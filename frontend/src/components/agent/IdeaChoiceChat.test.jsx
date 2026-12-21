import React from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import BusinessAssistant from "../BusinessAssistant";
import { useAuthStore } from "../../store/auth";
import { useWorkspaceStore } from "../../store/workspace";

// The team's retest, 21 Dec: "want to validate an idea" was priced for the business's own name without asking which idea
const IDEA = { kind: "needs_input", capability: "idea_validation", params: {}, message: "Happy to check an idea. Which one? Or tell me the new idea in a sentence.", fields: [
  { key: "idea_for", label: "Which idea?", type: "choice", required: true, options: [{ value: "business", label: "What Apex offers now" }, { value: "new", label: "A new idea" }] },
  { key: "idea", label: "Describe the new idea in a sentence or two", type: "textarea", required: true, show_if: { idea_for: "new" } }] };
const PLAN = { kind: "needs_input", capability: "business_plan_draft", params: { plan_for: "new", idea: "Meals" }, message: "One quick question so it fits.", fields: [
  { key: "purpose", label: "Who will read it?", type: "choice", required: true, options: [{ value: "investors", label: "Investors, to raise funding" },
    { value: "lender", label: "A bank or lender, for a loan" }, { value: "partners", label: "Partners or suppliers" }, { value: "planning", label: "Me and my team, to plan" }] }] };
let sent, first;
beforeEach(() => {
  sent = [];
  localStorage.setItem("ea_token", "test"); sessionStorage.clear();
  useAuthStore.setState({ email: "ada@example.test" });
  useWorkspaceStore.setState({ workspaceId: "ws1", workspaceName: "Apex", workspaceCompanyName: "Apex" });
  globalThis.fetch = vi.fn(async (url, init = {}) => {
    let out = {};
    if (/\/agent\/requests$/.test(String(url))) { const b = JSON.parse(init.body); sent.push(b); out = sent.length === 1 ? first : { kind: "answer", message: "Taken." }; }
    return new Response(JSON.stringify(out), { status: 200, headers: { "Content-Type": "application/json" } });
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });
async function say(t) {
  fireEvent.change(screen.getByPlaceholderText(/Ask EnterprateAI anything/), { target: { value: t } });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Send" })); });
  await act(async () => { await new Promise((r) => setTimeout(r, 50)); });
}

it("asks which idea, and an idea typed in words is the new one", async () => {
  first = IDEA;
  await act(async () => { render(<BusinessAssistant />); });
  await say("want to validate an idea");
  expect(sent).toHaveLength(1);      // nothing chosen for the owner
  await say("something with food");
  expect(sent).toHaveLength(2);
  expect(sent[1].params).toMatchObject({ idea_for: "new", idea: "something with food" });
});

it("a question about the choice is never saved as the idea", async () => {
  first = IDEA;
  await act(async () => { render(<BusinessAssistant />); });
  await say("want to validate an idea");
  await say("what does that mean exactly");
  expect(sent.filter((b) => b.params?.idea)).toHaveLength(0);
});

it("\"just for me\" is a plan for the owner and their team", async () => {
  first = PLAN;
  await act(async () => { render(<BusinessAssistant />); });
  await say("can you write a business plan for it");
  await say("just for me");
  expect(sent.at(-1).params).toMatchObject({ plan_for: "new", purpose: "planning" });
});
