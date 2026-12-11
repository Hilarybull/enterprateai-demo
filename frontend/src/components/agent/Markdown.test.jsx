import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import Markdown, { blocks } from "./Markdown";

afterEach(cleanup);

const REPLY = `## Cash position

You can afford it, with **£12,400** to spare.

| Supplier | Covered | Price |
|---|---|---|
| PixelWorks | 100% | £8,500.00 |
| WebCraft | 75% | £6,900.00 |

**What to do next:**
1. Chase Greenfield's £9,000 now.
2. Ask BrightTech to pay early.

- A point
  - a detail under it`;

describe("an Agent reply laid out as a business document", () => {
  it("renders headings, paragraphs, tables, numbered and bullet lists", () => {
    render(<Markdown text={REPLY} />);
    expect(screen.getByRole("heading", { name: "Cash position" })).toBeTruthy();
    expect(screen.getByText("£12,400").tagName).toBe("STRONG");
    const table = screen.getByRole("table");
    expect([...table.querySelectorAll("th")].map((th) => th.textContent)).toEqual(["Supplier", "Covered", "Price"]);
    expect(table.querySelectorAll("tbody tr")).toHaveLength(2);
    expect(table.querySelector("td:last-child").className).toContain("text-right");      // figures line up
    const lists = screen.getAllByRole("list");
    expect(lists[0].tagName).toBe("OL");
    expect(lists[0].querySelectorAll(":scope > li")).toHaveLength(2);
    expect(screen.getByText("a detail under it")).toBeTruthy();
    expect(document.body.textContent).not.toContain("|---|");
    expect(document.body.textContent).not.toContain("##");
  });

  it("never reads a reply as HTML, and links only to the app or https", () => {
    render(<Markdown text={'<img src=x onerror="alert(1)"> [ours](/dashboard) [bad](javascript:alert(1)) [site](https://gov.uk)'} />);
    expect(document.querySelector("img")).toBeNull();
    expect(screen.getByText(/<img src=x/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "ours" }).getAttribute("href")).toBe("/dashboard");
    expect(screen.getByRole("link", { name: "site" }).getAttribute("rel")).toContain("noopener");
    expect(screen.queryByRole("link", { name: "bad" })).toBeNull();
  });

  it("keeps plain sentences and line breaks as they were written", () => {
    const parts = blocks("First line\nsecond line\n\nNew paragraph");
    expect(parts.map((p) => p.type)).toEqual(["p", "p"]);
    expect(parts[0].lines).toEqual(["First line", "second line"]);
  });
});
