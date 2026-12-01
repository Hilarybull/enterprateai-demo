from types import SimpleNamespace
from app.modules.agent import conductor
from test_agent import Env, run

def test_short_followups_keep_selected_idea_instead_of_replacing_it_with_company_records():
    env=Env()
    data=env.businesses['A']['data']
    data['workspace_profile'].update(description='Management consulting',target_customer='Corporate finance teams')
    run(conductor._save_idea(env.orch,'A',{'description':'Mobile bicycle repairs','customer':'Commuters in Leeds'}))
    run(conductor._save_idea(env.orch,'A',{'price':30,'cost':10}))
    run(conductor._save_idea(env.orch,'A',{'monthly_sales':80}))
    saved=data['quick_check_answers']['test_idea']['answers']
    assert saved['description']=='Mobile bicycle repairs'
    assert saved['customer']=='Commuters in Leeds'
    assert saved['price']==30 and saved['cost']==10 and saved['monthly_sales']==80
    context=conductor._context(data)['idea']
    assert context['description']=='Mobile bicycle repairs'
    assert context['customer']=='Commuters in Leeds'


def test_saved_idea_numbers_are_numeric_even_when_model_adds_units():
    env=Env();data=env.businesses['A']['data']
    run(conductor._save_idea(env.orch,'A',{'description':'Mobile bicycle repairs','customer':'Commuters'}))
    run(conductor._save_idea(env.orch,'A',{'price':'£45 per repair','cost':'£12 direct cost','monthly_sales':'40 jobs per month'}))
    saved=data['quick_check_answers']['test_idea']['answers']
    assert (saved['price'],saved['cost'],saved['monthly_sales'])==(45,12,40)
    assert data['quick_check_answers']['test_idea']['result']['classification']!='Insufficient evidence'

def test_new_idea_does_not_inherit_the_previous_ideas_prices_or_customers():
    env=Env(); data=env.businesses['A']['data']
    run(conductor._save_idea(env.orch,'A',{'description':'Mobile bicycle repairs','customer':'Commuters','price':30,'cost':10}))
    run(conductor._save_idea(env.orch,'A',{'description':'Catering for school events','new_idea':True}))
    saved=data['quick_check_answers']['test_idea']['answers']
    assert saved['description']=='Catering for school events'
    assert 'price' not in saved and 'cost' not in saved and 'customer' not in saved


def test_same_idea_wording_change_keeps_its_figures_and_supports_a_complete_free_check():
    env=Env();data=env.businesses['A']['data']
    run(conductor._save_idea(env.orch,'A',{'description':'Mobile bicycle repairs','customer':'Commuters','price':45,'cost':12,'monthly_sales':40}))
    result=run(conductor._save_idea(env.orch,'A',{'description':'Mobile bike repair service','new_idea':False,'fixed_costs':200,'capacity':60,'demand':'enquiries'}))
    saved=data['quick_check_answers']['test_idea']['answers']
    assert saved['price']==45 and saved['cost']==12 and saved['monthly_sales']==40
    assert isinstance(result['score'],(int,float))


def test_separate_idea_does_not_overwrite_company_shared_answers():
    env=Env();data=env.businesses['A']['data']
    data['workspace_profile']['description']='Management consulting'
    data['shared_answers']={'customer':{'value':'Business owners','goal':'more_customers','offering':'Management consulting'}}
    run(conductor._save_idea(env.orch,'A',{'description':'Mobile bicycle repairs','customer':'Commuters','where':'Leeds'}))
    assert data['shared_answers']['customer']['value']=='Business owners'
    assert 'where' not in data['shared_answers']
    assert data['quick_check_answers']['test_idea']['answers']['customer']=='Commuters'

def test_validation_handover_receives_selected_idea_after_several_followups(monkeypatch):
    from app.modules.agent import router
    env=Env(); data=env.businesses['A']['data']
    data['workspace_profile'].update(description='Consultancy',target_customer='Corporations')
    run(conductor._save_idea(env.orch,'A',{'description':'Mobile bicycle repairs','customer':'Commuters in Leeds'}))
    run(conductor._save_idea(env.orch,'A',{'price':30}))
    received=[]
    async def validate(user,body,known):
        received.append(known['quick_check_answers']['test_idea']['answers'].copy())
        return {'kind':'answer','message':'Validation prepared for mobile bicycle repairs.'}
    monkeypatch.setattr(router,'_validate_idea',validate)
    result=run(conductor._idea_validation({'id':'owner'},'A',{'start':True},None,data))
    assert received[0]['description']=='Mobile bicycle repairs'
    assert received[0]['price']==30
    assert 'bicycle repairs' in result['final']['message']


def test_research_uses_selected_idea_without_filling_gaps_from_another_business(monkeypatch):
    from unittest.mock import AsyncMock
    from app.modules.agent import chat_agent, goal_router
    env=Env(); data=env.businesses['A']['data']
    data['workspace_profile'].update(description='Consultancy',target_customer='Corporations')
    run(conductor._save_idea(env.orch,'A',{'description':'Mobile bicycle repairs','price':30}))
    quote=AsyncMock(return_value={'allowed':True,'max':25})
    monkeypatch.setattr(goal_router,'quick_check_premium_quote',quote)
    run(chat_agent._use(env.orch,{'id':'owner'},'A',data,SimpleNamespace(),'research_business',{'goal':'test_idea','confirmed':False}))
    answers=quote.call_args.args[2].answers
    assert answers['description']=='Mobile bicycle repairs'
    assert answers['price']==30
    assert not answers.get('customer')


def test_premium_validation_context_does_not_replace_unknown_idea_customer(monkeypatch):
    from unittest.mock import AsyncMock
    from app.modules.agent import goal_router
    env=Env(); data=env.businesses['A']['data']
    data['workspace_profile'].update(description='Consultancy',target_customer='Corporations')
    monkeypatch.setattr(goal_router,'_business_for',AsyncMock(return_value=data))
    monkeypatch.setattr(goal_router,'_case_figures',AsyncMock(return_value={}))
    _,answers,_=run(goal_router._premium_context({'id':'owner'},'A','test_idea',{'description':'Mobile bicycle repairs','price':30}))
    assert answers['description']=='Mobile bicycle repairs'
    assert not answers.get('customer')


def test_separate_idea_shared_answers_do_not_populate_funding_or_launch():
    from datetime import date
    from app.modules.readiness.service import ReadinessService
    from app.modules.readiness import rules
    data={'workspace_profile':{'description':'Management consulting'},
          'shared_answers':{'customer':{'value':'Commuters who cycle','goal':'test_idea','offering':'Mobile bicycle repairs, separate from consulting'},
                            'where':{'value':'Leeds','goal':'test_idea','offering':'Mobile bicycle repairs, separate from consulting'}},
          'quick_check_answers':{'test_idea':{'answers':{'description':'Mobile bicycle repairs','where':'Leeds'}}}}
    for subject in (rules.FUNDING,rules.LAUNCH):
        values,_=ReadinessService.already_said(subject,data,date(2026,12,1))
        assert 'Commuters who cycle' not in str(values)
        assert 'Leeds' not in str(values)
