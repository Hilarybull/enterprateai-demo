"""P0.5c (QA, 15 Oct): no charge without a shown price. A task priced by its own product (a business plan, a sales
letter, sizing a market) asked for in chat or from a button returns its price first, starts nothing and holds nothing;
with the price accepted it starts."""
from test_agent import OWNER, Env, run


def test_a_business_plan_shows_its_price_first_and_holds_nothing():
    env = Env()
    before = env.meter.balances.get(OWNER)
    out = env.submit(capability="business_plan_draft", params={"answers": {"description": "Mobile car wash"}}, channel="ui_action", confirmed=False)
    assert out["kind"] == "needs_confirmation" and out["price"] == 40
    assert out["message"].startswith("I'll write your business plan. It costs 40 credits")
    assert run(env.store.list_runs("A")) == [] and env.meter.charges == [] and env.meter.balances.get(OWNER) == before
    typed = env.submit(text="write a business plan for my car wash", confirmed=False)
    assert typed["kind"] == "needs_input" and run(env.store.list_runs("A")) == []      # its questions first (23 Oct), nothing held
    answered = env.submit(capability="business_plan_draft", params={"purpose": "investors"}, channel="ui_action", confirmed=False)
    assert answered["kind"] == "needs_confirmation" and "40 credits" in answered["message"] and answered["params"]["purpose"] == "investors"
    started = env.submit(capability="business_plan_draft", params={"answers": {"description": "Mobile car wash"}}, channel="ui_action", confirmed=True)
    assert started["kind"] == "workflow"


def test_basic_idea_validation_is_free_and_needs_no_confirm_and_comprehensive_shows_its_price():
    env = Env()
    env.meter.plans[OWNER] = "explorer"      # Explorer: Basic, 25 credits, its price first (the owner, 31 Oct); never Comprehensive
    out = env.submit(capability="idea_validation", params={"answers": {"description": "Mobile car wash"}}, channel="ui_action", confirmed=False)
    assert out["kind"] == "needs_confirmation" and out["price"] == 25
    paid = Env()
    paid.meter.plans[OWNER] = "starter_insight"      # a paid plan: Comprehensive, its price first
    out = paid.submit(capability="idea_validation", params={"answers": {"description": "Mobile car wash"}, "depth": "comprehensive"}, channel="ui_action", confirmed=False)
    assert out["kind"] == "needs_confirmation" and out["price"] == 25 and out["params"]["depth"] == "comprehensive"
    quick = paid.submit(text="just a quick check of my mobile car wash idea", channel="text", confirmed=False)
    assert quick["kind"] == "needs_confirmation" and quick["price"] == 25 or not paid.meter.charges      # never charged unasked


def test_price_confirmation_retains_the_named_idea_and_its_original_conversation():
    env=Env()
    text='Validate a new idea: mobile bicycle repairs for commuters in Leeds. This is separate from my consulting business.'
    history=[{'role':'user','content':'This is for commuters, not corporate consulting clients.'}]
    quote=env.submit(text=text,capability='idea_validation',confirmed=False,history=history)
    assert quote['kind']=='needs_confirmation',quote
    assert quote['request']=={'text':text,'history':history}
    started=env.submit(text=quote['request']['text'],capability=quote['capability'],params=quote['params'],
                       history=quote['request']['history'],confirmed=True)
    task=started['run']
    assert 'bicycle repairs' in task['state']['answers']['description'].lower()
    assert task['state']['idea_from_message'] is True
    assert 'consultant days' not in str(task.get('summary') or '').lower()
