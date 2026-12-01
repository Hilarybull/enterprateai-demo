from app.modules.agent import extraction
from test_goal_onboarding import world, OWNER
import pytest


def test_explicit_email_deferral_skips_optional_question_but_never_required_email():
    from app.modules.agent.orchestrator import extraction_defaults
    read=extraction.check('new_invoice',{'fields':{'email_later':{'value':True,'confidence':.99,'span':"add their email later"}}},"I'll add their email later",{},__import__('datetime').date.today())
    optional=extraction_defaults([{'key':'customer_email','type':'email','required':False}],read,{})[0]
    required=extraction_defaults([{'key':'customer_email','type':'email','required':True}],read,{})[0]
    assert optional['deferred'] is True
    assert not required.get('deferred')

@pytest.mark.parametrize('text,price,span', [('House Agency',None,None),('House Agency should be four hundred instead',400,'four hundred')])
def test_ai_read_returns_line_items_instead_of_dropping_them(world,monkeypatch,text,price,span):
    env,store,client,who=world; who['user']=OWNER
    task=env.submit(capability='new_invoice',channel='ui_action')['run']
    async def read_fields(**kwargs):
        assert 'Already supplied items' in kwargs['prompt']
        return {'fields':{'items':{'value':[{'name':'House Agency','quantity':1,'unit_price':price,'unit_price_span':span,'span':'House Agency'}],'confidence':.98,'span':'House Agency'}}}
    monkeypatch.setattr(env.orch.rt.classifier,'read_fields',read_fields,raising=False)
    monkeypatch.setattr(env.orch.rt.classifier,'available',True,raising=False)
    result=client.post(f"/workflow-runs/{task['id']}/read",json={'text':text,'field':'items','answers':{'items':[{'name':'','quantity':1,'unit_price':300}]}})
    assert result.status_code==200,result.text
    payload=result.json()
    assert payload['by']=='model'
    assert payload['values']['items'][0]['name']=='House Agency'
    assert bool(payload['values']['items'][0].get('price_stated'))==bool(span)
    assert not any(item.get('name')=='loken ltd' for item in payload['values']['items'])

def test_ai_read_failure_is_reported_instead_of_returning_guessed_values(world,monkeypatch):
    env,store,client,who=world;who['user']=OWNER
    task=env.submit(capability='new_invoice',channel='ui_action')['run']
    async def unavailable(**kwargs):
        raise RuntimeError('provider unavailable')
    monkeypatch.setattr(env.orch.rt.classifier,'read_fields',unavailable,raising=False)
    monkeypatch.setattr(env.orch.rt.classifier,'available',True,raising=False)
    result=client.post(f"/workflow-runs/{task['id']}/read",json={'text':'House Agency','field':'items'})
    assert result.status_code==200
    assert result.json()=={'values':{},'by':'unavailable'}
