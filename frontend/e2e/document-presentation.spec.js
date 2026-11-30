import { expect, test } from "@playwright/test";
import { stubApi } from "./stub.js";

for (const width of [390, 1280]) {
  test(`forecast table and loading feedback at ${width}px`, async ({ page }) => {
    await stubApi(page);
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/agent");
    await page.evaluate(async () => {
      const React = (await import("/node_modules/.vite/deps/react.js")).default;
      const { createRoot } = (await import("/node_modules/.vite/deps/react-dom_client.js")).default;
      const { DocView } = await import("/src/components/readiness/Panels.jsx");
      const Button = (await import("/src/components/Button.jsx")).default;
      const mount = document.createElement("div");
      mount.style.cssText = "position:fixed;inset:0;z-index:99999;background:white;padding:12px;overflow:auto";
      document.body.appendChild(mount);
      const rows = Array.from({ length: 13 }, (_, n) => `| ${n + 1}/2027 | GBP 600.00 | GBP 600.00 | GBP 0.00 | GBP 10,200.00 | GBP -9,000.00 | forecast |`).join("\n");
      createRoot(mount).render(React.createElement("div", { style: { maxWidth: 900, margin: "auto" } },
        React.createElement(DocView, { text: `Monthly cash forecast\n\nMONTHLY CASH FORECAST\n| Month | Opening cash | Trading receipts | Financing receipts | Payments | Closing cash | Basis |\n| --- | --- | --- | --- | --- | --- | --- |\n${rows}` }),
        React.createElement(Button, { onClick: () => new Promise(resolve => { window.finishDownload = resolve; }) }, "Download PDF")));
    });
    const table = page.getByRole("table");
    await expect(table).toBeVisible();
    await expect(table.getByRole("columnheader")).toHaveCount(7);
    await expect(table.getByRole("row")).toHaveCount(14);
    const region = page.getByRole("region", { name: "Document table" });
    const size = await region.evaluate(el => ({ width: el.clientWidth, scroll: el.scrollWidth, right: el.getBoundingClientRect().right }));
    expect(size.right).toBeLessThanOrEqual(width);
    if (width === 390) expect(size.scroll).toBeGreaterThan(size.width);
    await page.getByRole("button", { name: "Download PDF", exact: true }).click();
    await expect(page.getByRole("button", { name: "Downloading…" })).toBeDisabled();
    await page.screenshot({ path: `../.tmp/forecast-table-${width}.png` });
    await page.evaluate(() => window.finishDownload());
    await expect(page.getByRole("button", { name: "Download PDF", exact: true })).toBeEnabled();
  });
}
