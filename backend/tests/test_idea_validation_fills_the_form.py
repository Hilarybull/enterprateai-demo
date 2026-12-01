"""Idea validation asked for in the Agent chat fills the Idea Validation form with what the owner said: the wizard's own
steps, saved with the workspace, for the page to fill the fields still empty."""
from test_agent import Env


def test_the_agents_idea_validation_fills_the_wizard_form_from_what_was_said():
    env = Env()
    said = {"description": "Weekend cookery classes for children", "customer": "Parents of 8 to 12 year olds",
            "problem": "Parents want screen free weekends for their children"}
    res = env.submit(text="validate my idea", capability="idea_validation", params={"answers": said})
    form = env.businesses["A"]["data"]["agent_validation_form"]
    assert form["run_id"] == res["run"]["id"]
    assert form["form"]["step1"]["idea_description"] == said["description"]
    assert form["form"]["step2"] == {"problem_description": said["problem"], "who_affected": said["customer"], "proposed_solution": said["description"]}
    assert form["form"]["step3"]["primary_segment"] == said["customer"]
    assert "steps_completed" not in form["form"]
    links = (res["run"]["state"]["outcome"] or {}).get("links") or []
    assert links[1]["label"] == "the Idea Validation form" and links[1]["to"].startswith("/validation?history_id=agent-")


def test_separate_idea_keeps_its_supplied_economics_in_the_validation_form():
    env=Env()
    said={'description':'Mobile bicycle repairs','customer':'Commuters','problem':'Repairs disrupt commuting','price':45,'cost':12,'monthly_sales':40}
    res=env.submit(text='Validate a new idea: mobile bicycle repairs',capability='idea_validation',params={'idea_for':'new','idea':said['description'],'answers':said})
    form=env.businesses['A']['data']['agent_validation_form']['form']
    assert form['step7']['proposed_price']=='45'
    assert 'Still needed: price per sale' not in res['run'].get('summary','')


def test_chat_validation_maps_saved_idea_location_before_starting(monkeypatch):
    from types import SimpleNamespace
    from app.modules.agent import router
    from test_agent import OWNER,run
    env=Env();received=[]
    original=env.orch.submit
    async def submit(req,**kwargs):
        received.append(req.params['answers'])
        return await original(req,**kwargs)
    monkeypatch.setattr(env.orch,'submit',submit)
    monkeypatch.setattr(router,'get_orchestrator',lambda:env.orch)
    known={'quick_check_answers':{'test_idea':{'answers':{'description':'Mobile bicycle repairs','customer':'Commuters','problem':'Delayed repairs','where':'Leeds','price':45,'cost':12,'monthly_sales':40}}}}
    run(router._validate_idea({'id':OWNER,'email':OWNER},SimpleNamespace(business_id='A',text='Start the idea validation',locale=None),known))
    assert received[0]['location']=='Leeds'
    form=env.businesses['A']['data']['agent_validation_form']['form']
    assert form['step1']['operating_country']=='Leeds'
