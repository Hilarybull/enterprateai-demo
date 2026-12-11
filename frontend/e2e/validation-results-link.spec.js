// "See details" on an idea validation opens its results and stays there (the owner, 26 Oct: it came back to the start page).
// Every API call is answered by stubs here: nothing reaches a server.
import { expect, test } from "@playwright/test";
import { stubApi } from "./stub.js";

for (const [mode, title] of [
  ["results", "the validation results link lands on the results page and stays"],
  ["form", "the saved validation opens from Edit inputs without credits"],
  ["score", "editing a comprehensive validation previews its score without starting paid research"],
]) {
  test(title, async ({ page }) => {
    await stubApi(page);
    const entry = { id: "agent-1", type: "v4_validation", title: "Bush Clearing", status: "pending", journey: "comprehensive", created_at: "2026-10-26T12:00:00Z",
      payload: {
        step1: { idea_name: "Bush Clearing", idea_type: "service" },
        step2: { problem_description: "Landowners have overgrown paths" },
        step3: { primary_segment: "Local landowners" },
        step5: { solution_description: "Provide a scheduled clearing service" },
        validation_mode: "comprehensive",
      },
      result: { scores: { potential_score: 8, evidence_confidence_score: 30 }, verdict: { category: "Risky" }, risk_flags: [], experiments: [] } };
    await page.route("http://api.test/validation/A", async (route) => {
      if (route.request().method() !== "GET") return route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ id: "A", name: "E2E Car Wash Abuja", data: { workspace_profile: { company_name: "E2E Car Wash Abuja" }, onboarding: { completed: true }, validation_history: [entry] } }) });
    });
    const requests = [];
    page.on("request", (request) => {
      if (request.method() === "POST" && request.url().includes("/validation/evaluate-v4")) requests.push(request.url());
    });
    await page.route("http://api.test/validation/A/history/agent-1/score-preview", async (route) => {
      expect(route.request().postDataJSON().inputs.step1.idea_name).toBe("Bush Clearing");
      await route.fulfill({ json: { scores: { potential_score: 61 } } });
    });
    await page.goto("/validation?history_id=agent-1&history_type=v4_validation" + (mode === "results" ? "&view=results" : ""));
    if (mode === "score") {
      await expect(page.getByRole("button", { name: "View saved results · 0 credits" })).toBeVisible();
      for (let step = 1; step < 12; step += 1) {
        await page.getByRole("button", { name: "Continue", exact: true }).click();
      }
      await page.getByRole("button", { name: "Preview updated score · 0 credits" }).click();
      await expect(page.getByRole("status").filter({ hasText: "Updated score preview: 61/100" })).toBeVisible();
    } else {
      if (mode === "form") await page.getByRole("button", { name: "View saved results · 0 credits" }).click();
      await expect.poll(() => new URL(page.url()).pathname, { timeout: 15000 }).toBe("/results");
      await page.waitForTimeout(1500);
      expect(new URL(page.url()).pathname).toBe("/results");
    }
    expect(requests).toEqual([]);
    await expect(page.getByRole("button", { name: "Use 25 credits" })).toHaveCount(0);
  });
}
