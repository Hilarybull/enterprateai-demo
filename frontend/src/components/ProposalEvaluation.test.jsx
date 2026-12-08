import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";

const { apiRequest } = vi.hoisted(() => ({ apiRequest: vi.fn() }));
vi.mock("../api/client", () => ({ apiRequest: (...args) => apiRequest(...args) }));
vi.mock("../lib/agent", () => ({ submitAgentRequest: vi.fn() }));

import ProposalEvaluation from "./ProposalEvaluation";

afterEach(() => { cleanup(); apiRequest.mockReset(); });

describe("proposal evaluation on new submissions", () => {
  it("checks each unassessed proposal and only names a provisional leader when all criteria have evidence", async () => {
    let current = {
      snapshot: "a".repeat(64), stale: false,
      criteria: [{ text: "Delivery experience", weight: 2 }, { text: "Support", weight: 1 }],
      proposals: ["vendor-a", "vendor-b"].map(id => ({ id, supplier: id, confirmed: {}, suggestion: null, weighted_score: null })),
      provisional_leader_id: null, commercial_flags: {}, comparable_prices: {},
    };
    apiRequest.mockImplementation(async (path, method) => {
      if (method === "GET") return current;
      const id = path.includes("vendor-a") ? "vendor-a" : "vendor-b";
      const findings = id === "vendor-a"
        ? [{ criterion: 0, state: "supported", score: 90, explanation: "Evidence" }, { criterion: 1, state: "supported", score: 80, explanation: "Evidence" }]
        : [{ criterion: 0, state: "supported", score: 70, explanation: "Evidence" }, { criterion: 1, state: "supported", score: 60, explanation: "Evidence" }];
      current = { ...current, proposals: current.proposals.map(p => p.id === id ? { ...p, suggestion: { findings, terms: {} }, suggested_weighted_score: id === "vendor-a" ? 86.67 : 66.67, supported_criteria: 2 } : p), provisional_leader_id: "vendor-a" };
      return current;
    });

    render(<ProposalEvaluation request={{ id: "request", title: "Office support" }} workspaceId="buyer" onClose={() => {}} />);
    await waitFor(() => expect(apiRequest.mock.calls.filter(([path, method]) => method === "POST" && path.includes("/assist/")).length).toBe(2));
    expect(await screen.findByText(/Provisional strongest match:/)).toBeTruthy();
    const leaderScore = screen.getByText(/Provisional evidence score 86.67\/100/);
    expect(within(leaderScore.closest("li")).getByText(/2\/2 criteria supported/)).toBeTruthy();
    expect(screen.getAllByText(/2\/2 criteria supported/)).toHaveLength(2);
  });
});
