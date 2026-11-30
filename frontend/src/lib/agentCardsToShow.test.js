// A form leaves the conversation once it's been dealt with (the owner, 1 Nov: "if they want to attend again they can request").
import { expect, it, vi } from "vitest";

vi.mock("../api/client", () => ({ apiRequest: vi.fn(), apiRequestCached: vi.fn() }));
import { cardsToShow } from "./agent";

const form = { role: "assistant", content: "Here's what's left.", cards: [{ type: "pending" }, { type: "next" }] };
const you = { role: "user", content: "thanks" };

it("keeps the refreshed approval card without repeating the older actionable pack", () => {
  const old={type:"readiness_tasks",topic:"funding",case_id:"a",revision:7};
  const current={...old,revision:8,approval_receipt:"saved"};
  const list=[{role:"assistant",cards:[old]},{role:"assistant",content:"Approved",cards:[current]}];
  expect(cardsToShow(list,0)).toEqual([]);
  expect(cardsToShow(list,1)).toEqual([current]);
  expect(cardsToShow([{cards:[current]},{cards:[old]}],0)).toEqual([current]);
});

it("keeps a form while it is the newest thing in the chat", () => {
  expect(cardsToShow([form], 0).map((c) => c.type)).toEqual(["pending", "next"]);
});

it("drops it once the owner replies, or a newer form comes", () => {
  expect(cardsToShow([form, you], 0)).toEqual([]);
  expect(cardsToShow([form, { role: "assistant", content: "More", cards: [{ type: "choose" }] }], 0)).toEqual([]);
});

it("keeps results as the record, and a draft as one line to show again", () => {
  const list = [{ role: "assistant", content: "Done", cards: [{ type: "score_change" }, { type: "result" }, { type: "preview", item: { draft_id: "d1", open: true }, preview: { text: "long" } }] }, you];
  const kept = cardsToShow(list, 0);
  expect(kept.map((c) => c.type)).toEqual(["score_change", "result", "preview"]);
  expect(kept[2]).toEqual({ type: "preview", item: { draft_id: "d1", open: false } });
});

it("keeps the progress card only while the work is running", () => {
  const list = [{ role: "assistant", content: "Started", cards: [{ type: "progress" }] }, you];
  expect(cardsToShow(list, 0, true).map((c) => c.type)).toEqual(["progress"]);
  expect(cardsToShow(list, 0, false)).toEqual([]);
});


it("one readiness summary per case in a reply, including saved duplicate cards", () => {
  const reply = { role: "assistant", cards: [
    { type: "result", case_id: "a", score: 52 },
    { type: "result", case_id: "b", score: 10 },
    { type: "next", case_id: "a", score: 53 },
    { type: "score_change", case_id: "a", before: 52, after: 53 },
  ] };
  expect(cardsToShow([reply], 0)).toEqual(reply.cards.slice(1));
});
