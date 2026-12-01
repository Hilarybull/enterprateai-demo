// A task started from the Agent box or the chat stays on the page: questions open in a dialog,
// what it prepares is confirmed in a line and lands in Needs Approval, and nothing changes the route.
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import AgentPanel from "./AgentPanel";
import BusinessAssistant from "../BusinessAssistant";
import { useAuthStore } from "../../store/auth";
import { useWorkspaceStore } from "../../store/workspace";

const QUESTION = { question: "Who is this quotation for, and what should it include?", fields: [
  { key: "customer_id", label: "Customer", type: "customer", required: true, new_label: "+ New customer",
    options: [{ value: "c1", label: "QA Round Six Ltd", email: "qa@six.test" }, { value: "c2", label: "Frank", email: "frank@frank.test" }] },
  { key: "customer_name", label: "Customer name", type: "text", required: true, default: "", show_if: { customer_id: "new" } },
  { key: "customer_email", label: "Customer email", type: "email", required: true, default: "", show_if: { customer_id: "new" } },
  { key: "items", label: "Items", type: "line_items", required: true, suggested: [],
    catalogue: [{ id: "p1", name: "Strategy Workshop", unit_price: 1500 }, { id: "p4", name: "Bookkeeping", unit_price: 200 }] }] };
const asking = { id: "run-q", status: "running", substatus: "waiting_for_information", workflow_key: "enquiry_to_quote",
  step: { index: 2, total: 5, title: "Match the customer" }, pending_question: QUESTION };
const ready = { id: "run-q", status: "awaiting_approval", workflow_key: "enquiry_to_quote", summary: "Prepared draft quotation QUO-12.", credits_used: 1 };
const READY_TEXT = "Quotation QUO-12 for £480.00 is ready. It's in Needs Approval.";

let calls;
let started;      // what /agent/requests answers
let reads;        // what GET /workflow-runs/run-q answers, in order (the last repeats)

beforeEach(() => {
  calls = [];
  started = { kind: "workflow", run: asking };
  reads = [{ run: ready, approvals: [{ id: "a1", status: "pending", tool_id: "send_quotation", payload: { reference: "QUO-12", total: 480, currency: "GBP" } }] }];
  localStorage.setItem("ea_token", "test");
  sessionStorage.clear();
  useAuthStore.setState({ email: "ada@example.test" });
  useWorkspaceStore.setState({ workspaceId: "ws1", workspaceName: "Apex", workspaceCompanyName: "Apex" });
  globalThis.fetch = vi.fn(async (url, init = {}) => {
    const path = String(url);
    const method = init.method || "GET";
    calls.push({ path, method, body: typeof init.body === "string" ? JSON.parse(init.body) : null });
    let out = {};
    if (/\/agent\/requests$/.test(path)) out = started;
    else if (/\/workflow-runs\/run-q\/read$/.test(path)) out = { by: "model", values: { items: [{ product_id: "p4", name: "Bookkeeping", quantity: 1, unit_price: 200 }] } };
    else if (/\/workflow-runs\/run-q\/input$/.test(path)) out = { run: ready };
    else if (/\/workflow-runs\/run-q$/.test(path)) out = reads.length > 1 ? reads.shift() : reads[0];
    return new Response(JSON.stringify(out), { status: 200, headers: { "Content-Type": "application/json" } });
  });
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); });

const SUMMARY = { suggestions: [], needs_approval: [], entitlement: { is_paid: true, agent_tasks: true, monthly_runs: 50, monthly_runs_used: 0, credits: 40 } };
function Where() { return <p data-testid="elsewhere">{useLocation().pathname}</p>; }
function mount(onChanged = vi.fn(), summary = SUMMARY) {
  const tree = (s) => (<MemoryRouter initialEntries={["/dashboard"]}><Routes>
    <Route path="/dashboard" element={<AgentPanel businessId="ws1" summary={s} onChanged={onChanged} />} />
    <Route path="*" element={<Where />} /></Routes></MemoryRouter>);
  const view = render(tree(summary));
  return { onChanged, show: (s) => view.rerender(tree(s)) };
}
async function type(text) {
  fireEvent.change(screen.getByLabelText("Ask the EnterprateAI Agent"), { target: { value: text } });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Send" })); });
}
const onTheDashboard = () => screen.queryByTestId("elsewhere") === null && screen.getByLabelText("Ask the EnterprateAI Agent");
const posts = (pattern) => calls.filter((c) => c.method === "POST" && pattern.test(c.path));

describe("the Agent box keeps the owner on the dashboard", () => {
  it("'need a quotation' opens the question in place; customer and items answered, the draft is confirmed and is in Needs Approval", async () => {
    const { onChanged } = mount();
    await type("need a quotation");
    const dialog = screen.getByRole("dialog", { name: "A few details" });
    expect(onTheDashboard()).toBeTruthy();                                // no route change
    // Counted in the task's own questions, never the workflow's steps (QA P2-1), and only those it will ask (E4): a new
    // customer's name and email are not counted until "+ New customer" is chosen.
    expect(dialog.querySelector("[data-step]").textContent).toBe("Question 1 of 2");
    expect(within(dialog).queryByText(QUESTION.question)).toBeNull();      // one question at a time: the form's own question isn't asked over the field's
    // Customers on record, searchable, with "+ New customer"; a new customer's name and email are asked only once chosen.
    expect(within(dialog).getByLabelText("Search your customers")).toBeTruthy();
    fireEvent.click(within(dialog).getByLabelText("+ New customer"));
    expect(dialog.querySelector("[data-step]").textContent).toBe("Question 1 of 4");      // "+ New customer": their name and email are now to be asked
    fireEvent.change(within(dialog).getByLabelText("Search your customers"), { target: { value: "fra" } });
    expect(within(dialog).queryByText("QA Round Six Ltd")).toBeNull();
    fireEvent.click(within(dialog).getByText("Frank"));
    await act(async () => { fireEvent.click(within(dialog).getByRole("button", { name: "Send" })); });
    expect(dialog.querySelector("[data-step]").textContent).toBe("Question 2 of 2");      // a customer on record: their name and email drop out
    // The catalogue item brings its price, which stays editable; "+ Other item" is offered.
    fireEvent.change(within(dialog).getByLabelText("Item"), { target: { value: "p4" } });
    expect(within(dialog).getByLabelText("Unit price").value).toBe("200");
    fireEvent.change(within(dialog).getByLabelText("Quantity"), { target: { value: "2" } });
    expect(within(dialog).getByRole("button", { name: "+ Other item" })).toBeTruthy();
    await act(async () => { fireEvent.click(within(dialog).getByRole("button", { name: "Send" })); });
    expect(posts(/\/workflow-runs\/run-q\/input$/)[0].body).toEqual({ background: true, answers: { customer_id: "c2",
      items: [{ product_id: "p4", name: "", quantity: "2", unit_price: 200 }] } });
    expect(posts(/\/agent\/requests$/)[0].body.background).toBe(true);      // started by the server, watched here
    expect(await screen.findByText(READY_TEXT)).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(onChanged).toHaveBeenCalled();                                 // Needs Approval reloads at once
    expect(onTheDashboard()).toBeTruthy();
    // The task's page opens only when the owner asks for it.
    fireEvent.click(screen.getByRole("button", { name: "See details" }));
    expect((await screen.findByTestId("elsewhere")).textContent).toBe("/agent/runs/run-q");      // its task page: no result of its own
  });

  it("'quote Frank for 2 months bookkeeping' needs no questions: the confirmation appears straight away", async () => {
    started = { kind: "workflow", run: ready };
    mount();
    await type("quote Frank for 2 months bookkeeping");
    expect(await screen.findByText(READY_TEXT)).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(posts(/\/input$/).length).toBe(0);
    expect(onTheDashboard()).toBeTruthy();
  });

  it("the Agent card is the same Agent as on the homepage: the shared shell, its turning border and its dark panel", () => {
    mount();
    const card = screen.getByRole("region", { name: "EnterprateAI Agent" });
    expect(card.hasAttribute("data-agent-shell")).toBe(true);
    for (const cls of ["m-agent-card", "rounded-2xl", "p-[2px]", "shadow-[0_20px_60px_rgba(108,92,231,0.25)]"]) expect(card.className.split(" ")).toContain(cls);
    expect(card.querySelector("[data-agent-border-clip]").className).toContain("overflow-clip");      // only the moving border is clipped
    expect(card.querySelector(":scope > [data-agent-border-clip] > .m-agent-border").getAttribute("aria-hidden")).toBe("true");
    const panel = card.querySelector(":scope > [data-agent-panel]");
    for (const cls of ["rounded-[14px]", "bg-gradient-to-br", "from-[#1e1b4b]", "via-[#312e81]", "to-[#4c1d95]"]) expect(panel.className.split(" ")).toContain(cls);
    // Who it is, as on the homepage: the avatar, the name in white, "Online" in words, and the subtitle at 70% white.
    const who = card.querySelector("[data-agent-identity]");
    expect(who.querySelector("[data-agent-avatar]").style.width).toBe("32px");
    expect(who.querySelector("h2").textContent).toBe("EnterprateAIOnline");      // the shared shell's name, as on the homepage
    expect(who.querySelector("h2").className).toContain("text-white");
    expect(who.querySelector("[data-agent-subtitle]")).toBeNull();          // on the dashboard the greeting and the briefing take the subtitle's place
    expect(card.querySelector("[data-agent-greeting]").className).toMatch(/\btext-lg\b.*\bsm:text-xl\b/);
    expect(card.querySelector("[data-agent-greeting] span").className).toContain("truncate");      // one line, cut short at the card's width
    for (const cls of ["text-white/75", "line-clamp-2", "lg:line-clamp-1"]) expect(card.querySelector("[data-agent-briefing]").className.split(" ")).toContain(cls);
    // The field is white on the panel, with the solid brand Send button.
    const field = card.querySelector("[data-agent-field]");
    for (const cls of ["bg-white", "border-white"]) expect(field.className.split(" ")).toContain(cls);
    expect(screen.getByRole("button", { name: "Send" }).className).toContain("bg-brand-600");
    expect(card.hasAttribute("data-m-idle")).toBe(true);                    // the border rests when the card is off screen or the tab is hidden
    expect(card.className).not.toContain("border-slate-200");
  });

  it("Discard this request cancels the task, so it does not sit in Needs You", async () => {
    const { onChanged } = mount();
    await type("quote for QA Round Six");
    const dialog = screen.getByRole("dialog");
    onChanged.mockClear();
    fireEvent.click(within(dialog).getByRole("button", { name: "Discard this request" }));
    expect(posts(/\/cancel$/).length).toBe(0);                             // asked first (QA R12a)
    await act(async () => { fireEvent.click(within(dialog).getByRole("button", { name: "Yes, discard it" })); });
    expect(posts(/\/workflow-runs\/run-q\/cancel$/).length).toBe(1);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText("Discarded. Nothing was sent.")).toBeTruthy();
    expect(screen.queryByText(/I've kept that waiting for your answer/)).toBeNull();
    expect(onChanged).toHaveBeenCalled();
    expect(onTheDashboard()).toBeTruthy();
  });

  it("keeps the dialog open for the next question, and Cancel leaves the task waiting as a tile", async () => {
    const next = { ...asking, step: { index: 4, total: 5 }, pending_question: { question: "What VAT rate should this quotation use?",
      fields: [{ key: "vat_rate", label: "VAT rate (%)", type: "number", required: true, default: 0 }] } };
    globalThis.fetch.mockImplementation(async (url, init = {}) => {
      calls.push({ path: String(url), method: init.method || "GET", body: typeof init.body === "string" ? JSON.parse(init.body) : null });
      const out = /\/agent\/requests$/.test(String(url)) ? started : /\/input$/.test(String(url)) ? { run: next } : {};
      return new Response(JSON.stringify(out), { status: 200, headers: { "Content-Type": "application/json" } });
    });
    const { onChanged, show } = mount();
    await type("need a quotation");
    let dialog = screen.getByRole("dialog");
    fireEvent.click(within(dialog).getByText("Frank"));
    await act(async () => { fireEvent.click(within(dialog).getByRole("button", { name: "Send" })); });
    fireEvent.change(within(dialog).getByLabelText("Item"), { target: { value: "p1" } });
    await act(async () => { fireEvent.click(within(dialog).getByRole("button", { name: "Send" })); });
    dialog = screen.getByRole("dialog", { name: "A few details" });      // same place, next question
    expect(within(dialog).getByText("What VAT rate should this quotation use?")).toBeTruthy();
    // Counted across the task, not reset (QA E5). The first dialog said 2; a third the task asks after all drops the
    // "of" rather than raising the total (QA U3).
    expect(dialog.querySelector("[data-step]").textContent).toBe("Question 3");
    expect(dialog.querySelector("[data-opening]")).toBeNull();            // one question, asked once in the server's words
    expect(dialog.querySelector("[data-asks]").textContent).toBe("What VAT rate should this quotation use?");
    onChanged.mockClear();
    // Discard asks first; "Keep it" goes back to the question.
    fireEvent.click(within(dialog).getByRole("button", { name: "Discard this request" }));
    const choice = within(dialog).getByRole("group", { name: "Discard this request?" });
    expect(within(choice).getAllByRole("button").map((b) => b.textContent)).toEqual(["Yes, discard it", "Keep it"]);
    fireEvent.click(within(choice).getByRole("button", { name: "Keep it" }));
    expect(within(dialog).queryByRole("group", { name: "Discard this request?" })).toBeNull();
    // Close keeps the request waiting (QA R12a: the button says what it does).
    fireEvent.click(dialog.querySelector("[data-close]"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(posts(/\/input$/).length).toBe(1);                              // nothing more was answered
    expect(posts(/\/cancel$/).length).toBe(0);                             // and nothing was cancelled
    expect(screen.getByText(/I've kept that waiting for your answer/)).toBeTruthy();
    expect(onChanged).toHaveBeenCalled();
    expect(onTheDashboard()).toBeTruthy();
    // The reloaded card shows it as a tile, which opens the same question again.
    const question = { run_id: "run-q", ...next.pending_question };
    show({ ...SUMMARY, suggestions: [{ key: "question:run-q", icon: "chat", tone: "amber", mood: "needs_you", text: "What VAT rate should this quotation use?", question, action: { run_id: "run-q" } }] });
    fireEvent.click(screen.getByText("What VAT rate should this quotation use?").closest("button"));
    expect(within(screen.getByRole("dialog")).getByLabelText("VAT rate (%)")).toBeTruthy();
  });

  it("says 'Working on it…' in place while a task is running, then gives the result", async () => {
    vi.useFakeTimers();
    started = { kind: "workflow", run: { id: "run-q", status: "running", workflow_key: "enquiry_to_quote", step: { index: 2, total: 5, doing: "Matching the customer…" } } };
    reads = [{ run: { id: "run-q", status: "running", workflow_key: "enquiry_to_quote", step: { index: 4, total: 5, doing: "Drafting the quotation…" } } }, reads[0]];
    mount();
    await type("need a quotation for Frank");
    expect(screen.getByText("Working on it… Matching the customer…")).toBeTruthy();      // the step, not only a spinner
    await act(async () => { await vi.advanceTimersByTimeAsync(1600); });
    expect(screen.getByText("Working on it… Drafting the quotation…")).toBeTruthy();
    await act(async () => { await vi.advanceTimersByTimeAsync(1600); });
    expect(screen.getByText(READY_TEXT)).toBeTruthy();
    expect(onTheDashboard()).toBeTruthy();
  });

  it("shows a task that needs attention with its reason and the input it needs, in the same dialog", async () => {
    started = { kind: "workflow", run: { id: "run-q", status: "failed", reason_code: "invalid_customer_destination", workflow_key: "payment_followup",
      error: "Aftred has no email on record for INV-7. Add it and I'll prepare the reminder.", email_needed: { customer: "Aftred", reference: "INV-7" } } };
    globalThis.fetch.mockImplementation(async (url, init = {}) => {
      calls.push({ path: String(url), method: init.method || "GET", body: typeof init.body === "string" ? JSON.parse(init.body) : null });
      const out = /\/agent\/requests$/.test(String(url)) ? started
        : /\/customer-email$/.test(String(url)) ? { run: { id: "run-q", status: "awaiting_approval", workflow_key: "payment_followup" } }
        : { run: {}, approvals: [{ status: "pending", tool_id: "send_payment_reminder", payload: { invoice_reference: "INV-7", outstanding: 149, currency: "GBP" } }] };
      return new Response(JSON.stringify(out), { status: 200, headers: { "Content-Type": "application/json" } });
    });
    mount();
    await type("chase INV-7");
    const dialog = screen.getByRole("dialog", { name: "Aftred has no email on record for INV-7" });
    expect(within(dialog).getByText(/Add it and I'll prepare the reminder\./)).toBeTruthy();
    fireEvent.change(within(dialog).getByLabelText("Email address for Aftred"), { target: { value: "pay@aftred.test" } });
    await act(async () => { fireEvent.click(within(dialog).getByRole("button", { name: "Save and carry on" })); });
    expect(posts(/\/workflow-runs\/run-q\/customer-email$/)[0].body).toEqual({ email: "pay@aftred.test" });
    expect(await screen.findByText("Payment reminder for INV-7 (£149.00) is ready. It's in Needs Approval.")).toBeTruthy();
    expect(onTheDashboard()).toBeTruthy();
  });
});

describe("the chat bubble does the same", () => {
  it("asks a task's questions as chat messages with quick replies, then shows the finished document as one card", async () => {
    const assign = vi.fn();
    const before = window.location.href;
    await act(async () => { render(<BusinessAssistant />); });
    fireEvent.change(screen.getByPlaceholderText(/Ask EnterprateAI anything/), { target: { value: "need a quotation" } });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Send" })); });
    // No box with its own Send, Close or Discard: the question is a message, its answers are chips (the owner, 29 Oct)
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("group", { name: "A few details" })).toBeNull();
    expect(await screen.findByText(/Who is this quotation for, and what should it include\?$/)).toBeTruthy();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Frank" })); });
    expect(await screen.findByText(/What should it include\?/)).toBeTruthy();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Bookkeeping" })); });
    await act(async () => { fireEvent.click(await screen.findByRole("button", { name: "That's all" })); });
    const sent = calls.filter((c) => c.method === "POST" && /\/input$/.test(c.path)).at(-1);
    expect(sent.body.answers || sent.body).toMatchObject({ customer_id: "c2" });
    expect(await screen.findByText(new RegExp(READY_TEXT.replace(/[.£]/g, "\$&")))).toBeTruthy();
    expect(document.querySelector('[data-card="preview"]')).toBeTruthy();      // the document, to review here
    expect(window.location.href).toBe(before);
    expect(assign).not.toHaveBeenCalled();
  });
});

describe("a button elsewhere on the dashboard", () => {
  it("hands its task to the Agent box, which opens the question here", async () => {
    const { followInAgentBox } = await import("./AgentPanel");
    mount();
    await act(async () => { followInAgentBox({ run: asking }); });
    expect(screen.getByRole("dialog", { name: "A few details" })).toBeTruthy();
    expect(onTheDashboard()).toBeTruthy();
  });
});

describe("on the dashboard, a typed message goes to the Agent Centre", () => {
  it("hands what was typed to the one general chat (the owner, 28 Oct)", async () => {
    render(<MemoryRouter initialEntries={["/dashboard"]}><Routes><Route path="/dashboard" element={<AgentPanel businessId="b1" summary={SUMMARY} onChanged={() => {}} handoff />} />
      <Route path="/agent" element={<p data-testid="centre">{new URLSearchParams(window.location.search).get("chat") || "agent centre"}</p>} /></Routes></MemoryRouter>);
    fireEvent.change(screen.getAllByRole("textbox")[0], { target: { value: "how many business plans do i have" } });
    fireEvent.submit(screen.getAllByRole("textbox")[0].closest("form"));
    expect(await screen.findByTestId("centre")).toBeTruthy();
  });
});

describe("a service named in the request but not in the catalogue (the owner, 11 Nov)", () => {
  it("is kept as the line, and only its price is asked for", async () => {
    started = { kind: "workflow", run: { ...asking, pending_question: { question: "What should this invoice include?", fields: [
      { key: "customer_id", label: "Customer", type: "customer", required: true, default: "c2", options: [{ value: "c2", label: "Tosin Giwa", email: "t@g.test" }] },
      { key: "items", label: "Items", type: "line_items", required: true,
        suggested: [{ product_id: null, name: "SAP S4HANA Material Management", quantity: 1, unit_price: "" }],
        catalogue: [{ id: "p9", name: "Website Domain & Hosting", unit_price: 120 }] }] } } };
    await act(async () => { render(<BusinessAssistant />); });
    fireEvent.change(screen.getByPlaceholderText(/Ask EnterprateAI anything/), { target: { value: "create a new invoice for Tosin Giwa. Service is SAP S4HANA Material Management" } });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Send" })); });
    expect(await screen.findByText(/What's the price for SAP S4HANA Material Management\?/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Website Domain & Hosting" })).toBeNull();      // not asked what to include again
    fireEvent.change(screen.getByPlaceholderText(/Ask EnterprateAI anything/), { target: { value: "£1,500" } });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Send" })); });
    expect(await screen.findByText(/Added: .*SAP S4HANA Material Management/)).toBeTruthy();
    await act(async () => { fireEvent.click(await screen.findByRole("button", { name: "That's all" })); });
    const sent = calls.filter((c) => c.method === "POST" && /\/input$/.test(c.path)).at(-1);
    expect((sent.body.answers || sent.body).items).toEqual([{ product_id: null, name: "SAP S4HANA Material Management", quantity: 1, unit_price: 1500 }]);
  });

  it("for a new customer, asks their email (skippable) as itself, never behind \"What should this invoice include?\"", async () => {
    started = { kind: "workflow", run: { ...asking, pending_question: { question: "What should this invoice include?", fields: [
      { key: "customer_id", label: "Customer", type: "customer", required: true, default: "new", said: true, options: [{ value: "c1", label: "Alberto", email: "a@x.test" }] },
      { key: "customer_name", label: "Customer name", type: "text", required: true, default: "Tosin Giwa", show_if: { customer_id: "new" } },
      { key: "customer_email", label: "Customer email", type: "email", required: false, hint: "You can add it later.", show_if: { customer_id: "new" } },
      { key: "items", label: "Items", type: "line_items", required: true,
        suggested: [{ product_id: null, name: "SAP S4HANA Material Management", quantity: 1, unit_price: "" }],
        catalogue: [{ id: "p9", name: "Website Domain & Hosting", unit_price: 120 }] },
      { key: "discount", label: "Discount", type: "discount" },
      { key: "notes", label: "Notes on the invoice", type: "textarea" }] } } };
    await act(async () => { render(<BusinessAssistant />); });
    fireEvent.change(screen.getByPlaceholderText(/Ask EnterprateAI anything/), { target: { value: "create a new invoice for Tosin Giwa. Service is SAP S4HANA Material Management" } });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Send" })); });
    expect((await screen.findAllByText("What is the customer's email address? You can add it later.")).length).toBeGreaterThan(0);
    expect(screen.queryByText(/What should this invoice include\?/)).toBeNull();
    fireEvent.change(screen.getByPlaceholderText(/Ask EnterprateAI anything/), { target: { value: "later" } });      // never kept as the address
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Send" })); });
    expect(await screen.findByText(/What's the price for SAP S4HANA Material Management\?/)).toBeTruthy();
    fireEvent.change(screen.getByPlaceholderText(/Ask EnterprateAI anything/), { target: { value: "1500" } });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Send" })); });
    await act(async () => { fireEvent.click(await screen.findByRole("button", { name: "That's all" })); });
    const sent = calls.filter((c) => c.method === "POST" && /\/input$/.test(c.path)).at(-1);
    const given = sent.body.answers || sent.body;
    expect(given.customer_name).toBe("Tosin Giwa");
    expect(given.customer_email).toBeUndefined();      // left for later: the draft is made, the address asked when it's sent
    expect(screen.queryByText(/Any discount to give\?/)).toBeNull();      // extras are changed on the draft, not asked one by one
    expect(screen.queryByText(/say to the customer/)).toBeNull();
    expect(given.items).toEqual([{ product_id: null, name: "SAP S4HANA Material Management", quantity: 1, unit_price: 1500 }]);
  });
});
