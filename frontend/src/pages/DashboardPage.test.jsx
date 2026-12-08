import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import DashboardPage from "./DashboardPage";
import { useWorkspaceStore } from "../store/workspace";

beforeEach(() => useWorkspaceStore.setState({ workspaceId: null, workspaceName: "", workspaceCheckedOnce: true }));
afterEach(cleanup);

it("shows the familiar dashboard launchpad and core actions", () => {
  render(<MemoryRouter><DashboardPage /></MemoryRouter>);
  expect(screen.getByRole("heading", { name: "Your Idea-to-Launch Journey Starts Here" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Start Planning" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Run Validation" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Simulate" })).toBeTruthy();
});

it("keeps dashboard cards stacked on phones and expands them at larger breakpoints", () => {
  render(<MemoryRouter><DashboardPage /></MemoryRouter>);
  const actions = [...document.querySelectorAll("div")].find((node) =>
    node.className?.includes("xl:grid-cols-4") && node.className?.includes("sm:grid-cols-2")
  );
  const metrics = [...document.querySelectorAll("div")].find((node) =>
    node.className?.includes("xl:grid-cols-5") && node.className?.includes("grid-cols-2")
  );
  expect(actions).toBeTruthy();
  expect(metrics).toBeTruthy();
});

it("includes ledger sales in the main dashboard financial overview", async () => {
  const ws = { id: "ws-ledger", data: { financials: {
    invoices: [{ id: "inv", status: "paid", total_amount: 100, payments: [{ amount: 100 }] }],
    expenses: [], sales_ledger: [
      { id: "paid-sale", total: 50, cost_of_sales: 10, paid: true },
      { id: "unpaid-sale", total: 25, paid: false },
    ],
  }, catalogue: { products: [], customers: [], vendors: [] } } };
  localStorage.setItem("ea_token", "test");
  useWorkspaceStore.setState({ workspaceId: "ws-ledger", currency: "GBP", workspaceDataRefreshTrigger: 0 });
  globalThis.fetch = vi.fn(async (url) => new Response(JSON.stringify(String(url).includes("/validation/") ? ws : {}), {
    status: 200, headers: { "Content-Type": "application/json" },
  }));
  render(<MemoryRouter><DashboardPage /></MemoryRouter>);
  await waitFor(() => expect(screen.getByText("£175.00")).toBeTruthy());
  expect(screen.getByText("£140.00")).toBeTruthy();
  expect(screen.getByText("£25.00")).toBeTruthy();
});
