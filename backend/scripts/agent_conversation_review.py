"""Hold a realistic conversation with the Agent, using the real AI model, and save the transcript for the team to read.

It checks what tests can't: whether the Agent sounds like a sharp, proactive business advisor. It runs in memory (no
database, no email is sent; only the AI provider is called) on a trading business with invoices paid and overdue, two
staff, a supplier RFP with four proposals and quote requests (tests/agent_trading_seed.py).

Run from backend/ with the product's AI key in the environment (never commit it):
    PowerShell:  $env:CLAUDE_API_KEY="..."; python scripts/agent_conversation_review.py
    bash:        CLAUDE_API_KEY=... python scripts/agent_conversation_review.py
Output: scripts/agent_conversation_review.md (a readable transcript, with the time each reply took). About 15 replies.
Read it as an owner would: is each reply correct, clear, well organised and proactive?
"""
from __future__ import annotations

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)
sys.path.insert(0, os.path.join(BACKEND, "tests"))

if not any(os.environ.get(k) for k in ("CLAUDE_API_KEY", "ANTHROPIC_API_KEY")):
    print("Set CLAUDE_API_KEY (the product's Anthropic key) first. Nothing was run.")
    sys.exit(2)
for name in ("SUPABASE_URL", "PUBLIC_SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_KEY", "SUPABASE_ANON_KEY", "RESEND_API_KEY"):
    os.environ[name] = ""      # in memory only: never the hosted database, never a real email
os.environ["AGENT_CONDUCTOR"] = "1"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.modules.agent import goal_router, goals  # noqa: E402
from app.modules.agent import router as agent_router  # noqa: E402
from app.modules.agent.services import LLMClassifier  # noqa: E402
from app.shared.auth.deps import get_current_user  # noqa: E402
from agent_trading_seed import seed  # noqa: E402
from test_agent import OWNER, Env  # noqa: E402

# One conversation, as an owner would hold it: greeting, questions, a multi-part request, follow-ups and small talk
CONVERSATION = [
    "Good morning",
    "Yes, go ahead",
    "How is the business doing overall?",
    "Why is cash so tight when we're selling well?",
    "What happens if BrightTech stops buying from us?",
    "Can we afford to hire a salesperson at £30,000 a year?",
    "Add Harbour Hotels as a customer, their email is dana@harbour.test, and prepare a quotation for 2 strategy workshops",
    "Compare the bids we received for the website project",
    "Which one would you pick, and why?",
    "Are we ready to raise £100,000?",
    "Thanks, that's really helpful",
    "What should I focus on this week?",
]


def main() -> None:
    env = Env(credits=100000)
    env.orch.rt.classifier = LLMClassifier()
    agent_router.get_orchestrator = lambda: env.orch
    goal_router.get_orchestrator = lambda: env.orch
    goal_router._store = goals.SessionStore()
    app.dependency_overrides[get_current_user] = lambda: {"id": OWNER, "email": OWNER}
    seed(env)
    lines = ["# Agent conversation review", "", "A trading business (invoices paid and overdue, two staff, an RFP with four bids, quote requests). "
             "Each reply as the owner sees it, with how long it took.", ""]
    history: list[dict] = []
    with TestClient(app) as client:
        for said in CONVERSATION:
            started = time.monotonic()
            r = client.post("/agent/requests", json={"business_id": "A", "source_channel": "text", "text": said, "history": history[-12:]})
            secs = round(time.monotonic() - started, 1)
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {"message": r.text[:500]}
            reply = str(body.get("message") or "")
            if not reply and isinstance(body.get("run"), dict):
                q = (body["run"].get("pending_question") or {})
                reply = f"(a form: {q.get('question') or body['run'].get('status')})"
            buttons = [a.get("label") for a in body.get("actions") or [] if a.get("label")][:4]
            lines += [f"## Owner: {said}", "", reply or f"({body.get('kind')})", ""]
            if buttons:
                lines += ["Buttons: " + " · ".join(f"`{b}`" for b in buttons), ""]
            lines += [f"*{secs}s{' · written by the AI voice' if body.get('voiced') else ''}*", "", "---", ""]
            history += [{"role": "user", "content": said}, {"role": "assistant", "content": reply}]
            print(f"{secs:>5}s  {said[:60]}")
    out = os.path.join(HERE, "agent_conversation_review.md")
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"\nSaved: {out}. Emails sent: {len(env.comms.sent)} (must be 0).")


if __name__ == "__main__":
    main()
