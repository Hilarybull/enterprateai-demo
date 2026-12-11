import React from "react";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { apiRequest, apiRequestCached } from "../../api/client";
import ReadinessTasks from "./ReadinessTasks";
import FundingOptions from "./FundingOptions";
vi.mock("../../api/client", () => ({ apiRequest: vi.fn(), apiRequestCached: vi.fn() }));
beforeEach(()=>{apiRequest.mockResolvedValue({});apiRequestCached.mockImplementation(path=>apiRequest(path));});
afterEach(() => { cleanup(); apiRequest.mockReset(); });
const subject = { revision: 7, data: { purpose: "Equipment", agent_drafts: {} }, profile_definition: { sections: [
  { key: "goal", fields: [{ key: "purpose", label: "What is the funding for?", type: "textarea" }] }] } };
const item = { case_id: "case", topic: "funding", title: "Your remaining funding items", items: [{ title: "Confirm your funding purpose", section: "goal" }], drafts: [] };
const click = async name => { await act(async () => { fireEvent.click(screen.getByRole("button", { name })); }); };

test("funding alternatives use a readable name and keep the case id out of chat text", async()=>{
  const send=vi.fn();
  const id="d6ee4997-8287-4779-9e17-46f5087ac8b1";
  render(<FundingOptions item={{case_id:id,case_title:"My stock loan",options:[]}} onSend={send}/>);
  await click("Check funding requirements");
  const [text,context]=send.mock.calls[0];
  expect(text).toContain("My stock loan");
  expect(text).not.toContain(id);
  expect(context).toEqual({caseId:id});
  expect(screen.getByRole("button",{name:"Find other funding options"})).toBeTruthy();
  expect(screen.getByRole("button",{name:"Try a smaller funding amount"})).toBeTruthy();
});

test.each([[[]], [[{ title: "Working capital loan", url: "https://lender.example.test/loan" }]]])(
  "funding options offer readiness help for the exact case (%j)", async (options) => {
    const send = vi.fn();
    render(<FundingOptions item={{case_id: "case-7", case_title: "Stock loan", options}} onSend={send}/>);
    await click("Improve funding readiness");
    expect(send).toHaveBeenCalledWith("Show me what to improve for Stock loan.", {
      readinessList: {topic: "funding", caseId: "case-7"}
    });
  }
);

test.each([8,49,50,75])("funding preparation requires at least 50 percent: %s", async score => {
  apiRequestCached.mockResolvedValue({});
  const send=vi.fn();
  const pack={title:"Funding pack",status:"not_prepared",to:"/funding/case?tab=documents"};
  render(<ReadinessTasks item={{...item,score,pack}} businessId="business" onSend={send}/>);
  if(score>=50) {
    expect(screen.getByRole("button",{name:"Prepare pack documents"})).toBeTruthy();
    expect(screen.queryByRole("button",{name:"Use agent to fill missing details"})).toBeNull();
  } else {
    expect(screen.queryByRole("button",{name:"Prepare pack documents"})).toBeNull();
    await click("Use agent to fill missing details");
    expect(send).toHaveBeenCalledWith(expect.stringContaining("my current funding case"),{caseId:"case"});
    expect(send).toHaveBeenCalledWith(expect.stringContaining("Show suggestions for review"),{caseId:"case"});
    expect(apiRequest.mock.calls.some(call=>call[0].endsWith("/prepare-pack"))).toBe(false);
  }
});

test("existing funding documents remain accessible below 50 percent", async () => {
  apiRequestCached.mockResolvedValue({});
  apiRequest.mockImplementation(async path => /materials/.test(path) ? {items:[],kinds:[]} : subject);
  render(<ReadinessTasks item={{...item,score:8,pack:{title:"Funding pack",status:"partial",to:"/funding/case?tab=documents",documents:[{title:"Saved report",status:"draft"}]}}} businessId="business" onSend={vi.fn()}/>);
  await click("Open pack documents");
  expect(apiRequest.mock.calls.some(call=>call[0].endsWith("/prepare-pack"))).toBe(false);
});

test("Each pending item offers manual fields and saves their values to the correct case", async () => {
  apiRequest.mockImplementation(async (path, method) => method === "PATCH" ? subject : /readiness-items/.test(path) ? { ...item, items: [] }
    : { ...subject, actions: [{ title: item.items[0].title, section: "goal" }] });
  const updated = vi.fn(), send = vi.fn();
  render(<ReadinessTasks item={{ ...item, items: [{ title: item.items[0].title }] }} businessId="business" onUpdated={updated} onSend={send} />);
  expect(screen.getByRole("button", { name: "Help me fill this" })).toBeTruthy();
  await click("I’ll fill it myself");
  const input = screen.getByLabelText("What is the funding for?");
  expect(input.value).toBe("Equipment");
  expect(screen.queryByRole("alert")).toBeNull();
  fireEvent.change(input, { target: { value: "Staff salaries" } });
  await click("Save changes");
  expect(apiRequest).toHaveBeenCalledWith("/businesses/business/funding-cases/case", "PATCH", { revision: 7, changes: { purpose: "Staff salaries", agent_drafts: {} } });
  expect(updated).toHaveBeenCalled();
  expect(send).not.toHaveBeenCalled();
});

test("editing a draft saves it for review without approving it", async () => {
  const draftSubject = { ...subject, data: { ...subject.data, agent_drafts: { purpose: { value: "New equipment", source: "Suggested by the agent" } } } };
  apiRequest.mockImplementation(async path => /readiness-items/.test(path) ? item : draftSubject);
  render(<ReadinessTasks item={{ ...item, drafts: [{ label: "Purpose", value: "New equipment" }] }} businessId="business" onUpdated={vi.fn()} onSend={vi.fn()} />);
  await click("Review");
  await click("Edit");

  fireEvent.change(screen.getByLabelText("What is the funding for?"), { target: { value: "Replacement laptops" } });
  await click("Save changes");
  const patch = apiRequest.mock.calls.find(call => call[1] === "PATCH")[2];
  expect(patch.changes.purpose).toBeUndefined();
  expect(patch.changes.agent_drafts.purpose.value).toBe("Replacement laptops");
  expect(apiRequest.mock.calls.some(call => /assessments/.test(call[0]))).toBe(false);
});

test("agent drafting updates the selected card without posting a chat prompt", async () => {
  const send = vi.fn();
  const card = {...item, drafts:[{path:"purpose",label:"Funding purpose",value:"Payroll"}]};
  apiRequest.mockResolvedValue({card, message:"Draft ready for review.", draft_paths:["purpose"]});
  render(<ReadinessTasks item={item} businessId="business" onSend={send} />);
  await click("Help me fill this");
  expect(send).not.toHaveBeenCalled();
  const request = apiRequest.mock.calls.find(call => call[0].endsWith("/draft-item"));
  expect(request[2]).toMatchObject({revision:item.revision, title:item.items[0].title});
  expect(await screen.findByRole("dialog")).toBeTruthy();
});

test("selected draft has one local busy indicator until it finishes", async () => {
  let finish;
  apiRequest.mockImplementation(() => new Promise(resolve => {finish = resolve;}));
  const send = vi.fn();
  render(<ReadinessTasks item={item} businessId="business" onSend={send} />);
  await click("Help me fill this");
  expect(screen.getAllByText("Working on this item…")).toHaveLength(1);
  expect(send).not.toHaveBeenCalled();
  await act(async () => finish({message:"Please provide the missing date.",card:item}));
  expect(screen.queryByText("Working on this item…")).toBeNull();
});

test("document review opens documents and saves the review instead of showing risk fields", async () => {
  const step = { title: "Provide and review the preparation documents", code: "C8.A", review: "documents", section: "documents", has_values: true, values: [{label:"Business plan",value:"Document attached"}] };
  const live = { ...subject, id: "case", can: { "funding.review": true }, actions: [{ ...step, status: "open" }],
    data: { documents: { business_plan: { artifact_id: "document" } } },
    profile_definition: { ...subject.profile_definition, required_documents: [{ key: "business_plan", label: "Business plan" }] } };
  apiRequest.mockImplementation(async path => /readiness-items/.test(path) ? item : live);
  const updated = vi.fn();
  render(<ReadinessTasks item={{ ...item, items: [step] }} businessId="business" onUpdated={updated} onSend={vi.fn()} />);
  await click("Review"); await click("Edit");
  expect(screen.getByRole("button", { name: "View" })).toBeTruthy();
  await click("Mark as reviewed");
  expect(apiRequest).toHaveBeenCalledWith("/businesses/business/funding-cases/case/documents/business_plan", "POST", { reviewed: true });
  await waitFor(() => expect(updated).toHaveBeenCalled());
  expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
});

test("reviewer tasks open the reviewer confirmation form", async () => {
  const step = { title: "Confirm the evidence is relevant", code: "C4.B", review: "attestation", section: "validation", has_values: true, values: [{label:"Customer evidence",value:"Interview notes"}] };
  const live = { ...subject, id: "case", can: { "funding.review": true }, actions: [step], evidence: [],
    profile_definition: { sections: [{ key: "validation", fields: [], attest: ["C4.B"], evidence: ["C4.A"] }],
      criteria: [{ checks: [{ code: "C4.B", label: "Evidence relevance" }] }] } };
  apiRequest.mockResolvedValue(live);
  render(<ReadinessTasks item={{ ...item, items: [step] }} businessId="business" onUpdated={vi.fn()} onSend={vi.fn()} />);
  await click("Review"); await click("Edit");
  await click("Review this");
  expect(screen.getByRole("button", { name: "Confirm it is in place" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Record that it is not in place" })).toBeTruthy();
});

test("funding sources have their own results UI and do not show draft controls", () => {
  render(<FundingOptions item={{ routes: ["loan"], options: [{ title: "Working Capital Loan", route: "loan", text: "Funding for working capital", url: "https://lender.example.test/loan" }] }} />);
  expect(screen.getByText("Working Capital Loan")).toBeTruthy();
  expect(screen.getByRole("link", { name: /View funding source/ }).href).toBe("https://lender.example.test/loan");
  expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
});

test.each([["Adopt suggestion", true], ["Reject", false]])("%s saves the user's decision and removes the pending draft", async (action, approved) => {
  const saved = { ...subject, data: { ...subject.data, agent_drafts: { purpose: { value: "Payroll" } } } };
  apiRequest.mockImplementation(async path => /readiness-items/.test(path) ? item : saved);
  render(<ReadinessTasks item={{ ...item, drafts: [{ path: "purpose", label: "Funding purpose", value: "Payroll" }] }} businessId="business" onUpdated={vi.fn()} onSend={vi.fn()} />);
  await click(action);
  const changes = apiRequest.mock.calls.find(call => call[1] === "PATCH")[2].changes;
  expect(changes.agent_drafts).toEqual({});
  if (approved) expect(changes.purpose).toBe("Payroll");
  else { expect(changes.purpose).toBeUndefined(); expect(changes.rejected_drafts).toContain("purpose"); }
});


test.each(["funding","launch"])("%s populated items review first, then offer an editing choice", async topic=>{
  const populated={...item,revision:7,topic,items:[{code:"C1.A",title:"Confirm the goal",section:"goal",has_values:true,values:[{path:"purpose",label:"Purpose",value:"Equipment"}]}]};
  apiRequest.mockResolvedValue(subject);
  render(<ReadinessTasks item={populated} businessId="business" onUpdated={vi.fn()} onSend={vi.fn()}/>);
  expect(screen.getByRole("button",{name:"Approve"})).toBeTruthy();expect(screen.getByRole("button",{name:"Reject"})).toBeTruthy();
  expect(screen.queryByRole("button",{name:"Help me fill this"})).toBeNull();expect(screen.queryByLabelText("What is the funding for?")).toBeNull();
  await click("Review");expect(screen.getByLabelText("Review values").textContent).toContain("Equipment");
  expect(apiRequest.mock.calls.every(call=>call[1]===undefined)).toBe(true);await click("Edit");
  expect(screen.getByRole("button",{name:"Help me edit this"})).toBeTruthy();
  expect(screen.getByLabelText("What is the funding for?").value).toBe("Equipment");expect(screen.queryByRole("alert")).toBeNull();
});

test.each(["documents","evidence","forecast"])("empty %s checks offer filling and never review or approve",review=>{
  render(<ReadinessTasks item={{...item,revision:7,items:[{title:"Missing evidence",review,has_values:false,values:[]}]}} businessId="business" onSend={vi.fn()}/>);
  if (review === "forecast") expect(screen.getByRole("button",{name:"Help me fill this"})).toBeTruthy();
  else expect(screen.queryByRole("button",{name:"Help me fill this"})).toBeNull();
  expect(screen.getByRole("button",{name:review === "evidence" ? "Add evidence" : "I’ll fill it myself"})).toBeTruthy();
  expect(screen.queryByRole("button",{name:"Review"})).toBeNull();expect(screen.queryByRole("button",{name:"Approve"})).toBeNull();
});

test("previously saved incorrect review buttons refresh even when the case revision is unchanged", async()=>{
  const stale={...item,type:"readiness_tasks",revision:7,items:[{code:"C4.A",title:"Attach evidence",has_values:true,values:[{label:"Summary",value:"No traction yet"}]}]};
  apiRequest.mockResolvedValue({...stale,items:[{...stale.items[0],has_values:false,values:[]}]});
  render(<ReadinessTasks item={stale} businessId="business" onSend={vi.fn()}/>);
  await screen.findByRole("button",{name:"Help me fill this"});
  expect(screen.queryByRole("button",{name:"Review"})).toBeNull();
  expect(screen.queryByRole("button",{name:"Approve"})).toBeNull();
});

test("review uses a popup, keeps editing there, and restores focus when dismissed", async()=>{
  const populated={...item,revision:7,items:[{code:"C1.A",title:"Confirm the goal",section:"goal",has_values:true,values:[{label:"Purpose",value:"Equipment"}]}]};
  apiRequest.mockResolvedValue(subject);
  render(<ReadinessTasks item={populated} businessId="business" onSend={vi.fn()}/>);
  const opener=screen.getByRole("button",{name:"Review"}); opener.focus();
  await click("Review");
  const popup=screen.getByRole("dialog",{name:"Purpose"});
  expect(popup.getAttribute("aria-modal")).toBe("true");
  expect(within(popup).getByLabelText("Review values").textContent).toContain("Equipment");
  expect(document.body.style.overflow).toBe("hidden");
  await click("Edit");
  expect(within(screen.getByRole("dialog")).getByLabelText("What is the funding for?").value).toBe("Equipment");
  fireEvent.keyDown(screen.getByRole("dialog"),{key:"Escape"});
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.activeElement).toBe(opener);
  expect(document.body.style.overflow).not.toBe("hidden");
});

test.each(["funding","launch"])("%s editing a suggested risk loads its values and keeps the edit pending adoption",async topic=>{
  const proposed=[{id:"risk-1",risk:"Demand is unproven",action:"Interview five customers"}];
  const live={...subject,data:{risks:[],agent_drafts:{risks:{value:proposed,source:"Suggested by the Agent"}}},profile_definition:{sections:[{key:"risks",fields:[{key:"risks",label:"Known material risks",type:"list",item:"risk",fields:[{key:"risk",label:"Risk"},{key:"action",label:"Action"}]}]}]}};
  const card={...item,topic,revision:7,items:[{code:"C8.B",title:"List the risks",section:"risks",has_values:true,values:[{path:"risks",label:"Risks",value:"Demand is unproven",draft:true}]}]};
  apiRequest.mockResolvedValue(live);
  render(<ReadinessTasks item={card} businessId="business" onSend={vi.fn()}/>);
  await click("Review");await click("Edit");
  expect(screen.getByLabelText("Risk").value).toBe("Demand is unproven");
  expect(screen.getByLabelText("Action").value).toBe("Interview five customers");
  fireEvent.change(screen.getByLabelText("Risk"),{target:{value:"Demand needs validation"}});
  await click("Save changes");
  const changes=apiRequest.mock.calls.find(call=>call[1]==="PATCH")[2].changes;
  expect(changes.risks).toBeUndefined();
  expect(changes.agent_drafts.risks.value[0]).toMatchObject({risk:"Demand needs validation",action:"Interview five customers"});
  expect(changes.agent_drafts.risks.source).toContain("awaiting approval");
});

test.each([["Approve",true],["Reject",false]])("%s applies only the selected populated item with its version",async(label,approve)=>{
  const filled={...item,revision:7,items:[{code:"C1.A",title:"Confirm the goal",has_values:true,values:[{path:"purpose",label:"Purpose",value:"Equipment"}]}]};
  apiRequest.mockResolvedValue({card:{...filled,type:"readiness_tasks",revision:8,items:[]},message:"Decision saved"});
  render(<ReadinessTasks item={filled} businessId="business" onUpdated={vi.fn()} onSend={vi.fn()}/>);await click(label);
  expect(apiRequest).toHaveBeenCalledWith("/businesses/business/agent/readiness-items/funding/case/decision","POST",{code:"C1.A",revision:7,approve},{timeoutMs:120000});
  expect(screen.getByRole("status").textContent).toBe("Decision saved");
});


test("bulk approval sends displayed suggestions and populated items to one server decision", async () => {
  const card = { ...item, revision: 7, items: [{code:"C4.B",title:"Review evidence",has_values:true,values:[{label:"Evidence",value:"Five interviews"}]}], drafts: [
    {path:"purpose",label:"Funding purpose",value:"Staff salaries"},
    {path:"target_amount",label:"Funding amount",value:"GBP 2,900"},
  ] };
  apiRequestCached.mockResolvedValue({});
  apiRequest.mockResolvedValue({message:"Approved",card:{...card,type:"readiness_tasks",score:65,revision:8,items:[],drafts:[]}});
  const respond=vi.fn();
  render(<ReadinessTasks item={card} businessId="business" onUpdated={vi.fn()} onSend={vi.fn()} onResponse={respond}/>);
  expect(screen.getByText("Staff salaries")).toBeTruthy();
  await click("Adopt and approve all");
  expect(apiRequest).toHaveBeenCalledWith("/businesses/business/agent/readiness-items/funding/case/approve-all","POST",{
    revision:7,paths:["purpose","target_amount"],codes:["C4.B"]
  },{timeoutMs:120000});
  expect(screen.getByRole("button",{name:"Adopt and approve all"}).disabled).toBe(true);
  expect(respond).toHaveBeenCalledTimes(1);
  expect(respond.mock.calls[0][0].cards[0]).toMatchObject({score:65,revision:8});
  expect(screen.getByText(/readiness score is now 65\/100/)).toBeTruthy();
});

test.each(["funding","launch"])("%s approval stays disabled until changed items arrive", async topic => {
  apiRequestCached.mockResolvedValue({});
  const before={...item,topic,revision:7,drafts:[{path:"purpose",label:"Purpose",value:"Equipment"}]};
  const after={...before,type:"readiness_tasks",revision:8,drafts:[],items:[],score:70};
  const response=vi.fn();
  apiRequest.mockResolvedValue({message:"Approved",card:after});
  const view=render(<ReadinessTasks item={before} businessId="business" onResponse={response}/>);
  await click("Adopt and approve all");
  expect(screen.getByRole("button",{name:"Adopt and approve all"}).disabled).toBe(true);
  await click("Adopt and approve all");
  expect(apiRequest.mock.calls.filter(call=>call[0].endsWith("/approve-all"))).toHaveLength(1);
  view.rerender(<ReadinessTasks item={{...after,revision:9,drafts:[{path:"purpose",label:"Purpose",value:"Updated equipment"}]}} businessId="business" onResponse={response}/>);
  expect(screen.getByRole("button",{name:"Adopt and approve all"}).disabled).toBe(false);
  expect(response).toHaveBeenCalledTimes(1);
});

test.each(["funding","launch"])("%s approval survives unmount and API hydration without a client receipt", async topic => {
  const saved={...item,type:"readiness_tasks",topic,revision:9,approval_token:"unchanged-inputs",bulk_approved:true,
    items:[{code:"C8.A",title:"Review documents",has_values:true,values:[{label:"Document",value:"Attached"}]}]};
  apiRequestCached.mockResolvedValue(saved);
  const view=render(<ReadinessTasks item={saved} businessId="business"/>);
  expect(screen.getByRole("button",{name:"Adopt and approve all"}).disabled).toBe(true);
  view.unmount();
  render(<ReadinessTasks item={{...saved,bulk_approved:undefined}} businessId="business"/>);
  await waitFor(()=>expect(screen.getByRole("button",{name:"Adopt and approve all"}).disabled).toBe(true));
  await act(async()=>window.dispatchEvent(new Event("scroll")));
  expect(screen.getByRole("button",{name:"Adopt and approve all"}).disabled).toBe(true);
  await act(async()=>window.dispatchEvent(new CustomEvent("ea:readiness-updated",{detail:{businessId:"business",card:{...saved,revision:10}}})));
  expect(screen.getByRole("button",{name:"Adopt and approve all"}).disabled).toBe(true);
  await act(async()=>window.dispatchEvent(new CustomEvent("ea:readiness-updated",{detail:{businessId:"business",card:{...saved,revision:11,approval_token:"edited-inputs",bulk_approved:false}}})));
  expect(screen.getByRole("button",{name:"Adopt and approve all"}).disabled).toBe(false);
});

test("documents can be opened from the review step without generating or approving", async () => {
  apiRequestCached.mockResolvedValue({});
  apiRequest.mockImplementation(async path => /materials/.test(path) ? {items:[],kinds:[]} : subject);
  const documents={...item,score:80,items:[{code:"C8.A",title:"Review preparation documents",review:"documents",has_values:true,values:[{label:"Monthly forecast",value:"Document attached"}]}]};
  render(<ReadinessTasks item={documents} businessId="business" onSend={vi.fn()}/>);
  await click("Review");
  await click("Open documents to review");
  expect(screen.getByRole("dialog",{name:"Pack documents"})).toBeTruthy();
  expect(apiRequest.mock.calls.some(call=>call[0].endsWith("/prepare-pack") || call[0].endsWith("/decision"))).toBe(false);
});

test("bulk approval keeps a stale-revision error visible", async () => {
  apiRequestCached.mockResolvedValue({});
  apiRequest.mockRejectedValue(new Error("These values changed. Refresh before approving."));
  render(<ReadinessTasks item={{...item,revision:7,drafts:[{path:"purpose",label:"Purpose",value:"Equipment"}]}} businessId="business" onSend={vi.fn()}/>);
  await click("Adopt and approve all");
  expect(screen.getByRole("alert").textContent).toContain("changed");
});

test("paid research shows the real pack status alongside the score", () => {
  apiRequestCached.mockResolvedValue({});
  render(<ReadinessTasks item={{...item,score:63,pack:{title:"Funding pack",status:"not_prepared",message:"The pack documents have not been generated yet.",to:"/funding/case?tab=documents",missing:["Monthly cash forecast"]}}} businessId="business" onSend={vi.fn()}/>);
  expect(screen.getByLabelText("Your pack status").textContent).toContain("63/100");
  expect(screen.getByRole("button",{name:"Prepare pack documents"})).toBeTruthy();
  expect(screen.queryByRole("link",{name:"Prepare pack documents"})).toBeNull();
});


test("forecast review is a scrollable table with the original opening cash date", async () => {
  const forecast={...item,items:[{code:"C3.A",title:"Review the forecast",review:"forecast",has_values:true,values:[{label:"Oct",value:"Receipts: 200; payments: 0"}],forecast_table:{currency:"GBP",opening_cash:"1000.00",opening_cash_as_of:"2026-10-01",months:[{month:"2026-10",receipts:"200.00",payments:"0.00",basis:"actual"},{month:"2026-11",receipts:"600.00",payments:"10200.00",basis:"forecast"}]}}]};
  apiRequest.mockResolvedValue({...forecast,type:"readiness_tasks"});
  apiRequestCached.mockResolvedValue({});
  render(<ReadinessTasks item={forecast} businessId="business" onSend={vi.fn()}/>);
  await click("Review");
  const dialog=screen.getByRole("dialog");
  const table=within(dialog).getByRole("table");
  expect(within(table).getAllByRole("row")).toHaveLength(3);
  expect(within(table).getByRole("columnheader",{name:"Receipts (GBP)"})).toBeTruthy();
  expect(within(dialog).getByRole("region",{name:"Monthly cash forecast table"}).className).toContain("overflow-x-auto");
  expect(dialog.textContent).toContain("2026-10-01");
  expect(dialog.textContent).toContain("original source date is kept");
});


test("pack preparation opens a retryable dialog inside the chat", async () => {
  apiRequest.mockRejectedValue(new Error("Could not connect"));
  render(<ReadinessTasks item={{...item,score:50,pack:{title:"Funding pack",status:"not_prepared",to:"/funding/case?tab=documents"}}} businessId="business" />);
  await click("Prepare pack documents");
  const dialog = screen.getByRole("dialog", {name:"Pack documents"});
  expect(within(dialog).getByRole("alert").textContent).toContain("Could not connect");
  expect(within(dialog).getByRole("button", {name:"Try again"})).toBeTruthy();
  expect(apiRequest.mock.calls.some(call => call[0].endsWith("/prepare-pack"))).toBe(true);
});

test("Stop drafting aborts the selected request without starting a chat turn", async () => {
  let options;
  apiRequest.mockImplementation((path,method,body,opts) => {
    if (!path.endsWith("/draft-item")) return Promise.resolve({});
    options = opts;
    return new Promise((resolve,reject) => opts.signal.addEventListener("abort", () => reject(Object.assign(new Error("Stopped"),{code:"CANCELLED"}))));
  });
  const send = vi.fn();
  render(<ReadinessTasks item={item} businessId="business" onSend={send} />);
  await click("Help me fill this");
  await click("Stop drafting");
  expect(options.signal.aborted).toBe(true);
  expect(screen.queryByText("Working on this item…")).toBeNull();
  expect(screen.getByText(/Drafting stopped/)).toBeTruthy();
  expect(send).not.toHaveBeenCalled();
});


test("bulk approval refreshes changed values without repeating the approval", async () => {
  apiRequestCached.mockResolvedValue({});
  const latest={...item,type:"readiness_tasks",revision:8,drafts:[{path:"purpose",label:"Purpose",value:"Changed equipment"}]};
  apiRequest.mockImplementation((path, method) => path.endsWith("/approve-all") ? Promise.reject(Object.assign(new Error("HTTP 409"),{status:409})) : Promise.resolve(latest));
  render(<ReadinessTasks item={{...item,revision:7,drafts:[{path:"purpose",label:"Purpose",value:"Equipment"}]}} businessId="business"/>);
  await click("Adopt and approve all");
  expect(screen.getByText(/The list is refreshed/)).toBeTruthy();
  expect(screen.getByText("Changed equipment")).toBeTruthy();
  expect(apiRequest.mock.calls.filter(call => call[0].endsWith("/approve-all"))).toHaveLength(1);
  expect(screen.queryByRole("alert")).toBeNull();
});


test("an older hydration response cannot bring approved suggestions back", async () => {
  let hydrate;
  apiRequestCached.mockImplementation(() => new Promise(resolve=>{hydrate=resolve;}));
  const original={...item,type:"readiness_tasks",revision:7,drafts:[{path:"purpose",label:"Purpose",value:"Equipment"}]};
  const approved={...original,revision:8,items:[],drafts:[]};
  apiRequest.mockResolvedValue({message:"Approved",card:approved});
  render(<ReadinessTasks item={original} businessId="business"/>);
  await click("Adopt and approve all");
  expect(screen.getByRole("button",{name:"Adopt and approve all"}).disabled).toBe(true);
  await act(async()=>hydrate(original));
  expect(screen.getByRole("button",{name:"Adopt and approve all"}).disabled).toBe(true);
  expect(screen.queryByRole("button",{name:"Adopt suggestion"})).toBeNull();
});

test("a conflicting bulk value offers a direct edit while saved suggestions stay cleared", async () => {
  apiRequestCached.mockResolvedValue({});
  const conflict={...item,revision:8,items:[],drafts:[{path:"purpose",label:"Purpose",value:"Equipment"}],
    approval_errors:{purpose:"This value needs correction."}};
  apiRequest.mockResolvedValue(subject);
  render(<ReadinessTasks item={conflict} businessId="business"/>);
  expect(screen.getByText("Other valid suggestions were saved. These values need correction:")).toBeTruthy();
  await click("Edit Purpose");
  expect(screen.getByLabelText("What is the funding for?").value).toBe("Equipment");
});

test("returning to chat refreshes approvals saved by another tab", async () => {
  apiRequestCached.mockResolvedValue({});
  const original={...item,type:"readiness_tasks",revision:7,drafts:[{path:"purpose",label:"Purpose",value:"Equipment"}]};
  const approved={...original,revision:8,items:[],drafts:[]};
  apiRequest.mockResolvedValue(approved);
  render(<ReadinessTasks item={original} businessId="business"/>);
  await act(async()=>window.dispatchEvent(new Event("focus")));
  expect(screen.queryByRole("button",{name:"Adopt and approve all"})).toBeNull();
  expect(screen.getByText("No outstanding items on this check.")).toBeTruthy();
});

test("a failed bulk response reloads committed approvals instead of retaining every old draft", async () => {
  apiRequestCached.mockResolvedValue({});
  const original={...item,type:"readiness_tasks",revision:7,drafts:[{path:"purpose",label:"Purpose",value:"Equipment"}]};
  apiRequest.mockImplementation((path,method)=>method==="POST" ? Promise.reject(Object.assign(new Error("Connection interrupted"),{status:503})) : Promise.resolve({...original,revision:8,items:[],drafts:[]}));
  render(<ReadinessTasks item={original} businessId="business"/>);
  await click("Adopt and approve all");
  expect(screen.queryByRole("button",{name:"Adopt and approve all"})).toBeNull();
  expect(screen.getByText("No outstanding items on this check.")).toBeTruthy();
});
