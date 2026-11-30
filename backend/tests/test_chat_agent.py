"""The one Agent conversation with Claude (the owner, 11 Nov: "it should be able to chat and still carry out tasks when a task
is required", "for funding and launch readiness too"). Claude is scripted here, so these run offline: they check what the
loop does with what the model says and asks for, against the real orchestrator and workflows."""
from types import SimpleNamespace

import pytest

from app.core.config import get_settings
from app.modules.agent import chat_agent, conductor
from app.shared.llm import tool_chat
from app.shared.llm.tool_chat import Call, Reply
from test_agent import OWNER, Env, run

USER = {"id": OWNER, "email": OWNER}


def test_idea_saved_in_this_turn_is_available_to_validation_without_another_chat_turn(claude, monkeypatch):
    import copy
    from app.modules.agent import router
    script,seen=claude
    env=Env()
    original=copy.deepcopy(env.businesses["A"]["data"])
    script.extend([tool("save_idea",{"description":"Shoe polishing service"}), tool("run_idea_validation",{"start":False})])
    received=[]
    async def validation(user,body,known):
        idea=known["quick_check_answers"]["test_idea"]["answers"]["description"]
        received.append(idea)
        return {"kind":"answer","conversational":True,"credit_free":True,"message":"Validation costs 25 credits. Start when ready.","actions":[]}
    monkeypatch.setattr(router,"_validate_idea",validation)
    body=SimpleNamespace(business_id="A",text="Validate my idea: shoe polishing service",locale=None,history=[])
    result=run(chat_agent.turn(env.orch,USER,body,original))
    assert received == ["Shoe polishing service"]
    assert "25 credits" in result["message"]
    assert not original.get("quick_check_answers",{}).get("test_idea")
    assert not env.meter.charges


def test_funding_specialist_receives_the_visible_chat_not_just_the_latest_message(claude, monkeypatch):
    from app.modules.agent import converse
    from app.modules.agent.router import AgentRequestIn
    script, seen = claude
    env = Env()
    received = []
    async def specialist(**kwargs):
        received.append(kwargs)
        return {"kind": "answer", "message": "You said March next year. I'll use that."}
    monkeypatch.setattr(converse, "turn", specialist)
    script.append(tool("work_on_funding", {"request": "I already answered"}))
    history = [{"role": "user", "content": "I need NGN 1m for food by March next year."},
               {"role": "assistant", "content": "When do you need the money?"}]
    body = AgentRequestIn(business_id="A", text="I already answered", history=history)
    out = run(chat_agent.turn(env.orch, USER, body, env.businesses["A"]["data"]))
    assert received[0]["history"] == history and received[0]["text"] == "I already answered"
    assert "March next year" in out["message"]


def text(t):
    return Reply(text=t, provider="claude")


def tool(name, args, tid="t1"):
    return Reply(text="", calls=[Call(id=tid, name=name, input=args)], provider="claude")


@pytest.fixture
def claude(monkeypatch):
    """Claude, scripted: each call takes the next reply; what it was sent is kept."""
    script, seen = [], []
    monkeypatch.setattr(get_settings(), "claude_api_key", "test-key", raising=False)

    async def ask(items, user_id=None):
        seen.append([dict(m) if isinstance(m, dict) else m for m in items])
        return script.pop(0)
    monkeypatch.setattr(chat_agent, "_ask", ask)
    return script, seen


def say(env, words):
    known = env.businesses["A"]["data"]
    return run(conductor.turn(env.orch, USER, SimpleNamespace(business_id="A", text=words, locale=None), known))


def test_it_chats_then_drafts_the_invoice_for_a_service_not_in_the_catalogue(claude):
    script, seen = claude
    env = Env()
    script.append(text("Happy to. What's the price for SAP S4HANA Material Management? Next step: tell me the price."))
    out = say(env, "create a new invoice for Tosin Giwa. Service is SAP S4HANA Material Management")
    assert out["kind"] == "answer" and "price for SAP S4HANA" in out["message"]
    assert env.meter.balances[OWNER] == 98      # a written reply: one chat, charged once
    # The answer, with "no email": the invoice is drafted, waiting for approval, the email left for later
    script += [tool("create_invoice", {"customer_name": "Tosin Giwa", "customer_email": "", "items": [{"name": "SAP S4HANA Material Management", "quantity": 1, "unit_price": 300, "unit_cost": 0}],
                                       "due_date": "", "notes": "", "vat_rate": "", "price_agreed": False})]
    out = say(env, "300, no email for now")
    assert out["kind"] == "workflow" and out["run"]["status"] == "awaiting_approval"
    payload = run(env.store.list_approvals(run_id=out["run"]["id"], status="pending"))[0]["payload"]
    assert payload["customer_name"] == "Tosin Giwa" and [(i["description"], i["qty"], i["unit_price"]) for i in payload["items"]] == [("SAP S4HANA Material Management", 1, 300)]
    # The earlier turns were in what Claude read the second time
    assert "create a new invoice for Tosin Giwa" in str(seen[-1])


def test_a_missing_price_is_asked_for_and_nothing_is_left_half_started(claude):
    script, seen = claude
    env = Env()
    script += [tool("create_invoice", {"customer_name": "Tosin Giwa", "customer_email": "later", "items": [{"name": "Training", "quantity": 2, "unit_price": 0}],
                                       "due_date": "", "notes": "", "vat_rate": "", "price_agreed": False}),
               text("What's the price for each Training session? Next step: tell me the price.")]
    out = say(env, "invoice Tosin for 2 training sessions")
    assert out["kind"] == "answer" and "price" in out["message"]
    result = seen[-1][-1]["results"][0]["content"]
    assert "the price for Training" in result and "valid email" in result      # "later" is never kept as the address
    assert run(env.store.list_runs("A", statuses=["running"])) == []      # no task left waiting


def test_a_customer_on_record_and_a_catalogue_item_are_matched_for_a_quotation(claude):
    script, _seen = claude
    env = Env()
    script += [tool("create_quote", {"customer_name": "BrightTech Ltd", "customer_email": "buyer@brighttech.test", "items": [{"name": "Strategy Workshop", "quantity": 1, "unit_price": 1500}],
                                     "notes": "", "vat_rate": "", "price_agreed": False})]
    out = say(env, "quote BrightTech for a strategy workshop")
    assert out["kind"] == "workflow" and out["run"]["status"] == "awaiting_approval"
    payload = run(env.store.list_approvals(run_id=out["run"]["id"], status="pending"))[0]["payload"]
    assert payload["customer_name"] == "BrightTech Ltd" and payload["items"][0]["price_source"] == "catalogue"


def test_records_are_looked_up_instead_of_asked(claude):
    env = Env()
    assert chat_agent.find_customer(env.businesses["A"]["data"], "bright") == {"customers": [{"name": "BrightTech Ltd", "email": "buyer@brighttech.test"}]}
    assert chat_agent.find_customer(env.businesses["A"]["data"], "Tosin")["customers"] == []
    assert any(item["name"] == "Strategy Workshop" and item["price"] == 1500.0 and item["unit_cost"] == 300 for item in chat_agent.read_catalogue(env.businesses["A"]["data"])["items"])


def test_uploaded_figures_can_be_read_then_exported_within_one_turn(claude):
    from app.modules.agent import chat_files
    script, seen = claude
    env = Env()
    uploaded = run(chat_files.attach_upload(env.orch, USER, "A", "prices.csv", "text/csv", b"Item,Price\nTraining,300"))
    script += [tool("read_chat_document", {"document_id": uploaded["id"]}),
               tool("create_chat_file", {"format": "xlsx", "title": "Training prices", "columns": ["Item", "Price"], "rows": [["Training", 300]]}, "t2")]
    out = say(env, "Read prices.csv and make an Excel copy of the prices")
    assert out["cards"][0]["type"] == "download" and out["cards"][0]["format"] == "xlsx"
    assert "Training,300" in str(seen[-1])
    assert "prices.csv" in str(seen[0])
    assert env.meter.balances[OWNER] == 98
    assert run(chat_files.read_document(env.orch, USER, "A", out["cards"][0]["file_id"]))["text"].find("Training\t300") >= 0


def test_record_lookup_uses_fresh_business_data_and_pages_imported_records(claude):
    from app.modules.agent.chat_records import read_records
    script, seen = claude
    env = Env()
    old_context = dict(env.businesses["A"]["data"])
    env.businesses["A"]["data"]["catalogue"] = {"customers": [{"name": f"Imported customer {i}", "source": "xero"} for i in range(31)]}
    script += [tool("read_business_records", {"section": "customers", "offset": 30}), text("Your latest saved customer is Imported customer 30.")]
    out = run(chat_agent.turn(env.orch, USER, SimpleNamespace(business_id="A", text="Who is my latest customer?", locale=None), old_context))
    assert "Imported customer 30" in str(seen[-1]) and "latest saved" in out["message"]
    first = run(read_records(env.orch, USER, "A", {"section": "customers", "limit": 30}))
    assert first["total"] == 31 and first["next_offset"] == 30 and len(first["records"]) == 30
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        run(read_records(env.orch, USER, "B", {"section": "customers"}))
    assert exc.value.status_code == 404


def test_funding_work_goes_through_the_funding_chat_and_is_charged_once(claude, monkeypatch):
    script, _seen = claude
    env = Env()
    from app.modules.agent import converse
    asked = []

    async def funding_turn(*, orch, user, business_id, text):
        asked.append(text)
        res = await converse.paid_reply(orch, user, lambda: _reply())      # the funding chat charges its own replies when called alone
        return {"kind": "answer", "message": res.text, "actions": [{"label": "Search", "kind": "explain", "prompt": "Yes, start"}]}

    async def _reply():
        return SimpleNamespace(text="I'll search for programmes, lenders and investors that fit your case. Shall I start?",
                               kind="answer", message="I'll search for programmes, lenders and investors that fit your case. Shall I start?")
    monkeypatch.setattr(converse, "turn", funding_turn)
    script.append(tool("work_on_funding", {"request": "search for funding options"}))
    out = say(env, "search for funding options")
    assert asked == ["search for funding options"]
    assert out["message"].endswith("Shall I start?") and out["actions"][0]["prompt"] == "Yes, start"      # its reply and buttons, as they are
    assert env.meter.balances[OWNER] == 98      # one reply, one charge, never two


def test_other_areas_are_handed_over_without_a_charge(claude):
    script, _seen = claude
    env = Env()
    script.append(tool("hand_over", {"module": "contract"}))
    assert say(env, "draft a contract for BrightTech") == conductor.PASS
    assert env.meter.balances[OWNER] == 100


def test_provider_failure_returns_once_without_starting_another_legacy_model_loop(claude, monkeypatch):
    script, _seen = claude
    env = Env()

    async def broken(items, user_id=None):
        raise RuntimeError("model unavailable")
    monkeypatch.setattr(chat_agent, "_ask", broken)
    monkeypatch.setattr("app.modules.agent.research._default_llm", lambda _uid: None)
    assert say(env, "hello")["kind"] == "unavailable"
    assert env.meter.balances[OWNER] == 100      # nothing charged for a reply that wasn't written


# ── The provider layer: Claude first, OpenAI as the backup (the owner, 11 Nov) ──

def test_openai_answers_when_claude_cannot(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "claude_api_key", "k1", raising=False)
    monkeypatch.setattr(s, "openai_api_key", "k2", raising=False)
    tried = []

    async def claude_down(*a):
        tried.append("claude")
        raise RuntimeError("overloaded")

    async def openai_up(*a):
        tried.append("openai")
        return Reply(text="Hello from the backup.", provider="openai")
    monkeypatch.setattr(tool_chat, "_claude", claude_down)
    monkeypatch.setattr(tool_chat, "_openai", openai_up)
    got = run(tool_chat.chat(system="s", items=[{"role": "user", "text": "hi"}], tools=[]))
    assert tried == ["claude", "openai"] and got.text == "Hello from the backup."
    monkeypatch.setattr(s, "openai_api_key", None, raising=False)
    with pytest.raises(RuntimeError):
        run(tool_chat.chat(system="s", items=[{"role": "user", "text": "hi"}], tools=[]))
    monkeypatch.setattr(s, "claude_api_key", None, raising=False)
    assert tool_chat.providers() == [] and not chat_agent.available()


def test_one_conversation_reads_the_same_to_either_provider():
    items = [{"role": "user", "text": "invoice Tosin 300"},
             {"role": "note", "text": "CONTEXT: Apex"},
             {"role": "assistant", "text": "", "calls": [Call(id="call_1", name="create_invoice", input={"customer_name": "Tosin"})], "raw": None},
             {"role": "tool", "results": [{"id": "call_1", "name": "create_invoice", "content": '{"created": false}', "is_error": False}]}]
    claude = tool_chat.claude_messages(items)
    assert [m["role"] for m in claude] == ["user", "system", "assistant", "user"]
    assert claude[2]["content"][0] == {"type": "tool_use", "id": "call_1", "name": "create_invoice", "input": {"customer_name": "Tosin"}}
    assert claude[3]["content"][0]["tool_use_id"] == "call_1"
    openai = tool_chat.openai_input("SYSTEM", items)
    assert openai[0] == {"role": "system", "content": "SYSTEM"}
    assert openai[3] == {"type": "function_call", "call_id": "call_1", "name": "create_invoice", "arguments": '{"customer_name": "Tosin"}'}
    assert openai[4] == {"type": "function_call_output", "call_id": "call_1", "output": '{"created": false}'}
    tools = tool_chat.openai_tools(chat_agent.TOOLS)
    assert {t["name"] for t in tools} >= {"create_invoice", "work_on_funding"} and all(t["type"] == "function" for t in tools)
    assert next(t for t in tools if t["name"] == "create_invoice")["strict"] is True


def test_slow_provider_is_cancelled_and_backup_answers_inside_the_same_turn(monkeypatch):
    import asyncio
    monkeypatch.setattr(tool_chat, "PROVIDER_SECONDS", 0.01)
    monkeypatch.setattr(tool_chat, "providers", lambda: ["claude", "openai"])
    cancelled = []
    async def slow(*args):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.append(True)
    async def backup(*args): return Reply(text="The backup answered.", provider="openai")
    monkeypatch.setattr(tool_chat, "_claude", slow)
    monkeypatch.setattr(tool_chat, "_openai", backup)
    result = run(tool_chat.chat(system="s", items=[], tools=[]))
    assert cancelled == [True] and result.text == "The backup answered."


def test_a_reply_brings_its_quick_actions_as_buttons(claude):
    script, _seen = claude
    env = Env()
    script.append(text("It's a **new registration rather than a renewal**. Next step: register it.\n<quick_actions>\n- Register piclehdest.org for me\n"
                       "Show me the registration price\nIs it still linked to my hosting plan?\nOne too many\n</quick_actions>"))
    out = say(env, "can I renew piclehdest.org?")
    assert out["message"] == "It's a **new registration rather than a renewal**. Next step: register it." and out["quick"] is True
    assert [a["prompt"] for a in out["actions"]] == ["Register piclehdest.org for me", "Show me the registration price", "Is it still linked to my hosting plan?"]
    assert "quick_actions" not in str(env.businesses["A"]["data"].get("agent_thread"))      # the thread keeps the words, not the buttons


def test_a_task_that_needs_details_is_asked_by_the_agent_in_its_own_words(claude, monkeypatch):
    # The owner, 12 Nov: "Hello" answered with the business plan's form, "Who will read it?"
    script, seen = claude
    env = Env()

    async def plan(orch, user, business_id, args):
        return {"final": {"kind": "needs_input", "message": "Happy to draft your business plan. One quick question so it fits.",
                          "fields": [{"key": "purpose", "label": "Who will read it?", "required": True,
                                      "options": [{"value": "investors", "label": "Investors, to raise funding"}, {"value": "bank", "label": "A bank or lender, for a loan"}]}]}}
    monkeypatch.setattr(conductor, "_business_plan", plan)
    script += [tool("write_business_plan", {"start": False}), text("Happy to. Who's it for: **investors** or a **bank**? Next step: tell me who'll read it.")]
    out = say(env, "I need a business plan")
    assert out["kind"] == "answer" and out["message"].startswith("Happy to. Who's it for")      # the Agent's words, not the form
    asked = seen[-1][-1]["results"][0]["content"]
    assert "Who will read it?" in asked and "Investors, to raise funding" in asked


@pytest.mark.parametrize("kind", ["funding", "launch"])
@pytest.mark.parametrize("score", [0, 6])
def test_readiness_tool_uses_canonical_partial_score_and_saved_answers(monkeypatch, kind, score):
    from app.modules.agent import router
    async def subjects(*args):
        return [{"title": "Current case", "data": {"purpose": "Hiring", "stage": "pre_revenue", "traction": {"summary": "No traction yet"}},
                 "summary": {"score": score, "score_partial": True, "unfinished_areas": ["Funding goal", "Traction"]}}]
    monkeypatch.setattr(router, "_subjects_with_summary", subjects)
    result = run(chat_agent.readiness_status(Env().orch, USER, "A", kind))[kind][0]
    assert result["score"] == score and result["score_partial"] is True
    assert result["recorded_answers"]["purpose"] == "Hiring"
    assert result["recorded_answers"]["traction"]["summary"] == "No traction yet"


def test_readiness_status_distinguishes_saved_results_from_interrupted_work(monkeypatch):
    from datetime import datetime, timezone
    from app.modules.agent import router, research
    env=Env();data=env.businesses["A"]["data"]
    record={"id":"r","case_id":"case","goal":"need_funding","status":"researching","created_at":datetime.now(timezone.utc).isoformat(),"charged":0,"items":[]}
    research._runs(data)["r"]=record
    async def subjects(*args):
        return [{"id":"case","data":{"agent_drafts":{"purpose":{"value":"Hiring"}}},"summary":{"score":6,"score_partial":True}}]
    monkeypatch.setattr(router,"_subjects_with_summary",subjects)
    status=run(chat_agent.readiness_status(env.orch,USER,"A","funding"))["funding"][0]
    assert status["research_status"]=="interrupted" and status["research_credits_charged"]==0
    record.update(status="review",charged=60)
    status=run(chat_agent.readiness_status(env.orch,USER,"A","funding"))["funding"][0]
    assert status["research_status"]=="completed" and status["research_credits_charged"]==60
    assert status["draft_values_ready"]==["purpose"]


def test_funding_option_answers_keep_clickable_sources_without_a_model_turn(claude, monkeypatch):
    from app.modules.agent import readiness_chat
    script, seen = claude
    env = Env()
    option = {"title":"Example grant", "route":"grant", "url":"https://provider.example/grants"}
    async def saved(*args, **kwargs):
        return {"kind":"answer", "message":"Your saved options", "cards":[{"type":"options","options":[option]}]}
    monkeypatch.setattr(readiness_chat,"saved_funding_options_reply",saved)
    out = say(env, "what funding options do I have?")
    assert out["cards"][0]["options"][0]["url"] == option["url"]
    assert not seen and not env.meter.charges


@pytest.mark.parametrize("card_type",["choose","progress"])
def test_search_confirmation_and_progress_do_not_have_an_extra_chat_charge(claude,monkeypatch,card_type):
    from datetime import datetime, timezone
    from app.modules.agent import converse
    script,_=claude
    env=Env()
    async def funding_turn(**kwargs):
        return await converse._said(env.orch,USER,"A",kwargs["text"],"Searching" if card_type=="progress" else "Search price",[],datetime.now(timezone.utc),cards=[{"type":card_type,"case_id":"case"}])
    monkeypatch.setattr(converse,"turn",funding_turn)
    script.append(tool("work_on_funding",{"request":"Search for funding options"}))
    out=say(env,"Search for funding options")
    assert out["credit_free"] is True
    assert not env.meter.charges


@pytest.mark.parametrize("name",["readiness_status","read_business_records","list_chat_documents","read_catalogue"])
def test_failed_tools_across_modules_do_not_charge_for_an_error_reply(claude,monkeypatch,name):
    script,_=claude
    env=Env()
    async def failed(*args,**kwargs): return {"error":"Lookup failed"}
    monkeypatch.setattr(chat_agent,"_use",failed)
    script += [tool(name,{}),text("I could not load that record.")]
    out=say(env,"Check those records again")
    assert out["credit_free"] is True and "no reply credits" in out["message"]
    assert not env.meter.charges
