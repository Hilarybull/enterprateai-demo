import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { DocView } from "./Panels";
import { Btn } from "./Fields";
import Button from "../Button";
import ActionButton from "../ActionButton";

afterEach(cleanup);

it("renders forecast markup as accessible rows and columns inside a horizontal scroll region", () => {
  render(<DocView text={"Monthly cash forecast\n\nMONTHLY CASH FORECAST\n| Month | Opening cash | Payments | Closing cash |\n| --- | --- | --- | --- |\n| Nov 2026 | GBP 600.00 | GBP 10,200.00 | GBP -9,000.00 |\n\nSource: Saved forecast"} />);
  const table = screen.getByRole("table");
  expect(within(table).getAllByRole("columnheader")).toHaveLength(4);
  expect(within(table).getByRole("rowheader", { name: "Nov 2026" })).toBeTruthy();
  expect(within(table).getByRole("cell", { name: "GBP -9,000.00" })).toBeTruthy();
  expect(screen.getByRole("region", { name: "Document table" }).className).toContain("overflow-x-auto");
  expect(screen.queryByText(/\| ---/)).toBeNull();
  expect(screen.getByText("Saved forecast")).toBeTruthy();
});

it.each([Btn, Button, ActionButton])("shared buttons show progress and prevent duplicate clicks until an action finishes (%#)", async (Control) => {
  let finish;
  let calls = 0;
  render(<Control onClick={() => { calls++; return new Promise((resolve) => { finish = resolve; }); }}>Download PDF</Control>);
  fireEvent.click(screen.getByRole("button", { name: "Download PDF" }));
  const pending = screen.getByRole("button", { name: "Downloading…" });
  expect(pending.disabled).toBe(true);
  expect(pending.getAttribute("aria-busy")).toBe("true");
  fireEvent.click(pending);
  expect(calls).toBe(1);
  await act(async () => finish());
  expect(screen.getByRole("button", { name: "Download PDF" }).disabled).toBe(false);
});
