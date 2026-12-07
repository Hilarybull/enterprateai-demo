"""The coordinator's planner (agent audit step 2): one owner message -> a plan of tasks, each assigned to the specialist that owns
it, with the details the owner already gave and the order the tasks must run in.

Works without a model (rules), so the same plan is made whether or not an AI provider is available. The chat coordinator
(chat_agent.py) can also hand the planner a list of self-contained requests it wrote itself (``plan_from_requests``).

"Add Greenfield Cleaning as a customer, prepare a website proposal and create a £1,500 quotation. Let me review everything
before sending." becomes:
    t1 add_customer (Agent 4)        customer=Greenfield Cleaning
    t2 new_proposal (Agent 2)        customer, scope=website, total=1500      after t1
    t3 enquiry_to_quote (Agent 3)    customer, item=Website, 1500             after t1
    review_before_send = True (nothing is sent: every draft waits for approval anyway)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from app.modules.agent import specialists

# ── Reading the message ────────────────────────────────────────────────────────────────────────────────────────────────

_ACTION = (r"(?:add|create|make|prepare|draft|write|record|log|enter|invoice|bill|quote|send|remind|chase|follow up|compare|find|"
           r"assess|check|review|help|show|give|tell|validate|work out|calculate|reduce|cut|lower|hire|update|list|put|recommend|"
           r"run|model|simulate|look up|search|evaluate|shortlist|estimate|plan|set up|register|book|raise)")
_LEAD = r"(?:(?:then|also|and then|please|can you|could you|and)\s+)*"
_SPLIT = re.compile(rf"\s*(?:,\s*(?:and\s+)?|\s+and\s+|;\s*|\s+then\s+)(?={_LEAD}{_ACTION}\b|(?:an?|the)\s+(?:invoice|quote|quotation|proposal|expense)\b"
                    rf"|(?:what|which|how many|how much|why)\s+\w+)", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z'\"‘“])")
_STATEMENT = re.compile(r"^\s*(?:i|we)(?:'m|'ve|'d| am| have| had| want| would like| need| bought| paid| spent| run| own| sell| are|'re)?\b", re.I)
_REVIEW_FIRST = re.compile(r"\b(?:let me|i(?:'ll| will| want to)|i'd like to)\s+(?:review|check|see|approve)\b.*\b(?:before|first)\b|"
                           r"\b(?:don'?t|do not)\s+send\b|\bbefore sending\b|\breview (?:everything|it all|them) first\b", re.I)

_MONEY = re.compile(r"(£|\$|€|₦|GBP\s?|USD\s?|EUR\s?|NGN\s?)\s?(\d[\d,]*(?:\.\d+)?)\s*(k|m|thousand|million)?\b", re.I)
_CURRENCY = {"£": "GBP", "$": "USD", "€": "EUR", "₦": "NGN", "GBP": "GBP", "USD": "USD", "EUR": "EUR", "NGN": "NGN"}
_NAME = r"([A-Z][\w&'.-]*(?:\s+(?:[A-Z][\w&'.-]*|&|and|of|the)){0,5})"
_REQUEST = re.compile(r"^\s*(?:please\s+|can you\s+|could you\s+|and\s+|then\s+|also\s+)*" + _ACTION + r"\b", re.I)
_PRONOUN = re.compile(r"\b(?:them|they|their|him|her|it|this customer|that customer|the customer|this client|the client)\b", re.I)

# Capability rules for one fragment, most specific first. (capability, pattern)
_RULES: list[tuple[str, re.Pattern]] = [(cap, re.compile(rx, re.I)) for cap, rx in (
    # Agent 5 answers these from the records: a comparison of the proposals received, and the requests the business can quote for
    ("proposal_comparison", r"\b(?:compare|evaluate|rank|review|assess|score|shortlist)\b[^.]{0,60}\b(?:vendor|supplier|bidder)s?'?\s+(?:proposals?|bids?)"
                            r"|\b(?:rank|compare|evaluate|score|shortlist)\b[^.]{0,20}\b(?:proposals?|bids?|tenders? received|quotes? received)\b"
                            r"|\b(?:proposals?|bids?)\s+(?:\w+\s+){0,2}(?:submitted|received|got)\b|\b(?:best|top)\s+(?:three|3|two|2|five|5)\b[^.]{0,40}\b(?:proposals?|bids?|bidders?)\b"),
    ("rfq_opportunities", r"\b(?:find|show|any|list|which|what|are there)\b[^.]{0,30}\b(?:rfqs?|requests? for (?:a )?quot\w*|quote requests?)\b(?![^.]{0,30}\b(?:draft|write|create|send)\b)"
                          r"|\b(?:rfqs?|tenders?|opportunit\w+)\b[^.]{0,50}\b(?:respond|reply|bid|quote) (?:to|for|on)\b|\bopen rfqs?\b"),
    ("procurement", r"\b(?:rfqs?|rfps?|tenders?|request for (?:quotation|proposal)s?|(?:vendor|supplier|bidder)s?'? proposals?|proposals? (?:submitted|received)"
                    r"|find (?:me )?(?:new |some |a )?(?:suppliers?|vendors?)|\bsource\b[^.]{0,30}\b(?:suppliers?|vendors?)\b|supplier match)"),
    # Survival risk early warning (Agent 7): before the document rules, so "if Greenfield's invoice is paid late, can we pay
    # salaries?" is a cash question, never a new invoice
    ("survival_risk", r"\b(?:make|meet|cover|afford|pay)\s+(?:the\s+|our\s+|my\s+|next\s+|this month'?s\s+)?(?:payroll|salar(?:y|ies)|wages|staff|team|people|employees)\b"
                      r"|\benough\b[^.]{0,40}\b(?:to pay|to cover|for)\b[^.]{0,20}\b(?:payroll|salar|wages|staff|team|bills|rent|suppliers)"
                      r"|\bsurviv(?:e|al)\b|\bcash\s*(?:flow)?\s*(?:risk|crunch|gap|shortfall|problem|squeeze|warning)"
                      r"|\brun(?:ning)?\s+out\s+of\s+(?:cash|money)\b|\bcash\s*flow\s+forecast\b"
                      r"|\b(?:paid|pays|paying)\s+late\b[^.]{0,80}\b(?:salar|wages|bills|rent|payroll)|\b(?:late|delayed)\s+(?:payments?|invoices?)\b[^.]{0,80}\b(?:salar|wages|bills|rent|payroll)"),
    ("new_purchase_order", r"\bpurchase orders?\b|\b(?:raise|issue|send|draft)\s+(?:a\s+)?PO\b"),
    ("client_loss", r"\b(?:what if|what happens if|if)\s+we\s+los(?:e|t)\s+(?!money|cash|the bank)"),
    ("credit_note", r"\bcredit\s+(?:notes?|INV[- ]?\d|invoice|it|them)\b|\bcredit\b[^.]{0,30}\bback\b"),
    ("add_customer", r"\bas (?:a |an |our |my )?(?:new )?(?:customer|client)\b|\badd (?:a |an )?(?:new )?(?:customer|client)\b|\bnew (?:customer|client)\b(?!s)"),
    ("add_vendor", r"\bas (?:a |an |our |my )?(?:new )?(?:supplier|vendor)\b|\badd (?:a |an )?(?:new )?(?:supplier|vendor)\b"),
    ("add_catalogue_item", r"\b(?:catalogue|catalog|price list|service list|product list)\b"),
    ("record_expense", r"\b(?:record|log|add|enter|save)\b[^.]{0,40}\b(?:expense|cost|spend|spent|paid|purchase|bought|receipt from)\b|\bexpense\b"),
    ("record_gaps", r"\b(?:missing|incomplete|empty|without|no)\s+(?:an?\s+|their\s+)?(?:details|information|info|fields|emails?(?: address(?:es)?)?|phone(?: numbers?)?|addresses)\b"
                    r"|\brecords?\b[^.]{0,30}\bmissing\b"),
    ("payment_followup", r"\b(?:remind|chase|nudge)\b[^.]{0,60}\b(?:invoice|pay|paid|unpaid|customer|client|overdue|owe|debtors?|everyone|money)"
                         r"|\boverdue\b[^.]{0,40}\b(?:remind|chase)\b"),
    ("enquiry_lookup", r"\b(?:enquir|inquir)(?:y|ies)\b|\b(?:find|show|pull up|look up|open|read)\b[^.]{0,20}\b(?:message|query|request)\b[^.]{0,30}\b(?:from|sent)\b"),
    ("funding_pack_draft", r"\b(?:investor|lender|funding|pitch|investment)\s+(?:materials?|pack|deck|documents?|memo)\b"),
    ("funding_need", r"\bhow much (?:funding|money|investment|capital|finance)\b|\b(?:funding|investment|capital) (?:do )?(?:we|i) need\b"),
    ("expansion_check", r"\b(?:supports?|afford|ready (?:for|to)|room (?:for|to)|enough (?:cash|money) (?:for|to)|(?:have|got) (?:the )?(?:money|cash|funds) (?:for|to))\b[^.]{0,30}\b(?:expan\w*|grow(?:th|ing)?|scal(?:e|ing) up|open(?:ing)? (?:a )?(?:second|new|another) (?:site|shop|branch|location|office))"
                        r"|\bexpan\w*\b[^.]{0,40}\b(?:afford|affordable|support|cash position)\b"),
    ("new_proposal", r"\bproposals?\b"),
    ("enquiry_to_quote", r"\b(?:quote|quotation|estimate)\b(?!\s+me\b)"),
    ("new_invoice", r"\binvoice\b|\bbill (?:them|him|her)\b"),
    ("idea_validation", r"\bvalidat(?:e|ion)\b"),
    ("idea_assessment", r"\bassess\b[^.]{0,30}\bidea\b|\bidea\b[^.]{0,30}\b(?:assess|viable|viability|any good|work|stacks? up|worth|makes? (?:sense|money)|good one)\b"),
    ("business_plan_draft", r"\bbusiness plan\b"),
    ("launch_checklist", r"\bready to (?:launch|open|start trading)\b|\blaunch (?:checklist|readiness)\b"
                         r"|\b(?:in place|sorted|set up|ready)\b[^.]{0,25}\b(?:to|for (?:the )?)\s*(?:launch|open(?:ing)?|start trading)\b"),
    ("hire_comparison", r"\b(?:hir(?:e|ing)|recruit(?:ing)?|tak(?:e|ing) on|employ(?:ing)?|bring(?:ing)? in)\b[^.]{0,40}\b(?:salesperson|staff|employee|someone|person|manager|assistant|worker|developer|cleaner|apprentice|trainee|intern|graduate|"
                        r"freelancer|contractor|receptionist|accountant|bookkeeper|admin|[a-z]+er)\b"),
    ("health_check", r"\bhealth ?check\b|\bhow (?:is|'s) (?:my|our|the) business (?:doing|performing)\b"),
    ("price_change", r"\b(?:reduce|cut|lower|drop|raise|increase|put up|discount)\b[^.]{0,30}\bprices?\b|\bprices?\b[^.]{0,20}\bby \d"
                     r"|\bput\b[^.]{0,15}\bprices?\s+(?:up|down)\b|\bprices?\s+(?:up|down)\s+(?:by\s+)?\d"),
    ("cash_vs_sales", r"\b(?:cash|bank balance|money in the bank)\b[^.]{0,40}\b(?:fall|falling|down|drop|dropping|low|tight|shrink|decreas)"
                      r"|\b(?:sales|busier|busy|more work)\b[^.]{0,40}\b(?:but|so why|yet)\b[^.]{0,40}\b(?:cash|bank)\b"),
    ("client_loss", r"\blos(?:e|ing|t)\s+(?:our|my|the)?\s*(?:biggest|largest|top|main|best)?\s*(?:customer|client)\b"
                    r"|\b(?:biggest|largest|top|main|best)\s+(?:customer|client)\b[^.]{0,30}\b(?:leaves?|left|stops?|walks?|goes|went)\b"
                    r"|\bwhat (?:happens )?if\s+[A-Z][\w&'.-]*(?:\s+[A-Z][\w&'.-]*){0,3}\s+(?:stops? (?:buying|paying|using us)|leaves?|walks? away|goes elsewhere)\b"),
    ("risk_check", r"\brisks?\b|\bthreats?\b|\bwhat could go wrong\b|\bvulnerab\w*\b|\bweak (?:spots?|points?)\b"),
    ("service_answer", r"\b(?:what|which)\s+(?:services|products|do)\s+(?:do\s+)?(?:you|we)\s+(?:offer|sell|provide|do)\b|\b(?:services|products)\s+(?:do\s+)?(?:you|we)\s+(?:offer|sell)\b"),
    ("funding_readiness", r"\b(?:raise|raising|investment|investors?|funding|loan|grant|finance)\b"),
)]
_READINESS = re.compile(r"\breadiness\b|\bready\b|\bassess (?:our|my)\b", re.I)
_FUNDING_WORDS = re.compile(r"\b(?:raise|raising|investment|investors?|funding|loan|grant|finance)\b", re.I)

# The capabilities a task can have and which need a customer first
DOCUMENTS = {"new_proposal", "enquiry_to_quote", "new_invoice"}
# Other tasks for one customer: they share the customer named anywhere in the message ("a contract for X ... invoice them")
FOR_CUSTOMER = {"new_contract", "payment_followup", "receipt_send", "credit_note", "record_payment"}
# Tasks for one supplier: they wait for a supplier added in the same message and use its name
FOR_SUPPLIER = {"new_purchase_order", "supplier_bill"}
# Single tasks the coordinator answers itself (new capabilities, and requests the older rules misread)
DIRECT = {"survival_risk", "service_answer", "record_gaps", "health_check", "hire_comparison", "price_change", "cash_vs_sales", "enquiry_lookup",
          "launch_checklist", "funding_need", "funding_readiness_raise", "client_loss", "expansion_check", "proposal_comparison", "rfq_opportunities"}


@dataclass
class Task:
    id: str
    capability: str
    text: str                                  # the owner's words for this task
    specialist: str = ""
    answers: dict[str, Any] = field(default_factory=dict)
    depends_on: list[str] = field(default_factory=list)
    requested_by: str | None = None            # a specialist asked the coordinator for this task
    status: str = "planned"
    message: str = ""
    run_id: str | None = None
    result: dict[str, Any] = field(default_factory=dict)
    source: str = "rules"                      # "model": placed by the routing model or the AI model, a guess

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in ("id", "capability", "text", "specialist", "answers", "depends_on", "requested_by",
                                               "status", "message", "run_id", "result")}


@dataclass
class Plan:
    text: str
    tasks: list[Task]
    context: str = ""                          # statements that are not tasks ("I bought hosting from CloudHost for £240.")
    unplaced: list[str] = field(default_factory=list)       # requests no rule could place: the model is asked (coordinator.place)
    review_before_send: bool = False
    shared: dict[str, Any] = field(default_factory=dict)   # what several tasks use: customer, amount, scope

    @property
    def multi(self) -> bool:
        return len(self.tasks) >= 2


def money_in(text: str) -> tuple[float, str] | None:
    m = _MONEY.search(text or "")
    if not m:
        return None
    value = float(m.group(2).replace(",", ""))
    unit = (m.group(3) or "").lower()
    value *= 1000 if unit in ("k", "thousand") else 1_000_000 if unit in ("m", "million") else 1
    return value, _CURRENCY.get(m.group(1).strip().upper() if m.group(1).strip().isalpha() else m.group(1).strip(), "")


def _fragments(text: str) -> list[str]:
    out = []
    for sentence in _SENTENCE.split(" ".join(str(text or "").split())):
        for part in _SPLIT.split(sentence):
            part = part.strip(" ,;")
            if part:
                out.append(part)
    return out


def _asked(fragment: str) -> bool:
    try:
        from app.modules.agent import intent
        return intent.is_question(fragment)
    except Exception:      # noqa: BLE001
        return False


def _any_workflow(fragment: str) -> str | None:
    """Beyond the PRD's examples: the product's own task rules for every one of its workflows (intent.py), so "send the
    receipt for INV-3" or "draft a purchase order for Kit Ltd" are planned too. Only a request to act, never a question."""
    try:
        from app.modules.agent import intent
        from app.modules.agent.workflows import WORKFLOWS
        cap = intent.rule_capability(fragment, list(WORKFLOWS))
    except Exception:      # noqa: BLE001 - the planner's own rules still stand
        return None
    return cap if cap and specialists.owner_of(cap) else None


def classify(fragment: str, context: str = "") -> str | None:
    """The capability one fragment asks for, or None: the coordinator's rules first, then every workflow's own rules, then
    the small routing model."""
    return classify_with_source(fragment, context)[0]


def classify_with_source(fragment: str, context: str = "") -> tuple[str | None, str]:
    """(capability, where it came from: "rules" | "model" | ""). The routing model is a guess: it never reads a statement
    ("I want to launch…", "I have an idea…", "I already answered"), which belongs to the conversation it is part of."""
    found = _classify(fragment, context)
    found = found or (None if _asked(fragment) else _any_workflow(fragment))
    if found:
        return found, "rules"
    if len(fragment.split()) >= 3 and not _STATEMENT.match(fragment):
        from app.modules.agent import routing_model
        cap, _score = routing_model.predict(fragment)
        if cap and (cap == "records_question" or specialists.owner_of(_owned(cap))):
            return cap, "model"
    return None, ""


def _classify(fragment: str, context: str = "") -> str | None:
    for cap, rx in _RULES:
        if rx.search(fragment):
            if cap == "risk_check" and re.search(r"\bbiggest customer\b", fragment, re.I):
                continue
            if cap == "funding_readiness" and not _FUNDING_WORDS.search(fragment):
                continue
            if cap == "funding_readiness" and re.search(r"\braise\s+(?:a|an|the)\s+(?!loan\b|round\b|grant\b)", fragment, re.I) \
                    and not re.search(r"\b(?:funding|investment|investors?|capital|loan|grant)\b|£|\$|€|₦", fragment, re.I):
                continue
            return cap
    if _READINESS.search(fragment):
        if _FUNDING_WORDS.search(context):
            return "funding_readiness"
        if re.search(r"\blaunch\b", context, re.I):
            return "launch_checklist"
    return None


# ── Details the owner gave ─────────────────────────────────────────────────────────────────────────────────────────────

def _customer_in(fragment: str) -> str | None:
    for rx in (rf"\b[Aa]dd\s+{_NAME}\s+as\s+(?:a|an|our|my)\b", rf"\b(?:for|to|from|with)\s+{_NAME}(?=\s+(?:for|at|by|with|payable|due|as|and|on)\b|[,.;]|$)",
               rf"\b(?:invoice|quote|bill)\s+{_NAME}(?=\s+(?:for|£|\$|€|₦)|[,.;]|$)"):
        m = re.search(rx, fragment)
        if m:
            name = m.group(1).strip(" .,'")
            if name.lower() not in ("i", "my", "our", "the", "website", "new", "their") and not _MONEY.match(name) \
                    and not re.fullmatch(r"[A-Z]{1,5}[- ]?\d[\w-]*", name):      # INV-12 is a document, not a customer
                return name
    return None


def _scope_in(fragment: str) -> str | None:
    for rx in (r"\b(?:a|an|the|our|my)\s+(?:new\s+)?([a-z][a-z -]{1,30}?)\s+(?:proposal|quotation|quote|invoice)\b",
               r"\b(?:proposal|quotation|quote|invoice)\s+for\s+(?:their|the|a|an|our|my|its)?\s*(?:new\s+)?([a-z][a-z -]{2,40}?)(?=[,.;]|$|\s+(?:and|payable|due|by)\b)",
               r"\bfor\s+([a-z][a-z -]{2,40}?)(?=[,.;]|$|\s+(?:payable|due|by|within)\b)"):
        m = re.search(rx, fragment)
        if m:
            scope = re.sub(r"^(?:\d[\d,]*\s*)", "", m.group(1)).strip(" -")
            if scope and not re.fullmatch(r"(?:new|their|them|it|this|that|a|the)", scope):
                return scope
    return None


def _due_date(fragment: str, today: date) -> str | None:
    m = re.search(r"\b(?:within|in|net)\s+(\d{1,3})\s+days?\b|\b(\d{1,3})[- ]day terms\b", fragment, re.I)
    return (today + timedelta(days=int(m.group(1) or m.group(2)))).isoformat() if m else None


def _quoted(fragment: str) -> str | None:
    m = re.search(r"['\"‘“]([^'\"’”]{2,80})['\"’”]", fragment)
    return m.group(1).strip() if m else None


def _answers(cap: str, fragment: str, context: str, shared: dict, today: date) -> dict:
    """What this task can start with, from the owner's own words (its fragment, then the plan's context statements)."""
    a: dict[str, Any] = {}
    both = f"{fragment} {context}".strip()
    if cap == "add_customer":
        name = _customer_in(fragment)
        if name:
            a["customer_name"] = name
        email = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", fragment)
        if email:
            a["customer_email"] = email.group(0).rstrip(".")
    elif cap == "add_vendor":
        m = re.search(rf"\b[Aa]dd\s+{_NAME}\s+as\b", fragment)
        if m:
            a["vendor_name"] = m.group(1)
    elif cap in DOCUMENTS:
        name = None if _PRONOUN.search(fragment) and not _customer_in(fragment) else _customer_in(fragment)
        if name:
            a["customer_name"] = name
        amount = money_in(fragment)
        if amount:
            a["amount"] = amount[0]
        scope = _scope_in(fragment)
        if scope:
            a["scope"] = scope
        due = _due_date(fragment, today)
        if due and cap == "new_invoice":
            a["due_date"] = due
    elif cap in FOR_CUSTOMER:
        name = None if _PRONOUN.search(fragment) and not _customer_in(fragment) else _customer_in(fragment)
        if name:
            a["customer_name"] = name
    elif cap in FOR_SUPPLIER:
        vendor = re.search(rf"\b(?:from|to|with|for)\s+{_NAME}", fragment)
        if vendor and not _PRONOUN.fullmatch(vendor.group(1)):
            a["vendor_name"] = vendor.group(1).strip(" .,")
    elif cap == "record_expense":
        source = fragment if money_in(fragment) else both
        vendor = re.search(rf"\b(?:from|to|at|with)\s+{_NAME}", source) or re.search(rf"\bpaid\s+{_NAME}\s+(?=£|\$|€|₦|\d)", source)
        if vendor:
            a["vendor_name"] = vendor.group(1).strip(" .,")
        what = re.search(r"\b(?:bought|paid for|purchased|spent [^ ]+ on)\s+(.+?)\s+(?:from|at|for)\b", source, re.I) \
            or re.search(r"(?:£|\$|€|₦)\s?\d[\d,.]*\s+(?:for|on)\s+([a-z][a-z' -]{2,50}?)(?=\s*(?:[.,;]|$|\b(?:from|at|with|and)\b))", source, re.I)
        if what:
            a["description"] = what.group(1).strip()
        amount = money_in(source)
        if amount:
            a["amount"] = amount[0]
        if re.search(r"\b(?:bought|paid|purchased|spent)\b", source, re.I):
            a["paid"] = "yes"
        a["date"] = today.isoformat()
    elif cap == "add_catalogue_item":
        from app.modules.agent import workflows as _workflows  # noqa: F401 - loads newdocs in its own order
        from app.modules.agent.newdocs import item_name_in
        name = _quoted(fragment) or item_name_in(fragment)
        if name:
            a["name"] = name
        amount = money_in(fragment)
        if amount:
            a["price"] = amount[0]
    elif cap in ("idea_assessment", "idea_validation", "business_plan_draft"):
        idea = re.search(r"\b(?:start|open|launch|run|set up)\s+(?:an?\s+|my\s+)?(.+?business(?:\s+in\s+[A-Z][\w-]+)?)", both, re.I)
        if idea:
            a["description"] = idea.group(1).strip()
        where = re.search(r"\bin\s+([A-Z][\w-]+(?:\s+[A-Z][\w-]+)?)", both)
        if where:
            a["where"] = where.group(1)
        budget = money_in(context) if context else None
        if budget:
            a["budget"] = budget[0]
    elif cap in ("funding_readiness", "funding_pack_draft", "funding_need"):
        amount = money_in(both)
        if amount:
            a["amount"] = amount[0]
    elif cap == "hire_comparison":
        salary = money_in(both)
        if salary:
            a["salary"] = salary[0]
        months = re.search(r"\b(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+months?\b", both, re.I)
        if months:
            words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
            v = months.group(1).lower()
            a["delay_months"] = int(v) if v.isdigit() else words[v]
        uplift = re.search(r"\b(?:bring in|add|increase sales by|extra|more sales of|uplift of)\s+(£|\$|€|₦)?\s?(\d[\d,]*)", both, re.I)
        if uplift:
            a["uplift_monthly"] = float(uplift.group(2).replace(",", ""))
        role = re.search(r"\b(?:hire|recruit|take on|employ)\s+(?:an?\s+|another\s+)?([a-z]+(?:\s+[a-z]+)?)", both, re.I)
        if role:
            a["role"] = re.sub(r"\s+(?:at|for|on)$", "", role.group(1))
    elif cap == "price_change":
        pct = re.search(r"(\d{1,2}(?:\.\d+)?)\s*%", fragment)
        if pct:
            a["pct"] = float(pct.group(1))
        a["direction"] = "up" if re.search(r"\b(?:raise|increase|put up)\b", fragment, re.I) else "down"
    elif cap == "client_loss":
        m = re.search(rf"\b(?:los(?:e|ing|t)|if)\s+{_NAME}\s*(?:stops?|leaves?|walks?|goes|as\b|$|[?.,])", fragment)
        if m and not re.match(r"(?:our|my|the|a|we|they)\b", m.group(1), re.I):
            a["customer_name"] = m.group(1).strip(" .,'")
    elif cap == "expansion_check":
        amount = money_in(both)
        if amount:
            a["amount"] = amount[0]
    elif cap == "enquiry_lookup":
        name = _customer_in(fragment)
        if name:
            a["customer_name"] = name
    return a


# ── The plan ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def _follow_on(tasks: list[Task], cap: str, fragment: str) -> bool:
    """'What happens if …' right after a hiring or pricing question belongs to that question, not a new task."""
    return bool(tasks and tasks[-1].capability in ("hire_comparison", "price_change", "expansion_check")
                and cap in ("client_loss", "risk_check", "cash_vs_sales", "scenario_help", "expansion_scenario", "price_test")
                and re.search(r"\bwhat happens\b|\bwhat if\b|\bshow (?:me )?(?:what|how)\b", fragment, re.I))


def plan(text: str, today: date | None = None, records: dict | None = None) -> Plan:
    today = today or date.today()
    fragments = _fragments(text)
    review = bool(_REVIEW_FIRST.search(text or ""))
    context_parts: list[str] = []
    unplaced: list[str] = []
    questions: list[str] = []
    sources: dict[str, str] = {}
    picked: list[tuple[str, str]] = []
    for frag in fragments:
        if _REVIEW_FIRST.search(frag) and not classify(frag):
            continue
        cap, source = classify_with_source(frag, " ".join(fragments))
        sources[frag] = source
        if cap is None and _asked(frag):
            questions.append(frag)
            continue
        if cap is None and _REQUEST.match(frag) and not _REVIEW_FIRST.search(frag):
            unplaced.append(frag)
        if cap is None or (_STATEMENT.match(frag) and len(fragments) > 1 and cap not in ("hire_comparison",)
                           and any(classify(f, text) for f in fragments if f is not frag and not _STATEMENT.match(f))):
            context_parts.append(frag)
            continue
        picked.append((cap, frag))
    if any(sources.get(f) == "rules" for _c, f in picked):      # alongside other work, a question is a task of its own
        picked += [("records_question", q) for q in questions]
    else:
        context_parts += questions
    context = " ".join(context_parts)
    tasks: list[Task] = []
    for cap, frag in picked:
        if _follow_on(tasks, cap, frag):
            tasks[-1].text += f". {frag}"
            continue
        if any(t.capability == cap and cap not in DOCUMENTS for t in tasks):
            tasks[[t.capability for t in tasks].index(cap)].text += f". {frag}"
            continue
        if cap == "funding_readiness" and any(t.capability == "funding_readiness" for t in tasks):
            continue
        tasks.append(Task(id=f"t{len(tasks) + 1}", capability=cap, text=frag, source=sources.get(frag) or "rules"))
    # "Assess our readiness" after "I want to raise £100,000" is the funding check; a lone raise request is one too
    if not tasks and _FUNDING_WORDS.search(text or ""):
        tasks.append(Task(id="t1", capability="funding_readiness", text=text))
    shared: dict[str, Any] = {}
    for t in tasks:
        t.answers = _answers(t.capability, t.text, context, shared, today)
        if t.answers.get("customer_name") and "customer_name" not in shared and (t.capability in DOCUMENTS or t.capability in FOR_CUSTOMER or t.capability == "add_customer"):
            shared["customer_name"] = t.answers["customer_name"]
        for key in ("amount", "scope"):
            if t.answers.get(key) and key not in shared and t.capability in DOCUMENTS:
                shared[key] = t.answers[key]
    _link(tasks, shared, records or {})
    for t in tasks:
        owner = specialists.owner_of(_owned(t.capability))
        t.specialist = owner.key if owner else ""
    return Plan(text=text, tasks=tasks, context=context, review_before_send=review, shared=shared, unplaced=unplaced)


def add_task(p: Plan, capability: str, text: str, today: date | None = None, records: dict | None = None) -> Task:
    """A task the model placed (coordinator.place), joined to the plan with the same answers, links and owner as any other."""
    today = today or date.today()
    t = Task(id=f"t{len(p.tasks) + 1}", capability=capability, text=text)
    t.answers = _answers(capability, text, p.context, p.shared, today)
    p.tasks.append(t)
    for x in p.tasks:
        x.depends_on = []
    _link(p.tasks, p.shared, records or {})
    for x in p.tasks:
        x.depends_on = list(dict.fromkeys(x.depends_on))
        owner = specialists.owner_of(_owned(x.capability))
        x.specialist = owner.key if owner else ""
    return t


def _owned(capability: str) -> str:
    """Capabilities the planner uses that run as another capability of the same specialist."""
    return {"funding_readiness_raise": "funding_readiness"}.get(capability, capability)


def _on_record(records: dict, name: str | None) -> bool:
    want = " ".join(str(name or "").lower().split())
    return bool(want) and any(" ".join(str(c.get("name") or "").lower().split()) == want
                              for c in ((records.get("catalogue") or {}).get("customers") or []))


def _link(tasks: list[Task], shared: dict, records: dict) -> None:
    """Dependencies, shared details, and the work one specialist asks of another."""
    by_cap: dict[str, Task] = {}
    for t in tasks:
        by_cap.setdefault(t.capability, t)
    adder = by_cap.get("add_customer")
    enquiry = by_cap.get("enquiry_lookup")
    for t in tasks:
        if t.capability in DOCUMENTS:
            # The same customer, amount and scope across the drafts of one request ("them", "a £1,500 quotation")
            if shared.get("customer_name") and not t.answers.get("customer_name"):
                t.answers["customer_name"] = shared["customer_name"]
            for key in ("amount", "scope"):
                if key in shared and key not in t.answers:
                    t.answers[key] = shared[key]
            if adder and adder is not t:
                t.depends_on.append(adder.id)
            if enquiry and enquiry is not t:
                t.depends_on.append(enquiry.id)
        if t.capability in FOR_CUSTOMER and shared.get("customer_name") and not t.answers.get("customer_name"):
            t.answers["customer_name"] = shared["customer_name"]
        if t.capability in FOR_CUSTOMER and adder and adder is not t:
            t.depends_on.append(adder.id)
        if t.capability in FOR_SUPPLIER and "add_vendor" in by_cap:
            t.depends_on.append(by_cap["add_vendor"].id)
            t.answers.setdefault("vendor_name", by_cap["add_vendor"].answers.get("vendor_name"))
        if t.capability == "business_plan_draft" and "idea_assessment" in by_cap:
            t.depends_on.append(by_cap["idea_assessment"].id)
        if t.capability == "funding_pack_draft" and "funding_readiness" in by_cap:
            t.depends_on.append(by_cap["funding_readiness"].id)
    # Quote-to-Cash and Proposals need a customer on record: when the owner names someone new and the plan doesn't add them,
    # the specialist asks the coordinator, and Business Operations adds them first (PRD: "request coordination").
    if len(tasks) >= 2:
        added_names = {" ".join(str(t.answers.get("customer_name") or "").lower().split()) for t in tasks if t.capability == "add_customer"}
        names = list(dict.fromkeys(t.answers["customer_name"] for t in tasks if t.capability in DOCUMENTS and t.answers.get("customer_name")))
        for name in names:
            if " ".join(name.lower().split()) in added_names or _on_record(records, name):
                continue
            needing = [t for t in tasks if t.capability in DOCUMENTS and t.answers.get("customer_name") == name]
            owner = specialists.owner_of(needing[0].capability)
            added = Task(id=f"t{len(tasks) + 1}", capability="add_customer", text=f"Add {name} as a customer",
                         answers={"customer_name": name}, requested_by=owner.key if owner else None)
            tasks.insert(0, added)
            for t in needing:
                t.depends_on.append(added.id)


def plan_from_requests(requests: list[dict], today: date | None = None, records: dict | None = None) -> Plan:
    """A plan from the chat coordinator's own task list: [{"request": "...", "depends_on": [0, ...]}] (indices into the list)."""
    today = today or date.today()
    tasks: list[Task] = []
    for i, item in enumerate(requests or []):
        text = " ".join(str(item.get("request") or "").split())
        cap = classify(text, text) or item.get("capability")
        if not cap:
            continue
        task = Task(id=f"t{i + 1}", capability=cap, text=text)
        task.answers = _answers(cap, text, "", {}, today)
        for d in item.get("depends_on") or []:
            if isinstance(d, int) and 0 <= d < len(requests) and d != i:
                task.depends_on.append(f"t{d + 1}")
        tasks.append(task)
    shared: dict[str, Any] = {}
    for t in tasks:
        if t.answers.get("customer_name") and "customer_name" not in shared:
            shared["customer_name"] = t.answers["customer_name"]
    known = {t.id for t in tasks}
    for t in tasks:
        t.depends_on = [d for d in t.depends_on if d in known]
    _link(tasks, shared, records or {})
    for t in tasks:
        t.depends_on = list(dict.fromkeys(t.depends_on))
        owner = specialists.owner_of(_owned(t.capability))
        t.specialist = owner.key if owner else ""
    text = " ".join(str(r.get("request") or "") for r in requests or [])
    return Plan(text=text, tasks=tasks, shared=shared, review_before_send=bool(_REVIEW_FIRST.search(text)))


def direct_single(p: Plan) -> bool:
    """A one-task plan the coordinator answers itself rather than the older routing (new capabilities, known misreadings)."""
    if len(p.tasks) != 1:
        return False
    t = p.tasks[0]
    if t.capability in DIRECT:
        return True
    # "I want to raise £100,000 to expand": a funding request, never an expansion scenario
    if t.capability == "funding_readiness" and re.search(r"\b(?:raise|raising|investors?|investment)\b", p.text, re.I) and re.search(r"\bexpan", p.text, re.I):
        t.capability = "funding_readiness_raise"
        return True
    # "Review the enquiry from X and prepare a proposal": Agent 2, never procurement's proposal evaluation
    return False
