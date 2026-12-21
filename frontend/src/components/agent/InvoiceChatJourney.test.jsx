import React from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import BusinessAssistant from "../BusinessAssistant";
import { useAuthStore } from "../../store/auth";
import { useWorkspaceStore } from "../../store/workspace";

const Q1 = { question: "What should this invoice include?", fields: [
  { key: "customer_id", label: "Customer", type: "customer", required: true, new_label: "+ New customer", options: [{ value: "c1", label: "BrightTech Ltd" }] },
  { key: "customer_name", label: "Customer name", type: "text", required: true, show_if: { customer_id: "new" } },
  { key: "customer_email", label: "Customer email", type: "email", required: false, hint: "You can add it later.", show_if: { customer_id: "new" } },
  { key: "items", label: "Items", type: "line_items", required: true, catalogue: [] },
  { key: "discount", label: "Discount", type: "discount" },
  { key: "due_date", label: "Due date", type: "date", default: "2026-12-31" },
  { key: "notes", label: "Notes on the invoice", type: "textarea" }] };
const Q2 = { question: "What are the direct costs and supplier details for these invoice items?", fields: [
  { key: "unit_cost_0", label: "Cost of sales per unit for Biscuits", type: "number", required: true, hint: "Your direct cost for one unit. Enter 0 only if there is no direct cost." },
  { key: "vendor_0", label: "Supplier for Biscuits", type: "choice", required: true, options: [{ value: "none", label: "Own costs — no supplier bill" }, { value: "later", label: "I'll link a supplier later" }] }] };
const run1 = { id: "run-i", status: "running", workflow_key: "new_invoice", pending_question: Q1 };
const run2 = { id: "run-i", status: "running", workflow_key: "new_invoice", pending_question: Q2 };
const ready = { id: "run-i", status: "awaiting_approval", workflow_key: "new_invoice", summary: "Prepared draft invoice INV-1." };
let calls, inputs;
beforeEach(() => {
  calls = []; inputs = 0;
  localStorage.setItem("ea_token", "test"); sessionStorage.clear();
  useAuthStore.setState({ email: "ada@example.test" });
  useWorkspaceStore.setState({ workspaceId: "ws1", workspaceName: "Apex", workspaceCompanyName: "Apex" });
  globalThis.fetch = vi.fn(async (url, init = {}) => {
    const path = String(url); const method = init.method || "GET";
    const body = typeof init.body === "string" ? JSON.parse(init.body) : null;
    calls.push({ path, method, body });
    let out = {};
    if (/\/agent\/requests$/.test(path)) out = { kind: "workflow", run: run1 };
    else if (/\/read$/.test(path)) out = { by: "model", values: body.field === "items" ? { items: [{ product_id: null, name: "Biscuits", quantity: 3, unit_price: 2000, price_stated: true }] } : {} };
    else if (/\/input$/.test(path)) { inputs += 1; out = { run: inputs === 1 ? run2 : ready }; }
    else if (/\/workflow-runs\/run-i$/.test(path)) out = { run: inputs >= 2 ? ready : inputs === 1 ? run2 : run1, approvals: [{ id: "a1", status: "pending", tool_id: "send_invoice", payload: { reference: "INV-1", total: 7200, currency: "GBP" } }] };
    return new Response(JSON.stringify(out), { status: 200, headers: { "Content-Type": "application/json" } });
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const box = () => screen.getByPlaceholderText(/Ask EnterprateAI anything/);
async function say(t) { fireEvent.change(box(), { target: { value: t } }); await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Send" })); }); await act(async () => { await new Promise((r) => setTimeout(r, 50)); }); }

// QA 19 Dec (team report "Invoice is not working"): the whole invoice journey in the chat, as the team typed it, ends
// with the invoice in Needs Approval; the supplier question is understood in the owner's own words
it.each([
  ["I'll take a supplier later", "later"], ["I'll link a supplier later", "later"], ["later", "later"], ["supplier later", "later"],
  ["no supplier", "none"], ["none", "none"], ["own costs", "none"], ["Own costs — no supplier bill", "none"],
])("invoice journey: supplier answered as %j is read as %s", async (supplier, value) => {
  await act(async () => { render(<BusinessAssistant />); });
  await say("create an invoice");
  for (const t of ["Melisa", "Later", "3 x Biscuits @2000", "That's all", "200", supplier]) await say(t);
  await act(async () => { await new Promise((r) => setTimeout(r, 200)); });
  const sent = calls.filter((c) => /\/input$/.test(c.path)).map((c) => c.body.answers || c.body);
  expect(sent[0]).toMatchObject({ customer_id: "new", customer_name: "Melisa", items: [{ name: "Biscuits", quantity: 3, unit_price: 2000 }] });
  expect(sent[0].customer_email).toBeUndefined();
  expect(sent[1]).toEqual({ unit_cost_0: "200", vendor_0: value });
  expect(document.body.textContent).toMatch(/Invoice INV-1 for £7,200\.00 is ready\. It's in Needs Approval\./);
  expect(document.body.textContent).not.toMatch(/Pick one/);
});

it("an answer that fits no supplier option is asked again, with the options", async () => {
  await act(async () => { render(<BusinessAssistant />); });
  await say("create an invoice");
  for (const t of ["Melisa", "Later", "3 x Biscuits @2000", "That's all", "200", "maybe"]) await say(t);
  // Asked again in one short line, with the options as buttons (the team's retest, 21 Dec: never a run-on "Pick one:" list)
  expect(document.body.textContent).toMatch(/I didn't catch which one\. Choose one of these:/);
  expect(document.body.textContent).toMatch(/Own costs/);
  expect(calls.filter((c) => /\/input$/.test(c.path))).toHaveLength(1);
  await say("I'll sort the supplier later");
  expect(document.body.textContent).toMatch(/is ready\. It's in Needs Approval\./);
});
