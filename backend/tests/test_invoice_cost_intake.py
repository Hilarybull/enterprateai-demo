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



def test_invoice_price_and_quantity_edits_keep_its_costs_and_supplier_bill():
    env=Env()
    env.businesses['A']['data']['catalogue']['vendors']=[{'id':'v1','name':'Kitchen','payment_terms':'Net 14'}]
    task=env.submit(capability='new_invoice',channel='ui_action')['run']
    task=run(env.orch.provide_input(task['id'],OWNER,{'customer_id':'c1','items':[{'name':'Meal','quantity':2,'unit_price':300,'unit_cost':100,'vendor_id':'v1'}],'vat_rate':0}))
    before=env.fin['invoices'][-1]
    line_id=before['line_items'][0]['id'];bill_id=env.fin['expenses'][0]['id']
    old_approval=env.pending(task)[0]['id']
    changed=run(env.orch.edit_draft(task['id'],OWNER,{'items':[{'name':'Meal','quantity':3,'unit_price':350}]}))
    invoice=env.fin['invoices'][-1];line=invoice['line_items'][0]
    assert changed['status']=='awaiting_approval'
    assert float(line['cost_of_sales'])==100 and line['vendor_id']=='v1'
    assert line['id']==line_id and invoice['cost_of_sales']==300
    assert len(env.fin['expenses'])==1 and env.fin['expenses'][0]['id']==bill_id
    assert env.fin['expenses'][0]['amount']==300
    assert env.pending(changed)[0]['id']!=old_approval
    assert not env.comms.sent


def test_invoice_edit_keeps_deferred_supplier_and_can_change_its_cost_explicitly():
    env=Env();task=env.submit(capability='new_invoice',channel='ui_action')['run']
    task=run(env.orch.provide_input(task['id'],OWNER,{'customer_id':'c1','items':[{'name':'House Agency','quantity':1,'unit_price':300,'unit_cost':100,'supplier_link':'later'}],'vat_rate':0}))
    task=run(env.orch.edit_draft(task['id'],OWNER,{'items':[{'name':'House Agency','quantity':1,'unit_price':350}]}))
    line=env.fin['invoices'][-1]['line_items'][0]
    assert float(line['cost_of_sales'])==100 and line['supplier_link']=='later'
    run(env.orch.edit_draft(task['id'],OWNER,{'items':[{'name':'House Agency','quantity':1,'unit_price':350,'unit_cost':120}]}))
    assert env.fin['invoices'][-1]['cost_of_sales']==120


def test_quotation_price_edit_keeps_the_delivery_cost_saved_on_its_line():
    from test_agent import ENQUIRY
    env=Env()
    task=env.submit(capability='enquiry_to_quote',params=dict(ENQUIRY))['run']
    assert task['status']=='awaiting_approval'
    quote=env.fin['quotes'][0];cost=float(quote['line_items'][0]['cost_of_sales'])
    run(env.orch.edit_draft(task['id'],OWNER,{'items':[{'name':'Strategy Workshop','quantity':3,'unit_price':1600}]}))
    assert float(env.fin['quotes'][0]['line_items'][0]['cost_of_sales'])==cost
    assert env.fin['quotes'][0]['cost_of_sales']==3*cost



def test_quotation_without_email_is_drafted_and_cannot_be_emailed_until_address_is_added():
    env=Env()
    args={'customer_name':'QA Cedar Ltd','customer_email':'','items':[{'name':'Lunch meals','quantity':50,'unit_price':25}],'vat_rate':0}
    result=run(chat_agent._use(env.orch,{'id':OWNER,'email':OWNER},'A',env.businesses['A']['data'],SimpleNamespace(),'create_quote',args))
    assert 'final' in result,result
    task=result['final']['run']
    assert task['status']=='awaiting_approval',task
    assert env.fin['quotes'][-1]['total_amount']==1250
    assert not env.comms.sent
    approval=env.pending(task)[0]
    sent=run(chat_agent._use(env.orch,{'id':OWNER,'email':OWNER},'A',env.businesses['A']['data'],SimpleNamespace(),'decide_pending_item',{'item_id':approval['id'],'decision':'approve_and_send'}))
    assert sent.get('completed') is False
    assert sent['final']['run']['pending_question']
    assert not env.comms.sent


def test_team_chat_invoice_journey_new_customer_email_later_cost_and_supplier_later():
    """QA 19 Dec ("Invoice is not working"): Melisa, email later, 3 x Biscuits at 2000, cost 200, supplier later."""
    env=Env()
    task=env.submit(capability='new_invoice',channel='ui_action')['run']
    assert [f['key'] for f in task['pending_question']['fields']][:4] == ['customer_id','customer_name','customer_email','items']
    task=run(env.orch.provide_input(task['id'],OWNER,{'customer_id':'new','customer_name':'Melisa',
        'items':[{'product_id':None,'name':'Biscuits','quantity':3,'unit_price':2000}]}))
    asked={f['key']:f for f in task['pending_question']['fields']}
    assert set(asked) == {'unit_cost_0','vendor_0'}
    assert 'later' in [o['value'] for o in asked['vendor_0']['options']]
    task=run(env.orch.provide_input(task['id'],OWNER,{'unit_cost_0':'200','vendor_0':'later'}))
    assert task['status'] == 'awaiting_approval', task
    invoice=env.fin['invoices'][-1]
    assert invoice['customer_name'] == 'Melisa' and invoice['status'] == 'draft'
    assert invoice['total_amount'] == 7200 and invoice['cost_of_sales'] == 600
    assert invoice['line_items'][0]['supplier_link'] == 'later'
    assert not env.fin['expenses'] and not env.comms.sent
