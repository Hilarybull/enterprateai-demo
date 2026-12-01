import React from "react";
import {afterEach,beforeEach,describe,it,expect,vi} from "vitest";
import {render,screen,fireEvent,waitFor,cleanup} from "@testing-library/react";
import {PreviewCard} from "./ChatActions";
import {apiRequest} from "../../api/client";
import {approveAction,approveWithoutSending,rejectAction,AGENT_CHANGED_EVENT} from "../../lib/agent";
vi.mock("../../api/client",()=>({apiRequest:vi.fn()}));
vi.mock("../../lib/agent",()=>({AGENT_CHANGED_EVENT:"ea:agent:changed",agentErrorMessage:(_error,fallback)=>fallback,
 approveAction:vi.fn(),approveWithoutSending:vi.fn(),rejectAction:vi.fn()}));
const item={run_id:"run",approval_id:"old-approval",title:"Invoice",open:true};
const tools=["send_invoice","send_quotation","send_contract","send_receipt","send_proposal","send_purchase_order","send_credit_note","send_payment_reminder"];
const current=(kind)=>({found:true,approval_id:"current-approval",kind,title:"Current draft",total:350,currency:"GBP",lines:[{name:"Service",quantity:1,unit_price:350}]});
beforeEach(()=>{vi.clearAllMocks();approveAction.mockResolvedValue({message:"Sent."});approveWithoutSending.mockResolvedValue({message:"Approved. Not sent."});rejectAction.mockResolvedValue({message:"Rejected."});});
afterEach(cleanup);
describe.each(tools)("current approval for %s",kind=>{
 it("approves the displayed version without sending even when no email is saved",async()=>{
  apiRequest.mockResolvedValue(current(kind));const onDone=vi.fn();
  render(<PreviewCard businessId="business" item={item} onDone={onDone}/>);
  await screen.findByText("Total £350");await waitFor(()=>expect(screen.getByRole("button",{name:"Approve",exact:true}).disabled).toBe(false));
  fireEvent.click(screen.getByRole("button",{name:"Approve",exact:true}));
  await waitFor(()=>expect(approveWithoutSending).toHaveBeenCalledWith("run","current-approval"));
  expect(approveAction).not.toHaveBeenCalled();
  await waitFor(()=>expect(onDone).toHaveBeenCalledWith("Approved. Not sent.",expect.any(Object)));
 });
 it("sends or rejects the current version rather than the saved chat's old approval",async()=>{
  apiRequest.mockResolvedValue(current(kind));
  render(<PreviewCard businessId="business" item={item}/>);
  await screen.findByText("Total £350");await waitFor(()=>expect(screen.getByRole("button",{name:"Approve & send",exact:true}).disabled).toBe(false));
  fireEvent.click(screen.getByRole("button",{name:"Reject",exact:true}));
  await waitFor(()=>expect(rejectAction).toHaveBeenCalledWith("run","current-approval"));
  expect(approveWithoutSending).not.toHaveBeenCalled();
 });
});
it("refreshes an open draft after an edit elsewhere in the chat",async()=>{
 apiRequest.mockResolvedValueOnce(current("send_invoice"));
 render(<PreviewCard businessId="business" item={item}/>);
 await screen.findByText("Total £350");
 apiRequest.mockResolvedValue({...current("send_invoice"),approval_id:"edited-again",total:400});
 window.dispatchEvent(new Event(AGENT_CHANGED_EVENT));
 await screen.findByText("Total £400");await waitFor(()=>expect(screen.getByRole("button",{name:"Approve & send",exact:true}).disabled).toBe(false));
 fireEvent.click(screen.getByRole("button",{name:"Approve & send",exact:true}));
 await waitFor(()=>expect(approveAction).toHaveBeenCalledWith("run","edited-again"));
});
