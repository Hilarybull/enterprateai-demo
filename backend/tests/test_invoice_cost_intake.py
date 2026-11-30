from types import SimpleNamespace

from app.modules.agent import chat_agent
from app.modules.agent.sales_costs import cost_fields
from test_agent import Env, OWNER, run


def test_unknown_cost_is_asked_for_and_zero_is_an_explicit_answer():
    items = [{"name":"Lunch meal","quantity":40,"unit_price":2500}]
    fields = cost_fields(items,{})
    assert {field['key'] for field in fields} == {'unit_cost_0','vendor_0'}
    assert cost_fields(items,{}, {'unit_cost_0':0}) == []
    assert items[0]['supplier_link'] == 'none'


def test_saved_vendor_is_reused_and_unknown_vendor_is_not_accepted():
    data={'catalogue':{'vendors':[{'id':'supplier','name':'Kitchen','payment_terms':'Net 14'}]}}
    items=[{'name':'Meal','unit_cost':1500,'vendor_id':'supplier'}]
    assert cost_fields(items,data) == []
    assert cost_fields([{**items[0],'vendor_id':'someone-else'}],data)[0]['key'] == 'vendor_0'


def test_chat_costs_are_separate_from_selling_prices():
    env=Env()
    args={'customer_name':'Campus Hall','items':[{'name':'Lunch meal','quantity':40,'unit_price':2500}]}
    _,missing=chat_agent._answers(env.businesses['A']['data'],args,quote=False)
    assert any('Cost of sales' in label for label in missing)
    args['items'][0].update(unit_cost=1500,supplier_link='none')
    answers,missing=chat_agent._answers(env.businesses['A']['data'],args,quote=False)
    assert not missing
    assert answers['items'][0]['unit_price'] == 2500
    assert answers['items'][0]['unit_cost'] == 1500


def test_invoice_supplier_cost_creates_one_unpaid_bill_without_sending():
    env=Env()
    env.businesses['A']['data']['catalogue']['vendors']=[{'id':'v1','name':'Kitchen','payment_terms':'Net 14'}]
    r=env.submit(capability='new_invoice',channel='ui_action')['run']
    answers={'customer_id':'c1','items':[{'name':'Lunch meal','quantity':40,'unit_price':2500,'unit_cost':1500,'vendor_id':'v1'}],'vat_rate':20}
    r=run(env.orch.provide_input(r['id'],OWNER,answers))
    assert r['status'] == 'awaiting_approval', r
    invoice=env.fin['invoices'][-1]
    assert invoice['total_amount'] == 120000
    assert invoice['cost_of_sales'] == 60000
    assert len(env.fin['expenses']) == 1
    bill=env.fin['expenses'][0]
    assert bill['source_invoice_id'] == invoice['id'] and bill['amount'] == 60000
    assert bill['status'] == 'pending'
    assert not env.comms.sent


def test_approval_without_customer_email_returns_actual_waiting_workflow():
    env=Env()
    r=env.submit(capability='new_invoice',channel='ui_action')['run']
    r=run(env.orch.provide_input(r['id'],OWNER,{'customer_id':'new','customer_name':'Campus Hall','email_later':True,
        'items':[{'name':'Meal','quantity':40,'unit_price':2500,'unit_cost':0}],'vat_rate':20}))
    approval=env.pending(r)[0]
    result=run(chat_agent._use(env.orch,{'id':OWNER,'email':OWNER},'A',env.businesses['A']['data'],
        SimpleNamespace(), 'decide_pending_item',{'item_id':approval['id'],'decision':'approve_and_send'}))
    assert result.get('completed') is False, result
    assert result['final']['kind'] == 'workflow'
    assert result['final']['run']['pending_question']
    assert not env.comms.sent
    assert env.fin['invoices'][-1]['status'] == 'draft'


def test_quotation_for_unpriced_catalogue_item_uses_supplied_price_and_asks_only_missing_vat():
    env=Env()
    env.businesses['A']['data']['catalogue']['products']=[{'id':'food','name':'Food','base_price':0}]
    env.businesses['A']['data']['catalogue']['customers'][0].update(name='Campus Hall Association',email='')
    env.store.policies['A']['default_vat_rate']=None
    args={'customer_name':'Campus Hall Association','customer_email':'buyer@example.test',
          'items':[{'name':'Food','quantity':50,'unit_price':2500}], 'vat_rate':'','notes':'','price_agreed':True}
    result=run(chat_agent._use(env.orch,{'id':OWNER,'email':OWNER},'A',env.businesses['A']['data'],SimpleNamespace(), 'create_quote',args))
    assert 'error' not in result, result
    task=result['final']['run']
    assert task['pending_question']
    assert [field['key'] for field in task['pending_question']['fields'] if field.get('required')] == ['vat_rate']
    done=run(env.orch.provide_input(task['id'],OWNER,{'vat_rate':0}))
    assert done['status'] == 'awaiting_approval',done
    quote=env.fin['quotes'][-1]
    assert quote['customer_email'] == 'buyer@example.test'
    assert quote['total_amount'] == 125000
    assert quote['line_items'][0]['description'] == 'Food'
    assert not env.comms.sent
