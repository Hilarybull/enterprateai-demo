import { afterEach, beforeEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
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
