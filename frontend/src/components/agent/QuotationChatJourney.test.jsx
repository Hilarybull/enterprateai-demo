import React from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import BusinessAssistant from "../BusinessAssistant";
import { useAuthStore } from "../../store/auth";
import { useWorkspaceStore } from "../../store/workspace";

// QA 19 Dec, traced from the tester's own session on the hosted demo: "create a quotation", "loken ltd", "1 x Short stay"
// answered "I haven't changed the invoice items" three times, to "1 x Short stay", "complete" and "quotation, not invoice..."
const Q = { question: "Who is this quotation for, and what should it include?", fields: [
  { key: "customer_id", label: "Customer", type: "customer", required: true, new_label: "+ New customer", options: [{ value: "c-obi", label: "Obi" }] },
  { key: "customer_name", label: "Customer name", type: "text", required: true, show_if: { customer_id: "new" } },
  { key: "customer_email", label: "Customer email", type: "email", required: false, deferred: true, show_if: { customer_id: "new" } },
  { key: "items", label: "Items", type: "line_items", required: true, catalogue: [{ id: "p-short", name: "Short stay", unit_price: 150 }, { id: "p-long", name: "Long stay", unit_price: 900 }] },
  { key: "discount", label: "Discount", type: "discount" },
  { key: "valid_until", label: "Valid until", type: "date", default: "2027-01-18" },
  { key: "notes", label: "Notes", type: "textarea" }] };
const asking = { id: "run-q", status: "running", workflow_key: "enquiry_to_quote", pending_question: Q };
const ready = { id: "run-q", status: "awaiting_approval", workflow_key: "enquiry_to_quote", summary: "Prepared quotation QUO-9." };
let calls, readReply;
beforeEach(() => {
  calls = []; readReply = { by: "model", values: {} };      // the AI read finds nothing, as on the demo
  localStorage.setItem("ea_token", "test"); sessionStorage.clear();
  useAuthStore.setState({ email: "ada@example.test" });
  useWorkspaceStore.setState({ workspaceId: "ws1", workspaceName: "Apex", workspaceCompanyName: "Apex" });
  globalThis.fetch = vi.fn(async (url, init = {}) => {
    const path = String(url); const method = init.method || "GET";
    const body = typeof init.body === "string" ? JSON.parse(init.body) : null;
    calls.push({ path, method, body });
    let out = {};
    const sent = calls.some((c) => /\/input$/.test(c.path));
    if (/\/agent\/requests$/.test(path)) out = { kind: "workflow", run: asking };
    else if (/\/read$/.test(path)) out = readReply;
    else if (/\/input$/.test(path)) out = { run: ready };
    else if (/\/workflow-runs\/run-q$/.test(path)) out = { run: sent ? ready : asking, approvals: sent ? [{ id: "a1", status: "pending", tool_id: "send_quote", payload: { reference: "QUO-9", total: 150, currency: "GBP" } }] : [] };
    return new Response(JSON.stringify(out), { status: 200, headers: { "Content-Type": "application/json" } });
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const box = () => screen.getByPlaceholderText(/Ask EnterprateAI anything/);
async function say(t) { fireEvent.change(box(), { target: { value: t } }); await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Send" })); }); await act(async () => { await new Promise((r) => setTimeout(r, 50)); }); }
const text = () => document.body.textContent;
const reads = () => calls.filter((c) => /\/read$/.test(c.path));
const inputs = () => calls.filter((c) => /\/input$/.test(c.path)).map((c) => c.body.answers || c.body);

it("the tester's quotation goes through: a catalogue line is taken as written and 'complete' finishes it", async () => {
  await act(async () => { render(<BusinessAssistant />); });
  await say("create a quotation");
  await say("loken ltd");
  await say("1 x Short stay");
  expect(text()).toMatch(/Added: 1 × Short stay/);
  expect(reads()).toHaveLength(0);                                  // nothing plain is left to the AI read
  await say("complete");
  await act(async () => { await new Promise((r) => setTimeout(r, 200)); });
  expect(inputs()[0]).toMatchObject({ customer_id: "new", customer_name: "loken ltd", items: [{ product_id: "p-short", quantity: 1 }] });
  expect(text()).not.toMatch(/invoice items/);
  expect(text()).toMatch(/QUO-9/);
  // said where the conversation is now, after the owner's last answer, never back up above the questions
  expect(text().lastIndexOf("QUO-9")).toBeGreaterThan(text().lastIndexOf("complete"));
  expect(text().indexOf("QUO-9")).toBeGreaterThan(text().indexOf("1 x Short stay"));
});

it("'quotation, not invoice' and 'where is it' get where the quotation stands, and the question again, with the answers kept", async () => {
  await act(async () => { render(<BusinessAssistant />); });
  await say("create a quotation");
  await say("loken ltd");
  await say("quotation, not invoice...");
  expect(text()).toMatch(/Yes, this is a quotation\. So far: Customer name: loken ltd\./);
  await say("where's the quotation i just asked you to create");
  expect(text()).toMatch(/Your quotation isn't created yet/);
  expect(inputs()).toHaveLength(0);
  await say("2 x Long stay");
  await say("that's it");
  await act(async () => { await new Promise((r) => setTimeout(r, 200)); });
  expect(inputs()[0]).toMatchObject({ customer_name: "loken ltd", items: [{ product_id: "p-long", quantity: 2 }] });
});

it("a side question on the way is answered and the quotation waits with its answers kept, never thrown away", async () => {
  await act(async () => { render(<BusinessAssistant />); });
  await say("create a quotation");
  await say("loken ltd");
  await say("what's my VAT rate?");
  expect(text()).not.toMatch(/set the earlier form aside/);
  expect(text()).toMatch(/Back to your quotation: What should it include\?/);
  await say("1 x Short stay");
  await say("that's all");
  await act(async () => { await new Promise((r) => setTimeout(r, 200)); });
  expect(inputs()[0]).toMatchObject({ customer_name: "loken ltd", items: [{ product_id: "p-short" }] });
});

it("a request for other work still sets the form aside, and says so", async () => {
  await act(async () => { render(<BusinessAssistant />); });
  await say("create a quotation");
  await say("loken ltd");
  await say("create an invoice for Joe");
  expect(text()).toMatch(/I've set the earlier form aside\. Nothing from it was created or sent\./);
});

it("'complete' with nothing on the quotation asks for its items, never loops", async () => {
  await act(async () => { render(<BusinessAssistant />); });
  await say("create a quotation");
  await say("loken ltd");
  await say("complete");
  expect(text()).toMatch(/There's nothing on this quotation yet\. What should it include\?/);
  expect(inputs()).toHaveLength(0);
});

it("an item the AI can't read and that isn't plain is asked for again in the quotation's own words", async () => {
  await act(async () => { render(<BusinessAssistant />); });
  await say("create a quotation");
  await say("loken ltd");
  await say("the usual thing we do for them");
  expect(reads()).toHaveLength(1);
  expect(text()).toMatch(/I couldn't find an item in that\. What should this quotation include\?/);
  expect(text()).not.toMatch(/invoice/i);
});

it("with the AI unreachable, an item typed with its quantity still counts", async () => {
  readReply = { by: "unavailable", values: {} };
  await act(async () => { render(<BusinessAssistant />); });
  await say("create a quotation");
  await say("loken ltd");
  await say("2 x garden tidy");
  expect(text()).toMatch(/What's the price for garden tidy \(each, 2 of them\)\?/);
  await say("80");
  expect(text()).toMatch(/Added: 2 × garden tidy/);
});

it("'try again' is never taken as the customer's name", async () => {
  await act(async () => { render(<BusinessAssistant />); });
  await say("create a quotation");
  await say("try again");
  expect(text()).toMatch(/I need the customer's name here\./);
  await say("Tanzanite College");
  await say("1 x Short stay");
  await say("done");
  await act(async () => { await new Promise((r) => setTimeout(r, 200)); });
  expect(inputs()[0]).toMatchObject({ customer_name: "Tanzanite College" });
});
