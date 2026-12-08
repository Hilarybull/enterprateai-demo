import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import PricingPage from "./PricingPage";

const auth = vi.hoisted(() => ({ token: null, subscription: null }));
vi.mock("../store/auth", () => ({ useAuthStore: (select) => select(auth) }));
afterEach(() => {
  cleanup();
  auth.token = null;
});

function LoginDestination() {
  const { search } = useLocation();
  return <p>{new URLSearchParams(search).get("next")}</p>;
}

function showPricing(path) {
  render(<MemoryRouter initialEntries={[path]}>
    <Routes>
      <Route path="/pricing" element={<PricingPage />} />
      <Route path="/login" element={<LoginDestination />} />
    </Routes>
  </MemoryRouter>);
}

it("preserves the Starter plan and annual billing when continuing to sign in", () => {
  showPricing("/pricing?plan=starter_insight&billing=annual");
  fireEvent.click(screen.getByRole("button", { name: /continue with starter/i }));
  expect(screen.getByText("/pricing?plan=starter_insight&billing=annual")).toBeTruthy();
});

it("opens the selected monthly Decision Engine payment options when signed in", () => {
  auth.token = "test-token";
  showPricing("/pricing?plan=decision_engine&billing=monthly");
  expect(screen.getByRole("heading", { name: /subscribe to.*decision engine/i })).toBeTruthy();
  expect(screen.getByText("every month")).toBeTruthy();
});
