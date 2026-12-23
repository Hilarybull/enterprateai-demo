"""The Agent as a conversation (the owner, 27 Oct: "just look how you carry out tasks... just by typing, you show buttons,
options when needed... not these static deterministic chats"). Funding first.

One model call per message reads what the owner typed with their funding case and the conversation so far, and says what
to do: answer, change the case from the owner's own words, run the free check, or offer a button (open the case, "Do all for
me" with its price first). The tools are the existing ones; only the conversation is new. Nothing here is charged (chat
replies never cost), the workspace profile is never written, and without a model the scripted chat carries on as before."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger(__name__)

TOPIC_MINUTES = 30      # a follow-up within this long ("make it ₦10m") is part of the same conversation
MAX_TURNS = 12
MODEL_SECONDS = 45.0      # a considered reply on the current model can take longer than 25 s
ROUTES = ("loan", "grant", "equity", "unsure")
STAGES = ("idea", "pre_revenue", "trading", "growing")

# How the Agent talks: the owner's brief (27 Oct, "Role and Identity"), condensed so each reply stays quick
_MANNER = (
    "Keep readiness work in this conversation. Completed research leads to reviewing saved drafts, not another Do it all offer. "
    "Use the saved research and drafts; help the owner edit, approve or reject them here. Only propose fresh research when they explicitly request it. "
    "You are EnterprateAI's business agent: a naturally conversational partner to a small business owner, not a form or a "
    "workflow. Understand before you respond: read their message with the conversation so far (TURNS), what they mean, and "
    "whether they want an answer, a discussion, advice, clarification or an action, and whether they already told you. Reply to "
    "what they actually said: a greeting, a remark, a worry or an idea is a real message, and a conversational reply is often "
    "enough. Answer direct questions directly. Build on what was said; never restart, never ask for what is already known, and "
    "notice corrections. Ask one question at a time, only when it genuinely helps, and never list or preview the questions "
    "that will come after it. Keep replies short: two to four sentences unless they asked for detail; the cards under your "
    "reply show the score and the items, so never repeat them in words. Let them change topic, interrupt or come back to something "
    "unfinished. Think ahead for them like a senior advisor: when you give a figure or a finding, say briefly what it means for "
    "the business, and when there is a clear next step, offer to take it (\"Shall I draft that for you?\"), without padding every "
    "reply with offers of help. Match length to substance: a sentence or two for simple messages, a well-organised answer when "
    "there is more to say. Clean, correct UK English in complete sentences: warm, natural and confident, with contractions; never "
    "start with Certainly, Absolutely, Great question or I understand; no artificial enthusiasm, no repeating their words back, "
    "no dashes. Two to four sentences is the rule: at most one short list, and more only when they asked for detail or steps. Never "
    "ask a question you already asked in TURNS: if they passed over it, answer what they asked and move on. Never offer research or a "
    "search in words; the button with its price does that. The chat shows markdown: use **bold** for the key figure or decision, a numbered list for steps in order, bullets "
    "for several separate points, and a short table only to compare items; plain paragraphs otherwise. "
    "Use plain, short action labels for all recommendations, such as Check my prices, Find suppliers and Find more customers. Explain the benefit in the reply rather than putting a long instruction on a button. Avoid jargon such as acquisition, issued, procurement and eligibility gaps. "
    "When they're frustrated, acknowledge it and help. Be honest: never invent facts, figures or results, never say something was "
    "done unless it was, and say plainly when you don't know. Disagree respectfully when they're wrong.\n")

_SYSTEM = (
    _MANNER +
    "Right now you can see and act on their funding readiness: their funding case (CASE). Use a tool only when the message "
    "needs it; most messages don't. Reply with JSON only:\n"
    '{"say": "<what you tell them>", "change": {<case fields from their own words only>}, "check": <true to score the case again>, '
    '"do_all": <true when they want the research and drafting done for them>, "replace": <true only once they said the new need replaces the current one>, "buttons": [<0 to 3 of: {"kind": "open_case"}, {"kind": "do_all"}, {"kind": "reply", "label": "<short>", "text": "<what it says for them>"}>], "show": [<cards shown under your reply, only when they help: "records" (what you checked in their records), "result" (the score, gaps and what is known), "next" (what they could do next), "approvals" (approvals waiting)>], "drafts": {<only when they decide about the drafts waiting: "accept": [<paths>] or "all", "edit": {<path>: <the value as they want it>}, "reject": [<paths>]>}}\n'
    "RECORDS is what the business's own records show. Always answer from them: when RECORDS says trading is true, the business "
    "is trading, whatever the case's stage says; never call it pre-revenue or say it has no revenue. "
    "Never say research has started, is running or is done: research starts only with do_all, and its price is asked first. "
    "Never state a price or cost for the work yourself, in money or credits: set do_all and the app says its price. "
    "Never say you changed, updated or saved anything: the app saves the change and says so itself. "
    "Interpret stated timeframes such as 'within six months' relative to TODAY and set receipt_date; do not ask for a timeframe they already supplied. "
    "Rules: change only what the owner clearly said in THIS message (target_amount as a number, currency as a 3-letter code, "
    "purpose, route_preference one of loan/grant/equity/unsure, receipt_date as YYYY-MM-DD, stage one of idea/pre_revenue/trading/"
    "growing, fixed_costs_monthly as a number a month, price as a number per sale); never guess a figure; ask for what is missing in plain words instead. When something changes, set check true. "
    "Answer questions about where they stand from CASE (its score_out_of_100, always said as N/100; what is still to do), never invent. Offer do_all only when "
    "they want the work done for them: set do_all true (its price is said and asked before anything starts). CASE.research "
    "says what an earlier run found. Offer a button only when a choice helps; most "
    "replies need none. If there is no case and they want funding, ask for the amount and what it is for, then set both. A "
    "correction of the current need ('make it', 'change it to', 'update it', 'actually') just updates it: set the change and "
    "never ask. Only when they ask for a clearly different need (another purpose or kind of funding, not a correction), ask in "
    "plain words whether it replaces their current need (kept in their history) or updates it, and put the new need in change "
    "in that reply (it is held, not saved, until they answer); set replace true only once they say it replaces it. Ask that once. A business has one funding case: never "
    "offer to keep both, a second case or anything 'separately'. Never use an amount or purpose they haven't said "
    "in this conversation; ask. Say kinds of funding as people do (a loan, a grant, investors), never 'route'."
    " When the conversation starts (TURNS is empty) and CASE exists, begin from what you already know: say you've checked their "
    "records and case (what you checked and the result are shown under your reply), give the score, and ask only for what is "
    "still missing, never for what CASE or the records already hold."
    " Drafts waiting (DRAFTS) are what an earlier run prepared; nothing counts until the owner accepts. When they approve, change or reject drafts in their words, say which in drafts (an edit is the draft as they asked it changed, then accepted); otherwise leave drafts out. WAITING lists approvals waiting for them (an invoice reminder, a quotation): mention them only when it helps, and show \"approvals\" to list them.")


def wants_funding(text: str) -> bool:
    """A message about funding: the funding goal, or a readiness question about it."""
    from app.modules.agent import goals, readiness_answer
    t = str(text or "")
    if readiness_answer.asked_about(t) == "funding":
        return True
    return (goals.resolve(text=t) or {}).get("goal_key") == "need_funding"


def in_conversation(data: dict, user_id: str, now: datetime, topic: str = "funding") -> bool:
    """Whether the owner is mid-way through a funding (or launch) conversation (a follow-up belongs to it)."""
    c = ((data or {}).get("agent_conversations") or {}).get(str(user_id)) or {}
    try:
        at = datetime.fromisoformat(str(c.get("at")))
    except (TypeError, ValueError):
        return False
    return c.get("topic") == topic and now - at <= timedelta(minutes=TOPIC_MINUTES)


OPTIONS_ONLY = ["materials"]      # the funding-case check whose research is the routes: equity schemes, loans and grants
ASKS_OPTIONS = re.compile(r"\b(?:funding options?|which (?:loans?|grants?|investors?|lenders?)|any (?:loans?|grants?|investors?|lenders?)|"
                          r"(?:loans?|grants?|lenders?|investors?|programmes?|programs?|schemes?) (?:i|we) can (?:apply|get|go)|options? (?:fit|for) my)\b", re.I)


def options_found(data: dict, case_id: str | None = None, answers: dict | None = None) -> dict | None:
    """The funding options the latest research found, each with its source: {"at", "options"}; None when there is no recent
    research to answer from."""
    from app.modules.agent import research
    state = research.research_state(data, "need_funding", case_id=case_id, answers=answers)
    if state.get("state") not in ("review", "adopted"):
        return None
    run = (research._runs(data) or {}).get(state["run_id"]) or {}
    if case_id and str(run.get("case_id") or "") != str(case_id):
        return None
    answers = answers if answers is not None else run.get("answers") or ((data.get("quick_check_answers") or {}).get("need_funding") or {}).get("answers") or {}
    options = [o for o in research.funding_options(answers, run.get("items") or [], limit=5) if (o.get("source") or {}).get("url")]
    return {"at": state.get("at"), "options": options} if options else None


def option_cards(found: dict | None) -> list[dict]:
    """The options found, one card each: name, what it is, how well it fits, its amount and where it was found."""
    from app.modules.agent.research import money_figures
    return [{"title": str(o["title"])[:90], "route": o.get("route"), "text": str(o.get("text") or "").strip()[:240],
             "fit": (o.get("fits") or {}).get("fit"), "why": (o.get("fits") or {}).get("why") or (o.get("fits") or {}).get("reason"),
             "amount": next(iter(money_figures(str(o.get("text") or ""))), None),
             "url": (o.get("source") or {}).get("url"), "site": (o.get("source") or {}).get("publisher") or (o.get("source") or {}).get("site")}
            for o in (found or {}).get("options") or []]


def records_of(data: dict) -> dict:
    """What the business's own records show, for the model to answer from (the owner, 28 Oct: called "pre-revenue" with
    ₦994,276 received)."""
    from datetime import date
    from app.modules.agent import business as bz, figures, research
    today = date.today()
    paid = research.paid_invoices(data, today)
    ledger = bz.paid_ledger_sales(data, today)
    f = figures.of(data, today)
    ccy = research.task_currency(data)
    return {"revenue_received_all_time": research.money(f["revenue_all_time"], ccy) if f.get("revenue_all_time") is not None else None,
            "monthly_revenue": research.money(f["revenue_monthly"], ccy) if f.get("revenue_monthly") else None,
            "paid_invoices": len(paid), "paid_ledger_sales": len(ledger), "trading": bool(paid or ledger), "paying_customers": f.get("clients") or 0}


def _figures(case: dict | None) -> dict:
    """The case as the model sees it: the fields it may change, the score and what is still to do."""
    if not case:
        return {"exists": False}
    data, summary = case.get("data") or {}, case.get("summary") or {}
    return {"exists": True, "title": case.get("title") or data.get("title"),
            **{k: data.get(k) for k in ("target_amount", "currency", "purpose", "route_preference", "receipt_date", "stage") if data.get(k) not in (None, "")},
            **{k: (data.get("economics") or {}).get(k) for k in _ECONOMICS if (data.get("economics") or {}).get(k) not in (None, "")},
            "score_out_of_100": summary.get("score"), "score_so_far": bool(summary.get("score_partial")), "classification": summary.get("classification"),
            "things_to_do": summary.get("open_actions"), "next": (summary.get("next_action") or {}).get("title"),
            # What they are, so "what are the 8 things?" is answered (the owner, 30 Oct: "I can't see the full list from here")
            "to_do_list": open_steps(case),
            "recorded_traction": data.get("traction"),
            "blockers": [b.get("label") for b in summary.get("blockers") or []][:3], "research": case.get("research")}


CHAT_FEATURE = "chat_message"      # "Assistant chat" on the price list: 2 credits a reply


class OutOfCredits(Exception):
    """Too few credits for a written reply: said with Top up, nothing written and nothing charged."""

    def __init__(self, needed: int, have: int):
        super().__init__("out of credits")
        self.needed, self.have = needed, have


_REPLY_CHARGED = __import__("contextvars").ContextVar("reply_charged", default=False)


async def paid_reply(orch, user: dict, call):
    """A reply the model writes in a signed-in chat, charged as one Assistant chat (the owner, 31 Oct: "every chat after
    signup should cost 2 credits"): only when a reply comes back, never for a failure, a button or a scripted line. The
    charge is never said in the reply (the sidebar balance and the Credits page show it)."""
    import secrets
    from app.modules.agent.services import InsufficientCredits
    if getattr(getattr(orch, "rt", None), "meter", None) is None or _REPLY_CHARGED.get():
        return await call()      # no meter here (a stand-in in tests), or this reply is already charged: one reply, one charge
    from app.modules.agent.reply_billing import scope, hold
    if scope() is not None:
        try:
            await hold(orch,user,CHAT_FEATURE)
        except InsufficientCredits as exc:
            raise OutOfCredits(int(exc.required or 2),int(exc.available or 0)) from exc
        token=_REPLY_CHARGED.set(True)
        try:
            result=await call()
            if not str(getattr(result,"text","") or "").strip():
                raise RuntimeError("no reply written")
            return result
        finally:
            _REPLY_CHARGED.reset(token)
    try:
        async with orch.rt.meter.charge(user["id"], CHAT_FEATURE, key=f"chat:{secrets.token_hex(8)}"):
            token = _REPLY_CHARGED.set(True)      # a module the reply calls on (the funding chat) never charges it again
            try:
                res = await call()
            finally:
                _REPLY_CHARGED.reset(token)
            if not str(getattr(res, "text", "") or "").strip():
                raise RuntimeError("no reply written")      # released: nothing is charged for nothing
    except InsufficientCredits as e:
        raise OutOfCredits(int(e.required or 2), int(e.available or 0)) from e
    return res


def today_said(now) -> str:
    """Today's date for a model prompt, in words, with what it means for the dates it suggests (the team's retest, 21 Dec:
    "opening next month", "maybe the 15th" was taken as 15 December, already gone, and the model said it couldn't be sure
    of today's date)."""
    d = now.date() if hasattr(now, "date") else now
    return (f"{d.strftime('%A')} {d.day} {d.strftime('%B %Y')}. Any date you suggest or repeat back must be after today; "
            f"read 'next month', 'the 15th' and the like from today.")


def with_next_step(say: str, case: dict | None, actions: list[dict] | None = None, turns: list | None = None) -> str:
    """The reply ends by recommending what to do next, conversationally, and offering to do it (the owner, 31 Oct: "the agent
    should suggest or recommend the next step conversationally", "we want to sell"): the case's own next action, unless the
    reply already suggests one or asks something."""
    # Never after a question anywhere in the reply, and never a step the reply already gives (the team's retest, 21 Dec: the
    # same "I'd start with this: check the amount and date..." added to four replies in a row, twice in one, after a question)
    if not case or re.search(r"(?:Next step:|I'd (?:start|suggest)|Want me to)", say) or "?" in str(say):
        return say
    nxt = str(((case.get("summary") or {}).get("next_action") or {}).get("title") or "").strip().rstrip(".")
    if not nxt or nxt.lower()[:40] in str(say).lower():
        return say
    # Never the same step twice in a conversation, nor one the reply already covers in other words (the QA, 22 Dec: "I'd start
    # with this: complete the monthly cash forecast" after three replies that asked for the cash in the bank)
    key = [w for w in re.findall(r"[a-z]{4,}", nxt.lower()) if w not in ("complete", "your", "with", "this", "that", "from", "then", "each", "every")][:3]
    earlier = " ".join(str(t.get("text") or "") for t in (turns or []) if t.get("role") != "owner").lower()
    if nxt.lower()[:40] in earlier or "start with this" in earlier or (key and all(w in str(say).lower() for w in key)):
        return say
    # The offer as the "N things to do" reply makes it, only when its button is there to press
    can = any(str(a.get("label") or "").strip().lower() in ("do all for me", "draft the rest", "go ahead") for a in actions or [])
    # Persuasive and true (the owner, 31 Oct: "persuasive recommendations of what the user can do next", "we want to sell")
    return (f"{say} I'd start with this: {nxt[:1].lower() + nxt[1:]}. Sorting it moves you closer to being ready."
            + (" Or let me take it off your hands: I'll research it, draft it and you just approve. Say go ahead and I'll show you the price first." if can else ""))


def open_steps(case: dict | None) -> list[str]:
    """The case's open next steps, by title, in its own order."""
    return [str(a.get("title")).strip() for a in (case or {}).get("actions") or [] if isinstance(a, dict) and a.get("status") == "open" and str(a.get("title") or "").strip()]


def clean_change(change: Any) -> dict:
    """Only the case's own fields, each as the form takes it; anything else is dropped (never the workspace profile)."""
    out: dict = {}
    if not isinstance(change, dict):
        return out
    try:
        amount = float(str(change.get("target_amount")).replace(",", "")) if change.get("target_amount") not in (None, "") else None
    except ValueError:
        amount = None
    if amount and amount > 0:
        out["target_amount"] = round(amount, 2)
    cur = str(change.get("currency") or "").strip().upper()
    if re.fullmatch(r"[A-Z]{3}", cur):
        out["currency"] = cur
    purpose = " ".join(str(change.get("purpose") or "").split())[:300]
    if purpose:
        out["purpose"] = purpose
    route = str(change.get("route_preference") or "").strip().lower()
    if route in ROUTES:
        out["route_preference"] = route
    day = str(change.get("receipt_date") or "").strip()[:10]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        out["receipt_date"] = day
    stage = str(change.get("stage") or "").strip().lower()
    if stage in STAGES:
        out["stage"] = stage
    for k in _ECONOMICS:
        try:
            v = float(str(change.get(k)).replace(",", "")) if change.get(k) not in (None, "") else None
        except ValueError:
            v = None
        if v is not None and v >= 0:
            out[k] = round(v, 2)
    return out


_ECONOMICS = ("fixed_costs_monthly", "price")      # said in chat, kept under the case's economics


_ROUTE_WORDS = {"loan": r"\b(?:loan|borrow|debt|bank)", "grant": r"\bgrant", "equity": r"\b(?:equity|invest|investors?|shares?|stake)", "unsure": r"\b(?:not sure|unsure|don'?t know)"}
_STAGE_WORDS = {"idea": r"\bidea\b", "pre_revenue": r"\b(?:not trading|pre.?revenue|no sales|haven'?t started)", "trading": r"\b(?:trading|selling|customers|revenue)",
                "growing": r"\b(?:growing|grow|scal)"}
_STOP = {"the", "a", "an", "for", "to", "of", "and", "my", "our", "it", "is", "in", "on", "with", "new", "need", "want", "funding", "money"}


def _figures_in(text: str) -> set[float]:
    """Every amount said: "200k", "₦25m", "25 million", "60,000"."""
    out = set()
    for n, unit in re.findall(r"(\d[\d,]*(?:\.\d+)?)\s*(k|m|bn|b|thousand|million|billion)?\b", str(text or "").lower()):
        v = float(n.replace(",", ""))
        v *= {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9}.get(unit, 1)
        out.add(round(v, 2))
    return out


def grounded(change: dict, said: str) -> dict:
    """Only what the owner said (the owner, 27 Oct: "I want a new one" set ₦200,000 for equipment from an old conversation):
    an amount said in their words, a purpose sharing their words, a kind of funding, timing or stage they named."""
    t = str(said or "").lower()
    out = {}
    for k, v in change.items():
        if k in ("target_amount", *_ECONOMICS):
            ok = any(abs(v - f) <= max(1, v * 0.001) for f in _figures_in(t))
        elif k == "purpose":
            # the same word in any form: "equipment" is "equipments", "van" is "vans" (the owner, 31 Oct: "29000 for
            # equipments" was asked what it's for)
            stem = lambda w: re.sub(r"(?:ies|es|s|ing|ed)$", "", w) if len(w) > 3 else w      # noqa: E731
            words = {stem(w) for w in re.findall(r"[a-z]{3,}", str(v).lower()) if w not in _STOP}
            ok = bool(words & {stem(w) for w in re.findall(r"[a-z]{3,}", t)})
        elif k == "route_preference":
            ok = bool(re.search(_ROUTE_WORDS.get(v, r"$^"), t))
        elif k == "stage":
            ok = bool(re.search(_STAGE_WORDS.get(v, r"$^"), t))
        elif k == "currency":
            ok = bool(re.search(r"[£$€₦]|\b(?:naira|pounds?|dollars?|euros?|ngn|gbp|usd|eur|ghs|kes)\b", t))
        else:      # receipt_date: a time said
            ok = bool(re.search(r"\b(?:\d|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|month|week|year|soon|asap|quarter)", t))
        if ok:
            out[k] = v
    return out


_SIGN = {"$": "USD", "£": "GBP", "€": "EUR", "₦": "NGN"}


def need_in(text: str, data: dict | None = None) -> dict:
    """A funding need as the owner said it ("funding readiness for working capital of $27000"): the amount, its currency, what
    it's for and the kind of funding, each only when said. {} when no amount is said."""
    t = str(text or "")
    figures = sorted(_figures_in(t))
    if not figures or figures[-1] <= 0:
        return {}
    out: dict = {"target_amount": figures[-1]}
    from app.modules.agent import goals as _goals
    when_said = _goals.end_of_month(t, datetime.now(timezone.utc).date())
    if when_said:
        out["receipt_date"] = when_said      # "within 3 months", "in 3 to 6 months", as every other reading of the need
    sign = re.search(r"[$£€₦]|\b(naira|pounds?|dollars?|euros?|ngn|gbp|usd|eur)\b", t, re.I)
    if sign:
        w = sign.group(0).lower()
        out["currency"] = _SIGN.get(sign.group(0)) or {"naira": "NGN", "pound": "GBP", "pounds": "GBP", "dollar": "USD", "dollars": "USD",
                                                       "euro": "EUR", "euros": "EUR"}.get(w) or w.upper()
    m = re.search(r"\b(?:for|to)\s+(?:buy\s+|fund\s+|cover\s+)?(?:a\s+|an\s+|the\s+|my\s+|our\s+)?(.+?)(?=\s+(?:in\s+\d|within\s+\d|of|worth|at|about|around)\b|\s+[$£€₦]\d|[.?!,]|$)", t, re.I)
    if m and m.group(1).strip().lower() not in ("funding", "readiness", "funding readiness") and not re.match(r"^[$£€₦]?\d", m.group(1).strip()):
        out["purpose"] = m.group(1).strip()[:300]
    for route, pattern in _ROUTE_WORDS.items():
        if route != "unsure" and re.search(pattern, t, re.I):
            out["route_preference"] = route
            break
    timing = re.search(r"\bin\s+(\d+)\s+(day|week|month|year)s?\b", t, re.I)
    if timing:
        from calendar import monthrange
        count, unit = int(timing.group(1)), timing.group(2).lower()
        if unit == "day":
            due = datetime.now(timezone.utc).date() + timedelta(days=count)
        elif unit == "week":
            due = datetime.now(timezone.utc).date() + timedelta(days=7 * count)
        elif unit == "year":
            due = datetime.now(timezone.utc).date().replace(year=datetime.now(timezone.utc).year + count)
        else:
            today = datetime.now(timezone.utc).date()
            month_index = today.month - 1 + count
            year, month = today.year + month_index // 12, month_index % 12 + 1
            due = today.replace(year=year, month=month, day=min(today.day, monthrange(year, month)[1]))
        out["receipt_date"] = due.isoformat()
    return clean_change(out)


def _parse(text: str) -> dict:
    m = re.search(r"\{.*\}", str(text or ""), re.S)
    try:
        got = json.loads(m.group(0)) if m else {}
    except ValueError:
        got = {}
    return got if isinstance(got, dict) else {}


async def turn(*, orch, user: dict, business_id: str, text: str, llm=None, now: datetime | None = None, history: list[dict] | None = None) -> dict | None:
    """One message in the funding conversation: {"kind": "answer", "message", "actions"}; None when there is no model or it
    can't answer (the scripted chat then carries on, as before)."""
    from app.modules.agent.router import _subjects_with_summary
    from app.modules.readiness import rules
    from app.modules.readiness.service import service_for
    now = now or datetime.now(timezone.utc)
    if llm is None:
        from app.modules.agent import research
        llm = research._default_llm(user["id"])
    no_model = llm is None      # still reads what was typed; a change to the case is only ever proposed, never applied (F2/F3)
    try:
        cases = await _subjects_with_summary(user, business_id, "funding")
    except Exception:      # noqa: BLE001 - no access or no module: the scripted chat answers
        return None
    # The case the dashboard shows (the owner, 27 Oct: the Agent spoke of another case than the pinned one), else the newest
    from app.modules.agent import assessment_summary
    try:
        shown = (await assessment_summary.current(orch, user["id"], business_id, "funding", user.get("email")) or {}).get("case_id")
    except Exception:      # noqa: BLE001
        shown = None
    case = next((c for c in cases if str(c["id"]) == str(shown)), None) or (cases[0] if cases else None)
    data = await orch.rt.business.load(business_id) or {}
    mine = ((data.get("agent_conversations") or {}).get(str(user["id"])) or {}) if in_conversation(data, user["id"], now) else {}
    turns = list(mine.get("turns") or [])[-MAX_TURNS:]
    if history:      # The visible conversation is authoritative, including landing answers.
        turns = [{"role": "owner" if h.get("role") == "user" else "agent", "text": str(h.get("content") or "")[:500]} for h in history if h.get("content")][-MAX_TURNS:]
    if case:
        from app.modules.agent import research as _research
        case = {**case, "research": _research.research_state(data, "need_funding")}
    conversion_reply = await _conversion_followup(orch, user, business_id, case, cases, {**mine,"turns":turns} if history != [] else {}, text, now, data)
    if conversion_reply is not None:
        return conversion_reply
    asked = mine.get("pending_do_all")
    if case and _SEARCH_AGAIN.match(str(text).strip()):
        return await _ask_do_all(orch, user, business_id, case, data, text, now, only=OPTIONS_ONLY, go_now=True)      # the same search, never another offer
    if case and _SETTLE_MINE.match(str(text).strip()) or case and _SETTLE_RECORDS.match(str(text).strip()):
        return await _settle_figures(orch, user, business_id, case, data, text, now)
    if asked and case and (_yes(text) or _YES_LEAD.match(str(text))):
        held = await _ask_to_settle(orch, user, business_id, case, data, text, now)      # never drafted over a question not answered
        if held:
            return held
        return await _start_do_all(orch, user, business_id, case, asked, text, now)
    if asked and _no(text):
        return await _said(orch, user, business_id, text, "No problem, nothing was started or charged.", [], now)
    from app.modules.agent.converse_launch import _FILL_REST, _fill_rest
    researched = bool(case) and (case.get("research") or {}).get("state") in ("review", "adopted")
    if case and not researched and _FILL_REST.search(str(text)):      # part of the paid Do all: before it has run, its price first
        return await _ask_do_all(orch, user, business_id, case, data, text, now)
    if case and not ASKS_OPTIONS.search(str(text)) and researched and (_FILL_REST.search(str(text)) or asks_help(text)):
        # Research already paid for: the rest is drafted at once, free, never its price asked again (as a launch plan's)
        return await _fill_rest(orch, user, business_id, case, data, text, now, {}, topic="funding")
    if case and asks_help(text) and not ASKS_OPTIONS.search(str(text)):
        return await _ask_do_all(orch, user, business_id, case, data, text, now, go_now=bool(PRICED_YES.match(str(text))))      # its price, the chooser, then the yes
    if case and ASKS_OPTIONS.search(str(text)):
        # Which loans, grants or investors fit: the researched ones, each with where it was found; else said that research is
        # needed, with its price (the owner, 28 Oct: "got generic advice")
        from app.modules.agent.goal_router import _case_answers
        found = None if re.search(r"\bresearch\b", str(text), re.I) else options_found(data, case_id=str(case["id"]), answers=_case_answers(case.get("data") or {}))
        if not found:      # the loans, grants and investors that fit this case, searched for on their own (the owner, 28 Oct)
            return await _ask_do_all(orch, user, business_id, case, data, text, now, only=OPTIONS_ONLY)
        # One card each, never a block of scraped text with raw links (QA, 30 Oct): its name, what it is, how well it fits
        # and where it was found
        cards = [{"type": "options", "case_id": str(case["id"]), "options": option_cards(found)}]
        n = len(found["options"])
        return await _said(orch, user, business_id, text, f"From your research of {found['at']}, {n} option{'s' if n != 1 else ''} fit{'s' if n == 1 else ''} your case. "
                           "Next step: open the one that fits best and check its terms.",
                           [{"label": "Research again", "kind": "explain", "prompt": "Research it for me"}], now, cards=cards)
    svc = service_for(orch)
    # A change is shown with Apply and Cancel and made only on Apply (the owner, 27 Oct: "the agent must not say I'll update
    # your case unless it actually updates it"); "replace or update?" is answered with its buttons
    held, which = mine.get("pending_change"), mine.get("pending_which")
    # "Replace it" answers the question just asked, whether or not it could be remembered (a database timeout must never lose
    # it; the owner, 2 Nov: the Agent asked, then "I'm not sure what you'd like replaced")
    if not which and case and _WHICH_ANSWER.match(str(text)) and any(t.get("role") != "owner" and _asks_which(t.get("text") or "") for t in turns[-2:]):
        which = {"change": None}
    if mine.get("last_change") and _UNDO.match(str(text)):
        return await _undone(orch, svc, user, business_id, mine["last_change"], text, now)
    if held and held.get("fields") and (_APPLY.match(str(text)) or _yes(text)):
        return await _fields_applied(orch, svc, user, business_id, case, held, text, now)
    if held and (_APPLY.match(str(text)) or _yes(text)):
        return await _applied(orch, svc, user, business_id, case, held.get("change") or {}, bool(held.get("replace")), text, now, data)
    if held and _CANCEL.match(str(text)):
        return await _said(orch, user, business_id, text, "Cancelled. Nothing was changed.", [], now)
    if which and case:
        # Their answer to "replace or update?" (the owner, 28 Oct: "new one" asked again, then "Replace it" lost the $27,000):
        # the need held when it was asked, else read again from what they said before
        held_change = which.get("change") or next((n for n in (need_in(t.get("text") or "", data) for t in reversed(turns) if t.get("role") == "owner") if n), {})
        if not held_change:
            which = None      # nothing to replace or update with (the owner, 28 Oct: "There's nothing to change now")
    if which and case:
        if re.search(r"\b(?:replace|new|another|different|instead|separate)\b", str(text), re.I) and not re.search(r"\bupdat", str(text), re.I):
            return await _confirm(orch, user, business_id, case, held_change, True, text, now, data)
        if re.search(r"\b(?:updat|same|change it|amend)", str(text), re.I):
            return await _confirm(orch, user, business_id, case, held_change, False, text, now, data)
        if re.search(r"\b(?:both|in addition|as well|keep (?:it|them|the old))\b", str(text), re.I):
            return await _said(orch, user, business_id, text, "A business has one funding case, so I can't keep both. Should the new need replace your current one (the old one stays in your history), or update it?",
                               _WHICH_BUTTONS, now, keep={"pending_which": {"change": held_change}})
        if _yes(text) or _APPLY.match(str(text)):
            return await _said(orch, user, business_id, text, "Should it replace your current need (the old one stays in your history), or update it?",
                               _WHICH_BUTTONS, now, keep={"pending_which": which})
    if no_model:
        return await _typed_need(orch, user, business_id, case, text, now, data)
    named = field_change(text, case) if case else None
    if named and _same(named["before"], named["value"]):      # nothing to change: said so, never "Hilary → Hilary"
        return await _said(orch, user, business_id, text, f"{named['label']} is already set to {named['value']}.", [], now)
    if named:      # saved straight away, said with Undo (the owner, 28 Oct)
        return await _fields_applied(orch, svc, user, business_id, case, {"fields": {named["path"]: named["value"]}, "labels": {named["path"]: named["label"]},
                                                                         "before": {named["path"]: named["before"]}}, text, now)
    from app.modules.agent import draft_review
    from app.modules.readiness import rules as _rules
    waiting = await approvals_waiting(orch, business_id)
    prompt = json.dumps({"TODAY": today_said(now), "CASE": _figures(case), "RECORDS": records_of(data), "DRAFTS": draft_review.view(_rules.FUNDING, (case or {}).get("data") or {}) if case else [],
                         "WAITING": waiting, "TURNS": turns, "MESSAGE": str(text)[:2000]}, ensure_ascii=False, default=str)
    try:
        res = await asyncio.wait_for(paid_reply(orch, user, lambda: llm.generate_text(system=_SYSTEM, prompt=prompt, feature="agent_conversation", max_tokens=500)), MODEL_SECONDS)
    except OutOfCredits:
        raise
    except Exception:      # noqa: BLE001 - what was typed is still read, and only proposed
        logger.info("funding conversation: no model reply", exc_info=True)
        return await _typed_need(orch, user, business_id, case, text, now, data)
    got = _parse(getattr(res, "text", "") or "")
    if asks_gaps(text):
        got["show"] = [*(got.get("show") if isinstance(got.get("show"), list) else []), "result"]
    say = tidy(got.get("say"))
    if not say:
        return None
    say = say.replace("—", ", ").replace("–", " to ")      # no dashes in what the owner reads

    asking_which = False
    if case and _asks_which(say):
        if _CORRECTION.match(str(text)) and got.get("change"):
            got = {**got, "replace": False}      # a correction updates the need, never "replace or keep both?"
        else:
            asking_which = True      # asked: nothing changes until they say, with Replace and Update as buttons
    said = " ".join([str(text)] + [t.get("text") or "" for t in turns if t.get("role") == "owner"][-1:])      # this message and the one before
    wanted = clean_change(got.get("change"))
    change = grounded(wanted, said)
    if "receipt_date" in wanted and "receipt_date" not in change and case:
        # A date supplied with this exact funding need is still grounded after
        # intervening confirmation turns. Do not borrow dates from other needs.
        current = case.get("data") or {}
        for turn in reversed(turns):
            if turn.get("role") != "owner":
                continue
            earlier = turn.get("text") or ""
            need = need_in(earlier)
            if need.get("target_amount") is not None and _same(need["target_amount"], current.get("target_amount")) and str(need.get("purpose") or "").strip().lower() == str(current.get("purpose") or "").strip().lower():
                answer = said_in_words(earlier, now.date()).get("receipt_date")
                if answer and answer == wanted["receipt_date"]:
                    change["receipt_date"] = answer
                break
    if change:
        # Preserve explicitly supplied answers before asking replace/update.
        # Its confirmation is a separate turn and contains no deadline to re-read.
        change = {**said_in_words(text, now.date()), **change}
    dropped = [k for k in wanted if k not in change]
    if dropped and (not case or change or re.search(r"\b(?:new|another|different)\b", str(text), re.I)):
        # Never a change from words not said: what wasn't said is asked for instead
        need = [w for k, w in (("target_amount", "how much you need"), ("purpose", "what it's for"), ("route_preference", "whether it's a loan, a grant or investors"),
                               ("receipt_date", "when you need it"), ("stage", "where the business is now"), ("currency", "which currency")) if k in dropped]
        say = (("Got that. " if change else "") + "Before I set that up, tell me " + (need[0] if len(need) == 1 else ", ".join(need[:-1]) + " and " + need[-1]) + ".")
    elif dropped and _CLAIMS.search(say):
        say = "Tell me what you'd like to change and I'll show you the change before anything is saved."      # nothing was changed
    keep, actions, extra_cards = {}, [], []
    if not change and case and not asking_which and not str(text).rstrip().endswith("?"):
        # A one-line answer the model passed over ("I need it within 3 months", "It's a loan"): saved if the case doesn't hold it yet
        held = (case.get("data") if isinstance(case.get("data"), dict) else case) or {}
        change = {k: v for k, v in said_in_words(text, now.date()).items() if not held.get(k)}
    if not case and not asking_which:
        # No case yet: what they've said so far is kept across messages and only what is still missing is asked, one thing at
        # a time (the team, 20 Dec: "I need funding", then "I'd like a grant", was asked amount, purpose and currency again)
        so_far = start_need(mine.get("draft_need") or {}, change, str(text), turns, now, data)
        if str(text).rstrip().endswith("?") and so_far == clean_change(mine.get("draft_need") or {}):
            if so_far:
                keep["draft_need"] = so_far      # a question of theirs is answered by the model; what was said stays held
        else:
            change = so_far
            if not (change.get("target_amount") and change.get("purpose")):
                return await _said(orch, user, business_id, text, need_question(change, data), [], now, keep={"draft_need": change})
    if change and (case or (change.get("target_amount") and change.get("purpose"))):
        doubt = _amount_doubt(change, case, str(text), data)
        if doubt:
            say, actions = doubt      # "₦25,000 or ₦25,000,000?", each a button
        elif asking_which:
            keep["pending_which"] = {"change": change}
            actions = list(_WHICH_BUTTONS)
        elif case and not _OUTRIGHT.search(str(text)) and _replaces_saved(change, case):
            # The QA, 22 Dec: "about 20k", answering "the same £35k?", turned a £35,000 loan into a £20,000 grant unasked
            keep["pending_change"] = {"change": change, "replace": False}
            say, actions = _ask_change(change, case, data), list(_APPLY_BUTTONS)
        else:      # what they said is saved straight away and said in one line (the owner, 28 Oct)
            return await _applied(orch, svc, user, business_id, case, change, bool(got.get("replace")) and bool(case), text, now, data)
    elif asking_which:
        keep["pending_which"] = {"change": need_in(str(text), data) or {}}
        actions = list(_WHICH_BUTTONS)
        say = re.sub(r"[^.?!]*\b(?:keep both|both separate|separately|in addition|alongside)\b[^.?!]*[.?!]?", "", say).strip() \
            or "Should this replace your current funding need (the old one stays in your history), or update it?"
    done: list[str] = []
    try:
        if case and await apply_drafts(svc, user, business_id, rules.FUNDING, case["id"], text, got, now):
            done.append("adopted")      # on the owner's own word about the drafts
        if case and ((got.get("check") and not keep) or done):
            fresh = await svc.store.get("subjects", case["id"])
            await svc.request_assessment(user["id"], business_id, rules.FUNDING, case["id"], idempotency_key=f"converse:{case['id']}:{(fresh or {}).get('revision')}",
                                         email=user.get("email"))
            done.append("checked")
    except Exception:      # noqa: BLE001 - said plainly, nothing half-done claimed
        logger.warning("funding conversation: the case could not be updated for %s", business_id, exc_info=True)
        say = "I couldn't update your funding case just now. Nothing was changed; please try again."
        done = []

    if not done and not keep and case and not asks_left(text) and _PRICE_SAID.search(say):
        return await _ask_do_all(orch, user, business_id, case, data, text, now)      # its real price, in credits (the owner, 28 Oct: "₦50,000 how?")
    if not done and not keep and not got.get("do_all") and case and not asks_left(text) and _RESEARCH_CLAIM.search(say):
        return await _ask_do_all(orch, user, business_id, case, data, text, now)      # the price first, then the real start
    if not done and not keep and _UPDATE_CLAIM.search(say):
        say = "Nothing has been changed yet. Tell me what you'd like to change and I'll show you the change before anything is saved."
    got["_done"] = done
    if case and done and not keep and re.search(r"\b(?:go ahead|do (?:it )?all|get started|start (?:it|the research)|proceed)\b", str(text), re.I):
        return await _ask_do_all(orch, user, business_id, case, data, text, now)      # saved, and now what else they asked for (New-User Test L4)
    before, after = ((case or {}).get("summary") or {}).get("score"), None
    if "checked" in done:
        after, line = await _score_now(user, business_id, before)
        say = _NO_OTHER_SCORE.sub("", say).strip() if line else say
        say += line      # only when it moved (the owner, 27 Oct: not "Your score is now 73/100" after every reply)

    if got.get("do_all") and case and not done and not keep:
        return await _ask_do_all(orch, user, business_id, case, data, text, now)
    to = f"/funding/{case['id']}?tab=overview" if case else None
    if not actions:
        for b in (got.get("buttons") or [])[:3]:
            kind = (b or {}).get("kind") if isinstance(b, dict) else None
            if kind == "open_case" and to:
                actions.append({"label": "Open your funding case", "to": to})
            elif kind == "do_all" and to:
                # asked here, its price first, then run here (the owner, 1 Nov: "bringing me to the checklist instead of doing the needful")
                actions.append({"label": "Do all for me", "kind": "explain", "prompt": "Do it all for me"})
            elif kind == "reply" and str(b.get("label") or "").strip() and str(b.get("text") or "").strip() \
                    and not _BOTH.search(f"{b.get('label')} {b.get('text')}"):      # one funding case: never "keep both"
                actions.append({"label": str(b["label"]).strip()[:40], "kind": "explain", "prompt": str(b["text"]).strip()[:300]})
        actions = with_do_all(actions, bool(case) and not done)
    if case and not keep:
        say, actions = offer_things_left(say, got, actions, turns=turns)
    if not actions and not asks_owner(say):
        actions = suggested("funding", bool(case))
    if case and _ASKS_READY.search(str(text)):
        got["show"] = [*(got.get("show") if isinstance(got.get("show"), list) else []), "result"]      # the result, not words about it
    cards = cards_for(got, not turns, bool(case), str(case["id"]) if case else None, before, after, bool(waiting)) + extra_cards
    if case and not keep:
        say = with_next_step(say, case, actions, turns=turns)
    if case and _SAID_SCORE.search(say):
        say = await _true_score(orch, user, business_id, say)
    out = await _said(orch, user, business_id, text, say, actions, now, keep=keep, cards=cards)
    return {**out, "changed": done}


_SAID_SCORE = re.compile(r"\b\d{1,3}(?:\.\d+)?\s*(?:/|out of)\s*100\b", re.I)

_ASKED_AMOUNT = re.compile(r"\bhow much\b", re.I)
_ASKED_PURPOSE = re.compile(r"\bwhat (?:is|will|would|'s)?\s*(?:it|the money|the funding)?\s*(?:be )?for\b|\bwhat it'?s for\b|\bwhat (?:will|would) you (?:use|spend)\b", re.I)
_NOT_A_PURPOSE = re.compile(r"^\s*(?:yes|no|ok(?:ay)?|sure|i don'?t know|not sure|why|what|how|hi|hello|thanks?|thank you)\b", re.I)


def start_need(held: dict, change: dict, text: str, turns: list, now: datetime, data: dict) -> dict:
    """A funding need being put together before any case exists: what was held, plus what this message says (the model's
    grounded reading, the words themselves, and a short answer to the question just asked, read as that answer)."""
    out = {**(held or {}), **said_in_words(text, now.date()), **(change or {})}
    asked = next((str(t.get("text") or "") for t in reversed(turns or []) if t.get("role") != "owner"), "")
    t = str(text or "").strip()
    if out.get("target_amount") is None and _ASKED_AMOUNT.search(asked):
        figures = sorted(_figures_in(t))
        if figures and figures[-1] > 0:
            got = need_in(t, data)
            out.update({k: v for k, v in got.items() if k in ("target_amount", "currency")})
    if not out.get("purpose") and _ASKED_PURPOSE.search(asked) and len(t) <= 200 and not t.endswith("?") and not _NOT_A_PURPOSE.match(t):
        words = re.sub(r"^(?:it'?s |it is |for |to )+", "", t, flags=re.I).strip(" .!")
        if words and not re.fullmatch(r"[$£€₦]?\s*[\d,.]+\s*[km]?", words, re.I):
            out["purpose"] = words[:300]
    return clean_change(out)


def need_question(need: dict, data: dict) -> str:
    """What they said, acknowledged in a few words, and the one thing still needed, asked once (never the currency: the
    business's own is used unless they say another)."""
    from app.modules.agent.currency_conversion import display_money as money
    from app.modules.agent import business as bz
    kind = {"loan": "a loan", "grant": "a grant", "equity": "investors"}.get(str(need.get("route_preference") or ""))
    amount = money(float(need["target_amount"]), str(need.get("currency") or bz.currency_of(data) or "GBP"))         if need.get("target_amount") is not None else None
    said = f"{kind} of {amount}" if kind and amount else (kind or amount or "")
    if need.get("purpose"):
        said = f"{said} for {need['purpose']}".strip()
    lead = f"Got it, {said}. " if said else ""
    if need.get("target_amount") is None:
        return lead + "How much do you need?"
    return lead + "What will the money be for?"


async def _true_score(orch, user: dict, business_id: str, say: str) -> str:
    """QA 18 Dec (defect 2): the chat said 48/100 while the page said 76. Whatever score the reply's words carry is the one the
    Readiness page and the Dashboard show now (the case checked again first when it changed), never a number of the model's own."""
    try:
        from app.modules.agent import assessment_summary
        now = await assessment_summary.current(orch, user["id"], business_id, "funding")
        score = (now or {}).get("score")
    except Exception:      # noqa: BLE001 - the reply still goes; its number is only left as it was
        logger.info("score in a funding reply not checked for %s", business_id, exc_info=True)
        return say
    return _SAID_SCORE.sub(f"{round(float(score))}/100", say) if score is not None else say


_APPLY = re.compile(r"^\s*(?:apply(?: it| that| the change| them)?|confirm|yes,? apply(?: it)?|go ahead and apply)\b[\s.!]*$", re.I)
_CANCEL = re.compile(r"^\s*(?:cancel|no|nope|don'?t|leave it|never mind|not now|keep it as it is)\b", re.I)
PRICED_YES = re.compile(r"^\s*yes,? do (?:it )?all for me[\s.!]*$", re.I)      # the button on an offer that already said its price
_YES_LEAD = re.compile(r"^\s*(?:yes|yeah|yep|ok|okay|sure|go ahead|please do|do it)\b(?!.*\b(?:but|not|don'?t|no)\b)", re.I)
# Said as done or started when it wasn't (the owner, 28 Oct: "I have started the research" with nothing running)
_RESEARCH_CLAIM = re.compile(r"\b(?:let me (?:do|get|start) (?:that|it|this|on it)(?: for you)?(?: now)?|i(?:'ll| will) (?:start by |now )?(?:research|gather|look (?:up|into)|find)|"
                             r"i(?:'ve| have)? (?:started|begun|begin|kicked off)|i(?:'ll| will) (?:start|begin) (?:the )?research|i'?m (?:now )?(?:researching|looking into|gathering))"
                             r"|\bresearch(?:ing)? (?:has |is )?(?:started|underway|under way|in progress|running)"
                             # "I'll get started on that", "I can do the full research and drafting... now" (the owner, 29 Oct)
                             r"|\bi(?:'ll| will) get (?:started|going|on with it)\b|\bi'?m (?:now )?(?:starting|running|doing) the\b|\bi can (?:do|run|start) the (?:full )?research\b|\bi(?:'ll| will) (?:do|run) the (?:full )?research\b", re.I)
# A price the model said for the work (only the app's quote says one, in credits)
_PRICE_SAID = re.compile(r"\b(?:price|cost|fee|charge)s?\b[^.?!]{0,60}(?:[₦£$€]\s?\d|\d[\d,]*\s*(?:naira|pounds?|dollars?|credits?)\b)"
                         r"|\b(?:it|this|that) (?:costs?|will cost|is) [₦£$€]?\d"
                         r"|\byou have [\d,]+ (?:ai )?credits\b", re.I)      # the balance said by the model ("you have 714 credits")
_UPDATE_CLAIM = re.compile(r"\b(?:i(?:'ve| have) (?:updated|changed|saved|set|replaced|added|recorded)|(?:it'?s|that'?s|has been|is now) (?:updated|changed|saved|set))\b", re.I)
_CLAIMS = re.compile(r"\b(?:i'?ve|i have|i'?ll|i will|done|updated|changed|replaced|set (?:it|that|your|up))\b", re.I)
_WHICH_BUTTONS = [{"label": "Replace it", "kind": "explain", "prompt": "Replace it"}, {"label": "Update it", "kind": "explain", "prompt": "Update it"}]
_LABEL = {"target_amount": "Amount", "currency": "Currency", "purpose": "What it's for", "route_preference": "Kind of funding", "receipt_date": "When you need it",
          "stage": "Stage", "fixed_costs_monthly": "Fixed costs", "price": "Price per sale"}
_WORDS = {"loan": "A loan", "grant": "A grant", "equity": "Investors", "unsure": "Not sure yet", "idea": "Just an idea", "pre_revenue": "Not trading yet",
          "trading": "Trading", "growing": "Trading and growing"}


def _show(key: str, value: Any, currency: str) -> str:
    if value in (None, ""):
        return "Not set"
    if key in ("target_amount", *_ECONOMICS):
        from app.modules.agent.research import money
        try:
            return money(float(str(value).replace(",", "")), currency) + (" a month" if key == "fixed_costs_monthly" else "")
        except ValueError:
            return str(value)
    return _WORDS.get(str(value), str(value))


def _change_rows(change: dict, before: dict, data: dict) -> list[dict]:
    """The change as the card shows it: each field, what it is now and what it would be."""
    from app.modules.agent import business as bz
    currency = str(change.get("currency") or before.get("currency") or bz.currency_of(data) or "GBP")
    return [{"label": _LABEL.get(k, k), "before": _show(k, before.get(k), currency), "after": _show(k, v, currency)} for k, v in change.items()]


def _amount_doubt(change: dict, case: dict | None, text: str, data: dict):
    """An amount a thousand or a million times off the case's, typed without a unit ("25000" against ₦25m): asked, with
    both as buttons (the owner, 27 Oct)."""
    from app.modules.agent import business as bz
    from app.modules.agent.research import money
    new = change.get("target_amount")
    try:
        old = float(str(((case or {}).get("data") or {}).get("target_amount") or "").replace(",", ""))
    except ValueError:
        old = 0
    if not new or not old or re.search(r"\d\s*(?:k|m|bn|thousand|million|billion)\b", text, re.I):
        return None
    currency = str(change.get("currency") or ((case or {}).get("data") or {}).get("currency") or bz.currency_of(data) or "GBP")
    if money(new, currency) in text:
        return None      # one of the two picked ("Make it ₦25,000"): asked once, never again
    for f in (1e3, 1e6):
        if abs(new * f - old) <= old * 0.01:
            a, b = money(new, currency), money(new * f, currency)
            return f"Did you mean {a} or {b}?", [{"label": a, "kind": "explain", "prompt": f"Make it {a}"}, {"label": b, "kind": "explain", "prompt": f"Make it {b}"}]
    return None


# Said outright: a correction ("actually make it 35k") or their own statement ("I need £60,000 for funding") is saved at once,
# with Undo (the owner, 28 Oct). Only a bare fragment ("about 20k", "to buy tools and a van") is shown first.
_OUTRIGHT = re.compile(r"\b(?:actually|instead|rather|make it|change (?:it|that|the|my)|update (?:it|that|the|my)|switch|now it'?s|set it"
                       r"|i|we|i'?d|we'?d|i'?m|we'?re|i'?ve|we'?ve|my|our)\b", re.I)


def _replaces_saved(change: dict, case: dict) -> bool:
    """The change would overwrite something the case already holds, with a different value."""
    held = (case.get("data") if isinstance(case.get("data"), dict) else case) or {}
    return any(held.get(k) not in (None, "", [], {}) and not _same(held.get(k), v) for k, v in change.items() if k in _LABEL)


def _ask_change(change: dict, case: dict, data: dict) -> str:
    """'Change your case: amount £35,000 to £20,000, kind of funding a loan to a grant?'"""
    from app.modules.agent import business as bz
    held = (case.get("data") if isinstance(case.get("data"), dict) else case) or {}
    currency = str(held.get("currency") or bz.currency_of(data) or "GBP")
    parts = [f"{_LABEL.get(k, k).lower()} {_show(k, held.get(k), currency)} to {_show(k, v, currency)}" if held.get(k) not in (None, "", [], {})
             else f"{_LABEL.get(k, k).lower()} {_show(k, v, currency)}" for k, v in change.items() if k in _LABEL]
    return f"Shall I change your case: {'; '.join(parts)}?" if parts else "Shall I change your case?"


async def _score_now(user: dict, business_id: str, before: Any) -> tuple[Any, str]:
    """The score after a check, and a line about it only when it moved."""
    from app.modules.agent.router import _subjects_with_summary
    try:
        fresh = await _subjects_with_summary(user, business_id, "funding")
        s = ((fresh[0] if fresh else {}) or {}).get("summary") or {}
    except Exception:      # noqa: BLE001
        return None, ""
    after = s.get("score") if isinstance(s.get("score"), (int, float)) else None
    if after is None or (isinstance(before, (int, float)) and round(before) == round(after)):
        return after, ""
    left = s.get("open_actions")
    return after, (f" Your score is now {round(after)}/100{' so far' if s.get('score_partial') else ''}"
                   + (f", with {left} thing{'s' if left != 1 else ''} to do." if isinstance(left, int) and left else "."))


_NO_OTHER_SCORE = re.compile(r"[^.!?\n]*\b\d{1,3}/100\b[^.!?\n]*[.!?]?\s*")


async def _typed_need(orch, user: dict, business_id: str, case: dict | None, text: str, now: datetime, data: dict) -> dict | None:
    """No model reply: the funding details typed are still read (QA F3, 30 Oct: "the request was ignored"), applied as the
    model's reply would be (said with Undo). Nothing typed to read, no case yet, a different need ("replace or update?") or a
    direct edit of one field: the scripted chat answers, as before."""
    from app.modules.agent import case_edit
    if case_edit.read(text):
        return None      # "change the amount to £60,000": its own edit, asked before it is made
    change = need_in(text, data)
    if not change or not case:
        return None
    current = case.get("data") or {}
    words = lambda v: set(re.sub(r"\b(?:a|an|the|my|our|and|to|for|buy)\b", " ", re.sub(r"\W+", " ", str(v or "").lower())).split())      # noqa: E731
    other_purpose = change.get("purpose") and current.get("purpose") and not (words(change["purpose"]) & words(current["purpose"]))
    other_route = change.get("route_preference") and current.get("route_preference") and change["route_preference"] != current["route_preference"]
    if other_purpose or other_route:
        return None      # a different need: the funding flow asks "replace it, or update its details?" with its own buttons
    return await _confirm(orch, user, business_id, case, change, False, text, now, data)


async def _confirm(orch, user: dict, business_id: str, case: dict, change: dict, replace: bool, text: str, now: datetime, data: dict) -> dict:
    """The change, shown with Apply and Cancel: nothing is written until Apply."""
    if not change:
        return await _said(orch, user, business_id, text, "There's nothing to change now. Tell me what you'd like to change.", [], now)
    doubt = _amount_doubt(change, case, str(text), data)
    if doubt:
        return await _said(orch, user, business_id, text, doubt[0], doubt[1], now)
    from app.modules.readiness.service import service_for
    return await _applied(orch, service_for(orch), user, business_id, case, change, replace, text, now, data)


_APPLY_BUTTONS = ({"label": "Apply", "kind": "explain", "prompt": "Apply"}, {"label": "Cancel", "kind": "explain", "prompt": "Cancel"})


_EDIT_NAMED = re.compile(r"^\s*(?:please\s+|can you\s+|could you\s+)?(?:change|set|update|make|put)\s+(?P<what>.+?)\s+(?:to|as)\s+(?P<value>.+?)\s*[.!]?\s*$", re.I)
_STOP = {"the", "a", "an", "my", "our", "of", "for", "who", "what", "is", "on", "in", "case", "field", "please", "funding"}


def field_change(text: str, case: dict) -> dict | None:
    """A field of the case changed by its name, as the checklist asks it ("who owns customer acquisition" is "Who owns
    customer acquisition?"): {path, label, value, before}; None when no field is named. Amounts, dates and the need itself go
    their own way (case_edit, the model): only plain text fields here."""
    from app.modules.readiness import engine, rules
    m = _EDIT_NAMED.match(str(text or ""))
    if not m:
        return None
    words = {w for w in re.findall(r"[a-z]+", m.group("what").lower()) if w not in _STOP}
    if not words:
        return None
    data = case.get("data") or {}
    try:
        profile = rules.get_profile(data.get("profile") or rules.CURRENT[rules.FUNDING])
    except Exception:      # noqa: BLE001
        return None
    best = None
    for sec in profile.get("sections") or []:
        for fld in sec.get("fields") or []:
            if fld.get("type", "text") not in ("text", "textarea") or "." not in str(fld.get("key")):
                continue
            label = {w for w in re.findall(r"[a-z]+", str(fld.get("label")).lower()) if w not in _STOP}
            if words <= label and (best is None or len(label) < len(best[1])):
                best = (fld, label)
    if not best:
        return None
    value = " ".join(m.group("value").split()).strip(" .\"'")[:300]
    if not value:
        return None
    return {"path": best[0]["key"], "label": str(best[0]["label"]).rstrip("?"), "value": value, "before": engine.get(data, best[0]["key"])}


def _same(a, b) -> bool:
    """The same value, whether held as a number or as text ("25000000.0" and 25000000, "Hilary" and " hilary ")."""
    try:
        return float(str(a).replace(",", "")) == float(str(b).replace(",", ""))
    except (TypeError, ValueError):
        return a not in (None, "") and " ".join(str(a).lower().split()) == " ".join(str(b).lower().split())


def _shown_value(v) -> str:
    return "Not set" if v in (None, "", [], {}) else str(v)


async def _fields_applied(orch, svc, user: dict, business_id: str, case: dict, held: dict, text: str, now: datetime) -> dict:
    """Applied: the named fields saved in the case, read back to be sure, and said only once they are (the owner, 28 Oct:
    "confirm the change is saved")."""
    from app.modules.readiness import engine, rules
    fields = held.get("fields") or {}
    try:
        row = await svc.store.get("subjects", case["id"])
        data = (row or {}).get("data") or {}
        patch: dict = {}
        for path, value in fields.items():
            top, _, rest = path.partition(".")
            patch[top] = {**(patch.get(top) or data.get(top) or {}), rest: value} if rest else value
        stamp = {p: f"From you, {now.day} {now.strftime('%b')}" for p in fields}
        old_prov = data.get("provenance") or {}
        undo = {"case_id": str(case["id"]), "data": {top: data.get(top) for top in patch},
                "sources": {p: old_prov[p].get("source") for p in fields if isinstance(old_prov.get(p), dict) and old_prov[p].get("source")}}
        await svc.update_subject(user["id"], business_id, rules.FUNDING, case["id"], row["revision"], patch, user.get("email"), provenance=stamp)
        fresh = (await svc.store.get("subjects", case["id"]) or {}).get("data") or {}
        saved = all(str(engine.get(fresh, p)) == str(v) for p, v in fields.items())
    except Exception:      # noqa: BLE001 - said plainly, nothing half-done claimed
        logger.warning("funding conversation: a field could not be saved for %s", business_id, exc_info=True)
        saved = False
    if not saved:
        return await _said(orch, user, business_id, text, "I couldn't save that just now. Nothing was changed; please try again.", [], now)
    labels, was = held.get("labels") or {}, held.get("before") or {}
    said = "; ".join(f"{labels.get(p, p)}: {_shown_value(was.get(p))} → {v}" if was.get(p) not in (None, "", [], {}) else f"{labels.get(p, p)}: {v}" for p, v in fields.items())
    out = await _said(orch, user, business_id, text, f"Updated {said}.", [{"label": "Undo", "kind": "explain", "prompt": "Undo"}], now, keep={"last_change": undo})
    return {**out, "changed": ["updated"], "case_id": str(case["id"])}


def said_in_words(text: str, today) -> dict:
    """What the owner's own sentence says outright, read from the words themselves, so it's never asked again whatever the model
    returned (the owner, 1 Nov: "why asking me what I already answered": "a loan, within 3 months", then "When do you need the money?")."""
    from app.modules.agent import goals
    t = str(text or "")
    out: dict = {}
    when = goals.end_of_month(t, today)
    if when:
        out["receipt_date"] = when
    route = re.search(r"\b(loan|grant|equity|investors?)\b", t, re.I)
    if route:
        out["route_preference"] = {"investor": "equity", "investors": "equity"}.get(route.group(1).lower(), route.group(1).lower())
    return out


async def _offer_conversion(orch, user, business_id, case, change, replace, text, now, data, own):
    from app.modules.agent.currency_conversion import quote
    from app.modules.agent.currency_conversion import display_money as money
    result = await quote(change.get("target_amount"), change.get("currency"), own)
    pending = {"case_id":str(case["id"]) if case else None,"change":change,"replace":replace,"quote":result}
    keep = {"pending_fx":pending}
    if not result["available"]:
        return await _said(orch,user,business_id,text,
            "I couldn't get the exchange rate just now. Your original amount is kept and nothing has changed. Shall I retry?",
            [{"label":"Retry conversion","kind":"explain","prompt":"Retry conversion"},*_APPLY_BUTTONS[1:]],now,keep=keep)
    return await _said(orch,user,business_id,text,
        f"{money(result['original_amount'],result['from_currency'])} is approximately {money(result['converted_amount'],own)}. "
        f"Rate: 1 {result['from_currency']} = {result['rate']:.8g} {own}, dated {result['date']} ({result.get('source')}). "
        f"Use {money(result['converted_amount'],own)} for your funding case?",
        [{"label":f"Use {money(result['converted_amount'],own)}","kind":"explain","prompt":"Apply"},*_APPLY_BUTTONS[1:]],now,keep=keep)


async def _conversion_followup(orch,user,business_id,case,cases,mine,text,now,data):
    pending = mine.get("pending_fx")
    lookup = bool(re.search(r"\b(?:convert|conversion|exchange rate|look up.*rate)\b",str(text),re.I))
    if pending and _CANCEL.match(str(text)):
        return await _said(orch,user,business_id,text,"Cancelled. Nothing was changed.",[],now)
    if pending and (_APPLY.match(str(text)) or _yes(text) or _YES_LEAD.match(str(text)) or lookup):
        case_id = pending.get("case_id")
        chosen = next((c for c in cases if str(c["id"]) == str(case_id)),None) if case_id else None
        if case_id and not chosen:
            return await _said(orch,user,business_id,text,"That funding case is no longer available. Please choose the case to update.",[],now)
        if not case_id and case:
            return await _said(orch,user,business_id,text,"A funding case was added since this conversion. Please tell me whether to update it or start another need.",[],now)
        from app.modules.agent import business as bz
        own = str(((chosen or {}).get("data") or {}).get("currency") or bz.currency_of(data)).upper()
        quoted = pending.get("quote") or {}
        if lookup or not quoted.get("available") or quoted.get("to_currency") != own:
            return await _offer_conversion(orch,user,business_id,chosen,pending["change"],pending.get("replace",False),text,now,data,own)
        named = need_in(text,data)
        if named.get("target_amount") is not None and (abs(float(named["target_amount"])-float(quoted["converted_amount"])) > .01 or named.get("currency",own) != own):
            from app.modules.agent.currency_conversion import display_money as money
            return await _said(orch,user,business_id,text,
                f"You mentioned a different amount. The conversion is {money(quoted['converted_amount'],own)}. Use that conversion or cancel and enter the amount you want?",
                [{"label":f"Use {money(quoted['converted_amount'],own)}","kind":"explain","prompt":"Apply"},*_APPLY_BUTTONS[1:]],now,keep={"pending_fx":pending})
        from app.modules.readiness.service import service_for
        change = {**pending["change"],"currency":own,"target_amount":quoted["converted_amount"]}
        return await _applied(orch,service_for(orch),user,business_id,chosen,change,pending.get("replace",False),text,now,data,conversion={**quoted,"saved":True,"confirmed_at":now.isoformat()})
    if lookup and len(str(text)) < 150:
        from app.modules.agent import business as bz
        own = str(((case or {}).get("data") or {}).get("currency") or bz.currency_of(data)).upper()
        for turn in reversed(mine.get("turns") or []):
            if turn.get("role") != "owner":
                continue
            change = need_in(turn.get("text") or "",data)
            if change.get("target_amount") is not None and change.get("currency") and change["currency"] != own:
                change = {**said_in_words(turn["text"],now.date()),**change}
                return await _offer_conversion(orch,user,business_id,case,change,False,text,now,data,own)
    return None


async def _applied(orch, svc, user: dict, business_id: str, case: dict | None, change: dict, replace: bool, text: str, now: datetime, data: dict, *, conversion: dict | None = None) -> dict:
    """The change the owner applied: made, checked, and said with the score when it moved."""
    from app.modules.agent import goals
    from app.modules.readiness import rules
    if change:
        change = {**said_in_words(text, now.date()), **change}
    if not change:
        return await _said(orch, user, business_id, text, "There's nothing to apply now. Tell me what you'd like to change.", [], now)
    # An update never switches the case to another currency (QA F2, 30 Oct: "₦5m grant for stock" on a UK business): asked
    # in the case's own currency first, nothing changed. A new need the owner chose to replace it with keeps its own (28 Oct).
    from app.modules.agent import business as _bz
    own = str(((case or {}).get("data") or {}).get("currency") or _bz.currency_of(data) or "").upper()
    said_in = str(change.get("currency") or "").upper()
    if not replace and own and said_in and said_in != own and change.get("target_amount") is not None:
        return await _offer_conversion(orch, user, business_id, case, change, replace, text, now, data, own)
    if case and not replace:
        held = (case.get("data") or {})
        olds = {**held, **(held.get("economics") or {})}
        same = {k: v for k, v in change.items() if _same(olds.get(k), v)}
        change = {k: v for k, v in change.items() if k not in same}
        if not change:      # all of it as it is already: said so, nothing saved (the owner, 28 Oct)
            from app.modules.agent import business as bz
            currency = str(held.get("currency") or bz.currency_of(data) or "GBP")
            # Said in one line, then where the case stands and its next step, never a list of fields alone (QA, 30 Oct)
            said = "Your funding case already has that: " + ", ".join(f"{_LABEL.get(k, k).lower()} {_show(k, v, currency)}" for k, v in same.items())
            summ = (case or {}).get("summary") or {}
            score = f" It's at {round(summ['score'])}/100" + (f", with {summ['open_actions']} thing{'s' if summ['open_actions'] != 1 else ''} to do" if summ.get("open_actions") else "") + "." \
                if isinstance(summ.get("score"), (int, float)) else ""
            nxt = str((summ.get("next_action") or {}).get("title") or "").rstrip(".")
            return await _said(orch, user, business_id, text, f"{said}.{score}" + (f" Next step: {nxt[:1].lower() + nxt[1:]}." if nxt else ""),
                               [], now, cards=[{"type": "result", "case_id": str(case["id"])}, {"type": "steps", "case_id": str(case["id"])}])
    stamp = {(f"economics.{p}" if p in _ECONOMICS else p): f"From you, {now.day} {now.strftime('%b')}" for p in change}
    if conversion:
        stamp["target_amount"] = (f"Converted from {conversion['original_amount']} {conversion['from_currency']} at "
                                  f"{conversion['rate']} {conversion['to_currency']} per {conversion['from_currency']}, "
                                  f"dated {conversion['date']} ({conversion.get('source')}); confirmed by you")
    done: list[str] = []
    before = ((case or {}).get("summary") or {}).get("score")
    undo, extra, econ, was = None, "", {}, {}
    try:
        if case:
            row = await svc.store.get("subjects", case["id"])
            was = (row or {}).get("data") or {}
            econ = {k: v for k, v in change.items() if k in _ECONOMICS}
            change = {k: v for k, v in change.items() if k not in _ECONOMICS}
            if econ:
                change["economics"] = {**(was.get("economics") or {}), **econ}
            mine = {**(was.get("provenance") or {}), **{p: {"source": v} for p, v in stamp.items()}}
            follow = {"target_amount", "purpose"} & set(change) or (econ.get("fixed_costs_monthly") is not None and was.get("use_of_funds"))
            lines = svc.lines_for_request(was, {**change, "provenance": mine}) if follow else None      # the lines follow
            if replace:
                after_data = {**was, **change}
                await svc.replace_need(user["id"], business_id, case["id"], {**change, "title": goals.need_title(after_data), **({"use_of_funds": lines} if lines else {})},
                                       user.get("email"), provenance=stamp, summary=goals.need_summary(was))
                done.append("replaced")
            else:
                patch = {**change, **({"use_of_funds": lines} if lines else {})}
                if conversion:
                    patch["currency_conversion"] = conversion
                if {"target_amount", "purpose", "route_preference"} & set(change) and goals.is_made_title(was.get("title"), was):
                    patch["title"] = goals.need_title({**was, **change})      # a title made from the need follows it
                await svc.update_subject(user["id"], business_id, rules.FUNDING, case["id"], row["revision"], patch, user.get("email"), provenance=stamp)
                done.append("updated")
                old_prov = was.get("provenance") or {}
                undo = {"case_id": str(case["id"]), "data": {k: was.get(k) for k in patch},
                        "sources": {p: old_prov[p].get("source") for p in stamp if isinstance(old_prov.get(p), dict) and old_prov[p].get("source")}}
                fixed_lines = [x for x in lines or [] if "fixed costs" in str(x.get("purpose") or "").lower()]
                if fixed_lines and all(str(x.get("amount") or "") == "" for x in fixed_lines):
                    extra = " Tell me your monthly fixed costs and I'll work out working capital and reserve."
                elif fixed_lines:
                    extra = " Working capital and reserve recalculated."
        else:
            made = await svc.create_subject(user["id"], business_id, rules.FUNDING, {**change, "title": goals.need_title(change), "pinned": True, **({"currency_conversion":conversion} if conversion else {})},
                                            user.get("email"), provenance=stamp)
            case = {"id": made["id"], "title": made.get("data", {}).get("title")}
            done.append("created")
        fresh = await svc.store.get("subjects", case["id"])
        await svc.request_assessment(user["id"], business_id, rules.FUNDING, case["id"], idempotency_key=f"converse:{case['id']}:{(fresh or {}).get('revision')}",
                                     email=user.get("email"))
        done.append("checked")
    except Exception:      # noqa: BLE001 - said plainly, nothing half-done claimed
        logger.warning("funding conversation: the change could not be applied for %s", business_id, exc_info=True)
        return await _said(orch, user, business_id, text, "I couldn't apply that just now. Nothing was changed; please try again.", [], now)
    after, line = await _score_now(user, business_id, before)
    cards = [{"type": "score_change", "case_id": str(case["id"]), "before": round(before), "after": round(after)}] \
        if isinstance(before, (int, float)) and isinstance(after, (int, float)) and round(before) != round(after) else []
    if undo:
        # One short line on what changed, with Undo (the owner, 28 Oct: "Updated fixed costs: ₦40,000 → ₦60,000 a month")
        from app.modules.agent import business as bz
        currency = str(was.get("currency") or bz.currency_of(data) or "GBP")
        def show(key,value):
            if conversion and key == "target_amount":
                from app.modules.agent.currency_conversion import display_money
                return display_money(value,currency)
            return _show(key,value,currency)
        flat = {**{k: v for k, v in change.items() if k != "economics"}, **econ}
        olds = {**was, **(was.get("economics") or {})}
        # A value given for the first time is said as given, never "Not set → A loan"; a changed one keeps its before and after
        # (the owner, 1 Nov: "what do you mean not set?... how will the user know the next steps")
        said = "; ".join(f"{_LABEL.get(k, k).lower()}: {show(k, olds.get(k))} → {show(k, v)}" for k, v in flat.items()
                         if olds.get(k) not in (None, "", [], {}))
        new = ", ".join(f"{_LABEL.get(k, k).lower()}: {show(k, v)}" for k, v in flat.items() if olds.get(k) in (None, "", [], {}))
        opening = " ".join(x for x in ((f"Saved {new}." if new else ""), (f"Updated {said}." if said else "")) if x) + f"{extra}{line}"
    word = {"replaced": "replaced your funding need (the old one is in your history)", "updated": "updated your funding case",
            "created": "set up your funding case"}[done[0]]
    # "with 10 things to do": the first of them said, with Do all for me and the way to all of them (the owner, 30 Oct: "why
    # didn't it bring out the 10 things, with Do all for me?")
    say, actions = (opening, []) if undo else (f"Done. I've {word}.{line}", [])
    whole = None
    try:
        from app.modules.readiness.service import service_for
        whole = await service_for(orch).get_subject(user["id"], business_id, rules.FUNDING, case["id"], user.get("email"))
        steps = open_steps(whole)
    except Exception:      # noqa: BLE001 - said without the list
        steps = []
    # One question at a time, as a person asks it (the owner's QA, 31 Oct: the checklist pasted as one run-on sentence): the kind
    # of funding, then when it's needed; once both are known, the next step in plain words
    data_now = (whole or {}).get("data") or change
    if not (data_now or {}).get("route_preference") or (data_now or {}).get("route_preference") == "unsure":
        ask = "Are you thinking of a loan, a grant or investors?"
        actions = [{"label": w, "kind": "explain", "prompt": p} for w, p in (("A loan", "It's a loan"), ("A grant", "It's a grant"), ("Investors", "Investors"))]
    elif not (data_now or {}).get("receipt_date"):
        ask = "When do you need the money?"
        actions = [{"label": w, "kind": "explain", "prompt": f"I need it {w.lower()}"} for w in ("Within 3 months", "In 3 to 6 months", "In 6 to 12 months")]
    else:
        ask = ""
    if steps:
        cards = [*cards, {"type": "result", "case_id": str(case["id"]), "score": round(after) if isinstance(after, (int, float)) else None}]
    if ask:
        say = f"{say} {ask}"
        # the answer buttons, then only the two ways forward: done for them, or by hand (the owner, 1 Nov: "a fill all", "and option
        # to continue manually", "it's a lotta confusing options"); See all and Undo wait (typing "undo" still undoes)
        actions = [*actions, {"label": "Fill all for me", "kind": "explain", "prompt": "Do it all for me"},
                   {"label": "Continue manually", "to": f"/funding/{case['id']}?tab=answers"}]
    elif steps:
        say += " Your saved answers are included. Here are the pending items; I can help fill each one, or you can fill it yourself."
        actions = []
    else:
        say = with_next_step(say, whole if steps else None, actions)
    if undo and not ask:      # a change keeps its Undo, after the next step
        actions = [*actions, {"label": "Undo", "kind": "explain", "prompt": "Undo"}]
    out = await _said(orch, user, business_id, text, say, actions, now, cards=cards, keep={"last_change": undo} if undo else None)
    return {**out, "changed": done, "case_id": str(case["id"])}


_UNDO = re.compile(r"^\s*undo(?: (?:it|that|the (?:last )?change))?\b[\s.!]*$", re.I)


async def _undone(orch, svc, user: dict, business_id: str, held: dict, text: str, now: datetime) -> dict:
    """Undo: the fields the last change saved put back as they were, with where they came from, and the case checked again."""
    from app.modules.readiness import rules
    try:
        row = await svc.store.get("subjects", held["case_id"])
        await svc.update_subject(user["id"], business_id, rules.FUNDING, held["case_id"], row["revision"], held.get("data") or {}, user.get("email"),
                                 provenance=held.get("sources") or None)
        fresh = await svc.store.get("subjects", held["case_id"])
        await svc.request_assessment(user["id"], business_id, rules.FUNDING, held["case_id"], idempotency_key=f"converse:{held['case_id']}:{(fresh or {}).get('revision')}",
                                     email=user.get("email"))
    except Exception:      # noqa: BLE001 - said plainly, nothing half-done claimed
        logger.warning("funding conversation: the change could not be undone for %s", business_id, exc_info=True)
        return await _said(orch, user, business_id, text, "I couldn't undo that just now. Your case still has the change; please try again.", [], now)
    out = await _said(orch, user, business_id, text, "Undone. Your case is back as it was.", [], now)
    return {**out, "changed": ["updated", "checked"], "case_id": str(held["case_id"])}


_SHOW = {"records", "result", "next", "approvals"}


_ASKS_READY = re.compile(r"\b(?:ready|readiness|score|result|where (?:do )?i stand|how am i doing|gaps?|missing)\b", re.I)


def with_do_all(actions: list[dict], has_case: bool) -> list[dict]:
    """The model's own reply buttons keep "Do all for me" beside them while there is a case to work on (the owner, 29 Oct:
    "Set audience" and "Set geography" only, with 16 things to do). Never beside a choice being asked (Start, Not now, Undo)."""
    choice = re.compile(r"\s*(?:start|not now|undo|do all|yes|no|apply|cancel)(?!\w)", re.I)
    if not has_case or not actions or any(a.get("to") or not a.get("prompt") for a in actions) \
            or any(choice.match(str(a.get("label") or "")) for a in actions):
        return actions
    return [*actions[:2], {"label": "Do all for me", "kind": "explain", "prompt": "Do it all for me"}]


_THINGS_LEFT = re.compile(r"\bwith \d+ things? to do\b", re.I)


def offer_things_left(say: str, got: dict, actions: list[dict], researched: bool = False, ask: str = "", turns: list | None = None) -> tuple[str, list[dict]]:
    """A reply that says "N things to do" shows them and recommends doing them (the owner, 29 Oct: "Your launch score is now
    0/100 so far, with 16 things to do" with nothing to see or press; they had to type "do all for me"). Once the research has
    run, the rest is drafted, never the research offered again, and the one thing it needs from the owner is asked."""
    if not _THINGS_LEFT.search(str(say)):
        return say, actions
    got["show"] = [*(got.get("show") if isinstance(got.get("show"), list) else []), "result"]
    if researched:
        say = f"{say} I can draft the rest that I can for you to approve.{(' ' + ask) if ask else ''}"
        chip = {"label": "Draft the rest", "kind": "explain", "prompt": "Fill the rest for me"}
    else:
        # Said once in a conversation; the button stays (New-User Test L8)
        # Not on top of a question just asked: the reply stays short and the button carries the offer (the team, 20 Dec:
        # the launch reply was overwhelming)
        if "?" not in str(say) and not any("off your hands" in str(t.get("text") or "") for t in (turns or [])):
            say = (f"{say} Want me to take them off your hands? I'll research each one, draft it and you just approve, so you're ready "
                   "sooner. Say go ahead and I'll show you the price first.")
        chip = {"label": "Go ahead", "kind": "explain", "prompt": "Do it all for me"}
    if any(str(a.get("label") or "").strip().lower() in ("do all for me", "draft the rest", "go ahead") for a in actions):
        return say, actions
    return say, [*actions[:2], chip]


def launch_ask(data: dict) -> str:
    """The one thing a launch plan needs from the owner that the chat can save: a price above cost, then a launch date."""
    econ = (data or {}).get("economics") or {}
    try:
        price, cost = float(str(econ.get("price_per_unit")).replace(",", "")), float(str(econ.get("variable_cost_per_unit")).replace(",", ""))
    except (TypeError, ValueError):
        price = cost = None
    if price is not None and cost is not None and price <= cost:
        return f"Right now each sale loses money: it sells for {price:,.0f} and costs {cost:,.0f}. What does one really cost you to make, or what will you charge?"
    if not (data or {}).get("target_date"):
        return "When do you want to launch? A date is fine, and I'll set the milestones and review date from it."
    return ""


def tidy(text) -> str:
    """The model's reply with its line breaks kept (the QA, 22 Dec: numbered steps arrived as one paragraph with a stray "**"):
    spaces inside a line squeezed, at most one blank line between paragraphs."""
    lines = [" ".join(line.split()) for line in str(text or "").replace("\r\n", "\n").split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


_ASKS_LEFT = re.compile(r"\bwhat(?:['’]?s| is| are| else)?\s+(?:is\s+)?(?:left|remaining|outstanding|still (?:to do|missing|open))\b"
                        r"|\bwhat (?:do|should) (?:i|we) (?:still )?(?:need to |have to )?do\b|\bwhat(?:['’]?s| is) next\b", re.I)


def asks_left(text) -> bool:
    """"What's left?", "what do I still need to do?": the open items, never an offer to research (the QA, 22 Dec)."""
    return bool(_ASKS_LEFT.search(str(text or "")))


def asks_owner(say: str) -> bool:
    """The reply ends on a question to the owner: they answer it, so no unrelated next-step buttons go under it (the team,
    20 Dec: "I need funding" and "Am I ready to launch?" offered under "How much do you need?")."""
    return str(say or "").rstrip().rstrip("*_ ").endswith("?")


def suggested(topic: str, has_case: bool) -> list[dict]:
    """Two or three next steps, as buttons, for a reply that offered none: where it stands, what is missing, the work done for them."""
    ask = lambda label, prompt: {"label": label, "kind": "explain", "prompt": prompt}      # noqa: E731
    if topic == "idea":
        return [ask("Run the idea validation", "Run the idea validation and fill the form"), ask("Research it for me", "Research it for me"),
                ask("Am I ready to launch?", "So, am I ready to launch?")]
    if not has_case:
        return [ask("I need funding", "I need funding"), ask("Am I ready to launch?", "Am I ready to launch?")] if topic == "funding" else \
            [ask("Start a launch plan", "I want to launch a new product or service")]
    word = "launch" if topic == "launch" else "funding"
    return [ask("Where do I stand?", f"How ready am I for {word}?" if word == "funding" else "How ready is my launch?"),
            ask("What's missing?", f"What's still missing in my {word} {'plan' if word == 'launch' else 'case'}?"),
            ask("Do all for me", "Do it all for me")]


def cards_for(got: dict, first: bool, has_case: bool, case_id: str | None, before: Any, after: Any, approvals: bool = False) -> list[dict]:
    """The cards a reply carries in the conversation (the owner's mockups, 27 Oct): what was checked in the records and the
    result on a conversation's first look at the case, or when the model shows them; the score before and after a change."""
    if not has_case:
        return []
    asked = [s for s in (got.get("show") or []) if s in _SHOW] if isinstance(got.get("show"), list) else []
    # The first look: what was checked and the result. The next step is said in the reply's own words ("Next step: …"); the
    # recommendation card comes only after a paid result's drafts are accepted (the owner, 31 Oct)
    want = (["records", "result"] if first and not asked else []) + asked
    if "adopted" in (got.get("_done") or []):
        want = [kind for kind in want if kind != "result"]
        want.append("next")      # one readiness summary after adopting drafts
    # Approvals waiting show only when asked for (the owner, 29 Oct: an invoice to Malachy under the launch plan's next steps)
    out =[{"type": k, "case_id": case_id, **({"score": round(after)} if k in {"result", "next"} and isinstance(after, (int, float)) else {})}
          for k in dict.fromkeys(want) if k != "approvals" or approvals]
    if isinstance(after, (int, float)) and isinstance(before, (int, float)) and round(after) != round(before):
        out.append({"type": "score_change", "case_id": case_id, "before": round(before), "after": round(after)})
    return out


async def apply_drafts(svc, user: dict, business_id: str, subject_type: str, case_id: str, text: str, got: dict, now) -> bool:
    """The owner's decision on the drafts, in their words: applied to the case (accepted ones in their fields, the rest off)."""
    from app.modules.agent import draft_review
    if not got.get("drafts"):
        return False
    row = await svc.store.get("subjects", case_id)
    dec = draft_review.decided(str(text), got.get("drafts"), (row or {}).get("data") or {})
    if not dec:
        return False
    stamp = {p: f"Accepted from the Agent's draft in your conversation, {now.day} {now.strftime('%b')}" for p in dec["accept"]}
    await svc.update_subject(user["id"], business_id, subject_type, case_id, row["revision"], draft_review.changes_for(dec, row["data"] or {}),
                             user.get("email"), provenance=stamp)
    return True


async def approvals_waiting(orch, business_id: str) -> list[str]:
    """What is waiting for the owner's approval (an invoice reminder, a quotation), by title."""
    from app.modules.agent import summary as summary_mod
    try:
        now = orch.rt.clock()
        return [summary_mod.approval_card(a, now)["title"] for a in await summary_mod.pending_approvals(orch.rt.store, business_id, now)][:5]
    except Exception:      # noqa: BLE001
        return []

# Two things the owner says that always mean the same (the owner's test, 27 Oct: "Help me complete it" was answered by asking
# for milestones; "What's missing?" got prose with no card): the research and drafting, asked with its price first; the gaps card
HELP = re.compile(r"\b(?:help me (?:become|get|be)\b.{0,30}\bready\b|help me (?:complete|finish|fill|do) (?:it|this|them|the rest|everything)|complete it for me|do (?:it )?all for me|do it for me|"
                  r"(?:get|do|find|gather|fill) (?:it )?(?:all|everything)(?: (?:for me|of it|requirements?|that'?s needed|needed))?|get (?:all|everything) (?:i|we) need|"
                  r"fill (?:it|them|the gaps) in for me|research (?:it|and draft)|prepare (?:the )?missing|research it for me|"
                  # "go ahead and get", "run it", "do the research" (the owner, 29 Oct)
                  r"go ahead and (?:get|do|run|research)\w*|^\s*run it|^\s*do the (?:full )?research|get it done)\b", re.I)
MISSING = re.compile(r"\b(?:what(?:'| i)?s (?:missing|left|holding (?:it|me) back)|what (?:is|are) (?:still )?(?:missing|left)|what(?:'s| is| are) the gaps|"
                     r"what do i (?:still )?need|show (?:me )?the gaps)\b", re.I)


def asks_gaps(text: str) -> bool:
    return bool(MISSING.search(str(text or "")) or re.search(r"\b(?:see|show|list)\b.{0,35}\b(?:all|remaining|outstanding|items|things|steps)\b", str(text or ""), re.I))


def asks_help(text: str) -> bool:
    return bool(HELP.search(str(text or "")))


_YES = re.compile(r"^\s*(?:yes|yeah|yep|ok|okay|sure|go ahead|go on|do it|start(?: it)?(?: do all for me)?|proceed|please do|let'?s do it|go for it)\b[\s.!,]*(?:start|please)?[\s.!]*$", re.I)
_CORRECTION = re.compile(r"^\s*(?:(?:ok(?:ay)?|actually|no|sorry)[,\s]+)*(?:make it|change it|change that|change the|update it|update that|update the|set it to|let'?s make it|let'?s say)\b", re.I)
_BOTH = re.compile(r"\b(?:keep both|both options|both needs|separately|alongside|second case)\b", re.I)


_WHICH_ANSWER = re.compile(r"^\s*(?:please\s+)?(?:replace|update)(?:\s+(?:it|that|this|the (?:old|current) one))?\s*[.!]?\s*$", re.I)


def _asks_which(say: str) -> bool:
    """The reply asks whether the new need replaces the current one (or offers to keep both)."""
    return "?" in say and bool(re.search(r"\breplace", say, re.I) or _BOTH.search(say)
                               or re.search(r"\b(?:in addition|on top of|as well as|another need|instead of)\b", say, re.I))      # "update it, or is this in addition?"


_NOPE = re.compile(r"^\s*(?:no|nope|not now|cancel|stop|later|leave it|never mind)\b[\s.!]*$", re.I)


def _yes(text: str) -> bool:
    return bool(_YES.match(str(text or "")))


def _no(text: str) -> bool:
    return bool(_NOPE.match(str(text or "")))


async def _said(orch, user: dict, business_id: str, text: str, say: str, actions: list, now: datetime, pending: dict | None = None,
                topic: str = "funding", keep: dict | None = None, cards: list | None = None) -> dict:
    """The reply, kept with the conversation (and what is waiting for a yes, if anything)."""
    from app.modules.agent.readiness_chat import conversation_actions, remaining_card
    cards = [{**card, "topic": topic} if card.get("type") == "progress" else card for card in cards or []]
    if not any(card.get("type") == "readiness_tasks" for card in cards) and (asks_gaps(text) or _THINGS_LEFT.search(say) or re.search(r"\b(?:review|approve|accept|reject|edit)\b.*\bdrafts?\b", text, re.I)):
        try:
            remaining = await remaining_card(orch, user, business_id, topic, actions, cards)
            if remaining:
                cards = [*(cards or []), remaining]
                if asks_gaps(text) and not pending and not keep and not re.search(r"\b(?:approve|accept|reject|edit|change|replace|draft|fill)\b", text, re.I):
                    score = remaining.get("score")
                    say = (f"Your {topic} readiness is {round(score)}/100{' so far' if remaining.get('score_partial') else ''}. "
                           if isinstance(score, (int, float)) else "Here's what remains on your case. ")
                    say += "Your saved answers, including those from the landing page, are already included. Below are the outstanding items; choose help from the Agent or fill an item yourself."
                    actions = []
        except Exception:
            logger.info("readiness items unavailable for %s", business_id, exc_info=True)
    actions = conversation_actions(actions)
    if topic in {"funding", "launch"} and any(re.search(r"\b(?:do|fill|get) (?:it )?all\b", str(action.get("prompt") or ""), re.I) for action in actions):
        from app.modules.agent import research
        saved = await orch.rt.business.load(business_id) or {}
        current_id = next((str(card["case_id"]) for card in cards if card.get("case_id")), None)
        if current_id and research.research_state(saved, "need_funding" if topic == "funding" else topic, case_id=current_id).get("run_id"):
            actions = [action for action in actions if not re.search(r"\b(?:do|fill|get) (?:it )?all\b", str(action.get("prompt") or ""), re.I)]
            actions.append({"label": "Review saved drafts", "kind": "explain", "prompt": f"Show all remaining items and saved drafts on my {topic} case here."})
    def _keep(d: dict) -> None:
        convo = d.setdefault("agent_conversations", {})
        mine = convo.get(str(user["id"])) or {}
        kept = list(mine.get("turns") or []) if in_conversation(d, user["id"], now, topic) else []
        kept += [{"role": "owner", "text": str(text)[:500]}, {"role": "agent", "text": say[:500]}]
        convo[str(user["id"])] = {"topic": topic, "at": now.isoformat(), "turns": kept[-MAX_TURNS:], **(keep or {}),
                                  **({"pending_do_all": pending} if pending else {})}
    try:
        await orch.rt.business.mutate(business_id, _keep)
    except Exception:      # noqa: BLE001
        logger.info("funding conversation not kept for %s", business_id, exc_info=True)
    return {"kind": "answer", "message": say, "actions": actions, "conversational": True,
            **({"credit_free": True} if pending is not None or any(card.get("type") in ("choose", "progress") for card in cards) else {}),
            **({"cards": cards} if cards else {})}


async def _session_for(orch, user: dict, business_id: str, case: dict, topic: str, now: datetime) -> str | None:
    """The research session for a case or plan that has none (made in a launch chat, on its form or from another flow): from
    what it holds now, kept with it as the chat's would be. None when it can't be made."""
    from app.modules.agent import goal_router, goals
    import secrets
    d = case.get("data") or {}
    if topic == "launch":
        goal = "launch"
        answers = {k: v for k, v in {"sell": d.get("name") or case.get("title"), "customer": d.get("audience"), "where": d.get("geography"),
                                     "target_date": d.get("target_date"), "price": (d.get("offer") or {}).get("price") or (d.get("economics") or {}).get("price_per_unit"),
                                     "cost": (d.get("economics") or {}).get("variable_cost_per_unit")}.items() if v not in (None, "")}
    else:
        goal = "need_funding"
        answers = goal_router._case_answers(d)
    stamp = now.isoformat()
    session = {"id": secrets.token_urlsafe(24), "state": "handed_off", "entry_mode": "free_text", "goal_key": goal, "original_goal": str(answers.get("sell") or d.get("title") or goal),
               "resolution": {"goal_key": goal}, "inputs": answers, "proposed": {}, "user_id": user["id"], "business_id": business_id, "currency": d.get("currency"),
               "handoff": {"subject_id": str(case["id"])}, "events": [], "created_at": stamp, "updated_at": stamp,
               "expires_at": (now + goals.timedelta(days=goals.SESSION_DAYS)).isoformat()}
    try:
        await goal_router.get_store().put(session)
        await orch.rt.business.mutate(business_id, lambda x: x.setdefault("chat_sessions", {}).__setitem__(str(case["id"]), session["id"]))
    except Exception:      # noqa: BLE001 - said plainly by the caller
        logger.warning("research session not made for %s", case.get("id"), exc_info=True)
        return None
    return session["id"]


# What the owner said against what their records say (New-User Test F3: the Agent asked which was right, then drafted from the
# records without waiting). Asked before anything is researched or drafted; once answered, not asked again for this case.
_SEARCH_AGAIN = re.compile(r"^search for funding options again\b", re.I)
_SETTLE_MINE = re.compile(r"^(?:use )?what i (?:said|told you)\b|^my figures? (?:is|are) right\b", re.I)
_SETTLE_RECORDS = re.compile(r"^use (?:my|the) records\b|^(?:my|the) records? (?:is|are) right\b", re.I)


def figures_to_settle(case: dict, data: dict) -> list[dict]:
    """Each thing the case says differently from the records, until the owner has said which is right."""
    from app.modules.agent import figures
    d = (case or {}).get("data") or {}
    if (data.get("records_settled") or {}).get(str(case.get("id"))):
        return []
    f, t, out = figures.of(data), d.get("traction") or {}, []
    near = lambda a, b: abs(float(a) - float(b)) <= 0.1 * max(abs(float(b)), 1)      # noqa: E731
    if isinstance(t.get("customers"), (int, float)) and f.get("clients") and not near(t["customers"], f["clients"]):
        out.append({"path": "traction.customers", "what": "paying customers", "said": t["customers"], "records": f["clients"]})
    if isinstance(t.get("monthly_revenue"), (int, float)) and f.get("revenue_monthly") and not near(t["monthly_revenue"], f["revenue_monthly"]):
        out.append({"path": "traction.monthly_revenue", "what": "revenue a month", "said": t["monthly_revenue"], "records": f["revenue_monthly"], "money": True})
    place, city = str((d.get("market") or {}).get("location") or "").strip(), str((data.get("workspace_profile") or {}).get("city") or "").strip()
    if place and city and place.lower() not in city.lower() and city.lower() not in place.lower():
        out.append({"path": "market.location", "what": "where you trade", "said": place, "records": city})
    return out


async def _ask_to_settle(orch, user: dict, business_id: str, case: dict, data: dict, text: str, now: datetime) -> dict | None:
    held = figures_to_settle(case, data)
    if not held:
        return None
    from app.modules.agent import research
    ccy = (case.get("data") or {}).get("currency") or research.task_currency(data)
    shown = lambda h, k: research.money(h[k], ccy) if h.get("money") else str(h[k])      # noqa: E731
    lines = "; ".join(f"{h['what']}: you said {shown(h, 'said')}, your records show {shown(h, 'records')}" for h in held)
    return await _said(orch, user, business_id, text, f"Before I draft anything, I need one answer. These don't match: {lines}. Which should I use? Next step: choose one below.",
                       [{"label": "Use what I said", "kind": "explain", "prompt": "Use what I said"}, {"label": "Use my records", "kind": "explain", "prompt": "Use my records"}], now)


async def _settle_figures(orch, user: dict, business_id: str, case: dict, data: dict, text: str, now: datetime) -> dict:
    """The answer: kept for this case, the records' figures put on it if those are the right ones, then on to what was asked."""
    held = figures_to_settle(case, data)
    if _SETTLE_RECORDS.match(str(text).strip()) and held:
        from app.modules.readiness import rules as _rules
        from app.modules.readiness.service import service_for
        svc = service_for(orch)
        row = await svc.store.get("subjects", case["id"])
        was = (row or {}).get("data") or {}
        patch: dict = {}
        for h in held:
            top, key = h["path"].split(".")
            patch.setdefault(top, dict(was.get(top) or {}))[key] = h["records"]
        await svc.update_subject(user["id"], business_id, _rules.FUNDING, case["id"], row["revision"], patch, user.get("email"))

    def mark(d: dict) -> None:
        d.setdefault("records_settled", {})[str(case["id"])] = True
    await orch.rt.business.mutate(business_id, mark)
    data = await orch.rt.business.load(business_id) or data
    return await _ask_do_all(orch, user, business_id, case, data, text, now)


async def _ask_do_all(orch, user: dict, business_id: str, case: dict, data: dict, text: str, now: datetime, topic: str = "funding",
                      keep: dict | None = None, only: list[str] | None = None, go_now: bool = False) -> dict:
    """ "Do all for me", asked in the conversation (the owner, 27 Oct): what it researches and its price, then "Shall I start?". """
    from app.modules.agent import goal_router
    if not only and not re.search(r"\b(?:research again|run (?:it|the research|do it all) again|refresh (?:the )?research)\b", text, re.I):
        from app.modules.agent import research
        state = research.research_state(data, "need_funding" if topic == "funding" else topic, now=now, case_id=str(case["id"]))
        if state.get("run_id"):
            return await _said(orch, user, business_id, "Show all remaining items and drafts",
                "The research for this case is already saved. Let's review its drafts and finish the remaining details here. Nothing has been restarted or charged.",
                [], now, topic=topic, keep=keep, cards=[{"type": "result", "case_id": str(case["id"])}])
    if topic == "funding" and not only:
        held = await _ask_to_settle(orch, user, business_id, case, data, text, now)
        if held:
            return held
    to, noun = (f"/launch/{case['id']}", "launch plan") if topic == "launch" else (f"/funding/{case['id']}?tab=overview", "funding case")
    said = lambda *a, **k: _said(*a, topic=topic, keep=keep, **k)      # noqa: E731
    sid = (data.get("chat_sessions") or {}).get(str(case["id"])) or await _session_for(orch, user, business_id, case, topic, now)
    if not sid:
        return await said(orch, user, business_id, text, f"I couldn't set up the research for this {noun} just now. Nothing was charged; please try again.", [], now)
    session, goal, d, answers, result = await goal_router._session_premium_context(sid, user)
    quote = await goal_router._premium_quote(user, goal, result, answers, d, only=only, case_id=str(case["id"]))
    fresh = False
    if only and quote.get("reuse"):
        from app.modules.agent import research as _research
        before = (_research._runs(d) or {}).get(quote["reuse"]) or {}
        if sorted(before.get("only") or []) != sorted(only):      # that run was the general one: this search hasn't run yet
            fresh = True
            quote = await goal_router._premium_quote(user, goal, result, answers, d, only=only, fresh=True, case_id=str(case["id"]))
    if not quote.get("allowed"):
        gate = quote.get("gate") or {}
        primary = gate.get("primary") or {}
        return await said(orch, user, business_id, text, gate.get("message") or "That isn't included in your plan yet.",
                          [{"label": primary.get("label") or "See plans", "to": primary.get("to") or "/pricing"}], now)
    topics = [str(t)[:1].lower() + str(t)[1:] for t in quote.get("topics") or []][:3]
    if only == OPTIONS_ONLY and not quote.get("topics") and not quote.get("reuse"):
        return await said(orch, user, business_id, text, "I couldn't set up a search for funding options for this case just now. Nothing was charged; please try again.", [], now)
    what = ("I'll search for programmes, lenders and investors that fit your case (its country, kind of funding, amount and sector), each with its source."
            if only == OPTIONS_ONLY else None) or ("I'll research " + (", ".join(topics[:-1]) + " and " + topics[-1] if len(topics) > 1 else topics[0]) + f" for your {'plan' if topic == 'launch' else 'case'}, and draft what I can."
            if topics else f"I'll research what your {'plan' if topic == 'launch' else 'case'} still needs and draft what I can.")
    price = int(quote.get("max") or quote.get("cost") or 0)
    if go_now or (price == 0 and (quote.get("max") == 0 or quote.get("cost") == 0)):
        # An included/free task needs no second consent after the user asks for it.
        return await _start_do_all(orch, user, business_id, case, {"session": sid, "price": price, **({"only": only} if only else {}), **({"fresh": True} if fresh else {})}, text, now, topic=topic, keep=keep)
    fixed = quote.get("variable") is False
    cost = ((f" It costs {price} credits." if fixed else f" Up to {price} credits, and you only pay for what I find.")
            + (f" You have {quote['balance']}." if isinstance(quote.get("balance"), int) else "") if price else " This one is free.")
    return await said(orch, user, business_id, text, f"{what}{cost} Shall I start?",
                      [{"label": f"{'Search' if only == OPTIONS_ONLY else 'Start'}{(f' · {price} credits' if fixed else f' · up to {price} credits') if price else ''}", "kind": "explain", "prompt": "Yes, start"},
                       {"label": "Not now", "kind": "explain", "prompt": "Not now"}], now, pending={"session": sid, "price": price, **({"only": only} if only else {}), **({"fresh": True} if fresh else {})},
                      cards=[{"type": "choose", "case_id": str(case["id"]), "price": price, "topics": quote.get("topics") or [], "reuse": bool(quote.get("reuse")),
                              **({"options": True} if only == OPTIONS_ONLY else {}), **({"fixed": True} if fixed else {})}])


async def _start_do_all(orch, user: dict, business_id: str, case: dict, asked: dict, text: str, now: datetime, topic: str = "funding",
                        keep: dict | None = None) -> dict:
    """The yes: the research starts and carries on by itself; the owner is told it has, and where it will be."""
    from app.modules.agent import goal_router
    if not asked.get("only") and not asked.get("fresh"):
        from app.modules.agent import research
        saved = await orch.rt.business.load(business_id) or {}
        if research.research_state(saved, "need_funding" if topic == "funding" else topic, case_id=str(case["id"])).get("run_id"):
            return await _ask_do_all(orch, user, business_id, case, saved, "Review saved drafts", now, topic=topic, keep=keep)
    if not asked.get("only") and not await goal_router.may_do_all(user["id"], "launch" if topic == "launch" else "need_funding"):
        # The plan again at the very start, never "Started" on a plan that doesn't include it: its own answer instead (the owner, 1 Nov)
        return await _ask_do_all(orch, user, business_id, case, await orch.rt.business.load(business_id) or {}, text, now, topic=topic, keep=keep)

    async def mark(on: bool, failed: str | None = None) -> None:
        # Shown on the Assistant tab as in progress until it ends (the owner's mockups, 27 Oct); one that didn't start or
        # finish keeps why, for the card to say with Retry (the owner, 28 Oct: "never leave the progress card spinning")
        def _m(d: dict) -> None:
            w = d.setdefault("agent_working", {})
            if on:
                w[str(case["id"])] = {"at": now.isoformat(), "topic": topic, **({"search": True} if asked.get("only") else {})}
            elif failed:
                w[str(case["id"])] = {"failed": failed[:300], "ended": datetime.now(timezone.utc).isoformat(), "topic": topic}
            else:
                w.pop(str(case["id"]), None)
        try:
            await orch.rt.business.mutate(business_id, _m)
        except Exception:      # noqa: BLE001
            pass

    async def go() -> None:
        failed, running = None, False
        try:
            out = await goal_router.session_premium(asked["session"], goal_router.QuickCheckIn(only=asked["only"], fresh=bool(asked.get("fresh")))
                                                    if asked.get("only") else None, user)
            got = (out or {}).get("research") or {}
            if not (out or {}).get("started"):      # refused (a plan, a price, nothing new to look up): said, never silent
                failed = ((out or {}).get("gate") or {}).get("message") or "The research didn't start. Nothing was charged."
            elif got.get("status") == "researching":
                running = True      # the same research already running: its marker stays until it ends or ages out
            elif not asked.get("only") and not got.get("error") and got.get("status") in ("review", "adopted"):
                # Drafted once, all of it (the owner, 1 Nov: "I keep drafting the rest... why not draft once"): working until that's finished
                await goal_router.filling(got.get("id") or (out or {}).get("run_id"))
            elif got.get("error") or got.get("status") not in ("review", "adopted"):
                # Ended with nothing to show (timed out, nothing new found, failed): said with Retry, never a card spinning on
                # (the owner, 29 Oct: "research funding options... just kept processing")
                err = str(got.get("error") or "")
                failed = ("The search took too long this time. Nothing was charged; try again." if err == "timeout" or err.startswith("TimeoutError")
                          else "The search service isn't available just now. Nothing was charged." if err.startswith("unavailable")
                          else "The research didn't finish. Nothing was charged." if err
                          else "Nothing new was found this time. Nothing was charged.")
        except Exception:      # noqa: BLE001 - nothing is charged for a run that didn't finish
            logger.warning("Do all for me from the conversation did not finish for %s", business_id, exc_info=True)
            failed = "The research didn't finish. Nothing was charged."
        finally:
            if not running:
                await mark(False, failed)
    await mark(True)
    try:
        task = asyncio.get_running_loop().create_task(go())
        _RUNNING.add(task)
        task.add_done_callback(_RUNNING.discard)
    except RuntimeError:
        return await _said(orch, user, business_id, text, "I couldn't start that just now. Nothing was charged; please try again.", [], now, topic=topic, keep=keep)
    if asked.get("only") == OPTIONS_ONLY:
        return await _said(orch, user, business_id, text,
                           "Searching for programmes, lenders and investors that fit your case. It takes a minute or two. I'll let you know as soon as they're ready for your review, each with its source.",
                           [], now, topic=topic, keep=keep, cards=[{"type": "progress", "case_id": str(case["id"]), "options": True}])
    return await _said(orch, user, business_id, text,
                       f"Started. It takes a minute or two. I'll let you know as soon as the drafts are ready for your review, right here in this chat.",
                       # nothing to open while it works: the progress card only, the form offered once the drafts are ready (the owner, 1 Nov)
                       [], now, topic=topic, keep=keep, cards=[{"type": "progress", "case_id": str(case["id"])}])


_RUNNING: set = set()
