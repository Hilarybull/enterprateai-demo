from types import SimpleNamespace
from unittest.mock import AsyncMock
from app.modules.agent import chat_agent, goal_router
from test_agent import Env, OWNER, run


def test_invoice_tool_drafts_without_asking_again_for_deferred_email():
    env=Env()
    result=run(chat_agent._document(env.orch,{'id':OWNER,'email':OWNER},'A',env.businesses['A']['data'],{
        'customer_name':'New Loken Ltd','customer_email':'','items':[{'name':'House Agency','quantity':1,'unit_price':300,'unit_cost':0}],
        'vat_rate':'0','price_agreed':True},quote=False))
    task=result['final']['run']
    assert task['status']=='awaiting_approval',task.get('pending_question')
    assert not env.comms.sent

def test_catalogue_id_and_supplied_price_remain_separate_from_customer():
    env=Env()
    answers,missing=chat_agent._answers(env.businesses['A']['data'],{'customer_name':'Campus Hall Association','items':[{'product_id':'p1','name':'','quantity':40,'unit_price':2500,'unit_cost':0}]},quote=False)
    assert not missing
    assert answers['customer_name']=='Campus Hall Association'
    assert answers['items'][0]['name']=='Strategy Workshop'
    assert answers['items'][0]['unit_price']==2500

def test_ok_after_quoted_research_executes_once(monkeypatch):
    env=Env(); user={'id':OWNER,'email':OWNER}; body=SimpleNamespace(business_id='A',history=[],text='research prices')
    monkeypatch.setattr(goal_router,'quick_check_premium_quote',AsyncMock(return_value={'allowed':True,'max':20}))
    execute=AsyncMock(return_value={'started':True,'research':{'status':'review','items':[{'label':'Price comparison','text':'Published price is 25','sources':[{'title':'Supplier','url':'https://example.test/prices'}]}]}})
    monkeypatch.setattr(goal_router,'quick_check_premium',execute)
    quote=run(chat_agent._use(env.orch,user,'A',env.businesses['A']['data'],body,'research_business',{'goal':'price_offer','confirmed':False}))
    assert execute.await_count==0
    body.text='OK'; body.history=[{'role':'assistant','content':quote['final']['message']}]
    result=run(chat_agent.turn(env.orch,user,body,env.businesses['A']['data']))
    assert execute.await_count==1
    assert 'Research finished' in result['message'] and '25' in result['message']
    assert 'https://example.test/prices' in result['message']
    assert not env.businesses['A']['data']['agent_research_quotes']

def test_marketplace_listing_reads_workspace_status(monkeypatch):
    from app.modules.marketplace import service
    env=Env(); lookup=AsyncMock(return_value={'workspace_id':'A','is_published':True})
    monkeypatch.setattr(service,'get_listing_status',lookup)
    result=run(chat_agent._use(env.orch,{'id':OWNER},'A',{},SimpleNamespace(),'marketplace_listings',{'mode':'my_listing','search':''}))
    assert result['is_published'] is True
    lookup.assert_awaited_once_with(user_id=OWNER,workspace_id='A')
