import { describe, expect, it } from "vitest";
import { survivalNotices } from "./agent";

describe("the survival early warning in the bell", () => {
  it("shows a high or critical risk, with what is due and when", () => {
    const [n] = survivalNotices({ survival_watch: { level: "critical", title: "Cash may not cover salaries for 2 people", gap: 1743.8,
                                                    first_risk: { date: "2026-10-31", short_by: 1743.8 } } });
    expect(n).toMatchObject({ _notifType: "survival", level: "critical", title: "Cash may not cover salaries for 2 people", id: "critical-2026-10-31" });
  });
  it("shows nothing when the risk is low or only to watch, or never checked", () => {
    expect(survivalNotices({ survival_watch: { level: "medium" } })).toEqual([]);
    expect(survivalNotices({ survival_watch: { level: "low" } })).toEqual([]);
    expect(survivalNotices({})).toEqual([]);
    expect(survivalNotices(undefined)).toEqual([]);
  });
  it("comes back under a new id when the risk gets worse, so a dismissed warning isn't hidden for good", () => {
    const a = survivalNotices({ survival_watch: { level: "high", first_risk: { date: "2026-11-30" } } })[0].id;
    const b = survivalNotices({ survival_watch: { level: "critical", first_risk: { date: "2026-10-31" } } })[0].id;
    expect(a).not.toBe(b);
  });
});

import { progressText } from "./agent";

describe("progress through a message's tasks", () => {
  it("says how many are done and the latest one, by its specialist", () => {
    expect(progressText({ done: 2, total: 3, tasks: [
      { title: "Add Greenfield Cleaning as a customer", agent: 4, status: "done" },
      { title: "Create a £1,500 quotation", agent: 3, status: "waiting_approval" },
      { title: "Prepare a website proposal", agent: 2, status: "not_started" }] }))
      .toBe("2 of 3 tasks done · Agent 3, Create a £1,500 quotation: waiting for your approval");
    expect(progressText({ done: 0, total: 2, tasks: [{ title: "A", status: "not_started" }] })).toBe("0 of 2 tasks done");
    expect(progressText(undefined)).toBe("");
  });
});
