// Agent audit G7: a task skipped because data it needs is missing is "Not done: needs information", never "Completed".
import { describe, expect, it } from "vitest";
import { runStateLabel, runTone } from "./agent";

describe("task status labels", () => {
  it("says a task that is missing data needs information", () => {
    const run = { status: "succeeded", display_status: "nothing_to_do", needs_information: true, outcome: { skipped: true, reason: "no_costs" } };
    expect(runStateLabel(run)).toBe("Not done: needs information");
    expect(runTone(run)).toBe("amber");
  });

  it("keeps Nothing to do for a task with genuinely nothing to do", () => {
    const run = { status: "succeeded", display_status: "nothing_to_do", needs_information: false, outcome: { skipped: true, reason: "no_customer_revenue" } };
    expect(runStateLabel(run)).toBe("Nothing to do");
    expect(runTone(run)).toBe("slate");
  });

  it("never calls a skipped task Completed", () => {
    const run = { status: "succeeded", outcome: { skipped: true } };
    expect(runStateLabel(run)).not.toBe("Completed");
  });
});
