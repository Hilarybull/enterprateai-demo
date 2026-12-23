import { MemoryRouter, useLocation } from "react-router-dom";
// The chat bubble is the Agent: one entry point, the conversation sent with every message,
// what an answer costs, and what it remembers.
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import BusinessAssistant from "./BusinessAssistant";
import { clearConversation, getConversation, replyText, submitAgentRequest } from "../lib/agent";
import { useWorkspaceStore } from "../store/workspace";
import { useAuthStore } from "../store/auth";

let calls;
let replies;      // what the Agent says to each typed message, in order (the last one repeats)

it('waits for the saved chat before accepting a follow-up after refresh',async()=>{
  const original=globalThis.fetch;let finishListing;
  const listing=new Promise(resolve=>{finishListing=resolve;});
  globalThis.fetch=vi.fn(async(url,init)=>{
    if(String(url).endsWith('/agent/chats')) return new Response(JSON.stringify(await listing),{status:200,headers:{'Content-Type':'application/json'}});
    if(String(url).endsWith('/agent/chats/saved-chat')) return new Response(JSON.stringify({id:'saved-chat',messages:[{role:'user',content:'Invoice for Loken Ltd, £300'},{role:'assistant',content:'What are you charging for?'}]}),{status:200,headers:{'Content-Type':'application/json'}});
    return original(url,init);
  });
  await open();
  fireEvent.change(screen.getByPlaceholderText(/Ask EnterprateAI anything/),{target:{value:'Consulting'}});
  expect(screen.getByRole('button',{name:'Send',exact:true}).disabled).toBe(true);
  expect(screen.getByText('Restoring your conversation…')).toBeTruthy();
  expect(sent(/\/agent\/requests$/)).toHaveLength(0);
  await act(async()=>{finishListing({items:[{id:'saved-chat',at:'2026-12-01T08:00:00Z'}]});});
  expect(await screen.findByText('Invoice for Loken Ltd, £300')).toBeTruthy();
  await waitFor(()=>expect(screen.getByRole('button',{name:'Send',exact:true}).disabled).toBe(false));
  await act(async()=>{fireEvent.click(screen.getByRole('button',{name:'Send',exact:true}));});
  expect(sent(/\/agent\/requests$/)[0].body.history.some(message=>message.content==='Invoice for Loken Ltd, £300')).toBe(true);
});

it('unlocks the composer when the shared pending job finishes before history is restored',async()=>{
  const pendingKey='ea:agent:pending-reply:ws-2:ada@example.test';
  sessionStorage.setItem(pendingKey,JSON.stringify({job_id:'finished-elsewhere'}));
  const original=globalThis.fetch;
  let finishListing;
  globalThis.fetch=vi.fn(async(url,init={})=>{
    if(String(url).endsWith('/agent/chats') && (!init.method || init.method==='GET')) return new Promise(resolve=>{finishListing=()=>resolve(new Response(JSON.stringify({items:[]}),{status:200}));});
    return original(url,init);
  });
  await open();
  expect(screen.getByText('Restoring your conversation…')).toBeTruthy();
  sessionStorage.removeItem(pendingKey);
  await act(async()=>{finishListing();});
  fireEvent.change(screen.getByPlaceholderText(/Ask EnterprateAI anything/),{target:{value:'Change the draft to £350'}});
  await waitFor(()=>expect(screen.getByRole('button',{name:'Send',exact:true}).disabled).toBe(false));
  expect(screen.queryByRole('button',{name:'Stop response'})).toBeNull();
});

it('opens public tenders over the conversation without navigating away',async()=>{
  replies=[{kind:'answer',conversational:true,message:'Here are your matches.',actions:[{label:'Open Public Tenders',to:'/marketplace?tab=tenders'}]}];
  const original=globalThis.fetch;
  globalThis.fetch=vi.fn(async(url,init)=>String(url).includes('/public-tenders') ? new Response(JSON.stringify({items:[],total:0,page_size:24}),{status:200,headers:{'Content-Type':'application/json'}}) : original(url,init));
  function Where(){return <span data-testid='tender-chat-route'>{useLocation().pathname}</span>;}
  await act(async()=>{render(<MemoryRouter initialEntries={['/agent']}><BusinessAssistant /><Where /></MemoryRouter>);});
  await ask('Find tenders');
  fireEvent.click(await screen.findByRole('button',{name:'Open Public Tenders',exact:true}));
  expect(await screen.findByRole('dialog',{name:'Public tenders'})).toBeTruthy();
  expect(await screen.findByText('No tenders match your filters',{}, {timeout:20000})).toBeTruthy();
  expect(screen.getByTestId('tender-chat-route').textContent).toBe('/agent');
  expect(screen.getByText('Here are your matches.')).toBeTruthy();
});

it('keeps the sending status and asks the missing email only once',async()=>{
  replies=[{kind:'workflow',run:{id:'email-needed',status:'running',pending_question:{question:"What is the customer's email address? Nothing has been sent yet. What is the customer's email address?",fields:[{key:'customer_email',label:'Customer email',type:'email',required:true}]}}}];
  await open();await ask('Approve my invoice');
  const message=await screen.findByText("Nothing has been sent yet. What is the customer's email address?");
  expect(message.textContent.match(/email address/g)).toHaveLength(1);
});

it('does not ask for an optional email that the AI marked as deferred',async()=>{
  replies=[{kind:'needs_input',capability:'new_invoice',fields:[{key:'customer_name',label:'Customer name',type:'text',required:true,default:'Birch QA Ltd'},
    {key:'customer_email',label:'Customer email',type:'email',required:false,default:'',said:true,deferred:true}]},
    {kind:'answer',conversational:true,message:'Invoice ready for review.'}];
  await open();await ask("Create it, I'll add their email later");
  expect(await screen.findByText('Invoice ready for review.')).toBeTruthy();
  expect(screen.queryByText(/What is the customer's email address/)).toBeNull();
});

it.each([
  {done:"That's all",text:'It is House Agency',price:300,stated:false},
  {done:'That’s all, create it',text:'It is House Agency',price:300,stated:false},
  {done:"That's all",text:'House Agency should be four hundred instead',price:400,stated:true},
])("uses AI item details and finishes with $done ($text)",async({done,text,price,stated})=>{
  replies=[{kind:'workflow',run:{id:'ai-read-run',status:'running',pending_question:{question:'What should this invoice include?',fields:[{key:'items',label:'Items',type:'line_items',required:true,suggested:[{name:'',quantity:1,unit_price:300}],catalogue:[{id:'house',name:'House Agency',unit_price:200}]}]}}}];
  const original=globalThis.fetch;
  globalThis.fetch=vi.fn(async(url,init={})=>{
    if(String(url).endsWith('/workflow-runs/ai-read-run/read')) {
      calls.push({path:String(url),method:init.method,body:JSON.parse(init.body)});
      return new Response(JSON.stringify({by:'model',values:{items:[{product_id:'house',name:'House Agency',quantity:1,unit_price:stated ? price : 200,price_stated:stated}]}}),{status:200,headers:{'Content-Type':'application/json'}});
    }
    if(String(url).endsWith('/workflow-runs/ai-read-run/input')) {
      calls.push({path:String(url),method:init.method,body:JSON.parse(init.body)});
      return new Response(JSON.stringify({run:{id:'ai-read-run',status:'succeeded',summary:'Invoice draft prepared with the requested amount.'}}),{status:200,headers:{'Content-Type':'application/json'}});
    }
    return original(url,init);
  });
  await open();await ask('Create an invoice for Loken Ltd for 300');
  expect(await screen.findByText('What are you charging for? I already have the amount.')).toBeTruthy();
  await ask(text);
  expect(await screen.findByText(new RegExp(`Added:.*${price}`))).toBeTruthy();
  const read=sent(/\/workflow-runs\/ai-read-run\/read$/)[0];
  expect(read.body).toMatchObject({text,field:'items',answers:{items:[{unit_price:300}]}});
  await ask(done);
  expect(await screen.findByText('Invoice draft prepared with the requested amount.')).toBeTruthy();
  expect(sent(/\/workflow-runs\/ai-read-run\/input$/)[0].body.answers.items[0]).toMatchObject({name:'House Agency',unit_price:price});
});

it("keeps the customer and amount while asking only for the sale description",async()=>{
  replies=[{kind:'needs_input',capability:'new_invoice',message:'What should this invoice include?',fields:[
    {key:'customer_name',label:'Customer name',type:'text',required:true,default:'Loken Ltd'},
    {key:'customer_email',label:'Customer email',type:'email',required:false},
    {key:'items',label:'Items',type:'line_items',required:true,suggested:[{name:'',quantity:1,unit_price:300}],catalogue:[{id:'house',name:'House Agency',unit_price:200}]}
  ]},{kind:'answer',conversational:true,message:'Your invoice draft is ready for review.'}];
  await open(); await ask('craete sn invoice for loken ltd for 300');
  await ask('abc@example.test');
  expect(await screen.findByText('What are you charging for? I already have the amount.')).toBeTruthy();
  expect(screen.queryByText(/What's the price for/)).toBeNull();
  await ask('House Agency');
  expect(await screen.findByText('Your invoice draft is ready for review.')).toBeTruthy();
  expect(sent(/\/agent\/requests$/).at(-1).body.params).toMatchObject({customer_name:'Loken Ltd',items:[{name:'House Agency',quantity:1,unit_price:300}]});
});

it.each(["That's all!", "that’s all", "That's all, create it"])("retains a catalogue price and finishes on %s", async (done) => {
  replies=[{kind:'needs_input',capability:'new_invoice',message:'What should this invoice include?',fields:[{key:'items',label:'Items',type:'line_items',required:true,catalogue:[{id:'food',name:'Food',unit_price:0}],suggested:[{product_id:'food',name:'Food',quantity:50,unit_price:''}]}]}, {kind:'answer',conversational:true,message:'Invoice draft prepared.'}];
  await open(); await ask('Create my invoice');
  expect(await screen.findByText(/What's the price for Food/)).toBeTruthy();
  await ask('It’s ₦2,500 each');
  expect(await screen.findByText(/Anything else/)).toBeTruthy();
  await ask(done);
  expect(await screen.findByText('Invoice draft prepared.')).toBeTruthy();
  expect(sent(/\/agent\/requests$/).at(-1).body.params.items[0]).toMatchObject({product_id:'food',quantity:50,unit_price:2500});
});

beforeEach(() => {
  calls = [];
  replies = [{ kind: "answer", message: "Your revenue is steady.", conversational: true }];
  localStorage.setItem("ea_token", "test");
  sessionStorage.clear();
  useAuthStore.setState({ email: "ada@example.test" });
  useWorkspaceStore.setState({ workspaceId: "ws-2", workspaceName: "Apex Consulting Ltd", workspaceCompanyName: "Alchemy Test" });
  clearConversation("ws-2");
  clearConversation("ws-9");
  globalThis.fetch = vi.fn(async (url, init = {}) => {
    const path = String(url);
    const body = typeof init.body === "string" ? JSON.parse(init.body) : null;
    calls.push({ path, method: init.method || "GET", body });
    let out = {};
    if (/\/credits\/features/.test(path)) out = { features: [{ feature_code: "chat_message", credit_cost: 2, enabled: true }] };
    else if (/\/agent\/requests$/.test(path)) out = replies.length > 1 ? replies.shift() : replies[0];
    else if (/\/agent\/memory$/.test(path)) out = { fact: { id: "f1", text: body?.text } };
    return new Response(JSON.stringify(out), { status: 200, headers: { "Content-Type": "application/json" } });
  });
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); });

it("keeps the reply score and loads next steps directly without another AI turn", async () => {
  replies = [{ kind: "answer", conversational: true, message: "Your score is now 46/100.", cards: [
    { type: "score_change", case_id: "funding-1", before: 66, after: 46 },
    { type: "result", case_id: "funding-1" },
  ] }];
  const normalFetch = globalThis.fetch;
  globalThis.fetch = vi.fn(async (url, init) => {
    if (String(url).includes("/agent/readiness-items/funding/funding-1")) {
      calls.push({ path: String(url), method: "GET" });
      return new Response(JSON.stringify({ type: "readiness_tasks", case_id: "funding-1", topic: "funding", title: "Your remaining funding items", items: [{ title: "Confirm the funding date", detail: "A date is needed", code: "C1", section: "funding_goal" }], drafts: [] }), { status: 200 });
    }
    return normalFetch(url, init);
  });
  await act(async () => { render(<BusinessAssistant work={[{ id: "funding-1", kind: "funding", title: "Funding readiness", score: 61, detail: "Shoes loan" }]} />); });
  await ask("Update my funding need");
  expect(await screen.findByText("Funding readiness · 46/100")).toBeTruthy();
  expect(screen.queryByText("Funding readiness · 61/100")).toBeNull();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "See next steps" })); });
  expect(await screen.findByText(/Confirm the funding date/)).toBeTruthy();
  expect(sent(/\/agent\/requests$/)).toHaveLength(1);
  expect(calls.some(call => call.path.includes("/agent/readiness-items/funding/funding-1"))).toBe(true);
});

it("saves a document approval confirmation before showing it, so an immediate refresh retains it",async()=>{
  replies=[{kind:'answer',message:'Invoice ready',cards:[{type:'preview',item:{run_id:'approval-run',approval_id:'approval-current',title:'Invoice',open:true}}]}];
  const original=globalThis.fetch;
  let finishSave, savedMessages;
  globalThis.fetch=vi.fn(async(url,init={})=>{
    const path=String(url);
    if(path.includes('/agent/chat/preview')) return new Response(JSON.stringify({found:true,kind:'send_invoice',approval_id:'approval-current',title:'Invoice',total:350,currency:'GBP'}),{status:200});
    if(path.endsWith('/approve-without-sending')) return new Response(JSON.stringify({message:'Approved. Not sent: add the customer email.'}),{status:200});
    if(init.method==='PUT' && /\/agent\/chats\//.test(path)) {
      const body=JSON.parse(init.body);
      if(body.messages.some(m=>m.content==='Approved. Not sent: add the customer email.')) {
        savedMessages=body.messages;
        return new Promise(resolve=>{finishSave=()=>resolve(new Response(JSON.stringify({id:'chat'}),{status:200}));});
      }
    }
    return original(url,init);
  });
  await open(); await ask('Approve this test invoice');
  fireEvent.click(await screen.findByRole('button',{name:'Approve',exact:true}));
  await waitFor(()=>expect(finishSave).toBeTypeOf('function'));
  expect(screen.queryByText('Approved. Not sent: add the customer email.')).toBeNull();
  expect(savedMessages.at(-1).content).toBe('Approved. Not sent: add the customer email.');
  await act(async()=>{finishSave();});
  expect(await screen.findByText('Approved. Not sent: add the customer email.')).toBeTruthy();
});

it("offers concrete services for eligibility gaps when the agent omitted actions",async()=>{
  replies=[{kind:"answer",conversational:true,message:"Your stock loan is at 65/100. Traction is unfinished. There are no sales or customer enquiries yet. The next step is to test customer demand."}];
  await open(); await ask("Review my funding eligibility");
  expect(await screen.findByRole("button",{name:"Research my customers"})).toBeTruthy();
  expect(sent(/\/agent\/requests$/)).toHaveLength(1);
});

async function open() {
  // The Agent Centre's chat: always open there (the owner, 27 Oct)
  await act(async () => { render(<BusinessAssistant />); });
  if (vi.isFakeTimers()) await act(async () => { await vi.advanceTimersByTimeAsync(0); });
}
async function ask(text) {
  fireEvent.change(screen.getByPlaceholderText(/Ask EnterprateAI anything/), { target: { value: text } });
  if (vi.isFakeTimers()) {
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByRole('button',{name:'Send',exact:true}).disabled).toBe(false);
  } else await waitFor(()=>expect(screen.getByRole('button',{name:'Send',exact:true}).disabled).toBe(false));
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Send" })); });
}
const sent = (pattern) => calls.filter((c) => c.method === "POST" && pattern.test(c.path));

it("retries a temporarily unavailable acknowledgement with the same message identifier", async () => {
  vi.useFakeTimers();
  const normalFetch = globalThis.fetch;
  let attempts = 0;
  globalThis.fetch = vi.fn(async (url, init = {}) => {
    if (String(url).endsWith("/agent/requests")) {
      calls.push({ path: String(url), method: "POST", body: JSON.parse(init.body) });
      attempts += 1;
      if (attempts < 3) return new Response(JSON.stringify({ code: "service_unavailable", detail: "Try shortly" }), { status: 503 });
      return new Response(JSON.stringify({ kind: "answer", message: "Your funding request is ready." }), { status: 200 });
    }
    return normalFetch(url, init);
  });
  try {
    await open();
    await ask("What funding options do I have?");
    await act(async () => { await vi.advanceTimersByTimeAsync(3500); });
    expect(screen.getByText("Your funding request is ready.")).toBeTruthy();
    const requests = sent(/\/agent\/requests$/);
    expect(requests).toHaveLength(3);
    expect(new Set(requests.map(request => request.body.client_request_id)).size).toBe(1);
  } finally { vi.useRealTimers(); }
});

it("recovers an accepted reply when every POST acknowledgement is lost", async () => {
  vi.useFakeTimers();
  const normalFetch = globalThis.fetch;
  globalThis.fetch = vi.fn(async (url, init = {}) => {
    if (String(url).endsWith("/agent/requests")) {
      calls.push({ path: String(url), method: "POST", body: JSON.parse(init.body) });
      return new Response(JSON.stringify({ code: "service_unavailable" }), { status: 503 });
    }
    if (/\/agent\/replies\/by-request\//.test(String(url))) {
      return new Response(JSON.stringify({ state: "complete", job_id: "accepted-once", result: {
        kind: "answer", message: "Your original funding request is ready."
      } }), { status: 200 });
    }
    return normalFetch(url, init);
  });
  try {
    await open();
    await ask("Use the funding answers I already gave");
    const stored = JSON.parse(sessionStorage.getItem("ea:agent:pending-reply:ws-2:ada@example.test"));
    expect(stored.request_id).toBe(sent(/\/agent\/requests$/)[0].body.client_request_id);
    expect(JSON.stringify(stored)).not.toContain("funding answers");
    await act(async () => { await vi.advanceTimersByTimeAsync(3500); });
    expect(screen.getByText("Your original funding request is ready.")).toBeTruthy();
    expect(sent(/\/agent\/requests$/)).toHaveLength(3);
    expect(new Set(sent(/\/agent\/requests$/).map(r => r.body.client_request_id)).size).toBe(1);
  } finally { vi.useRealTimers(); }
});

it("recovers after refresh using only the original request identifier", async () => {
  sessionStorage.setItem("ea:agent:pending-reply:ws-2:ada@example.test", JSON.stringify({ request_id: "lost-post" }));
  const normalFetch = globalThis.fetch;
  globalThis.fetch = vi.fn(async (url, init = {}) => /\/agent\/replies\/by-request\/lost-post$/.test(String(url))
    ? new Response(JSON.stringify({ state: "complete", job_id: "recovered", user_message: "Loan needed by March",
      chat_id: "original-chat", result: { kind: "answer", message: "Your March deadline is retained." } }), { status: 200 })
    : normalFetch(url, init));
  await open();
  expect(await screen.findByText("Your March deadline is retained.")).toBeTruthy();
  expect(screen.getByText("Loan needed by March")).toBeTruthy();
  expect(sent(/\/agent\/requests$/)).toHaveLength(0);
});

it("shows the saved follow-up while its recovered reply is still pending", async () => {
  sessionStorage.setItem("ea:agent:pending-reply:ws-2:ada@example.test", JSON.stringify({ job_id: "pending-edit" }));
  const normalFetch = globalThis.fetch;
  let complete = false;
  globalThis.fetch = vi.fn(async (url, init = {}) => {
    const path = String(url);
    if ((!init.method || init.method === "GET") && path.endsWith("/agent/chats")) {
      return new Response(JSON.stringify({ items: [{ id: "another-chat", at: "2099-01-01T00:00:00Z" }] }), { status: 200 });
    }
    if ((!init.method || init.method === "GET") && path.endsWith("/agent/chats/another-chat")) {
      return new Response(JSON.stringify({ id: "another-chat", messages: [{ role: "user", content: "Show my stock levels" }] }), { status: 200 });
    }
    if ((!init.method || init.method === "GET") && path.endsWith("/agent/chats/original-chat")) {
      return new Response(JSON.stringify({ id: "original-chat", messages: [{ role: "user", content: "Quote for 40 meals" }] }), { status: 200 });
    }
    if (path.endsWith("/agent/replies/pending-edit")) return new Response(JSON.stringify({ state: complete ? "complete" : "pending", job_id: "pending-edit",
      user_message: "Make that 60 meals instead, with no VAT", chat_id: "original-chat",
      ...(complete ? { result: { kind: "answer", message: "Your quotation now totals £1,500." } } : {}) }), { status: 200 });
    return normalFetch(url, init);
  });
  await open();
  expect(await screen.findByText("Make that 60 meals instead, with no VAT")).toBeTruthy();
  expect(screen.getByText("Quote for 40 meals")).toBeTruthy();
  expect(screen.queryByText("Show my stock levels")).toBeNull();
  expect(screen.getByRole("progressbar")).toBeTruthy();
  expect(screen.queryByText("Your quotation now totals £1,500.")).toBeNull();
  complete = true;
  expect(await screen.findByText("Your quotation now totals £1,500.", {}, { timeout: 4000 })).toBeTruthy();
  expect(screen.getAllByText("Make that 60 meals instead, with no VAT")).toHaveLength(1);
  expect(sent(/\/agent\/requests$/)).toHaveLength(0);
});

it("lets the owner review a failed saved message before choosing to send again", async () => {
  sessionStorage.setItem("ea:agent:pending-reply:ws-2:ada@example.test", JSON.stringify({ job_id: "failed-job" }));
  const normalFetch = globalThis.fetch;
  globalThis.fetch = vi.fn(async (url, init = {}) => /\/agent\/replies\/failed-job$/.test(String(url))
    ? new Response(JSON.stringify({ state: "failed", user_message: "Keep the March funding deadline", chat_id: "original-chat",
      message: "The reply was interrupted." }), { status: 200 }) : normalFetch(url, init));
  await open();
  const retry = await screen.findByRole("button", { name: "Edit and retry" });
  fireEvent.click(retry);
  expect(screen.getByPlaceholderText(/Ask EnterprateAI anything/).value).toBe("Keep the March funding deadline");
  expect(document.activeElement).toBe(screen.getByRole("textbox", { name: "Message" }));
  expect(sent(/\/agent\/requests$/)).toHaveLength(0);
});

it("automatically restores a completed task's review card behind an interrupted reply", async () => {
  sessionStorage.setItem("ea:agent:pending-reply:ws-2:ada@example.test",JSON.stringify({job_id:"failed-job"}));
  const original=globalThis.fetch;
  const result={kind:"workflow",run:{id:"finished-validation",status:"succeeded",summary:"Validation finished at 45/100.",review:{draft_id:"saved-validation",title:"Shoe polishing",open:true}}};
  globalThis.fetch=vi.fn(async(url,init={})=>{
    const path=String(url);
    let body;
    if (/\/agent\/replies\/failed-job$/.test(path)) body={state:"failed",user_message:"Start the idea validation",chat_id:"original-chat",message:"The reply was interrupted."};
    else if(path.includes("/agent/chat/recovered-results")) body={items:[{job_id:"failed-job",user_message:"Start the idea validation",result}]};
    else if(path.includes("/agent/chat/preview")) body={found:true,draft_id:"saved-validation",title:"Shoe polishing",text:"# Validation result\n\nScore: 45/100",editable:false};
    return body ? new Response(JSON.stringify(body),{status:200}) : original(url,init);
  });
  await open();
  expect(await screen.findByText("Score: 45/100")).toBeTruthy();
  expect(screen.getByRole("button",{name:"Approve",exact:true})).toBeTruthy();
  expect(sent(/\/agent\/requests$/)).toHaveLength(0);
});

it("does not carry a late reply into another signed-in account", async () => {
  let complete;
  const normalFetch = globalThis.fetch;
  globalThis.fetch = vi.fn(async (url, init = {}) => {
    if (String(url).endsWith("/agent/requests")) return new Response(JSON.stringify({ kind: "pending_reply", job_id: "private-job" }), { status: 200 });
    if (/\/agent\/replies\/private-job$/.test(String(url))) return new Promise(resolve => { complete = resolve; });
    return normalFetch(url, init);
  });
  const pending = submitAgentRequest({ businessId: "ws-2", text: "Private funding details", background: true });
  await waitFor(() => expect(complete).toBeTypeOf("function"));
  useAuthStore.setState({ email: "another@example.test" });
  complete(new Response(JSON.stringify({ state: "complete", result: { kind: "answer", message: "Private old reply" } }), { status: 200 }));
  await expect(pending).rejects.toMatchObject({ code: "AGENT_REPLY_CONTEXT_CHANGED" });
  expect(getConversation("ws-2")).toEqual([]);
});

it("stops an endlessly pending reply check without losing the saved request or resubmitting", async () => {
  vi.useFakeTimers();
  const normalFetch = globalThis.fetch;
  globalThis.fetch = vi.fn(async (url, init = {}) => {
    if (String(url).endsWith("/agent/requests")) {
      calls.push({ path: String(url), method: "POST", body: JSON.parse(init.body) });
      return new Response(JSON.stringify({ kind: "pending_reply", job_id: "long-running" }), { status: 200 });
    }
    if (/\/agent\/replies\/long-running$/.test(String(url))) return new Response(JSON.stringify({ state: "pending" }), { status: 200 });
    return normalFetch(url, init);
  });
  try {
    await open();
    await ask("Check the saved funding work");
    await act(async () => { await vi.advanceTimersByTimeAsync(241000); });
    expect(screen.getByRole("button", { name: "Check reply" })).toBeTruthy();
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(sent(/\/agent\/requests$/)).toHaveLength(1);
    expect(JSON.parse(sessionStorage.getItem("ea:agent:pending-reply:ws-2:ada@example.test")).job_id).toBe("long-running");
  } finally { vi.useRealTimers(); }
});

it.each([{}, { state: "complete", result: null }, { state: "complete", result: [] }, { state: "complete", result: {} }])("keeps recovery available when the saved reply response has an invalid shape: %j", async (invalid) => {
  sessionStorage.setItem("ea:agent:pending-reply:ws-2:ada@example.test", JSON.stringify({ job_id: "invalid" }));
  const normalFetch = globalThis.fetch;
  globalThis.fetch = vi.fn(async (url, init = {}) => /\/agent\/replies\/invalid$/.test(String(url))
    ? new Response(JSON.stringify(invalid), { status: 200 }) : normalFetch(url, init));
  await open();
  expect(await screen.findByRole("button", { name: "Check reply" })).toBeTruthy();
  expect(screen.queryByRole("progressbar")).toBeNull();
  expect(sent(/\/agent\/requests$/)).toHaveLength(0);
});

it("automatically reconnects after more than three failed reply checks without resubmitting", async () => {
  vi.useFakeTimers();
  const fetchNormally = globalThis.fetch;
  let checks = 0;
  globalThis.fetch = vi.fn(async (url, init = {}) => {
    if (/\/agent\/requests$/.test(String(url))) {
      calls.push({ path: String(url), method: "POST", body: JSON.parse(init.body) });
      return new Response(JSON.stringify({ kind: "pending_reply", job_id: "reconnecting" }), { status: 200 });
    }
    if (/\/agent\/replies\/reconnecting$/.test(String(url))) {
      checks += 1;
      if (checks <= 4) return new Response(JSON.stringify({ detail: "Temporarily unavailable" }), { status: 503 });
      return new Response(JSON.stringify({ state: "complete", result: { kind: "answer", message: "Your earlier deadline is recovered." } }), { status: 200 });
    }
    return fetchNormally(url, init);
  });
  try {
    await open();
    await ask("I already answered");
    await act(async () => { await vi.advanceTimersByTimeAsync(13000); });
    expect(screen.getByRole("progressbar")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Check reply" })).toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(8000); });
    expect(screen.getByText("Your earlier deadline is recovered.")).toBeTruthy();
    expect(sent(/\/agent\/requests$/)).toHaveLength(1);
  } finally { vi.useRealTimers(); }
});

it("keeps clarification answers relevant and lets the owner type a different answer", async () => {
  replies = [{ kind: "answer", quick: true, message: "Did you mean no revenue, or no funding yet?",
    actions: ["No revenue yet", "No funding yet"].map(label => ({ label, prompt: label, kind: "explain", answers_question: true })) }];
  await open();
  await ask("None yet");
  expect(await screen.findByRole("button", { name: "No revenue yet" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "No funding yet" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "I need funding" })).toBeNull();
  replies = [{ kind: "answer", message: "Thanks, I'll use your explanation." }];
  await ask("I meant that this new project has no customers yet");
  expect(sent(/\/agent\/requests$/).at(-1).body.text).toBe("I meant that this new project has no customers yet");
});

it("hides old general suggestions when the reply asks a clarification", async () => {
  replies = [{ kind: "answer", quick: true, message: "What do you mean by none yet?",
    actions: [{ label: "Restart the loan", prompt: "Restart the loan", kind: "explain" }] }];
  await open();
  await ask("None yet");
  expect(await screen.findByText("What do you mean by none yet?")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Restart the loan" })).toBeNull();
  expect(screen.queryByRole("group", { name: "Suggested actions" })).toBeNull();
});

it("keeps thinking after handover while a background reply is pending, then displays it once", async () => {
  vi.useFakeTimers();
  const fetchNormally = globalThis.fetch;
  let checks = 0;
  globalThis.fetch = vi.fn(async (url, init = {}) => {
    if (/\/agent\/requests$/.test(String(url))) {
      calls.push({ path: String(url), method: "POST", body: JSON.parse(init.body) });
      return new Response(JSON.stringify({ kind: "pending_reply", job_id: "funding-reply" }), { status: 200 });
    }
    if (/\/agent\/replies\/funding-reply$/.test(String(url))) return new Response(JSON.stringify(++checks === 1
      ? { state: "pending" } : { state: "complete", result: { kind: "answer", message: "I have your NGN 1m food loan details." } }), { status: 200 });
    return fetchNormally(url, init);
  });
  const words = "I need funding: NGN 1m for food, a loan, March next year. The business is trading.";
  window.history.replaceState(null, "", `/agent?chat=${encodeURIComponent(words)}`);
  try {
    await open();
    expect(screen.getByText("Thinking…")).toBeTruthy();
    expect(screen.getByRole("progressbar")).toBeTruthy();
    expect(sent(/\/agent\/requests$/)[0].body.text).toBe(words);
    await act(async () => { await vi.advanceTimersByTimeAsync(1500); });
    expect(screen.getByText("I have your NGN 1m food loan details.")).toBeTruthy();
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(sent(/\/agent\/requests$/)).toHaveLength(1);
  } finally { vi.useRealTimers(); window.history.replaceState(null, "", "/"); }
});

it("resumes a saved pending reply after refresh without submitting the funding request again", async () => {
  sessionStorage.setItem("ea:agent:pending-reply:ws-2:ada@example.test", JSON.stringify({ job_id: "saved-reply" }));
  const fetchNormally = globalThis.fetch;
  globalThis.fetch = vi.fn(async (url, init) => /\/agent\/replies\/saved-reply$/.test(String(url))
    ? new Response(JSON.stringify({ state: "complete", user_message: "My food loan request", chat_id: "original-chat",
      result: { kind: "answer", message: "Your saved funding reply is ready." } }), { status: 200 }) : fetchNormally(url, init));
  await open();
  expect(await screen.findByText("Your saved funding reply is ready.")).toBeTruthy();
  expect(screen.getByText("My food loan request")).toBeTruthy();
  expect(sent(/\/agent\/requests$/)).toHaveLength(0);
});

it("shows thinking with progress until a delayed answer arrives", async () => {
  const fetchNormally = globalThis.fetch;
  let finish;
  globalThis.fetch = vi.fn((url, init) => /\/agent\/requests$/.test(String(url))
    ? new Promise(resolve => { finish = resolve; }) : fetchNormally(url, init));
  await open();
  await ask("What funding options do I have?");
  expect(screen.getByText("Thinking…")).toBeTruthy();
  expect(screen.getByRole("progressbar")).toBeTruthy();
  await act(async () => { finish(new Response(JSON.stringify({ kind: "answer", message: "Here are your funding options.", conversational: true }),
    { status: 200, headers: { "Content-Type": "application/json" } })); });
  expect(await screen.findByText("Here are your funding options.")).toBeTruthy();
  expect(screen.queryByRole("progressbar")).toBeNull();
});

it("the upload quick action opens the chat picker and follows the selected business", async () => {
  await open();
  const picker = document.querySelector("[data-chat-file]");
  const click = vi.spyOn(picker, "click");
  act(() => { window.dispatchEvent(new CustomEvent("ea:chat-upload")); });
  expect(screen.getByRole("menuitem",{name:/Upload a document/})).toBeTruthy();
  fireEvent.click(screen.getByRole("menuitem",{name:/Upload a document/}));
  expect(click).toHaveBeenCalledTimes(1);
  act(() => { useWorkspaceStore.setState({ workspaceId: "ws-9" }); });
  const file = new File(["Revenue,300"], "figures.csv", { type: "text/csv" });
  await act(async () => { fireEvent.change(picker, { target: { files: [file] } }); });
  expect(sent(/\/agent\/chat\/attach$/).at(-1).path).toContain("/businesses/ws-9/");
  expect(screen.getByText("Attached figures.csv")).toBeTruthy();
});

function ChatLocation() { return <p data-testid="chat-location">{useLocation().pathname}</p>; }

it("old checklist links list the items in chat and each item continues there", async () => {
  replies = [{ kind: "answer", message: "Nine things remain.", actions: [{ label: "See all 9", to: "/funding/case?tab=overview" }] },
    { kind: "answer", message: "Here are the remaining items.", cards: [{ type: "readiness_tasks", case_id: "case", topic: "funding", title: "Your remaining funding items", items: [{ title: "Confirm your target amount" }] }] },
    { kind: "answer", message: "What amount would you like to confirm?" }];
  render(<MemoryRouter initialEntries={["/agent"]}><BusinessAssistant waiting={{ count: 0, items: [] }} /><ChatLocation /></MemoryRouter>);
  await ask("Update my case");
  await act(async () => { fireEvent.click(await screen.findByRole("button", { name: "See all 9" })); });
  expect(await screen.findByText("1. Confirm your target amount")).toBeTruthy();
  expect(screen.getByRole("button", { name: "I’ll fill it myself" })).toBeTruthy();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Help me fill this" })); });
  expect(sent(/\/draft-item$/)).toHaveLength(1);
  expect(sent(/\/draft-item$/)[0].body.title).toBe("Confirm your target amount");
  expect(sent(/\/agent\/requests$/)).toHaveLength(2);
  expect(screen.getByTestId("chat-location").textContent).toBe("/agent");
});

it("sidebar navigation remembers the current conversation for the return action", async () => {
  window.history.replaceState(null, "", "/agent");
  render(<MemoryRouter initialEntries={["/agent"]}><BusinessAssistant waiting={{ count: 0, items: [] }} /><ChatLocation /></MemoryRouter>);
  await act(async () => {
    window.dispatchEvent(new CustomEvent("ea:chat-navigate", { detail: { to: "/integrations" } }));
  });
  expect(screen.getByTestId("chat-location").textContent).toBe("/integrations");
  const back = JSON.parse(sessionStorage.getItem("ea_came_from"));
  expect(back).toMatchObject({ to: "/agent", opens: "/integrations", name: "Agent Centre" });
  expect(typeof back.chat).toBe("string");
  expect(back.chat.length).toBeGreaterThan(0);
  window.history.replaceState(null, "", "/");
});

it.each([["more_customers", "customers"], ["business_risks", "risks"], ["price_offer", "pricing"]])("%s check is delegated without adding a second chat composer", async (goal_key, page) => {
  replies = [{ kind: "check", goal_key, said: "Help me with this check" },
    { kind: "answer", conversational: true, message: "I checked your records. What would you like to improve first?", actions: [] }];
  render(<MemoryRouter initialEntries={["/agent"]}><BusinessAssistant waiting={{ count: 0, items: [] }} /><ChatLocation /></MemoryRouter>);
  await ask("Help me with this check");
  expect(await screen.findByText("I checked your records. What would you like to improve first?")).toBeTruthy();
  expect(sent(/\/agent\/requests$/).at(-1).body).toMatchObject({ page, text: "Help me with this check" });
  expect(document.querySelector("[data-panel-chat]")).toBeNull();
  expect(screen.getAllByPlaceholderText(/Ask EnterprateAI anything/)).toHaveLength(1);
  expect(screen.getByTestId("chat-location").textContent).toBe("/agent");
});

it.each([
  ["funding", "I need funding", "/funding/f1?tab=assistant"],
  ["launch", "Help me launch my product", "/launch/l1?tab=assistant"],
  ["idea", "Help me explore my idea", "/check/idea?tab=assistant"],
])("%s specialist replies and follow-ups remain in the main conversation", async (kind, request, handover) => {
  replies = [
    { kind: "answer", conversational: true, case_id: "case-1", handover, message: `Here is your ${kind} result.`,
      actions: [{ label: "Explain the next step", kind: "explain", prompt: "What does that mean?" }] },
    { kind: "answer", conversational: true, message: "Here is what that step means." },
    { kind: "answer", conversational: true, message: "Let's prepare the quotation. Who is it for?" },
  ];
  render(<MemoryRouter initialEntries={["/agent"]}><BusinessAssistant waiting={{ count: 0, items: [] }} /><ChatLocation /></MemoryRouter>);
  await ask(request);
  expect(await screen.findByText(`Here is your ${kind} result.`)).toBeTruthy();
  expect(screen.getByTestId("chat-location").textContent).toBe("/agent");
  expect(calls.some(call => /readiness-question|\/chats\/case-/.test(call.path))).toBe(false);
  await ask("What does that mean?");
  expect(await screen.findByText("Here is what that step means.")).toBeTruthy();
  expect(sent(/\/agent\/requests$/).at(-1).body.history).toEqual(expect.arrayContaining([
    { role: "user", content: request }, { role: "assistant", content: `Here is your ${kind} result.` },
  ]));
  await ask("Draft a quotation instead");
  expect(await screen.findByText("Let's prepare the quotation. Who is it for?")).toBeTruthy();
  expect(screen.getByTestId("chat-location").textContent).toBe("/agent");
});

describe("the chat bubble is the Agent", () => {
  it("uses the business name the rest of the app shows, and never says what an answer costs", async () => {
    await open();
    expect(screen.getAllByText(/Alchemy Test/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/Apex Consulting/)).toBeNull();
    expect(document.body.textContent).not.toMatch(/credit/i);
  });

  it("sends every message to the Agent, for the business on screen, and never to a second chat", async () => {
    await open();
    const refreshed = vi.fn();
    window.addEventListener("ea:credits:refresh", refreshed);
    await ask("How is my revenue?");
    expect(await screen.findByText("Your revenue is steady.")).toBeTruthy();
    expect(sent(/\/agent\/requests$/)[0].body).toMatchObject({ business_id: "ws-2", text: "How is my revenue?", history: [{ role: "assistant", content: expect.any(String) }] });
    expect(calls.some((c) => /business-assistant/.test(c.path))).toBe(false);
    expect(refreshed).toHaveBeenCalled();
    window.removeEventListener("ea:credits:refresh", refreshed);
  });

  it("sends the conversation so far with each message, so turn three still has turn one", async () => {
    replies = [{ kind: "answer", message: "Noted: Bluebell." }, { kind: "answer", message: "You're welcome." }, { kind: "answer", message: "Bluebell." }];
    await open();
    await ask("My van is called Bluebell.");
    await screen.findByText("Noted: Bluebell.");
    await ask("Thanks");
    await screen.findByText("You're welcome.");
    await ask("And the name of my van was?");
    await waitFor(() => expect(sent(/\/agent\/requests$/).length).toBe(3));
    expect(sent(/\/agent\/requests$/)[2].body.history).toEqual([
      { role: "assistant", content: expect.any(String) },
      { role: "user", content: "My van is called Bluebell." }, { role: "assistant", content: "Noted: Bluebell." },
      { role: "user", content: "Thanks" }, { role: "assistant", content: "You're welcome." }]);
  });

  it("keeps the conversation per business, and a new conversation starts clean", async () => {
    await open();
    await ask("How is my revenue?");
    await screen.findByText("Your revenue is steady.");
    expect(getConversation("ws-2").length).toBe(3);
    expect(getConversation("ws-9")).toEqual([]);                          // another business sees none of it
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "New conversation" })); });
    expect(getConversation("ws-2")).toEqual([]);
    expect(screen.queryByText("Your revenue is steady.")).toBeNull();
    await ask("Anything new?");
    await waitFor(() => expect(sent(/\/agent\/requests$/).length).toBe(2));
    expect(sent(/\/agent\/requests$/)[1].body.history).toEqual([{ role: "assistant", content: expect.any(String) }]);
  });

  it("says exactly what is blocking it: credits, or the plan, with the way to upgrade", async () => {
    replies = [{ kind: "blocked", upgrade: true, reason_codes: ["credits_exhausted"], message: "This needs 2 credits; you have 0. Top up." }];
    await open();
    await ask("How is my revenue?");
    expect(await screen.findByText("This needs 2 credits; you have 0. Top up.")).toBeTruthy();
    expect(screen.getByText("See plans").getAttribute("href")).toBe("/pricing");
    cleanup();
    replies = [{ kind: "blocked", upgrade: true, reason_codes: ["plan_capability"], message: "Upgrade to use the Agent for this. Enquiry to Quote is included from the Starter plan." }];
    await open();
    await ask("Prepare a quotation for BrightTech");
    expect(await screen.findByText(/Upgrade to use the Agent for this\./)).toBeTruthy();
  });

  it("shows a finished task as a result with links to what it made, and several tasks as several replies", async () => {
    replies = [{ kind: "multi", results: [
      { kind: "workflow", run: { id: "run-1", status: "succeeded", summary: "If you lost QA Round Six, monthly revenue would fall by 66.7%.", next_action: "I'll keep watching.",
                                 outcome: { links: [{ label: "Full scenario in Simulation", to: "/simulation" }] } } },
      { kind: "workflow", run: { id: "run-2", status: "awaiting_approval", summary: "Prepared a reminder for INV-7." } }] }];
    await open();
    await ask("What if I lose QA Round Six and then chase INV-7");
    expect(await screen.findByText(/monthly revenue would fall by 66\.7%\. I'll keep watching\./)).toBeTruthy();
    expect(screen.getByRole("button",{name:"Full scenario in Simulation"})).toBeTruthy();
    expect(screen.getByText(/Prepared a reminder for INV-7\. It's in Needs Approval: nothing is sent until you approve it\./)).toBeTruthy();
    expect(screen.queryByText(/Open Simulation/)).toBeNull();
  });

  it("remembers a fact only after the owner presses Save", async () => {
    replies = [{ kind: "remember", fact: "we close at 5pm", can_save: true, message: "Shall I remember this for this business? “we close at 5pm”" }];
    await open();
    await ask("remember that we close at 5pm");
    expect(await screen.findByText(/Shall I remember this/)).toBeTruthy();
    expect(sent(/agent\/memory$/).length).toBe(0);
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save" })); });
    await waitFor(() => expect(sent(/businesses\/ws-2\/agent\/memory$/)[0].body).toEqual({ text: "we close at 5pm" }));
    expect(await screen.findByText(/Saved\. I'll remember/)).toBeTruthy();
  });

  it("puts any reply into words", () => {
    expect(replyText({ kind: "workflow", runs: [{}, {}], run: {} })).toMatch(/I've started 2 tasks/);
    expect(replyText({ kind: "answer", message: "A", evidence: [{ label: "L", value: "V" }], source: "S" })).toBe("A\n\n• L: V\n\nS");
    expect(replyText(null)).toBe("");
  });
});

describe("a task's questions", () => {
  it("are asked in the chat with their options as buttons, never in a dialog", async () => {
    replies = [{ kind: "needs_input", capability: "business_plan_draft", params: { existing_plan: "new", plan_for: "new", idea: "yam farming" },
      message: "Happy to draft your business plan. One quick question so it fits.",
      fields: [{ key: "purpose", label: "Who will read it?", type: "choice", options: [{ value: "investors", label: "Investors, to raise funding" }, { value: "planning", label: "Me and my team, to plan" }] }] },
    { kind: "answer", message: "Drafting it now.", conversational: true }];
    await open();
    await ask("new one...yam farming");
    expect(await screen.findByText(/One quick question so it fits\. Who will read it\?/)).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Me and my team, to plan" })); });
    await waitFor(() => expect(sent(/\/agent\/requests$/).at(-1).body).toMatchObject({ capability: "business_plan_draft",
      params: { existing_plan: "new", plan_for: "new", idea: "yam farming", purpose: "planning" } }));
  });
});

describe("asking again", () => {
  it("gets its answer again; only a questioned answer is not repeated", async () => {
    replies = [{ kind: "answer", message: "You have 5 business plans. Open one, or create a new one?", conversational: true }];
    await open();
    await ask("I need a business plan");
    await ask("I need business plan");
    await waitFor(() => expect(screen.getAllByText("You have 5 business plans. Open one, or create a new one?").length).toBe(2));
    expect(screen.queryByText(/I've said that already/)).toBeNull();
    await ask("but you said I only have 3");
    expect(await screen.findByText(/I've said that already/)).toBeTruthy();
  });
});

describe("a priced task", () => {
  it.each(['idea_validation','business_plan_draft','market_size'])("retains the original request when reopening a legacy %s price confirmation",async(capability)=>{
    localStorage.removeItem('ea_chat_fresh:ws-2');
    const text='Validate a new idea: mobile bicycle repairs for commuters in Leeds, separate from consulting.';
    const original=globalThis.fetch;
    globalThis.fetch=vi.fn(async(url,init={})=>{
      if(String(url).endsWith('/agent/chats') && (!init.method || init.method==='GET')) return new Response(JSON.stringify({items:[{id:'quoted-chat',at:'2026-12-03T09:00:00Z'}]}),{status:200});
      if(String(url).endsWith('/agent/chats/quoted-chat') && (!init.method || init.method==='GET')) return new Response(JSON.stringify({id:'quoted-chat',messages:[
        {role:'user',content:text}, {role:'assistant',content:'It costs 25 credits.',confirm:{capability,params:{depth:'comprehensive'}},prompts:[{label:'Start',prompt:'Start'}]}]}),{status:200});
      return original(url,init);
    });
    await open();
    fireEvent.click(await screen.findByRole('button',{name:'Start',exact:true}));
    await waitFor(()=>expect(sent(/\/agent\/requests$/).at(-1)?.body).toMatchObject({capability,text,confirmed:true,source_channel:'text',chat_id:'quoted-chat'}));
    expect(sent(/\/agent\/requests$/)).toHaveLength(1);
  });

  it("says its price with Start in the chat, and go ahead starts it, confirmed", async () => {
    replies = [{ kind: "needs_confirmation", reason_codes: ["price_confirmation_required"], capability: "business_plan_draft", price: 40, balance: 254,
      params: { existing_plan: "new", purpose: "investors" }, message: "I'll write your business plan, for investors. It costs 40 credits, and you have 254." },
    { kind: "answer", message: "Drafting it now.", conversational: true }];
    await open();
    await ask("business plan for investors");
    expect(await screen.findByRole("button", { name: "Start" })).toBeTruthy();
    await ask("go ahead");
    await waitFor(() => expect(sent(/\/agent\/requests$/).at(-1).body).toMatchObject({ capability: "business_plan_draft", confirmed: true,
      text: "business plan for investors", source_channel: "text", params: { existing_plan: "new", purpose: "investors" } }));
    expect(screen.queryByRole("button", { name: "Not now" })).toBeNull();      // its buttons go once it is answered
  });
});

describe("a draft made by a task", () => {
  it("shows a saved validation result here with approve, edit inputs and reject controls", async () => {
    replies=[{kind:"workflow",run:{id:"validation-run",status:"succeeded",summary:"Validation finished at 45/100.",review:{draft_id:"validation-draft",run_id:"validation-run",title:"Shoe polishing service",open:true}}}];
    const original=globalThis.fetch;
    globalThis.fetch=vi.fn(async(url,init)=>String(url).includes("/agent/chat/preview")
      ? new Response(JSON.stringify({found:true,kind:"idea_validation",draft_id:"validation-draft",title:"Shoe polishing service",text:"# Shoe polishing service\n\nScore: 45/100\n\nTest customer demand.",editable:false,edit_to:"/validation?history_id=saved&history_type=v4_validation"}),{status:200})
      : original(url,init));
    await open();await ask("Show my validation result");
    expect(await screen.findByText(/Test customer demand/)).toBeTruthy();
    expect(screen.getByRole("button",{name:"Approve",exact:true})).toBeTruthy();
    expect(screen.getByRole("button",{name:"Edit inputs"})).toBeTruthy();
    expect(screen.getByRole("button",{name:"Reject",exact:true})).toBeTruthy();
    expect(sent(/\/agent\/requests$/)).toHaveLength(1);
  });
  it("is shown in the chat to approve, edit or reject, with its full page a link away", async () => {
    const original=globalThis.fetch;
    globalThis.fetch=vi.fn(async(url,init)=>String(url).includes("/agent/chat/preview")
      ? new Response(JSON.stringify({found:true,draft_id:"d1",title:"yam farming",text:"# Business plan",editable:true}),{status:200})
      : original(url,init));
    replies = [{ kind: "workflow", run: { id: "run1", status: "succeeded", title: "Business Plan Draft",
      outcome: { plan: { title: "yam farming" }, links: [{ label: "draft business plan", to: "/blueprint?tab=business-plans&review=d1" }] } },
      message: "Your business plan is ready to review." }];
    await open();
    await ask("business plan for yam farming");
    expect(await screen.findByRole("button", { name: "Approve" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Reject" })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Open full page/ })).toBeTruthy();
    expect(screen.queryByRole("link", { name: /See details/ })).toBeNull();
  });
});

describe("a task's questions in the chat", () => {
  it("never says Working on it while asking, and a typed new customer's name is not asked again", async () => {
    const q = { question: "Which customer is it for?", fields: [
      { key: "customer_id", label: "Customer", type: "customer", required: true, new_label: "+ New customer", options: [{ value: "c1", label: "Malachy" }] },
      { key: "customer_name", label: "Customer name", type: "text", required: true, default: "", show_if: { customer_id: "new" } },
      { key: "customer_email", label: "Customer email", type: "email", required: false, default: "", show_if: { customer_id: "new" } }] };
    replies = [{ kind: "needs_input", capability: "new_invoice", params: {}, message: "Which customer is it for?", fields: q.fields }];
    await open();
    await ask("I need an invoice");
    await ask("carl");
    expect(await screen.findByText(/customer's email address/i)).toBeTruthy();
    expect(screen.queryByText(/customer's name/i)).toBeNull();      // "carl" is the name already
    expect(screen.queryByText("Working on it…")).toBeNull();
    expect(screen.getByRole("button", { name: "Skip" })).toBeTruthy();      // optional: a chip to skip it
  });
});

it("a free check from the landing page runs here and shows its result in the chat", async () => {
  sessionStorage.setItem("ea:chat:review", JSON.stringify({ sessionId: "s1", message: "Working on getting more customers now. One moment." }));
  const earlier = globalThis.fetch;
  const asked = [];
  globalThis.fetch = vi.fn(async (url, init) => {
    const path = String(url).replace(/^https?:\/\/[^/]+/, "");
    asked.push(path);
    const json = (out) => new Response(JSON.stringify(out), { status: 200, headers: { "Content-Type": "application/json" } });
    if (/\/task-sessions\/s1\/prepare$/.test(path)) return json({ first_value: true, goal_key: "more_customers", handoff: { to: "/dashboard" } });
    if (/\/task-sessions\/s1\/first-value$/.test(path)) return json({ result: { assessment_type: "customers_initial", headline: "Getting more customers", score: 30, evidence_coverage: 25, band: "Not ready yet", currency_sign: "£", key_numbers: [], gaps: { failed: [], early: [], unknown: [] }, strengths: [], blockers: [], metrics: [], criteria: [], free_next_actions: [], premium_gate: { allowed: true } } });
    return earlier(url, init);
  });
  await act(async () => { render(<MemoryRouter><BusinessAssistant /></MemoryRouter>); });
  await waitFor(() => expect(document.querySelector("[data-chat-first-value]")).toBeTruthy());
  expect(asked.some((p) => /\/prepare$/.test(p))).toBe(true);
  expect(screen.getByText("Working on getting more customers now. One moment.")).toBeTruthy();
  expect(screen.getByText(/saved under Results/)).toBeTruthy();
  expect(screen.queryByText(/couldn't be started/)).toBeNull();
});

it("a landing page task that turns into a running task is followed here, and a slow result still gives a way to it", async () => {
  sessionStorage.setItem("ea:chat:review", JSON.stringify({ sessionId: "s2" }));
  const earlier = globalThis.fetch;
  globalThis.fetch = vi.fn(async (url, init) => {
    const path = String(url).replace(/^https?:\/\/[^/]+/, "");
    const json = (out) => new Response(JSON.stringify(out), { status: 200, headers: { "Content-Type": "application/json" } });
    if (/\/task-sessions\/s2\/prepare$/.test(path)) return json({ first_value: true, goal_key: "more_customers", handoff: { to: "/check/customers", free: true } });
    if (/\/task-sessions\/s2\/first-value$/.test(path)) return json({});
    return earlier(url, init);
  });
  await act(async () => { render(<MemoryRouter><BusinessAssistant /></MemoryRouter>); });
  expect(await screen.findByText(/It's ready\. Next step: open it\./)).toBeTruthy();
  expect(screen.queryByText(/couldn't be started/)).toBeNull();
});

describe("a reply reads like a good chat reply (the owner, 12 Nov: \"some nice response like this\")", () => {
  it("shows bold where the Agent put it, copy and read aloud, and its contextual actions next to the composer, once", async () => {
    replies = [{ kind: "answer", conversational: true, quick: true,
      message: "The domain service is no longer active, so this would be a **new registration rather than a renewal**. Next step: register it.",
      actions: [{ label: "Register piclehdest.org for me", kind: "explain", prompt: "Register piclehdest.org for me" },
                { label: "Show me the registration price", kind: "explain", prompt: "Show me the registration price" }] }];
    await open();
    await ask("Can I renew my domain?");
    const strong = await screen.findByText("new registration rather than a renewal");
    expect(strong.tagName).toBe("STRONG");
    expect(document.body.textContent).not.toContain("**");
    expect(screen.getAllByRole("button", { name: "Copy reply" }).length).toBeGreaterThan(1);      // every reply, the greeting too
    expect(screen.getByRole("group", { name: "Suggested actions" }).contains(screen.getByRole("button", { name: "Register piclehdest.org for me" }))).toBe(true);
    expect(screen.getAllByRole("button", { name: "Register piclehdest.org for me" }).length).toBe(1);      // never twice
    replies = [{ kind: "answer", message: "It's £12 a year.", conversational: true }];
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Show me the registration price" })); });
    expect(sent(/\/agent\/requests$/).at(-1).body.text).toBe("Show me the registration price");
    expect(await screen.findByText("It's £12 a year.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Register piclehdest.org for me" })).toBeNull();      // only the latest reply’s actions
  });
});


it("shows a Stop response control and stops the accepted reply", async () => {
  const normalFetch = globalThis.fetch;
  let resolvePoll;
  globalThis.fetch = vi.fn(async (url, init = {}) => {
    if (String(url).endsWith("/agent/requests")) return new Response(JSON.stringify({kind:"pending_reply",job_id:"job"}),{status:200});
    if (String(url).endsWith("/stop")) {
      calls.push({path:String(url),method:init.method});
      return new Response(JSON.stringify({message:"Stopped. Any changes already completed are kept."}),{status:200});
    }
    if (String(url).includes("/agent/replies/job")) return new Promise(resolve => {resolvePoll = resolve;});
    return normalFetch(url, init);
  });
  await open();
  fireEvent.change(screen.getByLabelText("Message"), {target:{value:"Find funding"}});
  fireEvent.click(screen.getByRole("button",{name:"Send"}));
  const stop = await screen.findByRole("button",{name:"Stop response"});
  await waitFor(() => expect(resolvePoll).toBeTruthy());
  fireEvent.click(stop);
  expect(await screen.findByText("Stopped. Any changes already completed are kept.")).toBeTruthy();
  expect(screen.getByRole("button",{name:"Send"})).toBeTruthy();
  await act(async () => resolvePoll(new Response(JSON.stringify({state:"failed",message:"Stopped at your request."}),{status:200})));
  expect(screen.queryByText("Stopped at your request.")).toBeNull();
});


it("waits for the reply to be accepted when Stop is clicked immediately", async () => {
  const normalFetch = globalThis.fetch;
  let acceptReply;
  let stopped = false;
  const stopRequest = vi.fn(() => {
    stopped = true;
    return new Response(JSON.stringify({state:"stopped",message:"Stopped. Any changes already completed are kept."}), {status:200});
  });
  globalThis.fetch = vi.fn(async (url, init = {}) => {
    const path = String(url);
    if (path.endsWith("/agent/requests")) return new Promise(resolve => { acceptReply = resolve; });
    if (path.endsWith("/stop")) return stopRequest();
    if (path.endsWith("/agent/replies/job")) {
      return new Response(JSON.stringify(stopped
        ? {state:"failed",stopped:true,message:"Stopped at your request."} : {state:"pending"}), {status:200});
    }
    return normalFetch(url, init);
  });

  await open();
  fireEvent.change(screen.getByLabelText("Message"), {target:{value:"Validate my idea"}});
  fireEvent.click(screen.getByRole("button", {name:"Send"}));
  await waitFor(() => expect(acceptReply).toBeTruthy());
  fireEvent.click(screen.getByRole("button", {name:"Stop response"}));
  expect(stopRequest).not.toHaveBeenCalled();

  await act(async () => acceptReply(new Response(JSON.stringify({kind:"pending_reply",job_id:"job"}), {status:200})));
  expect(await screen.findByText("Stopped. Any changes already completed are kept.")).toBeTruthy();
  expect(stopRequest).toHaveBeenCalledTimes(1);
  expect(screen.queryByText(/HTTP 404|Stopped at your request/)).toBeNull();
});
