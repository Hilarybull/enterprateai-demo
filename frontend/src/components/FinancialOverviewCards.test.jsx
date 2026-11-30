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
