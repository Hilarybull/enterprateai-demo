// The owner's mockups, 27 Oct: Idea Validation opens on its Assistant, with the check, its research and the catalogue beside it.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";

vi.mock("../components/readiness/IdeaAssistant", () => ({ default: () => <div data-idea-assistant>assistant</div> }));
vi.mock("../components/QuickCheck", () => ({ default: ({ goalKey }) => <div data-quick-check={goalKey}>check</div>, QUICK_CHECKS: { test_idea: { title: "Test a business idea", intro: "" }, price_offer: { title: "Pricing", intro: "" } } }));
vi.mock("./ReadinessPage", () => ({ SavedResearch: ({ goal }) => <div data-saved-research={goal}>research</div> }));
vi.mock("../components/readiness/CaseAssistant", () => ({ SideCards: ({ feature }) => <div data-side-cards={feature}>side</div> }));
vi.mock("../api/client", () => ({ apiRequest: vi.fn(async () => ({ business: { name: "Fashionista" } })) }));
vi.mock("../components/CheckAssistant", () => ({ default: ({ topic, said }) => <div data-check-assistant={topic} data-said={said}>chat</div> }));
import QuickCheckPage from "./QuickCheckPage";
import { useWorkspaceStore } from "../store/workspace";

afterEach(cleanup);
function AgentChatMock() {
  const location = useLocation();
  const params = new URLSearchParams(location.search);
  return <div data-agent-chat data-chat-prompt={params.get("chat")} />;
}
const at = (path) => render(<MemoryRouter initialEntries={[path]}><Routes>
  <Route path="/check/:goal" element={<QuickCheckPage />} />
  <Route path="/agent" element={<AgentChatMock />} />
</Routes></MemoryRouter>);

it("opens Idea Validation in the main chat", async () => {
  useWorkspaceStore.setState({ workspaceId: "b1" });
  at("/check/idea");
  expect(document.querySelector("[data-agent-chat]")?.getAttribute("data-chat-prompt")).toBe("Validate my business idea");
});

it("hands the user's own sentence to the main chat unchanged", async () => {
  useWorkspaceStore.setState({ workspaceId: "b1" });
  at("/check/idea?said=a%20mobile%20car%20wash");
  expect(document.querySelector("[data-agent-chat]")?.getAttribute("data-chat-prompt")).toBe("a mobile car wash");
  cleanup();
  at("/check/pricing?said=soap%20bars");
  expect(document.querySelector("[data-agent-chat]")?.getAttribute("data-chat-prompt")).toBe("soap bars");
});

it("opens pricing, customers and risk checks in the main chat, regardless of the old result tab", () => {
  useWorkspaceStore.setState({ workspaceId: "b1" });
  at("/check/pricing?tab=result");
  expect(document.querySelector("[data-agent-chat]")?.getAttribute("data-chat-prompt")).toBe("Help me price my product or service");
  cleanup();
  at("/check/customers");
  expect(document.querySelector("[data-agent-chat]")?.getAttribute("data-chat-prompt")).toBe("Help me win more customers");
  cleanup();
  at("/check/risks");
  expect(document.querySelector("[data-agent-chat]")?.getAttribute("data-chat-prompt")).toBe("Review my business risks");
});

it("keeps the full pricing check available when explicitly requested", async () => {
  useWorkspaceStore.setState({ workspaceId: "b1" });
  at("/check/pricing?view=full");
  expect(document.querySelector('[data-check-assistant="pricing"]')).toBeTruthy();
});

it("the Assessment tab offers Run the idea validation, asked in the Assistant (the owner, 30 Oct)", async () => {
  useWorkspaceStore.setState({ workspaceId: "b1" });
  at("/check/idea?view=full&tab=assessment");
  const run = await screen.findByRole("button", { name: "Run the idea validation" });
  fireEvent.click(run);
  await waitFor(() => expect(document.querySelector("[data-idea-assistant]")).toBeTruthy());
});
