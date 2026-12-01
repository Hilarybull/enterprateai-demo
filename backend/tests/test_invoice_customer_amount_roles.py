from datetime import date
import pytest
from app.modules.agent import said
from test_agent import Env, OWNER, run

@pytest.mark.parametrize('text',[
    'craete sn invoice for loken ltd for 300',
    'create an invoice for Loken Ltd for 300',
    'please raise an invoice to Loken Ltd for 300',
])
def test_customer_and_amount_without_sale_description(text):
    read=said.read(text,date(2026,12,1))
    assert read['party'].lower()=='loken ltd',read
    assert read['amount']==300
    assert read['items']==[{'name':'','quantity':1,'unit_price':300}]
    assert not read.get('work')

def test_invoice_continues_after_cost_and_supplier_later_to_real_preview():
    env=Env()
    task=env.submit(text='craete sn invoice for loken ltd for 300')['run']
    fields={f['key']:f for f in task['pending_question']['fields']}
    assert fields['customer_name']['default'].lower()=='loken ltd'
    assert fields['items']['suggested'][0]['unit_price']==300
    assert fields['items']['suggested'][0]['name']==''
    task=run(env.orch.provide_input(task['id'],OWNER,{'customer_id':'new','customer_name':'Loken Ltd','customer_email':'abc@example.test','items':[{'name':'House Agency','quantity':1,'unit_price':200}]}))
    fields=task['pending_question']['fields']
    assert all('loken ltd for 300' not in f['label'].lower() for f in fields)
    task=run(env.orch.provide_input(task['id'],OWNER,{'unit_cost_0':200,'vendor_0':'later'}))
    assert task['status']=='awaiting_approval',task
    invoice=env.fin['invoices'][-1]
    assert invoice['customer_name']=='Loken Ltd'
    assert invoice['line_items'][0]['description']=='House Agency'
    assert invoice['cost_of_sales']==200
    assert not env.comms.sent
