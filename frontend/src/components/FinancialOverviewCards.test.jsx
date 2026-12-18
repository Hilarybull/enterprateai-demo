import React from "react";
import {afterEach,expect,it} from "vitest";
import {cleanup,render,screen} from "@testing-library/react";
import FinancialOverviewCards from "./FinancialOverviewCards";
afterEach(cleanup);
const invoice={id:"invoice",status:"paid",total_amount:1000,currency:"GBP",cost_of_sales:300,line_items:[{id:"line",qty:1,cost_of_sales:300,supplier_bill_id:"bill"}]};
const bill={id:"bill",status:"pending",price:300,currency:"GBP",source_invoice_id:"invoice",source_line_id:"line"};
const show=(expense,inv=invoice)=>render(<FinancialOverviewCards invoices={[inv]} expenses={[expense]} wsCurrency="GBP" formatMoney={value=>`£${Number(value).toFixed(2)}`}/>);
it.each([["pending",undefined,1000,300],["paid",undefined,700,0],["pending",100,900,200]])("counts the linked supplier bill once when %s",(status,paid_amount,cash,payable)=>{
  show({...bill,status,paid_amount});
  expect(screen.getByRole("button",{name:/^Cash /}).textContent).toContain(`£${cash.toFixed(2)}`);
  expect(screen.getByRole("button",{name:/^Cost of Sales /}).textContent).toContain("£300.00");
  expect(screen.getByRole("button",{name:/^Pending payables /}).textContent).toContain(`£${payable.toFixed(2)}`);
});
it("does not merge a different expense just because its amount matches",()=>{
  show({...bill,id:"other",status:"paid",source_invoice_id:undefined,source_line_id:undefined});
  expect(screen.getByRole("button",{name:/^Cash /}).textContent).toContain("£400.00");
});
it("converts a paid supplier bill once in the workspace currency",()=>{
  render(<FinancialOverviewCards invoices={[{...invoice,currency:"USD"}]} expenses={[{...bill,status:"paid",currency:"USD"}]} fxRates={{USD:0.8}} wsCurrency="GBP" formatMoney={value=>`£${Number(value).toFixed(2)}`}/>);
  expect(screen.getByRole("button",{name:/^Cash /}).textContent).toContain("£560.00");
});
it("includes recorded ledger sales in revenue, cash, cost of sales, receivables and this month's run rate",()=>{
  const today = new Date().toISOString();
  const salesLedger = [
    {id:"paid-sale",product_name:"Lunch",customer_name:"Campus Hall",quantity:2,total:500,cost_of_sales:200,paid:true,paid_at:today,currency:"GBP"},
    {id:"unpaid-sale",product_name:"Lunch",customer_name:"Other customer",quantity:1,total:250,cost_of_sales:100,paid:false,date:today,currency:"GBP"},
  ];
  render(<FinancialOverviewCards invoices={[]} expenses={[]} salesLedger={salesLedger} wsCurrency="GBP" formatMoney={value=>`£${Number(value).toFixed(2)}`}/>);
  expect(screen.getByRole("button",{name:/^Revenue /}).textContent).toContain("£750.00");
  expect(screen.getByRole("button",{name:/^Cash /}).textContent).toContain("£300.00");
  expect(screen.getByRole("button",{name:/^Cost of Sales /}).textContent).toContain("£200.00");
  expect(screen.getByRole("button",{name:/^Receivables /}).textContent).toContain("£250.00");
  expect(screen.getByRole("button",{name:/^Monthly run rate /}).textContent).toContain("£500.00");
});
// QA 18 Dec 2026: the Overview showed overdue 0 and receivables £0 while the Invoices tab showed overdue invoices, because only
// the status word "delivered" counted. Every issued invoice counts now, whatever its status word, less what was paid.
it("counts sent, overdue and part-paid invoices in receivables and overdue, as the Invoices tab does",()=>{
  const past="2026-01-15", future="2099-01-01";
  const invoices=[
    {id:"a",status:"sent",total_amount:3600,due_date:past,currency:"GBP"},
    {id:"b",status:"overdue",total_amount:900,due_date:past,currency:"GBP"},
    {id:"c",status:"viewed",total_amount:650,due_date:past,currency:"GBP"},
    {id:"d",status:"sent",total_amount:960,due_date:future,currency:"GBP",payments:[{amount:400,paid_at:"2026-02-01"}]},
    {id:"e",status:"draft",total_amount:5000,due_date:past,currency:"GBP"},
    {id:"f",status:"paid",total_amount:1200,due_date:past,currency:"GBP"},
    {id:"g",status:"cancelled",total_amount:700,due_date:past,currency:"GBP"},
  ];
  render(<FinancialOverviewCards invoices={invoices} expenses={[]} wsCurrency="GBP" formatMoney={value=>`£${Number(value).toFixed(2)}`}/>);
  expect(screen.getByRole("button",{name:/^Overdue invoices /}).textContent).toContain("3");
  expect(screen.getByRole("button",{name:/^Receivables /}).textContent).toContain("£5710.00");
  expect(screen.getByRole("button",{name:/^Revenue /}).textContent).toContain("£7310.00");
});
