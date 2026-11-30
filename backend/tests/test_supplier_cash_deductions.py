from datetime import date
import pytest
from app.modules.agent.business import cash_position
from app.shared.supplier_costs import unbilled_cost_of_sales

@pytest.mark.parametrize("status,paid_amount,cash",[("pending",None,1000),("paid",None,700),("pending",100,900)])
def test_linked_bill_is_one_cash_outflow(status,paid_amount,cash):
    invoice={"id":"invoice","status":"paid","total_amount":1000,"currency":"GBP","cost_of_sales":300,"line_items":[{"id":"line","qty":1,"cost_of_sales":300,"supplier_bill_id":"bill"}]}
    bill={"id":"bill","status":status,"price":300,"currency":"GBP","source_invoice_id":"invoice","source_line_id":"line"}
    if paid_amount is not None:bill["paid_amount"]=paid_amount
    assert unbilled_cost_of_sales(invoice,[bill])==0
    assert cash_position({"financials":{"invoices":[invoice],"expenses":[bill]}},date(2026,11,27))["cash"]==cash

def test_equal_amounts_without_a_link_are_separate_costs():
    invoice={"id":"invoice","status":"paid","total_amount":1000,"cost_of_sales":300}
    bill={"id":"other","status":"paid","price":300}
    assert cash_position({"financials":{"invoices":[invoice],"expenses":[bill]}},date(2026,11,27))["cash"]==400
