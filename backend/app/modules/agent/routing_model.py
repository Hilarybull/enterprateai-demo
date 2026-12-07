"""A small routing model for the coordinator (agent audit 04, the PRD's "small routing model"): where no rule reads a request,
it picks the capability whose example requests are closest in meaning, with no AI provider and no network.

How it works: every example request is turned into word stems (with a small business vocabulary, so "wages" and "payroll" are
the same thing, and "borrow" is about funding); each capability is the TF-IDF weighted set of its examples' stems; a request
goes to the capability with the closest example (cosine similarity), only when that is clearly better than the next one.
Below the bar it says nothing, and the request goes on as before (the chat conductor, or the model when one is configured).

Trained on the examples below only. Its vocabulary was written after the rules' misses on tests/agent_routing_heldout.UNSEEN
had been seen, so that set no longer measures it fairly; HIDDEN, written before this model was first run, does
(docs/agent-audit/04-complete.md).
"""
from __future__ import annotations

import math
import re
from functools import lru_cache

MIN_SCORE = 0.34      # below this, no prediction
MIN_MARGIN = 0.06     # the best capability must beat the next one by this much

# Examples per capability: the PRD's requests, the first two routing sets, and plain descriptions of each capability
EXAMPLES: dict[str, list[str]] = {
    "idea_assessment": ["assess my business idea", "is the idea any good", "does this idea stack up", "is my idea viable", "will this business idea work",
                        "look at whether the idea makes sense"],
    "idea_validation": ["validate this idea", "validate my idea for a business"],
    "business_plan_draft": ["prepare a business plan", "write me a business plan", "I need a business plan to show the bank", "draft a business plan"],
    "launch_checklist": ["am I ready to launch", "are we ready to start trading", "is everything in place for us to launch", "launch readiness checklist"],
    "enquiry_lookup": ["review the enquiry from a customer", "pull up the enquiry", "find the message a customer sent us", "read the request from a client"],
    "service_answer": ["what services do you offer", "which products do we sell", "what do we offer customers",
                       "list our services and prices"],
    "new_proposal": ["prepare a proposal for a new website", "draft a proposal for a client"],
    "new_invoice": ["create an invoice for a customer", "bill a customer for work", "invoice a client for the retainer", "make an invoice"],
    "enquiry_to_quote": ["create a quotation", "put together a quote for a client", "quote a customer for a job", "give a customer a price"],
    "payment_followup": ["remind customers whose invoices are overdue", "chase everyone who hasn't paid", "nudge a customer about an overdue invoice",
                         "send reminders for late invoices"],
    "receipt_send": ["send the receipt for an invoice"],
    "credit_note": ["issue a credit note against an invoice", "credit an invoice back to a customer"],
    "new_contract": ["draw up a service agreement", "prepare a contract for a client retainer"],
    "add_customer": ["add a new customer", "add a client with their email", "new customer details"],
    "add_vendor": ["add a supplier", "set up a vendor"],
    "add_catalogue_item": ["add a service to the catalogue at a price", "put a product on our price list"],
    "record_expense": ["record an expense", "log money spent on something", "we paid a supplier for something, record it", "I bought something, record the cost"],
    "record_gaps": ["which customer records have missing details", "which suppliers are missing an email address", "customers with incomplete details",
                    "records without contact details"],
    "proposal_comparison": ["compare the vendor proposals for our RFP and recommend the best", "rank the bids we received", "which supplier proposal is best"],
    "rfq_opportunities": ["find RFQs we can respond to", "quote requests waiting that we could answer", "are there any open RFQs for us"],
    "procurement": ["draft an RFQ", "find suppliers for a service", "source a supplier nearby"],
    "funding_need": ["how much funding do we need", "how much money should we raise", "how much investment do we need to grow"],
    "funding_pack_draft": ["prepare investor materials", "put together an investor deck", "prepare a funding pack"],
    "funding_readiness": ["assess our funding readiness", "are we ready for a bank loan", "are we ready for a grant application", "are we ready for investors"],
    "health_check": ["give me a business health check", "how is the business doing overall", "run a health check on the company"],
    "survival_risk": ["can we make payroll", "will we run out of cash", "is there a cash crunch coming", "can we still pay salaries if a customer pays late",
                      "will there be enough in the bank to pay the team", "are we heading for a cash shortfall"],
    "hire_comparison": ["can we afford to hire a salesperson", "what would taking on a bookkeeper do to us", "should we hire an apprentice"],
    "price_change": ["can we reduce prices by 10%", "if we put our prices up how much business can we lose", "what happens to profit if we cut prices"],
    "cash_vs_sales": ["why are sales increasing but cash falling", "we are busier than ever so why is the bank balance going down",
                      "why does cash keep dropping when sales are up"],
    "client_loss": ["what happens if we lose our biggest customer", "what if a customer stops buying from us", "what if we lose a client"],
    "expansion_check": ["does our cash position support expansion", "do we have the money to open a second office", "can our finances support a new branch",
                        "can we afford to expand"],
    "risk_check": ["where are our biggest business risks", "what could go wrong for the business", "what are the main threats to the business",
                   "list our biggest risks"],
    "new_purchase_order": ["raise a purchase order to a supplier", "create a purchase order for equipment"],
    "sales_letter_draft": ["write a sales letter for our service"],
    "capacity_check": ["check whether we have capacity for more clients"],
    "records_question": ["how many invoices do I have", "which customers owe us money", "list my quotations", "show invoice number"],
}

_STOP = set("a an the and or of for to in on at by with from our my we i us you your me is are be was were do does did can could should would will "
            "it its this that these those there their them they what which how why when where who whom please just some any all much many more "
            "have has had get got if so but as into about than then also".split())
# A small business vocabulary: words that mean the same thing for routing
_SAME = {"wage": "salary", "wages": "salary", "payroll": "salary", "salaries": "salary", "staff": "employee", "team": "employee", "people": "employee",
         "borrow": "fund", "loan": "fund", "lend": "fund", "finance": "fund", "funding": "fund", "investment": "fund", "invest": "fund", "capital": "fund",
         "money": "cash", "bank": "cash", "balance": "cash", "funds": "cash", "healthy": "health", "overview": "health", "doing": "health",
         "exposed": "risk", "exposure": "risk", "threat": "risk", "threats": "risk", "danger": "risk", "vulnerable": "risk", "wrong": "risk", "risks": "risk",
         "client": "customer", "clients": "customer", "customers": "customer", "buyer": "customer", "buy": "offer", "sell": "offer", "provide": "offer",
         "offerings": "offer", "products": "service", "product": "service", "services": "service", "spent": "spend", "paid": "spend", "bought": "spend",
         "log": "record", "note": "record", "bid": "proposal", "bids": "proposal", "tender": "proposal", "proposals": "proposal",
         "hire": "recruit", "hiring": "recruit", "employ": "recruit", "taking": "recruit", "apprentice": "employee", "manager": "employee",
         "shop": "premises", "office": "premises", "branch": "premises", "site": "premises", "open": "launch", "trading": "launch",
         "cheaper": "price", "prices": "price", "pricing": "price", "late": "overdue", "unpaid": "overdue", "owe": "overdue",
         "contact": "detail", "phone": "detail", "email": "detail", "address": "detail", "missing": "incomplete", "without": "incomplete"}


def _stem(w: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if len(w) > 4 + len(suffix) - 2 and w.endswith(suffix):
            return w[: -len(suffix)]
    return w


def tokens(text: str) -> list[str]:
    out = []
    for w in re.findall(r"[a-z]+", str(text or "").lower()):
        if w in _STOP or len(w) < 2:
            continue
        w = _SAME.get(w, w)
        out.append(_SAME.get(_stem(w), _stem(w)))
    return out


@lru_cache(maxsize=1)
def _index():
    docs = [(cap, tokens(t)) for cap, items in EXAMPLES.items() for t in items]
    df: dict[str, int] = {}
    for _cap, toks in docs:
        for t in set(toks):
            df[t] = df.get(t, 0) + 1
    n = len(docs)
    idf = {t: math.log((1 + n) / (1 + c)) + 1 for t, c in df.items()}

    def vec(toks):
        tf: dict[str, float] = {}
        for t in toks:
            tf[t] = tf.get(t, 0) + 1
        v = {t: c * idf.get(t, math.log(1 + n) + 1) for t, c in tf.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norm for t, x in v.items()}
    return [(cap, vec(toks)) for cap, toks in docs], vec


def predict(text: str) -> tuple[str | None, float]:
    """(capability, score), or (None, score) when no capability is clearly the closest."""
    examples, vec = _index()
    q = vec(tokens(text))
    if not q:
        return None, 0.0
    best: dict[str, float] = {}
    for cap, v in examples:
        score = sum(x * v.get(t, 0.0) for t, x in q.items())
        if score > best.get(cap, 0.0):
            best[cap] = score
    ranked = sorted(best.items(), key=lambda kv: kv[1], reverse=True)
    if not ranked:
        return None, 0.0
    top, score = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0.0
    if score < MIN_SCORE or score - second < MIN_MARGIN:
        return None, round(score, 3)
    return top, round(score, 3)
