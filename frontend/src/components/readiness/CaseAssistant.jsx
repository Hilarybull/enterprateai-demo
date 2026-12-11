// The Assistant tab (the owner's mockups, 27 Oct: "exactly like the mockups"): the conversation in the middle with its cards
// (what was checked in the records, the result and its gaps, how to continue, the research in progress, the score before and
// after, what to do next), and beside it the business, the score, recent activity and quick actions. Everything shown comes
// from the case and the business's own records; nothing is invented, and nothing is used before the owner approves it.
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import ChatMessageInput from "../ChatMessageInput";
import Markdown from "../agent/Markdown";
import { createPortal } from "react-dom";
import { useNavigate, useSearchParams } from "react-router-dom";
import { apiRequest } from "../../api/client";
import { noteCameFrom } from "../../lib/cameFrom";
import UkDateInput from "../UkDateInput";
import { AFTER_WORDS, DOES_IT, NEW_REQUEST, cardsToShow, questionOf, useFollowRuns, agentErrorMessage, approveAction, continueConversation, doesItFirst, getChat, getConversation, replyText, saveChat, submitAgentRequest } from "../../lib/agent";
import { sectionCounts } from "../../lib/caseSteps";
import { attest, getPath, isReady, milestoneWords, reviewDocument, saveForecast } from "../../lib/readiness";
import { AddEvidence } from "./Evidence";
import { useAuthStore } from "../../store/auth";
import { PreviewCard, SLOW, ScenarioCard, SegmentsCard, chatActions, said as sayDone } from "../agent/ChatActions";
import { ActivitySheet, BreakdownSheet, ProfileSheet, StepsSheet } from "../agent/Sheets";
import { SavedResearch } from "../../pages/ReadinessPage";
import { ActionsPanel } from "./Panels";

const BOX = "rounded-2xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900";
const LINK = "inline-flex items-center gap-1 text-[13px] font-semibold text-brand-700 hover:underline dark:text-brand-300";
// A yes to a price just said, as the dashboard's Agent reads it
const YES = /^\s*(?:start|yes|yeah|yep|ok(?:ay)?|sure|go ahead|go on|do it|proceed|please do|confirm)\b/i;
const WORDS = {
  funding: { area: "funding readiness", result: "Your funding readiness result", score: "Funding Readiness Score", ready: "Funding ready",
    progress: "Funding research in progress", checking: "I'm checking your records to assess your funding readiness.",
    start: ["How ready am I for funding?", "What's missing?", "Help me complete it"] },
  launch: { area: "launch readiness", result: "Your launch readiness result", score: "Launch Readiness Score", ready: "Ready to launch",
    progress: "Launch research in progress", checking: "I'm checking your records to assess your launch readiness.",
    start: ["How ready is my launch?", "What's missing?", "Help me complete it"] },
  idea: { area: "idea", result: "Initial viability result", score: "Viability", ready: "Strong viability",
    progress: "Research in progress", checking: "Checking the information already available about your proposed service.",
    start: ["Is my idea worth launching?", "What's holding it back?", "Research it for me"] },
};

const clock = (at) => { try { return new Date(at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }); } catch { return ""; } };
function ago(at) {
  const s = Math.max(0, (Date.now() - new Date(at).getTime()) / 1000);
  if (!Number.isFinite(s)) return "";
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}
function money(n, ccy) {
  try { return new Intl.NumberFormat(undefined, { style: "currency", currency: ccy || "GBP", currencyDisplay: "narrowSymbol", maximumFractionDigits: 0 }).format(Number(n) || 0); } catch { return String(n); }
}
// "Suggested by the Agent." on its own, never "Drafted suggested by the Agent." (the owner, 28 Oct)
export const fromLine = (src) => { const t = String(src || "from your records and research").trim(); return /^suggested/i.test(t) ? `${t[0].toUpperCase()}${t.slice(1)}.` : `Drafted ${t}.`; };
// A money draft as money ("4000.0" is ₦4,000); anything else as it is
const isAmount = (v) => /^\s*-?\d[\d,]*(\.\d+)?\s*$/.test(String(v ?? ""));
const pct = (n) => Math.max(0, Math.min(100, Math.round(Number(n) || 0)));
const tone = (n) => (n >= 70 ? "emerald" : n >= 40 ? "amber" : "rose");
const STROKE = { emerald: "stroke-emerald-500", amber: "stroke-amber-500", rose: "stroke-rose-500" };
const BAR = { emerald: "bg-emerald-500", amber: "bg-amber-500", rose: "bg-rose-500" };

// The mockups' line icons (the owner, 27 Oct: "match the icons"), one stroke style, drawn here so nothing is fetched
const PATHS = {
  doc: "M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6", bars: "M5 20V10M10 20V4M15 20v-7M20 20v-4", users: "M9 11a4 4 0 100-8 4 4 0 000 8zM2 21c0-4 3-6 7-6s7 2 7 6M17 11a3 3 0 000-6M22 21c0-3-2-5-5-5",
  tag: "M3 12V4h8l10 10-8 8zM7.5 7.5h.01", db: "M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3zM4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3",
  trend: "M3 17l6-6 4 4 8-8M15 7h6v6", target: "M12 21a9 9 0 100-18 9 9 0 000 18zM12 16a4 4 0 100-8 4 4 0 000 8zM12 12h.01", pie: "M12 3v9h9A9 9 0 1112 3zM15 3.5A9 9 0 0120.5 9H15z",
  upload: "M14 3H7v18h10V8zM14 3v5h5M12 18v-6M9 14l3-3 3 3", plug: "M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3zM4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6",
  invoice: "M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6", mail: "M3 6h18v12H3zM3 7l9 6 9-6", bulb: "M9 18h6M10 21h4M12 3a6 6 0 00-4 10.5c.8.8 1 1.5 1 2.5h6c0-1 .2-1.7 1-2.5A6 6 0 0012 3z",
  layers: "M12 3l9 5-9 5-9-5zM3 13l9 5 9-5", pen: "M4 20h4L20 8l-4-4L4 16zM14 6l4 4", sparkles: "M12 3l1.6 4.4L18 9l-4.4 1.6L12 15l-1.6-4.4L6 9l4.4-1.6z",
};
function Glyph({ name, className = "h-5 w-5" }) {
  return <svg aria-hidden="true" viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={PATHS[name] || PATHS.doc} /></svg>;
}
const SECTION_ICON = { goal: "target", market: "pie", traction: "trend", finances: "bars", team: "users", documents: "doc", customers: "users", economics: "tag",
  cash: "bars", delivery: "layers", operations: "layers", prerequisites: "doc", idea: "bulb", customer: "users", margin: "tag", break_even: "bars", capacity: "layers",
  demand: "trend", competitors: "pie" };
const RECORD_ICON = { profile: "doc", revenue: "bars", customers: "users", pricing: "tag", costs: "db", sales: "trend", customer: "users", capacity: "layers", price: "tag", demand: "bars" };
function Ok({ className = "h-5 w-5" }) {
  return <svg aria-hidden="true" viewBox="0 0 24 24" className={`${className} text-emerald-600`} fill="none" stroke="currentColor" strokeWidth="1.8"><circle cx="12" cy="12" r="9" /><path d="M8 12.5l2.7 2.7L16 10" strokeLinecap="round" strokeLinejoin="round" /></svg>;
}
function Spark() {
  return <svg aria-hidden="true" viewBox="0 0 24 24" className="h-5 w-5 text-brand-600" fill="currentColor"><path d="M12 2l1.9 6.1L20 10l-6.1 1.9L12 18l-1.9-6.1L4 10l6.1-1.9z" /></svg>;
}
function Check({ className = "h-5 w-5" }) {
  return <svg aria-hidden="true" viewBox="0 0 24 24" className={`${className} text-emerald-600`} fill="currentColor"><path d="M12 2a10 10 0 100 20 10 10 0 000-20zm-1.2 14.2l-4-4 1.4-1.4 2.6 2.6 5.6-5.6 1.4 1.4z" /></svg>;
}
function Spinner({ className = "h-4 w-4" }) {
  return <span aria-hidden="true" className={`${className} inline-block shrink-0 animate-spin rounded-full border-2 border-brand-200 border-t-brand-600`} />;
}
function Info({ children }) {
  return (
    <p className="mt-3 flex items-start gap-2 rounded-xl bg-brand-50 px-3 py-2.5 text-[12.5px] text-brand-900 dark:bg-brand-950/40 dark:text-brand-100">
      <svg aria-hidden="true" viewBox="0 0 24 24" className="mt-px h-4 w-4 shrink-0" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 8h.01" /></svg>
      <span>{children}</span>
    </p>
  );
}
function Ring({ score, size = 132, label, toneOf = null }) {
  const n = score === null || score === undefined ? null : pct(score);
  const r = (size - 14) / 2;
  const c = 2 * Math.PI * r;
  return (
    <div className="relative shrink-0" style={{ width: size, height: size }} data-assistant-ring={n ?? ""}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden="true" className="-rotate-90">
        <circle cx={size / 2} cy={size / 2} r={r} strokeWidth="11" fill="none" className="stroke-slate-100 dark:stroke-slate-800" />
        {n !== null && <circle cx={size / 2} cy={size / 2} r={r} strokeWidth="11" fill="none" strokeLinecap="round" className={`${STROKE[toneOf || tone(n)]} transition-[stroke-dashoffset] duration-700`}
          strokeDasharray={c} strokeDashoffset={c * (1 - n / 100)} />}
      </svg>
      <span className="absolute inset-0 flex flex-col items-center justify-center text-center">
        <span className="text-[30px] font-bold leading-none tabular-nums text-slate-900 dark:text-slate-50">{n ?? "?"}<span className="text-[15px] font-semibold text-slate-500">/100</span></span>
        {label && <span className="mt-1 max-w-[62%] text-[11.5px] leading-tight text-slate-500">{label}</span>}
      </span>
    </div>
  );
}
const CHIP = { Missing: "bg-rose-50 text-rose-700 dark:bg-rose-950/40 dark:text-rose-200", Incomplete: "bg-amber-50 text-amber-800 dark:bg-amber-950/40 dark:text-amber-200",
  "Needs improvement": "bg-amber-50 text-amber-800 dark:bg-amber-950/40 dark:text-amber-200", Available: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-200",
  "Not found": "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300", Completed: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-200",
  "To do": "bg-amber-50 text-amber-800 dark:bg-amber-950/40 dark:text-amber-200" };
const Chip = ({ children }) => <span className={`shrink-0 whitespace-nowrap rounded-md px-2 py-0.5 text-[11.5px] font-semibold ${CHIP[children] || CHIP["Not found"]}`}>{children}</span>;

/** The case's areas with what each still needs: Missing (nothing in it), Incomplete (partly), Needs improvement (filled, with a step). */
function gapsOf(subject, steps) {
  // The check's own open steps count too: an area with one is never "Completed" (the owner's QA, 27 Oct)
  const open = [...steps, ...(subject.actions || []).filter((x) => ["open", "in_progress", "awaiting_evidence"].includes(x.status) && x.section
    && !steps.some((st) => st.section === x.section && st.key === x.code)).map((x) => ({ section: x.section, key: x.code }))];
  return sectionCounts(subject, open).map((x) => ({ ...x, title: (subject.sections || []).find((s) => s.key === x.key)?.title || x.key,
    state: x.done ? "Completed" : x.answered === 0 ? "Missing" : / to fix$/.test(x.text) ? "Needs improvement" : "Incomplete" }));
}

// ── The cards in the conversation ────────────────────────────────────────────

function RecordsCard({ records, live, words, title = ["Reviewing business information", "Business information reviewed"] }) {
  const [shown, setShown] = useState(live ? 0 : records.length);
  useEffect(() => {
    if (shown >= records.length) return undefined;
    const t = setTimeout(() => setShown((n) => n + 1), 450);
    return () => clearTimeout(t);
  }, [shown, records.length]);
  const done = shown >= records.length;
  return (
    <div className={`${BOX} p-5`} data-card="records">
      <div className="flex items-start gap-3.5">
        {done ? <Check className="h-9 w-9" /> : <Spinner className="h-9 w-9 border-[3px]" />}
        <div>
          <p className="text-[17px] font-bold text-slate-900 dark:text-slate-50">{done ? title[1] : title[0]}</p>
          <p className="text-[13px] text-slate-500">{words.checking}</p>
        </div>
      </div>
      <ul className="mt-4 divide-y divide-slate-100 dark:divide-slate-800">
        {records.map((r, i) => (
          <li key={r.key} className="flex items-center justify-between gap-3 py-3 text-[14.5px]">
            <span className="flex items-center gap-3.5 text-slate-800 dark:text-slate-100">
              {i < shown && r.available ? <Check /> : <span className="h-5 w-5 rounded-full border-2 border-slate-300 dark:border-slate-600" />}
              <span className="text-slate-600 dark:text-slate-300"><Glyph name={RECORD_ICON[r.key]} /></span>
              {r.label}
            </span>
            <span className="text-[13px]">
              {i < shown ? (r.available ? <span className="inline-flex items-center gap-1.5 font-medium text-emerald-600"><Ok className="h-[18px] w-[18px]" />Completed</span> : <span className="text-slate-500">Not found</span>)
                : i === shown ? <span className="inline-flex items-center gap-1.5 text-slate-500"><Spinner className="h-4 w-4" />Scanning…</span> : <span className="text-slate-400">Pending</span>}
            </span>
          </li>
        ))}
      </ul>
      <Info>{done ? "I only use what's in your records. Anything not found stays empty until you add it or approve a draft." : "This usually takes a few seconds. I'll then check your readiness and suggest next steps."}</Info>
    </div>
  );
}

function ResultCard({ subject, steps, records, words, score, onOpen }) {
  const gaps = gapsOf(subject, steps).filter((g) => g.state !== "Completed");
  const sm = subject.summary || {};
  const ready = isReady({ ...sm, score: score ?? sm.score });
  return (
    <div className={`${BOX} p-5`} data-card="result">
      <div className="flex flex-col items-start gap-5 sm:flex-row sm:items-center">
        {/* The ring says what the badge says (the owner, 28 Oct: a green ring beside "Important gaps identified") */}
        <Ring score={score} label={ready ? words.ready : "So far"} toneOf={ready ? "emerald" : gaps.length ? "rose" : "amber"} />
        <div className="min-w-0 flex-1">
          <p className="text-[18px] font-bold text-slate-900 dark:text-slate-50">{words.result}</p>
          <span className={`mt-2 inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-[13px] font-semibold ${ready ? "bg-emerald-50 text-emerald-700" : gaps.length ? "bg-rose-50 text-rose-700" : "bg-amber-50 text-amber-800"}`}>
            {ready ? words.ready : gaps.length ? "Important gaps identified" : "Run the check to see your result"}
          </span>
          <p className="mt-2 text-[13.5px] text-slate-600 dark:text-slate-300">
            {/* The one count of what is left, as the Checklist says it (the owner, 28 Oct: "2 things" here, another number there) */}
            {ready ? "Every area is complete and the key evidence is in place."
              : typeof sm.open_actions === "number" && sm.open_actions > 0 ? `${sm.open_actions} thing${sm.open_actions === 1 ? "" : "s"} to do first${sm.next_action?.title ? `, starting with: ${String(sm.next_action.title).replace(/\.$/, "")}.` : "."}`
              : gaps.length ? `There ${gaps.length === 1 ? "is 1 area" : `are ${gaps.length} areas`} to address before you're ready.` : "Your answers are in. Run the check to see where you stand."}
          </p>
        </div>
      </div>
      {/* Two columns while there is room for both in full; stacked when there isn't, never a label cut off (the owner, 28 Oct) */}
      <div className="ea-two-col mt-4 grid gap-3">
        <div className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
          <p className="mb-1 text-[14px] font-bold text-slate-900 dark:text-slate-100">Readiness gaps</p>
          {gaps.length ? (
            <ul>{gaps.map((g) => (
              <li key={g.key}><button type="button" data-row onClick={() => onOpen(g.key)} className="flex w-full items-center justify-between gap-2 py-1.5 text-left text-[13.5px] text-slate-700 hover:text-brand-700 dark:text-slate-200">
                <span className="flex min-w-0 flex-1 items-center gap-2.5"><span className="shrink-0 text-slate-600"><Glyph name={SECTION_ICON[g.key]} className="h-[18px] w-[18px]" /></span><span className="min-w-0 leading-snug">{g.title}</span></span>
                <span className="flex shrink-0 items-center gap-1.5"><Chip>{g.state}</Chip><span aria-hidden="true" className="text-slate-400">›</span></span>
              </button></li>
            ))}</ul>
          ) : <p className="py-1.5 text-[13px] text-slate-500">No gaps left.</p>}
        </div>
        <div className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
          <p className="mb-1 text-[14px] font-bold text-slate-900 dark:text-slate-100">Available information</p>
          <ul>{records.map((r) => (
            <li key={r.key} className="flex items-center justify-between gap-2 py-1.5 text-[13.5px] text-slate-700 dark:text-slate-200">
              <span className="flex min-w-0 flex-1 items-center gap-2">{r.available ? <Check className="h-[18px] w-[18px] shrink-0" /> : <span className="h-4 w-4 shrink-0 rounded-full border-2 border-slate-300" />}<span className="shrink-0 text-slate-600"><Glyph name={RECORD_ICON[r.key]} className="h-4 w-4" /></span><span className="min-w-0 leading-snug">{r.label}</span></span>
              <Chip>{r.available ? "Available" : "Not found"}</Chip>
            </li>
          ))}</ul>
        </div>
      </div>
      {!ready && gaps.length > 0 && (
        <div className="mt-3 flex items-start gap-3 rounded-xl bg-blue-50 px-4 py-3 text-[13px] text-slate-700 dark:bg-brand-950/40 dark:text-slate-200">
          <span className="text-blue-600"><Glyph name="bulb" className="h-6 w-6" /></span>
          {/* "Shows potential" only when something on record shows it (the owner's QA, 31 Oct: said with nothing found) */}
          <span><span className="block font-semibold text-blue-900 dark:text-blue-100">{records.some((r) => r.available)
            ? "Your business shows potential, but there are some important gaps." : "You're at the starting line, with a clear path forward."}</span>
            Closing the missing and incomplete areas raises your score. It shows how prepared you are, not whether {subject.kind === "launch_initiative" || subject.kind === "launch" || /launch/i.test(words.area || "") ? "the launch will succeed" : "funding will be given"}.</span>
        </div>
      )}
    </div>
  );
}

function ChooseCard({ subject, steps, price, onHelp, onSelf, busy, reuse = false, options = false, topics = [], fixed = false }) {
  const [pick, setPick] = useState("help");
  if (options) return (
    // "Find options": a search for the funders that fit, never the general "complete your case" offer (the owner, 28 Oct)
    <div className={`${BOX} p-5`} data-card="choose" data-options>
      <p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">Find funding options</p>
      <p className="mt-1 text-[13.5px] text-slate-600 dark:text-slate-300">I'll search for programmes, lenders and investors that fit your case: its country, kind of funding, amount and sector. Each option comes with its source.</p>
      {topics.length > 0 && <ul className="mt-2 list-disc space-y-0.5 pl-5 text-[13.5px] text-slate-700 dark:text-slate-200">{topics.map((t) => <li key={t}>{t}</li>)}</ul>}
      <p className="mt-2 text-[13px] text-slate-500">{price ? `Up to ${price} credits, and you only pay for what I find.` : reuse ? "Free: nothing has changed since your last search, so it is shown again." : "Free."}</p>
      <button type="button" disabled={busy} onClick={onHelp} className="mt-3 rounded-lg bg-brand-600 px-4 py-2 text-[13.5px] font-semibold text-white hover:bg-brand-700 disabled:opacity-60">
        {`Search${price ? ` · up to ${price} credits` : ""}`}
      </button>
    </div>
  );
  const gaps = gapsOf(subject, steps).filter((g) => g.state !== "Completed");
  const Option = ({ id, title, text, recommended, icon }) => (
    <button type="button" role="radio" aria-checked={pick === id} onClick={() => setPick(id)}
      className={`relative flex-1 rounded-xl border p-4 text-left transition ${pick === id ? "border-brand-500 bg-brand-50/60 ring-1 ring-brand-500 dark:bg-brand-950/30" : "border-slate-200 hover:border-slate-300 dark:border-slate-700"}`}>
      <span className={`absolute right-3 top-3 h-4 w-4 rounded-full border-2 ${pick === id ? "border-brand-600 bg-brand-600 shadow-[inset_0_0_0_3px_white]" : "border-slate-300"}`} aria-hidden="true" />
      <span className="mb-2 flex h-10 w-10 items-center justify-center rounded-full bg-blue-50 text-brand-600"><Glyph name={icon} /></span>
      <span className="block pr-6 text-[14.5px] font-bold text-slate-900 dark:text-slate-50">{title}</span>
      <span className="mt-1 block text-[13px] text-slate-600 dark:text-slate-300">{text}</span>
      {recommended && <span className="mt-2 inline-block rounded-full bg-brand-100 px-2 py-0.5 text-[11px] font-semibold text-brand-800">Recommended</span>}
    </button>
  );
  return (
    <div className={`${BOX} p-5`} data-card="choose">
      <p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">Choose how to continue</p>
      <p className="text-[13px] text-slate-500">I can complete the missing information from your records, trusted sources and benchmarks, or you can enter it yourself.</p>
      <div role="radiogroup" aria-label="How to continue" className="mt-3 flex flex-col gap-3 sm:flex-row">
        <Option id="help" icon="sparkles" title="Help me complete it" recommended text={`I'll research and prepare the missing information, then show you everything for review and approval.${price ? (fixed ? ` ${price} credits.` : ` Up to ${price} credits.`) : reuse ? " Free: nothing has changed since your last research, so it is shown again." : " Free."}`} />
        <Option id="self" icon="pen" title="Enter information myself" text="I'll take you through each section and you enter the information yourself." />
      </div>
      {gaps.length > 0 && (
        <div className="mt-4">
          <p className="text-[13.5px] font-bold text-slate-900 dark:text-slate-100">Missing information ({gaps.length} area{gaps.length === 1 ? "" : "s"})</p>
          <ul className="mt-1 space-y-1">{gaps.map((g) => (
            <li key={g.key} className="flex items-center gap-2.5 text-[13.5px] text-slate-800 dark:text-slate-200">
              {/* All answered but a step still open: to confirm, never shown as missing (the owner, 28 Oct) */}
              <span className={`flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full text-[11px] font-bold text-white ${g.answered >= g.total ? "bg-amber-500" : "bg-rose-500"}`} aria-hidden="true">!</span>
              <span className="min-w-0 flex-1 leading-snug sm:w-48 sm:flex-none">{g.title}</span>
              <span className="shrink-0 whitespace-nowrap text-slate-500">{g.answered >= g.total ? `Answered, ${(/: (\d+) to fix$/.exec(g.text) || [0, 1])[1]} to confirm` : <>{g.answered} of {g.total}<span className="max-sm:hidden"> answered</span></>}</span></li>
          ))}</ul>
        </div>
      )}
      <Info>All researched and prepared information is shown to you for review and approval before it becomes part of your case.</Info>
      <button type="button" disabled={busy} onClick={() => (pick === "help" ? onHelp() : onSelf())}
        className="mt-3 rounded-lg bg-brand-600 px-4 py-2 text-[13.5px] font-semibold text-white hover:bg-brand-700 disabled:opacity-60">
        {pick === "help" ? `Start${price ? (fixed ? ` · ${price} credits` : ` · up to ${price} credits`) : ""}` : "Enter it myself"}
      </button>
    </div>
  );
}

function ProgressCard({ subject, steps, ctx, words, onReview, onRetry, draftsOnly = false, justStarted = false, drafts = 0, options = false, onDecideAll = null, onResults = null, onNext = null }) {
  const [deciding, setDeciding] = useState("");
  const gaps = gapsOf(subject, steps).filter((g) => g.state !== "Completed");
  // Drafts waiting are the research done (the owner, 28 Oct: "9 drafts waiting" beside "Processing…")
  const review = ((!draftsOnly && ctx?.research?.state === "review") || drafts > 0) && !ctx?.working;      // funding and launch: its drafts, never a list of leftover findings
  const done = review || (ctx?.research?.state === "adopted" && !ctx?.working);      // drafts back win over an older failure (29 Oct)
  // Not running and nothing to show for it: said, with Retry, never a spinner for ever (the owner, 28 Oct)
  if (ctx && !ctx.working && !done && (ctx.failed || !justStarted)) {
    return (
      <div className={`${BOX} p-5`} data-card="progress" data-research-failed>
        <p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">The research didn't finish</p>
        <p className="mt-1 text-[13.5px] text-slate-600 dark:text-slate-300">{ctx.failed || "It stopped before it found anything. Nothing was charged."}</p>
        {onRetry && <button type="button" onClick={onRetry} className="mt-3 rounded-lg bg-brand-600 px-4 py-2 text-[13.5px] font-semibold text-white hover:bg-brand-700" data-research-retry>Retry</button>}
      </div>
    );
  }
  return (
    <div className={`${BOX} p-5`} data-card="progress">
      {/* Side by side only when the card has room for both (the owner, 30 Oct: squeezed beside the snapshot column) */}
      <div className="flex flex-wrap gap-4">
        <div className="min-w-0 flex-[3_1_20rem]">
          <div className="flex items-center gap-3">
            {done ? <Check className="h-8 w-8" /> : <Spinner className="h-8 w-8" />}
            <div>
              <p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">{options ? (done ? "Funding options found" : "Searching for funding options") : done ? "Research complete" : words.progress}</p>
              {/* What came back, said as it is (the owner, 28 Oct: three areas "Drafted", one finding) */}
              <p className="text-[13px] text-slate-500" data-research-found>{done && options ? ((ctx?.funding_options || []).length ? `${ctx.funding_options.length} option${ctx.funding_options.length === 1 ? "" : "s"} found, each with its source. They're below.` : "No options with a source I could check this time.") : done ? drafts > 0 ? `${drafts} draft${drafts === 1 ? "" : "s"} to review before I use ${drafts === 1 ? "it" : "them"}.` : (!review && ctx?.research?.state === "adopted" ? "Your findings are reviewed and in use." : ctx?.research?.findings ? `${ctx.research.findings} finding${ctx.research.findings === 1 ? "" : "s"} to review before I use ${ctx.research.findings === 1 ? "it" : "them"}.` : "Nothing found this time. Nothing was charged for it.") : options ? "Programmes, lenders and investors that fit your case's country, kind of funding, amount and sector, each with its source." : "I'm completing your information from your records and trusted sources."}</p>
            </div>
          </div>
          {!done && <div className="mt-3 h-2 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800"><div className="h-full w-1/3 animate-pulse rounded-full bg-brand-600" /></div>}
          {!done && <p className="mt-2 text-[12.5px] text-slate-500" data-research-eta>{options ? "This usually takes about 2 minutes." : "This usually takes 2 to 3 minutes."} You can carry on while I work, and I'll say here when it's done.</p>}
          <ul className="mt-3 space-y-2">{(options ? [] : gaps.length ? gaps : gapsOf(subject, steps)).slice(0, 6).map((g) => (
            <li key={g.key} className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 px-3 py-2.5 text-[13.5px] dark:border-slate-700">
              <span className="flex min-w-0 flex-1 items-center gap-3 font-semibold text-slate-800 dark:text-slate-100"><span className="shrink-0 text-slate-600"><Glyph name={SECTION_ICON[g.key]} /></span><span className="min-w-0">{g.title}</span></span>
              {done ? <span className="flex shrink-0 items-center gap-1.5 whitespace-nowrap text-[12.5px] font-semibold text-slate-600"><Check className="h-4 w-4" />Checked</span>
                : <span className="flex shrink-0 items-center gap-1.5 whitespace-nowrap text-[12.5px] text-brand-700"><Spinner className="h-3.5 w-3.5" />Processing…</span>}
            </li>
          ))}</ul>
          {/* The price against what others charge, said in the chat (the owner, 28 Oct) */}
          {done && ctx?.idea?.price_check?.text && <p className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-[13.5px] text-amber-900" data-price-check>{ctx.idea.price_check.text}</p>}
          {/* The next step once the research is done, reviewed or not: the Idea Validation (the owner, 29 Oct) */}
          {/* Done never ends without a step (the owner, 30 Oct: "you have marked everything checked, yet no CTA"): the drafts
              still waiting first, then what is left on the plan */}
          {(review || (done && (onResults || onNext || drafts > 0))) && (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              {(review || drafts > 0) && <button type="button" onClick={onReview} className="rounded-lg bg-brand-600 px-4 py-2 text-[13.5px] font-semibold text-white hover:bg-brand-700" data-review-findings>
                {drafts > 0 ? `Review drafts (${drafts})` : `Review findings${ctx.research?.findings ? ` (${ctx.research.findings})` : ""}`}
              </button>}
              {/* Decided here too, and the result it changes one press away (the owner, 28 Oct: "option to see the validation result
                  dashboard, accept or reject") */}
              {review && !drafts && onDecideAll && ctx?.research?.run_id && <>
                <button type="button" disabled={Boolean(deciding)} onClick={async () => { setDeciding("accept"); try { await onDecideAll("accept"); } finally { setDeciding(""); } }}
                  className="rounded-lg border border-brand-600 px-4 py-2 text-[13.5px] font-semibold text-brand-700 hover:bg-brand-50 disabled:opacity-60" data-accept-all>{deciding === "accept" ? "Accepting…" : "Accept all"}</button>
                <button type="button" disabled={Boolean(deciding)} onClick={async () => { setDeciding("reject"); try { await onDecideAll("reject"); } finally { setDeciding(""); } }}
                  className="rounded-lg border border-slate-300 px-4 py-2 text-[13.5px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60 dark:border-slate-600 dark:text-slate-200" data-reject-all>{deciding === "reject" ? "Rejecting…" : "Reject all"}</button>
              </>}
              {onResults && <button type="button" onClick={onResults} className={review ? "ml-auto text-[13.5px] font-semibold text-brand-700 hover:underline dark:text-brand-300" : "rounded-lg bg-brand-600 px-4 py-2 text-[13.5px] font-semibold text-white hover:bg-brand-700"} data-see-results>Run the Idea Validation →</button>}
              {!onResults && onNext && done && <button type="button" onClick={onNext}
                className={review || drafts > 0 ? "rounded-lg border border-brand-600 px-4 py-2 text-[13.5px] font-semibold text-brand-700 hover:bg-brand-50" : "rounded-lg bg-brand-600 px-4 py-2 text-[13.5px] font-semibold text-white hover:bg-brand-700"} data-see-next>See your next steps →</button>}
            </div>
          )}
        </div>
        <div className="min-w-0 flex-[1_1_14rem] self-start rounded-xl bg-brand-50/70 p-4 dark:bg-brand-950/30">
          <p className="flex items-center gap-2 text-[13.5px] font-bold text-slate-900 dark:text-slate-100"><Spark />What EnterprateAI is doing</p>
          <ul className="mt-3 space-y-3 text-[12.5px]">
            {[["Reusing your business data", "From your profile, customers and transactions.", true],
              ["Researching supporting evidence", "Market data and comparable businesses.", done],
              ["Drafting what's missing", "Each draft waits for your approval.", done]].map(([t, d, ok]) => (
              <li key={t} className="flex gap-2">{ok ? <Check className="h-4 w-4 shrink-0" /> : <Spinner className="h-4 w-4 shrink-0" />}
                <span><span className="block font-semibold text-slate-800 dark:text-slate-100">{t}</span><span className="text-slate-500">{d}</span></span></li>
            ))}
          </ul>
        </div>
      </div>
      <Info>Drafts need your review before they're used in any document or shared with anyone.</Info>
    </div>
  );
}

function ScoreChangeCard({ subject, steps, before, after, words, current = true }) {
  const ready = subject.summary?.classification === "ready";
  const areas = gapsOf(subject, steps);
  const up = after - before;
  // Why it moved, from the last two checks: what is now met, what no longer is, a new checklist (the owner, 28 Oct)
  const sw = subject.score_why || {};
  const why = [...(sw.checklist ? ["The checklist was updated, so some checks are new or worded differently."] : []),
    ...(sw.met || []).map((l) => `Now met: ${l}`), ...(sw.lost || []).map((l) => `No longer met: ${l}`)];
  return (
    <div className={`${BOX} overflow-hidden`} data-card="score_change">
      <div className={`flex items-center gap-3 px-5 py-4 ${up > 0 ? "bg-emerald-50 dark:bg-emerald-950/30" : "bg-slate-50 dark:bg-slate-800/50"}`}>
        {up > 0 ? <Check className="h-9 w-9" /> : <Spark />}
        <div>
          <p className="text-[17px] font-bold text-slate-900 dark:text-slate-50">{ready ? `Your case is now ${words.ready.toLowerCase()}.` : up > 0 ? "Your score went up." : "Your score changed."}</p>
          <p className="text-[13px] text-slate-600 dark:text-slate-300">{ready ? "Every area is complete and the key evidence is in place." : "Here's what changed and what's still open."}</p>
        </div>
      </div>
      <div className="flex flex-col items-start gap-5 p-5 sm:flex-row sm:items-center">
        <Ring score={after} label={words.area.replace(/^./, (c) => c.toUpperCase())} />
        <div className="min-w-0 flex-1">
          <p className={`text-[15px] font-bold ${up > 0 ? "text-emerald-600" : "text-slate-700"}`}>{up > 0 ? "↑ +" : ""}{up} point{Math.abs(up) === 1 ? "" : "s"}</p>
          <p className="text-[13px] text-slate-500">from {before}/100 to {after}/100</p>
        </div>
      </div>
      {current && why.length > 0 && (
        <ul className="mx-5 mb-4 space-y-1 rounded-xl bg-slate-50 px-4 py-3 text-[13px] text-slate-700 dark:bg-slate-800/60 dark:text-slate-200" data-score-why>
          <li className="font-semibold text-slate-900 dark:text-slate-100">Why it changed</li>
          {why.map((w) => <li key={w}>{w}</li>)}
        </ul>
      )}
      {current && <div className="px-5 pb-5">
        <p className="mb-1 text-[13.5px] font-bold text-slate-900 dark:text-slate-100">Key areas ({areas.filter((a) => a.state === "Completed").length} of {areas.length} complete)</p>
        <ul className="divide-y divide-slate-100 dark:divide-slate-800">{areas.map((a) => (
          <li key={a.key} className="flex items-center justify-between gap-2 py-2 text-[13.5px] text-slate-700 dark:text-slate-200">
            <span className="flex items-center gap-2">{a.state === "Completed" ? <Check className="h-4 w-4" /> : <span className="h-4 w-4 rounded-full border-2 border-amber-400" />}{a.title}</span>
            <Chip>{a.state === "Completed" ? "Completed" : "To do"}</Chip>
          </li>
        ))}</ul>
      </div>}
    </div>
  );
}

/** Ready (funding-07): said as a result, with the score and how sure the check is, above what to do next. */
function ReadyCard({ subject, score, words }) {
  const sm = subject.summary || {};
  const level = String(sm.confidence || "").toLowerCase();
  return (
    <div className="rounded-2xl border border-emerald-200 bg-emerald-50/70 p-5 dark:border-emerald-900 dark:bg-emerald-950/30" data-card="ready">
      <div className="flex flex-wrap items-center gap-4">
        <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-emerald-600 text-[22px] font-bold text-white" aria-hidden="true">✓</span>
        <div className="min-w-0 flex-1">
          <p className="text-[18px] font-bold text-slate-900 dark:text-slate-50">{words.ready}</p>
          <p className="text-[13px] text-slate-600 dark:text-slate-300">{subject.kind === "launch_initiative" || subject.type === "launch_initiative" ? "Your offer, pricing and delivery meet the key requirements of the check." : "Your profile, documents and financials meet the key requirements of the check."}</p>
        </div>
        <div className="flex gap-2">
          <span className="rounded-xl bg-white/80 px-3 py-2 dark:bg-slate-900/60"><span className="block text-[12px] text-slate-500">Readiness score</span><span className="text-[18px] font-bold tabular-nums text-slate-900 dark:text-slate-50">{pct(score)}<span className="text-[13px] font-medium text-slate-500"> / 100</span></span></span>
          {level && <span className="rounded-xl bg-white/80 px-3 py-2 dark:bg-slate-900/60"><span className="block text-[12px] text-slate-500">Confidence</span><span className={`text-[18px] font-bold ${level === "high" ? "text-emerald-600" : level === "medium" ? "text-amber-600" : "text-slate-700"}`}>{level.charAt(0).toUpperCase() + level.slice(1)}</span></span>}
        </div>
      </div>
    </div>
  );
}

function NextCard({ feature, ctx, onTab, send, score = null, name = "", steps = [] }) {
  const navigate = useNavigate();
  const canDraftMore = canDraftAny(steps, ctx?.draft_fields);
  const rows = [
    ...(feature === "funding" && !["review", "adopted"].includes(ctx?.research?.state) && !ctx?.working
      ? [{ key: "do_all", icon: "sparkles", tone: "bg-violet-50 text-violet-600", title: "Let me do it all for you",
          ...(ctx?.can_do_all === false
            ? { text: "Part of the Decision Engine plan: I research what's missing and draft it, and you just approve it.", cta: "See Decision Engine", go: () => navigate("/pricing") }
            : { text: `I research what's missing and draft it for you to approve.${ctx?.do_all_price ? ` ${ctx.do_all_price} credits.` : ""}`, cta: "Do all for me", go: () => send("Yes, do it all for me") }), primary: true }] : []),
    ...(feature === "funding" && ["review", "adopted"].includes(ctx?.research?.state) && !ctx?.working && canDraftMore
      ? [{ key: "draft", icon: "sparkles", tone: "bg-violet-50 text-violet-600", title: "Let me draft what's left",
          text: "Every field still empty, with estimates where your records have none, for you to approve. No extra charge.", cta: "Draft the rest", go: () => send("Fill the rest for me"), primary: true }] : []),
    ...(feature === "funding"
      // A plan draft already waiting is reviewed, never drafted again (QA, 30 Oct: "Draft your business plan" beside a draft
      // in Needs Approval)
      ? [(((ctx?.approvals?.items) || []).some((a) => /business plan/i.test(`${a.kind} ${a.title}`))
        ? { key: "plan", icon: "doc", tone: "bg-blue-50 text-blue-600", title: "Review your business plan draft", text: "It's waiting in Needs Approval for you to accept, edit or reject.", cta: "Review the plan", go: () => navigate("/agent?tab=needs_approval"), primary: true }
        : { key: "plan", icon: "doc", tone: "bg-blue-50 text-blue-600", title: "Prepare your business plan", text: "A business plan made from your existing data.", cta: "Create business plan", go: () => send("Draft my business plan"), primary: ["review", "adopted"].includes(ctx?.research?.state) }),
         ...(["review", "adopted"].includes(ctx?.research?.state) ? [{ key: "left", icon: "pen", tone: "bg-amber-50 text-amber-600", title: "Fill in what's left", text: "See every item still open, and answer them here.", cta: "Show what's left", go: () => send("What's left?") }] : []),
         { key: "options", icon: "target", tone: "bg-emerald-50 text-emerald-600", title: "Find funding options", text: "Investors, grants and loans that match your case.", cta: "Find options", go: () => send("Research funding options for my case") }]      // real research, its price first (28 Oct); a quotation is never a funding step (QA, 30 Oct)
      // What fits where the plan stands (the owner, 28 Oct: "you can't be recommending these steps at 0%"): the plan first while
      // it is thin, testing it once it holds together, the launch decision only when it is close to ready
      : [...(!(Number(score) >= 60) ? [{ key: "complete", icon: "pen", tone: "bg-amber-50 text-amber-600", title: "Complete your launch plan",
            text: "What you're launching, its price, who it's for and when. Your score rises as you fill them in.", cta: "Fill in the gaps", go: () => onTab?.("answers"), primary: true }] : []),
         // Research already done: what is still blank is drafted next, never the research offered again (the owner, 29 Oct)
         ...(!(Number(score) >= 40) && !["review", "adopted"].includes(ctx?.research?.state) ? [{ key: "help", icon: "sparkles", tone: "bg-blue-50 text-blue-600", title: "Let me prepare it for you",
               text: "I'll research and draft what's missing, for you to approve.", cta: "Help me complete it", go: () => send("Help me complete it") }] : []),
         // Once it's drafted, the Agent hands on to what comes next (the owner, 1 Nov: "hands off, recommend other features")
         ...(!ctx?.validated && ["review", "adopted"].includes(ctx?.research?.state) ? [{ key: "validate", icon: "target", tone: "bg-emerald-50 text-emerald-600", title: "Validate this product", text: "See whether people will pay for it before you spend more.", cta: "Validate it", go: () => send(`Run the idea validation for ${name || "this product"}`) }] : []),
         ...(["review", "adopted"].includes(ctx?.research?.state) ? [{ key: "plan", icon: "doc", tone: "bg-blue-50 text-blue-600", title: "Write its business plan", text: "A business plan for this product, from what's on your plan.", cta: "Create business plan", go: () => send(`Draft a business plan for ${name || "this product"}`) }] : []),
         ...(Number(score) >= 40 || ["review", "adopted"].includes(ctx?.research?.state) ? [{ key: "market", icon: "layers", tone: "bg-blue-50 text-blue-600", title: "Test it on the Marketplace", text: "List the service so customers can request quotations.", cta: "List on the Marketplace", go: () => send("Help me list this service on the Marketplace"), primary: Number(score) >= 60 }] : []),
         ...(Number(score) >= 60 ? [{ key: "decide", icon: "pen", tone: "bg-violet-50 text-violet-600", title: "Decide how to launch", text: "Launch now, test first or wait, from where your plan stands.", cta: "Help me decide",
            go: () => send(`Should I launch ${name || "this"} now, test it first or wait?`) }] : [])]),
  ];
  return (
    <div className={`${BOX} p-5`} data-card="next">
      <p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">Recommended next actions</p>
      <p className="text-[13px] text-slate-500">Choose an option below to continue, or ask me anything.</p>
      <ul className="mt-3 space-y-3">{rows.map((r) => (
        <li key={r.key} className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 p-4 max-sm:flex-wrap dark:border-slate-700">
          <span className="flex min-w-0 items-center gap-4">
            {r.icon && <span className={`flex h-14 w-14 shrink-0 items-center justify-center rounded-xl ${r.tone}`}><Glyph name={r.icon} className="h-7 w-7" /></span>}
            <span className="min-w-0"><span className="block text-[15.5px] font-bold text-slate-900 dark:text-slate-50">{r.title}</span><span className="text-[13px] text-slate-500">{r.text}</span></span>
          </span>
          <button type="button" onClick={r.go} className={`shrink-0 whitespace-nowrap rounded-lg px-4 py-2 text-[13px] font-semibold ${r.primary ? "bg-brand-600 text-white hover:bg-brand-700" : "border border-brand-600 text-brand-700 hover:bg-brand-50"}`}>{r.cta} →</button>
        </li>
      ))}</ul>
    </div>
  );
}

/** A change to the case, shown before anything is saved (the owner, 27 Oct: "must not say I'll update your case unless it
 *  actually updates it"): each field as it is and as it would be, made only on Apply. */
function ChangeCard({ card, live, onApply, onCancel, busy }) {
  return (
    <div className={`${BOX} p-5`} data-card="change">
      <p className="text-[15px] font-bold text-slate-900 dark:text-slate-50">{card.create ? "Set up your funding case" : card.replace ? "Replace your funding need" : "Change to your case"}</p>
      <p className="text-[12.5px] text-slate-500">{card.replace ? "The current need stays in your history." : "Nothing is saved until you apply it."}</p>
      <table className="mt-3 w-full text-[13.5px]">
        <tbody className="divide-y divide-slate-100 dark:divide-slate-800">{(card.rows || []).map((r) => (
          <tr key={r.label}>
            <td className="py-2 pr-3 text-slate-500">{r.label}</td>
            {!card.create && <td className="py-2 pr-3 text-slate-500 line-through decoration-slate-300">{r.before}</td>}
            <td className="py-2 font-semibold text-slate-900 dark:text-slate-50">{r.after}</td>
          </tr>
        ))}</tbody>
      </table>
      {live && (
        <div className="mt-3 flex gap-2">
          <button type="button" disabled={busy} onClick={onApply} className="rounded-lg bg-brand-600 px-4 py-2 text-[13.5px] font-semibold text-white hover:bg-brand-700 disabled:opacity-60" data-change-apply>Apply</button>
          <button type="button" disabled={busy} onClick={onCancel} className="rounded-lg border border-slate-300 px-4 py-2 text-[13.5px] font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-600 dark:text-slate-200">Cancel</button>
        </div>
      )}
    </div>
  );
}

// ── Approvals waiting, in the conversation (the mockups' "Pending approvals") ──

export function ApprovalsCard({ ctx, onDone, onReview = null, onEdit = null }) {
  const navigate = useNavigate();
  const [sent, setSent] = useState({});
  const [problem, setProblem] = useState("");
  const items = ctx?.approvals?.items || [];
  const approve = async (a) => {
    setProblem("");
    setSent((x) => ({ ...x, [a.approval_id]: "sending" }));
    try { await approveAction(a.run_id, a.approval_id); setSent((x) => ({ ...x, [a.approval_id]: "sent" })); onDone?.(); }
    catch (e) { setSent((x) => ({ ...x, [a.approval_id]: null })); setProblem(agentErrorMessage(e, "That couldn't be sent just now. Nothing was sent.")); }
  };
  const initials = (t) => String(t || "?").replace(/[^A-Za-z ]/g, " ").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("") || "?";
  return (
    <div className={`${BOX} p-5`} data-card="approvals">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">Pending approvals</p>
          <p className="text-[13px] text-slate-500">Review and approve what's ready to send.</p>
        </div>
        <span className="text-[13px] font-semibold text-brand-700">{items.length} waiting</span>
      </div>
      {items.length ? (
        <ul className="mt-3 space-y-3">{items.map((a) => (
          <li key={a.approval_id || a.draft_id || a.run_id || a.title} className="rounded-xl border border-slate-200 p-4 dark:border-slate-700">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <span className="flex min-w-0 items-center gap-3">
                <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-rose-50 text-[14px] font-bold text-rose-700">{initials(a.subtitle?.replace(/^(For|Ready to send to)\s+/, "") || a.title)}</span>
                <span className="min-w-0"><span className="block text-[14.5px] font-bold text-slate-900 dark:text-slate-50">{a.title}</span><span className="block text-[13px] text-slate-500">{a.subtitle}</span></span>
              </span>
              <span className={`rounded-full px-2.5 py-1 text-[12px] font-semibold ${sent[a.approval_id] === "sent" ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-700"}`}>
                {sent[a.approval_id] === "sent" ? "Sent" : `Waiting${a.age ? ` · ${a.age}` : ""}`}
              </span>
            </div>
            {!a.approval_id ? (
              // An Agent draft (a business plan, an idea's validation): reviewed on its own page
              <button type="button" onClick={() => (onReview ? onReview(a) : navigate(a.to || `/agent/runs/${a.run_id}`))} className="mt-3 rounded-lg bg-brand-600 px-4 py-2 text-[13px] font-semibold text-white hover:bg-brand-700">Review</button>
            ) : sent[a.approval_id] !== "sent" && (
              <div className="mt-3 flex flex-wrap gap-2">
                <button type="button" onClick={() => (onReview ? onReview(a) : navigate(`/agent/runs/${a.run_id}`))} className="whitespace-nowrap rounded-lg border border-slate-200 px-3 py-2 text-[13px] font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200">Review message</button>
                <button type="button" disabled={sent[a.approval_id] === "sending"} onClick={() => approve(a)} className="whitespace-nowrap rounded-lg bg-brand-600 px-3 py-2 text-[13px] font-semibold text-white hover:bg-brand-700 disabled:opacity-60">{sent[a.approval_id] === "sending" ? "Sending…" : "Approve send"}</button>
                <button type="button" onClick={() => (onEdit ? onEdit(a) : navigate(`/agent/runs/${a.run_id}`))} className="whitespace-nowrap rounded-lg border border-slate-200 px-3 py-2 text-[13px] font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200">Edit</button>
              </div>
            )}
          </li>
        ))}</ul>
      ) : <p className="mt-2 text-[13px] text-slate-500">Nothing is waiting for your approval.</p>}
      {problem && <p role="alert" className="mt-2 text-[13px] font-semibold text-rose-600">{problem}</p>}
      <Info>Messages to customers, such as invoice reminders, are never sent without your approval.</Info>
    </div>
  );
}

// ── Review the Agent's drafts (the mockups' "Review enriched information") ──

const TAG = { "External research": "bg-blue-50 text-blue-700 dark:bg-blue-950/40 dark:text-blue-200", "Existing business data": "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-200",
  "AI-assisted draft": "bg-violet-50 text-violet-700 dark:bg-violet-950/40 dark:text-violet-200" };
const tagOf = (src) => (/estimate|suggested/i.test(String(src || "")) ? "AI-assisted draft" : /research|web|market|search|source/i.test(String(src || "")) ? "External research" : /record|invoice|customer|profile|catalogue|your /i.test(String(src || "")) ? "Existing business data" : "AI-assisted draft");
const sameValue = (a, b) => (a !== null && a !== undefined && a !== "" && b !== null && b !== undefined && b !== "" && Math.abs(Number(String(a).replace(/,/g, "")) - Number(String(b).replace(/,/g, ""))) < 0.005) || JSON.stringify(a ?? "") === JSON.stringify(b ?? "") || String(a ?? "").trim() === String(b ?? "").trim();
// A field the checklist doesn't name, in words ("market.size" is "Market size"), never its path
const words = (path) => String(path).split(".").pop().replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
/** The drafts still waiting, each with its field's label and section. */
export function waitingDrafts(subject) {
  const data = subject?.data || {};
  const where = {};
  (subject?.profile_definition?.sections || []).forEach((sec) => (sec.fields || []).forEach((f) => { where[f.key] = { label: f.label || f.key, section: sec.key, sectionTitle: sec.title, type: f.type }; }));
  return Object.entries(data.agent_drafts || {}).filter(([path, d]) => d && "value" in d && !sameValue(getPath(data, path), d.value))
    .map(([path, d]) => ({ path, draft: d, label: where[path]?.label || words(path), section: where[path]?.section || "other", sectionTitle: where[path]?.sectionTitle || "Other",
      money: where[path]?.type === "money" || (!where[path] && /price|cost|budget|revenue|amount/i.test(path) && isAmount(d.value)) }));
}
// A row in words: never its ids, links or yes/no flags shown as "true" (the test run and the permit from the records, 29 Oct)
const rowText = (r) => milestoneWords(r) || (r && typeof r === "object" ? [...new Set(Object.entries(r).filter(([k, v]) => k !== "id" && !/_id$|^source_reference$|^process_version$/.test(k)
  && v !== null && v !== "" && typeof v !== "object" && typeof v !== "boolean").map(([, v]) => String(v).replace(/_/g, " ")))].join(": ") : String(r ?? ""));

/** Spending lines as a table, in the workspace's currency, with their total against the amount asked (the owner's test,
 *  27 Oct: raw "9880000", a label named twice, lines adding up to ₦10,000,000 of a ₦25,000,000 ask). */
/** True on a phone-width screen, followed as it changes: what is drawn is the one that fits, never both. */
function useNarrow() {
  const query = "(max-width: 639.98px)";
  const [narrow, setNarrow] = useState(() => typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia(query).matches);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return undefined;
    const m = window.matchMedia(query);
    const on = () => setNarrow(m.matches);
    m.addEventListener?.("change", on);
    return () => m.removeEventListener?.("change", on);
  }, []);
  return narrow;
}

function LinesTable({ rows, currency, target }) {
  const narrow = useNarrow();
  const total = rows.reduce((t, r) => t + (Number(String(r?.amount ?? "").replace(/,/g, "")) || 0), 0);
  const ask = Number(String(target ?? "").replace(/,/g, "")) || 0;
  const gap = ask ? ask - total : 0;
  return (
    <>
    {narrow ? (
    <ul className="mt-3 divide-y divide-slate-100 rounded-xl border border-slate-200 dark:divide-slate-800 dark:border-slate-700" data-lines-stacked>
      {rows.map((r, j) => (
        <li key={r?.id || j} className="px-3 py-2.5">
          <div className="flex items-baseline justify-between gap-3"><span className="text-[13px] font-semibold text-slate-700 dark:text-slate-200">{r?.category || "Other"}</span>
            <span className="whitespace-nowrap text-[14px] font-semibold tabular-nums text-slate-900 dark:text-slate-50">{money(r?.amount, currency)}</span></div>
          <p className="mt-0.5 text-[13px] text-slate-600 dark:text-slate-300">{r?.purpose || r?.line || ""}</p>
        </li>
      ))}
      <li className="flex items-baseline justify-between gap-3 bg-slate-50 px-3 py-2.5 text-[13.5px] font-semibold dark:bg-slate-800/60"><span>Total funding requirement</span><span className="whitespace-nowrap tabular-nums">{money(total, currency)}</span></li>
    </ul>
    ) : (
    <div className="mt-3 overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-700">
      <table className="w-full text-[13.5px]">
        <thead className="bg-slate-50 text-left text-[12.5px] text-slate-600 dark:bg-slate-800/60"><tr><th className="whitespace-nowrap px-3 py-2.5 font-semibold">Category</th><th className="min-w-[11rem] whitespace-nowrap px-3 py-2.5 font-semibold">What it pays for</th><th className="px-3 py-2.5 text-right font-semibold">Amount</th><th className="w-32 px-3 py-2.5 font-semibold max-sm:hidden">Share</th></tr></thead>
        <tbody className="divide-y divide-slate-100 dark:divide-slate-800">{rows.map((r, j) => (
          <tr key={r?.id || j}><td className="whitespace-nowrap px-3 py-2 text-slate-600 dark:text-slate-300">{r?.category || "Other"}</td>
            <td className="px-3 py-2 text-slate-800 dark:text-slate-100">{r?.purpose || r?.line || ""}</td>
            <td className="whitespace-nowrap px-3 py-2 text-right font-semibold tabular-nums text-slate-900 dark:text-slate-50">{money(r?.amount, currency)}</td>
            <td className="px-3 py-2 max-sm:hidden">{(() => { const share = total ? Math.round(100 * (Number(String(r?.amount ?? "").replace(/,/g, "")) || 0) / total) : 0; return (
              <span className="block"><span className="text-[12.5px] font-semibold text-slate-700 dark:text-slate-200">{share}%</span>
                <span className="mt-1 block h-1.5 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800"><span className="block h-full rounded-full bg-blue-500" style={{ width: `${share}%` }} /></span></span>); })()}</td></tr>
        ))}</tbody>
        <tfoot><tr className="bg-slate-50 font-semibold dark:bg-slate-800/60"><td className="px-3 py-2.5" colSpan={2}>Total funding requirement</td><td className="px-3 py-2.5 text-right tabular-nums">{money(total, currency)}</td><td className="px-3 py-2.5 max-sm:hidden">100%</td></tr></tfoot>
      </table>
    </div>
    )}
      {ask > 0 && Math.abs(gap) > 1 && (
        <p role="alert" className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[12.5px] font-semibold text-amber-900" data-lines-gap>
          These lines add up to {money(total, currency)}, {money(Math.abs(gap), currency)} {gap > 0 ? "less" : "more"} than the {money(ask, currency)} you're asking for. Edit them on Inputs, or ask me to redo them.
        </p>
      )}
    </>
  );
}

// A list draft (milestones, dependencies) or one record (the test run) edited in place, row by row: never another tab
// (the owner, 30 Oct: "why is edit taking me away from here?")
const ROW_SKIP = /^id$|_id$|^source_reference$|^process_version$|^status$|^critical$|^applicable$/;
function RowsEdit({ value, onChange, label }) {
  const single = !Array.isArray(value);
  const rows = single ? [value] : value;
  const put = (j, k, v) => {
    const next = rows.map((r, i) => (i === j ? { ...r, [k]: v } : r));
    onChange(single ? next[0] : next);
  };
  return (
    <div className="mt-3 space-y-3" data-rows-edit>
      {rows.map((r, j) => (
        <div key={r?.id || j} className="grid gap-2 rounded-xl border border-slate-200 p-3 sm:grid-cols-2 dark:border-slate-700">
          {Object.entries(r || {}).filter(([k, v]) => !ROW_SKIP.test(k) && typeof v !== "object" && typeof v !== "boolean").map(([k, v]) => (
            <label key={k} className="block text-[12px] font-semibold text-slate-500">{words(k)}
              <input aria-label={`${label} ${j + 1} ${words(k)}`} value={String(v ?? "")} onChange={(e) => put(j, k, e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[13.5px] font-normal text-slate-800 focus:border-brand-500 focus:outline-none dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100" />
            </label>
          ))}
        </div>
      ))}
    </div>
  );
}

function ReviewScreen({ drafts, edits, setEdits, onApproveAll, onRequest, busy, firstField, currency, target, decided = [], onDecide, onUndo, forecast = null }) {
  const [more, setMore] = useState(false);      // the phone's ⋯ menu
  const [rowsOpen, setRowsOpen] = useState({});      // list drafts being edited in place
  const boxes = useRef({});
  // In the conversation, every draft at once under its area's name: no tabs, no second chat (the owner, 27 Oct); each with
  // its own Approve, Edit and Reject, a decided one folded to its label with Undo (the owner, 28 Oct)
  const open = drafts.filter((d) => !decided.some((x) => x.d.path === d.path));
  const shown = [...open, ...decided.map((x) => ({ ...x.d, decided: x.kind }))]
    .sort((a, b) => String(a.sectionTitle).localeCompare(String(b.sectionTitle)));
  const BTN = "rounded-lg border border-slate-300 px-3 py-1.5 text-[13px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60 dark:border-slate-600 dark:text-slate-200";
  return (
    <section aria-label="Review enriched information" className={`${BOX} min-w-0 space-y-4 p-5 max-sm:p-4`} data-review-screen>
      <div>
        <p className="text-[18px] font-bold text-slate-900 dark:text-slate-50">Review enriched information</p>
        <p className="text-[13.5px] text-slate-500">Review and refine what I prepared. Approve it to update your case.</p>
        {forecast?.drafted_by === "Agent" && !forecast?.confirmed_at && (
          <div data-review-forecast>
            <ForecastSeen forecast={forecast} currency={currency} />
            <p className="mt-1 text-[12.5px] text-slate-500">Approve all confirms this forecast too. To change it, open Inputs first.</p>
          </div>
        )}
        <p className="mt-1 text-[13px] font-semibold text-slate-700 dark:text-slate-200" data-drafts-left>{open.length} draft{open.length === 1 ? "" : "s"} waiting</p>
      </div>
      <div className="grid grid-cols-1 gap-4">
        {shown.map((d, i) => {
          const v = d.path in edits ? edits[d.path] : d.draft.value;
          const tag = tagOf(d.draft.source);
          if (d.decided) return (
            <div key={d.path} className="flex items-center gap-3 rounded-xl border border-slate-200 px-4 py-2.5 text-[13.5px] dark:border-slate-700" data-draft-decided={d.decided}>
              <span className="min-w-0 truncate font-semibold text-slate-800 dark:text-slate-100">{d.label}</span>
              <span className={`shrink-0 rounded-md px-2 py-0.5 text-[12px] font-semibold ${d.decided === "approved" ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-600"}`}>{d.decided === "approved" ? "Approved" : "Rejected"}</span>
              <button type="button" onClick={() => onUndo?.(d.path)} className="ml-auto shrink-0 text-[13px] font-semibold text-brand-700 hover:underline dark:text-brand-300" data-draft-undo>Undo</button>
            </div>
          );
          const list = Array.isArray(v) || (v !== null && typeof v === "object");      // a list, or one record (the test run): edited on Inputs
          return (
            <div key={d.path} className={`${BOX} p-5 max-sm:rounded-none max-sm:border-0 max-sm:border-b max-sm:px-0 max-sm:pb-4 max-sm:pt-0`} data-draft-review={d.path}>
              <p className="text-[11.5px] font-semibold uppercase tracking-wide text-slate-500">{d.sectionTitle}</p>
              <p className="text-[15px] font-bold text-slate-900 dark:text-slate-50">{d.label}</p>
              <p className="text-[12.5px] text-slate-500">{fromLine(d.draft.source)}</p>
              {list && rowsOpen[d.path] ? (
                <RowsEdit value={v} label={d.label} onChange={(next) => setEdits((x) => ({ ...x, [d.path]: next }))} />
              ) : Array.isArray(v) && v.some((r) => r && typeof r === "object" && "amount" in r) ? (
                <LinesTable rows={v} currency={currency} target={d.path === "use_of_funds" ? target : null} />
              ) : list ? (
                <ul className="mt-3 divide-y divide-slate-100 rounded-xl border border-slate-200 text-[13.5px] dark:divide-slate-800 dark:border-slate-700">
                  {(Array.isArray(v) ? v : [v]).map((r, j) => <li key={j} className="px-3 py-2 text-slate-800 dark:text-slate-100">{rowText(r)}</li>)}
                </ul>
              ) : (
                <textarea ref={(el) => { boxes.current[d.path] = el; if (i === 0 && firstField) firstField.current = el; }} aria-label={d.label}
                  value={d.money && !(d.path in edits) && isAmount(v) ? money(String(v).replace(/,/g, ""), currency) : String(v ?? "")} rows={Math.min(8, Math.max(2, Math.ceil(String(v ?? "").length / 60)))}
                  onChange={(e) => setEdits((x) => ({ ...x, [d.path]: typeof d.draft.value === "number" || d.money ? e.target.value.replace(/[^\d.]/g, "") : e.target.value }))}
                  className="mt-3 w-full rounded-xl border border-slate-200 bg-white p-3 text-[13.5px] text-slate-800 focus:border-brand-500 focus:outline-none dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100" />
              )}
              <div className="mt-2 flex items-center justify-between gap-2">
                <span className={`rounded-md px-2 py-1 text-[12px] font-semibold ${TAG[tag]}`}>{tag}</span>
                {d.path in edits && <span className="rounded-md bg-violet-50 px-2 py-1 text-[12px] font-semibold text-violet-700">Edited by you</span>}
              </div>
              {onDecide && (
                <div className="mt-3 flex flex-wrap gap-2" data-draft-actions>
                  <button type="button" disabled={busy} onClick={() => onDecide(d, "approved")} className="rounded-lg bg-brand-600 px-3 py-1.5 text-[13px] font-semibold text-white hover:bg-brand-700 disabled:opacity-60" data-draft-approve>Approve</button>
                  <button type="button" disabled={busy} onClick={() => (list ? setRowsOpen((x) => ({ ...x, [d.path]: !x[d.path] })) : boxes.current[d.path]?.focus())} className={BTN} data-draft-edit>
                    {list && rowsOpen[d.path] ? "Done editing" : "Edit"}</button>
                  <button type="button" disabled={busy} onClick={() => onDecide(d, "rejected")} className={BTN} data-draft-reject>Reject</button>
                </div>
              )}
            </div>
          );
        })}
      </div>
      {/* One bar at the foot of the review, never over its heading (the owner, 28 Oct); on a phone, Request changes in ⋯ */}
      <div className="flex flex-nowrap items-center gap-2 rounded-2xl border border-slate-200 bg-white p-3 max-sm:flex-wrap max-sm:rounded-none max-sm:border-0 max-sm:p-0 dark:border-slate-800 dark:bg-slate-900" data-review-bar>
        <button type="button" disabled={busy || !open.length} onClick={onApproveAll} className="shrink-0 whitespace-nowrap rounded-lg bg-brand-600 px-5 py-2.5 text-[14px] font-semibold text-white hover:bg-brand-700 disabled:opacity-60" data-approve-all>✓ {decided.length ? "Approve the rest" : "Approve all"}</button>
        <button type="button" onClick={onRequest} className="shrink-0 whitespace-nowrap rounded-lg border border-slate-300 px-4 py-2.5 text-[14px] font-semibold text-slate-700 hover:bg-slate-50 max-sm:hidden dark:border-slate-600 dark:text-slate-200">Request changes</button>
        <div className="relative sm:hidden">
          <button type="button" aria-label="More" aria-haspopup="menu" aria-expanded={more} onClick={() => setMore((v) => !v)} className="rounded-lg border border-slate-300 px-3 py-2.5 text-[14px] font-semibold text-slate-700 dark:border-slate-600 dark:text-slate-200">⋯</button>
          {more && <div role="menu" className="absolute bottom-12 left-0 z-20 w-48 rounded-xl border border-slate-200 bg-white py-1 shadow-lg dark:border-slate-700 dark:bg-slate-900">
            <button type="button" role="menuitem" onClick={() => { setMore(false); onRequest(); }} className="block w-full px-3 py-2 text-left text-[14px] text-slate-700 hover:bg-slate-50 dark:text-slate-200">Request changes</button></div>}
        </div>
        <span className="ml-auto min-w-0 whitespace-nowrap text-xs text-slate-500 max-sm:ml-0 max-sm:basis-full" title="Approved information updates your case.">Updates your case once approved</span>
      </div>
    </section>
  );
}


// ── The idea being tested (the mockups' Idea Validation) ─────────────────────

const VIAB = { "Very Strong": "emerald", Strong: "emerald", Fair: "amber", Weak: "rose" };
const met = (idea, key) => ((idea?.criteria || []).find((c) => c.key === key) || {}).state;
const isMet = (idea, key) => met(idea, key) === "met";
/** The idea as a case: one area per criterion, so the shared cards (choose, progress, score change) read it the same way. */
export function ideaSubject(idea) {
  const score = typeof idea?.score_out_of_100 === "number" ? idea.score_out_of_100 : idea?.partial_score ?? null;
  return { id: "idea", kind: "idea", title: idea?.answers?.description || "Your idea", data: {}, summary: { score, classification: idea?.viability === "Strong" || idea?.viability === "Very Strong" ? "ready" : idea?.viability ? "not_ready" : null },
    sections: (idea?.criteria || []).map((c) => ({ key: c.key, title: c.label, answered: c.state === "met" ? 1 : 0, total: 1 })) };
}

function ViabilityCard({ idea, score }) {
  const v = idea?.viability;
  const t = VIAB[v] || "amber";
  const weak = idea?.weaknesses || [];
  return (
    <div className={`${BOX} p-5`} data-card="viability">
      <div className="flex flex-col items-start gap-5 sm:flex-row sm:items-center">
        <Ring score={score} label={v ? `${v} Viability` : "So far"} />
        <div className="min-w-0 flex-1">
          <p className="flex flex-wrap items-center gap-2 text-[18px] font-bold text-slate-900 dark:text-slate-50">Initial viability result
            {v && <span className={`rounded-lg px-2.5 py-1 text-[13px] font-semibold ${t === "emerald" ? "bg-emerald-50 text-emerald-700" : t === "rose" ? "bg-rose-50 text-rose-700" : "bg-amber-50 text-amber-800"}`}>{v} Viability</span>}</p>
          <p className="mt-2 text-[13.5px] text-slate-600 dark:text-slate-300">{v || (score !== null && score !== undefined) ? (weak.length ? `${(idea.strengths || []).length ? "There's a lot going for it" : "It's early"}, but ${weak.slice(0, 2).join(" and ").toLowerCase()}.` : "Every part of it holds up on your numbers.")
            : "Tell me your price, expected sales, costs and capacity, and I'll work out its viability."}</p>
        </div>
      </div>
      <div className="mt-4 grid gap-3 md:grid-cols-2">
        <div className="rounded-xl bg-emerald-50/60 p-4 dark:bg-emerald-950/20">
          <p className="mb-2 text-[14px] font-bold text-slate-900 dark:text-slate-100">Strengths</p>
          {(idea?.strengths || []).length ? <ul className="space-y-1.5">{idea.strengths.map((x) => <li key={x} className="flex items-start gap-2 text-[13.5px] text-slate-700 dark:text-slate-200"><Check className="h-4 w-4 shrink-0" />{x}</li>)}</ul>
            : <p className="text-[13px] text-slate-500">None shown yet.</p>}
        </div>
        <div className="rounded-xl bg-amber-50/60 p-4 dark:bg-amber-950/20">
          <p className="mb-2 text-[14px] font-bold text-slate-900 dark:text-slate-100">Weaknesses</p>
          {weak.length ? <ul className="space-y-1.5">{weak.map((x) => <li key={x} className="flex items-start gap-2 text-[13.5px] text-slate-700 dark:text-slate-200"><span className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-amber-500 text-[10px] font-bold text-white">!</span>{x}</li>)}</ul>
            : <p className="text-[13px] text-slate-500">None found.</p>}
        </div>
      </div>
      {!isMet(idea, "demand") && v && <Info>This service may work, but it shouldn't be launched heavily without stronger market proof.</Info>}
    </div>
  );
}

function LaunchFitCard({ idea, onMarket }) {
  const rows = [
    ["Offer definition", isMet(idea, "idea") && isMet(idea, "customer") ? "Ready" : "Not ready"],
    ["Pricing", isMet(idea, "margin") ? (isMet(idea, "competitors") ? "Ready" : "Ready for testing") : "Not ready"],
    ["Capacity", isMet(idea, "capacity") ? "Ready" : "Not ready"],
    ["Economic viability", isMet(idea, "margin") && isMet(idea, "break_even") ? "Strong" : "Not ready"],
    ["Real-world traction", isMet(idea, "demand") ? "Ready" : met(idea, "demand") === "partial" ? "Early" : "Insufficient"],
  ];
  const test = !isMet(idea, "demand");
  const toneOf = (x) => (["Ready", "Strong"].includes(x) ? "text-emerald-600" : ["Ready for testing", "Early"].includes(x) ? "text-amber-600" : "text-rose-600");
  return (
    <div className={`${BOX} p-5`} data-card="launch_fit">
      <p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">Launch readiness</p>
      <div className="mt-3 grid gap-5 md:grid-cols-[12rem_minmax(0,1fr)]">
        <div className="text-center">
          <span className={`mx-auto flex h-28 w-28 items-center justify-center rounded-full border-[10px] ${test ? "border-amber-400" : "border-emerald-500"} `} aria-hidden="true"><svg viewBox="0 0 24 24" className="h-10 w-10 text-slate-800 dark:text-slate-100" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M5 15c-1.5 1.3-2 4-2 6 2 0 4.7-.5 6-2M9 18l-3-3M14.5 4.5C17 2 21 3 21 3s1 4-1.5 6.5L13 16l-5-5z" /><circle cx="15.5" cy="8.5" r="1.5" /></svg></span>
          <p className="mt-3 text-[16px] font-bold text-slate-900 dark:text-slate-50">{test ? "Test before full launch" : "Ready to launch"}</p>
          <p className="text-[12.5px] text-slate-500">{test ? "Strong foundations, but it needs real customers before a full commercial launch." : "The offer, pricing, capacity and demand hold up."}</p>
        </div>
        <ul className="divide-y divide-slate-100 dark:divide-slate-800">{[...rows, ["Launch recommendation", test ? "Test market first" : "Launch"]].map(([k, v]) => (
          <li key={k} className="flex items-center justify-between gap-2 py-2.5 text-[13.5px]"><span className="text-slate-700 dark:text-slate-200">{k}</span><span className={`font-semibold ${k === "Launch recommendation" ? (test ? "text-amber-600" : "text-emerald-600") : toneOf(v)}`}>{v}</span></li>
        ))}</ul>
      </div>
      {test && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl bg-brand-50 px-4 py-3 text-[13px] text-brand-900 dark:bg-brand-950/40 dark:text-brand-100">
          <span><b>Best next step:</b> list it on the Marketplace so customers can request quotations. It builds proof before you commit to a full launch.</span>
          <button type="button" onClick={onMarket} className="rounded-lg bg-brand-600 px-3 py-1.5 text-[13px] font-semibold text-white hover:bg-brand-700">Publish to Marketplace</button>
        </div>
      )}
    </div>
  );
}

function RiskCard({ risk, onScenario, onSegments }) {
  if (!risk) return null;
  const bars = [[risk.customer, risk.share, "bg-rose-500"], ["Other customers", risk.others, "bg-blue-400"], [`Long tail${risk.tail_count ? ` (${risk.tail_count} customers)` : ""}`, risk.tail, "bg-slate-400"]].filter(([, n]) => n > 0);
  return (
    <div className={`${BOX} p-5`} data-card="risk">
      <div className="flex items-start justify-between gap-3">
        <div><p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">Customer concentration risk</p>
          <p className="text-[13px] text-slate-500">A large share of your revenue comes from one customer, which makes revenue and cash flow less stable.</p></div>
        <span className={`rounded-md px-2 py-0.5 text-[12.5px] font-semibold ${risk.level === "High" ? "bg-rose-50 text-rose-700" : risk.level === "Medium" ? "bg-amber-50 text-amber-800" : "bg-emerald-50 text-emerald-700"}`}>{risk.level}</span>
      </div>
      <div className="mt-3 grid gap-4 rounded-xl border border-slate-200 p-4 md:grid-cols-2 dark:border-slate-700">
        <div><p className="text-[12.5px] text-slate-500">Main customer</p><p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">{risk.customer}</p>
          <p className="mt-1 text-[30px] font-bold text-rose-600">{risk.share}%<span className="ml-2 text-[13px] font-normal text-slate-500">of paid revenue, last 12 months</span></p></div>
        <ul className="space-y-2">{bars.map(([k, n, c]) => (
          <li key={k} className="grid grid-cols-[minmax(0,1fr)_6rem_2.5rem] items-center gap-2 text-[12.5px] text-slate-600 dark:text-slate-300">
            <span className="truncate">{k}</span><span className="h-2 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800"><span className={`block h-full ${c}`} style={{ width: `${n}%` }} /></span><span className="text-right tabular-nums">{n}%</span>
          </li>
        ))}</ul>
      </div>
      <p className="mt-3 text-[13.5px] font-semibold text-slate-800 dark:text-slate-100">Run scenarios</p>
      <div className="mt-2 grid gap-2 sm:grid-cols-3">
        {[["Simulate order reduction", "Model 10 to 50% lower orders"], ["Simulate payment delay", "Model a 30 to 90 day delay"], ["Explore new customer segments", "Find and assess new markets"]].map(([t, d]) => (
          <button key={t} type="button" onClick={() => (t.startsWith("Explore") ? onSegments?.() : onScenario(t.includes("delay") ? "payment_delay" : "order_reduction", t))} className="rounded-xl border border-brand-200 px-3 py-2 text-left hover:bg-brand-50"><span className="block text-[13px] font-semibold text-brand-700">{t}</span><span className="text-[11.5px] text-slate-500">{d}</span></button>
        ))}
      </div>
    </div>
  );
}

function IdeaChooseCard({ price, onStart, onSelf, busy, reuse = false }) {
  const [pick, setPick] = useState("help");
  const Option = ({ id, title, text }) => (
    <button type="button" role="radio" aria-checked={pick === id} onClick={() => setPick(id)}
      className={`relative flex-1 rounded-xl border p-4 text-left ${pick === id ? "border-brand-500 bg-brand-50/60 ring-1 ring-brand-500 dark:bg-brand-950/30" : "border-slate-200 dark:border-slate-700"}`}>
      <span className={`absolute left-3 top-3 h-4 w-4 rounded-full border-2 ${pick === id ? "border-brand-600 bg-brand-600 shadow-[inset_0_0_0_3px_white]" : "border-slate-300"}`} aria-hidden="true" />
      <span className="block pl-6 text-[14.5px] font-bold text-slate-900 dark:text-slate-50">{title}</span>
      <span className="mt-1 block pl-6 text-[13px] text-slate-600 dark:text-slate-300">{text}</span>
    </button>
  );
  return (
    <div className={`${BOX} p-5`} data-card="choose">
      <p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">Choose how to continue</p>
      <div role="radiogroup" aria-label="How to continue" className="mt-3 flex flex-col gap-3 sm:flex-row">
        {/* The Idea Validation itself: the run that answers margin, break-even and demand (the owner, 31 Oct: "start should just
            run the idea validation") */}
        <Option id="help" title="Run the idea validation" text="I'll fill in the Idea Validation form from your idea and records, estimate what's missing, and give you its full result to accept, modify or reject." />
        <Option id="self" title="Enter information myself" text="I'll take you through the inputs and you enter them yourself." />
      </div>
      <p className="mt-4 text-[13.5px] font-bold text-slate-900 dark:text-slate-100">What it works out</p>
      <ul className="mt-1 divide-y divide-slate-100 dark:divide-slate-800">{["Margin per sale", "Break-even sales", "Market demand", "Risks", "Next steps"].map((w) => (
        <li key={w} className="flex items-center justify-between py-2 text-[13.5px] text-slate-700 dark:text-slate-200"><span className="flex items-center gap-2"><span className="h-4 w-4 rounded-full border-2 border-slate-300" />{w}</span><span className="text-[12.5px] text-slate-400">Pending</span></li>
      ))}</ul>
      <Info>Its result waits for you to accept, modify or reject. Any price is said first, and you're charged only when it finishes.</Info>
      {/* Both ways as buttons of their own: one press, nothing to pick first (the owner, 29 Oct: "the enter by yourself on the idea
          validation is still not working fine") */}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button type="button" disabled={busy} onClick={onStart} className={`rounded-lg px-4 py-2 text-[13.5px] font-semibold disabled:opacity-60 ${pick === "help" ? "bg-brand-600 text-white hover:bg-brand-700" : "border border-brand-600 text-brand-700 hover:bg-brand-50"}`} data-idea-start>
          Run the idea validation
        </button>
        <button type="button" disabled={busy} onClick={onSelf} className={`rounded-lg px-4 py-2 text-[13.5px] font-semibold disabled:opacity-60 ${pick === "self" ? "bg-brand-600 text-white hover:bg-brand-700" : "border border-slate-300 text-slate-700 hover:bg-slate-50 dark:border-slate-600 dark:text-slate-200"}`} data-idea-self>
          Enter it myself
        </button>
      </div>
    </div>
  );
}

// The idea's details in the conversation (the owner, 28 Oct: "Add idea details"): what is known filled in, the owner changes
// what's wrong or missing; saved through the same check the Assessment tab uses, said as "Updated …" with Undo
const IDEA_FIELDS = [["description", "Service", "text"], ["customer", "Target customer", "text"], ["price", "Price", "money"], ["cost", "Cost per sale", "money"],
  ["monthly_sales", "Expected sales a month", "number"], ["capacity", "Capacity a month", "number"], ["demand", "Demand evidence", "choice"]];
const DEMAND_WORDS = { assumption: "None yet, it is my assumption", research: "Research", enquiries: "Enquiries", lois: "Letters of intent", pilot: "A paid pilot",
  paying: "Paying customers", repeat: "Repeat customers" };
function IdeaFormCard({ businessId, idea, currency, onSaved, say, onBack = null }) {
  const known = idea?.answers || {};
  const [form, setForm] = useState(() => Object.fromEntries(IDEA_FIELDS.map(([k]) => [k, known[k] ?? ""])));
  const [state, setState] = useState({ busy: false, done: null, problem: "" });
  const shown = (k, v) => (v === "" || v === null || v === undefined ? "not set" : k === "demand" ? DEMAND_WORDS[v] || v : ["price", "cost"].includes(k) ? money(v, currency) : String(v));
  const post = (answers) => apiRequest(`/businesses/${businessId}/quick-check/test_idea`, "POST", { answers });
  const save = async () => {
    const was = Object.fromEntries(IDEA_FIELDS.map(([k]) => [k, known[k] ?? ""]));
    const next = Object.fromEntries(IDEA_FIELDS.map(([k, , t]) => [k, t === "money" || t === "number" ? (form[k] === "" ? "" : Number(String(form[k]).replace(/[^\d.]/g, ""))) : form[k]]));
    const moved = IDEA_FIELDS.filter(([k]) => String(next[k] ?? "") !== String(was[k] ?? ""));
    if (!moved.length) { setState({ busy: false, done: { line: "Nothing changed: every detail is already set as shown." }, problem: "" }); return; }
    setState({ busy: true, done: null, problem: "" });
    try {
      await post({ ...known, ...next });
      const line = `Updated ${moved.map(([k, label], i) => `${i ? label.toLowerCase() : label}: ${shown(k, was[k])} → ${shown(k, next[k])}`).join("; ")}.`;
      // said once, in the chat with its next step; the card keeps only Undo (the owner, 31 Oct: the update was shown twice)
      setState({ busy: false, done: { line: say ? "Saved." : line, was }, problem: "" });
      say?.(line);
      onSaved?.();
    } catch (e) { setState({ busy: false, done: null, problem: agentErrorMessage(e, "Those details couldn't be saved just now.") }); }
  };
  const undo = async () => {
    const was = state.done?.was;
    if (!was) return;
    setState((x) => ({ ...x, busy: true }));
    try { await post({ ...known, ...was }); setForm(was); setState({ busy: false, done: { line: "Undone. Your idea is back as it was." }, problem: "" }); say?.("Undone. Your idea is back as it was."); onSaved?.(); }
    catch (e) { setState((x) => ({ ...x, busy: false, problem: agentErrorMessage(e, "That couldn't be undone just now.") })); }
  };
  if (state.done) return (
    <div className={`${BOX} flex items-center gap-3 p-4 text-[13.5px]`} data-card="idea_form" data-saved>
      <span className="min-w-0 flex-1 text-slate-700 dark:text-slate-200">{state.done.line}</span>
      {state.done.was && <button type="button" disabled={state.busy} onClick={undo} className="shrink-0 font-semibold text-brand-700 hover:underline disabled:opacity-60 dark:text-brand-300" data-idea-undo>Undo</button>}
    </div>
  );
  const box = "mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-[13.5px] text-slate-800 focus:border-brand-500 focus:outline-none dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100";
  return (
    <div className={`${BOX} p-5`} data-card="idea_form">
      <p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">Your idea's details</p>
      <p className="text-[13px] text-slate-500">Change what's wrong or missing, then save.</p>
      <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
        {IDEA_FIELDS.map(([k, label, t]) => (
          <label key={k} className={`block text-[12.5px] font-semibold text-slate-600 dark:text-slate-300 ${k === "description" || k === "customer" ? "sm:col-span-2" : ""}`}>{label}
            {t === "choice" ? (
              <select value={form[k] ?? ""} onChange={(e) => setForm((f) => ({ ...f, [k]: e.target.value }))} className={box}>
                <option value="">Choose</option>
                {Object.entries(DEMAND_WORDS).map(([v, w]) => <option key={v} value={v}>{w}</option>)}
              </select>
            ) : (
              <input value={form[k] ?? ""} inputMode={t === "text" ? undefined : "decimal"} onChange={(e) => setForm((f) => ({ ...f, [k]: e.target.value }))} className={box} />
            )}
          </label>
        ))}
      </div>
      {state.problem && <p role="alert" className="mt-2 text-[13px] font-semibold text-rose-600">{state.problem}</p>}
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <button type="button" disabled={state.busy} onClick={save} className="rounded-lg bg-brand-600 px-4 py-2 text-[13.5px] font-semibold text-white hover:bg-brand-700 disabled:opacity-60" data-idea-save>Save</button>
        {/* Changed my mind: back to the choice, to have it filled in instead (the owner, 30 Oct) */}
        {onBack && <button type="button" disabled={state.busy} onClick={() => { setState({ busy: false, done: { line: "Closed. Pick how to continue below." }, problem: "" }); onBack(); }} className="rounded-lg border border-slate-300 px-4 py-2 text-[13.5px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60 dark:border-slate-600 dark:text-slate-200" data-idea-back>Back to the options</button>}
      </div>
    </div>
  );
}

// Then the idea validation, the main flow, one press away (the owner, 30 Oct: "fill these first, then run the idea validation")
const VALIDATE_NEXT = [{ label: "Run the idea validation", prompt: "Run the idea validation" }];

const ONCE = new Set(["findings", "choose", "next", "research_again", "progress", "pending"]);

// What's left, in the chat, to fill in right here (the owner, 1 Nov: "it should provide the pendings for filling on the chat"): a
// single answer is typed in its box and saved on the case; a forecast, a table or evidence opens where it's done.
const NOT_TYPED = /dependencies|prerequisites|dry_run|forecast|use_of_funds|milestone|evidence|responsibilities|gaps|risks|confirm|economics$|^economics\b|no_gaps|no_known_risks/i;
// Offered only for what's really on the list and the Agent can write: never a button that answers "I can't" (the owner, 1 Nov)
const DRAFT_FIELD_OF = { "team.no_gaps": "team.gaps", no_known_risks: "risks" };
const fieldOfStep = (st) => { try { return new URLSearchParams(String(st?.to || "").split("?")[1] || "").get("field"); } catch { return null; } };
export function canDraftAny(steps, fields) {
  const can = new Set(fields || []);
  return (steps || []).some((st) => { const f = fieldOfStep(st); return f && !st.drafted && can.has(DRAFT_FIELD_OF[f] || f); });
}
// A confirmation always shows what it confirms (the owner, 1 Nov: "how can you confirm what you can't view, see")
const SEEN = "mt-2 space-y-2 rounded-xl bg-slate-50 px-3 py-2.5 text-[13.5px] text-slate-700 dark:bg-slate-800/60 dark:text-slate-200";
const DEMAND_OF = { "funding:C4.B": "C4.A", "launch:C1.B": "C1.A" };
function ForecastSeen({ forecast, currency }) {
  const f = forecast || {};
  const months = (f.months || []).filter((m) => m && (m.receipts || m.payments));
  const cur = f.currency || currency;
  const same = (k) => new Set(months.map((m) => String(m[k] ?? ""))).size === 1;
  const notes = (f.assumptions || []).filter((a) => a?.text);
  return (
    <div className={SEEN} data-forecast-seen>
      <p className="font-semibold text-slate-900 dark:text-slate-50">{months.length}-month cash forecast{f.drafted_by === "Agent" ? " (my estimate)" : ""}</p>
      {f.opening_cash !== undefined && f.opening_cash !== null && f.opening_cash !== "" && <p>Cash at the start: {money(f.opening_cash, cur)}</p>}
      {months.length > 0 && same("receipts") && same("payments")
        ? <p>Every month, from {months[0].month} to {months[months.length - 1].month}: {money(months[0].receipts, cur)} in, {money(months[0].payments, cur)} out.</p>
        : <ul className="max-h-40 overflow-y-auto">{months.map((m) => <li key={m.month}>{m.month}: {money(m.receipts || 0, cur)} in, {money(m.payments || 0, cur)} out</li>)}</ul>}
      {notes.length > 0 && <p className="text-[12.5px] text-slate-500">Based on: {notes[0].text}.</p>}
    </div>
  );
}
function ConfirmSeen({ st, subject, data, feature }) {
  const code = st.attest?.code;
  const cur = data?.currency || subject?.forecast?.data?.currency;
  const check = DEMAND_OF[`${feature}:${code}`];
  if (check) {
    const items = (subject?.evidence || []).filter((e) => (e.links || []).some((l) => l.check === check));
    return (
      <ul className={SEEN} data-confirm-seen>{items.map((e) => (
        <li key={e.id}>
          <p className="font-semibold text-slate-900 dark:text-slate-50">{e.title}{e.effective_date ? `, ${String(e.effective_date).slice(0, 10)}` : ""}</p>
          {e.claim && <p>{e.claim}</p>}
          {/^https?:/.test(String(e.source?.reference || "")) && <a href={e.source.reference} target="_blank" rel="noreferrer" className="font-semibold text-brand-700 hover:underline">Read the source</a>}
          {e.type === "research" && <p className="text-[12.5px] text-slate-500">This is market research, not proof from your own customers.</p>}
        </li>))}</ul>
    );
  }
  if (code === "C5.B" || code === "C2.B") {
    const rows = code === "C5.B" ? [["Price per sale", "economics.price"], ["Direct cost per sale", "economics.direct_cost"], ["Fixed costs each month", "economics.fixed_costs_monthly"]]
      : [["Price per unit", "economics.price_per_unit"], ["Cost to deliver one", "economics.variable_cost_per_unit"], ["Fixed costs each month", "economics.fixed_costs_monthly"]];
    const [price, cost, fixed] = rows.map(([, p]) => Number(String(getPath(data || {}, p) ?? "").replace(/,/g, "")));
    const each = price - cost;
    return (
      <div className={SEEN} data-confirm-seen>
        {rows.map(([label, p]) => <p key={p}>{label}: {getPath(data || {}, p) ? money(getPath(data, p), cur) : "Not set"}</p>)}
        {each > 0 && fixed > 0 && <p className="font-semibold text-slate-900 dark:text-slate-50">You make {money(each, cur)} on each sale, so you break even at about {Math.ceil(fixed / each)} sales a month.</p>}
      </div>
    );
  }
  if (code === "C6.A") {
    const list = Array.isArray(data?.prerequisites) ? data.prerequisites : [];
    return <ul className={SEEN} data-confirm-seen>{list.map((x, i) => <li key={x.id || i}>{x.name}{String(x.applicable) === "no" ? " (doesn't apply)" : x.critical ? " (required before launch)" : ""}</li>)}</ul>;
  }
  return null;
}
const BOXED = "min-w-0 flex-1 rounded-lg border border-slate-200 px-3 py-2 text-[14px] outline-none focus:border-brand-500 dark:border-slate-700 dark:bg-slate-900";
const SAVE = "rounded-lg bg-brand-600 px-4 py-2 text-[13px] font-semibold text-white hover:bg-brand-700 disabled:opacity-50";
// A step done here, in the chat (the owner, 1 Nov: "why are they taking me away from the chat?"): the months on spending lines, a
// milestone's missing details, a simple forecast, or a press to confirm. Null when it needs its own page (evidence, a long list).
function PendingInline({ st, data, typed, setTyped, done, onField, subject, subjectId, businessId, feature, onSaved, otherwise }) {
  const [problem, setProblem] = useState("");
  const [costs, setCosts] = useState([{ label: "", amount: "", month: subject?.forecast?.data?.start_month || "" }]);
  const val = (k) => typed[`${st.key}:${k}`] || "";
  const set = (k, v) => setTyped((t) => ({ ...t, [`${st.key}:${k}`]: v }));
  const rowsAt = (path) => { const v = getPath(data || {}, path); return Array.isArray(v) ? v : []; };
  const attempt = async (fn) => { setProblem(""); try { await fn(); done(); onSaved?.(); } catch { setProblem("That didn't save just now. Please try again."); } };
  const oops = problem && <p role="alert" className="mt-1 w-full text-[12.5px] font-semibold text-rose-600">{problem}</p>;
  if (st.attest) {
    const check = DEMAND_OF[`${feature}:${st.attest.code}`];
    const items = check ? (subject?.evidence || []).filter((e) => (e.links || []).some((l) => l.check === check)) : [];
    if (check && !items.length) return <p className="mt-2 text-[13px] text-slate-500">There's no evidence to confirm yet. Add it first.</p>;
    // Never claims more than it is: research is confirmed as research
    const rationale = items.length && items.every((e) => e.type === "research") ? "Reviewed by the owner: market research that applies to this offer, not evidence from their own customers." : st.attest.rationale;
    return (
      <div>
        <ConfirmSeen st={st} subject={subject} data={data} feature={feature} />
        <button type="button" className={`${SAVE} mt-2`} onClick={() => attempt(() => attest(businessId, feature, subjectId, { code: st.attest.code, passed: true, rationale }))}>{check ? "I've read it, and it applies" : "These are right"}</button>{oops}
      </div>
    );
  }
  if (st.key === "forecast.confirm" && subject?.forecast?.data) {
    const fc = subject.forecast;
    return (
      <div>
        <ForecastSeen forecast={fc.data} currency={data?.currency} />
        <button type="button" className={`${SAVE} mt-2`} onClick={() => attempt(() => saveForecast(businessId, feature, subjectId, { ...fc.data, opening_cash_as_of: fc.data.opening_cash_as_of || new Date().toISOString().slice(0, 10) }, fc.revision))}>This forecast is right</button>{oops}
      </div>
    );
  }
  if (st.confirmGoal && onField) return <div className="mt-2"><button type="button" className={SAVE} onClick={() => attempt(async () => onField("timing_confirmed", true))}>Confirm</button>{oops}</div>;
  if (/tab=evidence/.test(String(st.to || "")) && subject && !st.attest) {
    return <div className="mt-2"><AddEvidence businessId={businessId} feature={feature} subject={subject} defaultCheck={feature === "funding" ? "C4.A" : undefined} onAdded={() => { done(); onSaved?.(); }} onCancel={() => {}} /></div>;
  }
  const fieldHere = fieldOfStep(st) || "";
  const SELECT = "rounded-lg border border-slate-200 px-3 py-2 text-[14px] dark:border-slate-700 dark:bg-slate-900";
  // Setup and running commitments, answered here in the chat (the owner, 2 Nov: "they are taking me away"), or none
  if (/commitments/i.test(st.title || "") && subject?.forecast?.data) {
    const fc = subject.forecast;
    const save = (changes) => attempt(() => saveForecast(businessId, feature, subjectId, { ...fc.data, opening_cash_as_of: fc.data.opening_cash_as_of || new Date().toISOString().slice(0, 10), ...changes }, fc.revision));
    const put = (i, k, v) => setCosts((rows) => rows.map((r, n) => (n === i ? { ...r, [k]: v } : r)));
    const filled = costs.filter((r) => r.label.trim() || r.amount.trim());
    const ready = filled.length > 0 && filled.every((r) => r.label.trim() && Number(r.amount.replace(/,/g, "")) > 0 && r.month);
    return (
      <form className="mt-2 space-y-2" onSubmit={(e) => { e.preventDefault(); if (ready) save({ no_commitments: false, commitments: [...(fc.data.commitments || []), ...filled.map((r) => ({ label: r.label.trim(), amount: r.amount.replace(/,/g, ""), month: r.month, kind: "operating", basis: "assumption" }))] }); }}>
        {costs.map((r, i) => (
          <div key={i} className="flex flex-wrap items-center gap-2">
            <input aria-label="What it's for" placeholder="What it's for, such as rent" value={r.label} onChange={(e) => put(i, "label", e.target.value)} className={BOXED} />
            <input aria-label="Amount" inputMode="decimal" placeholder="Amount" value={r.amount} onChange={(e) => put(i, "amount", e.target.value)} className="w-28 rounded-lg border border-slate-200 px-3 py-2 text-[14px] outline-none focus:border-brand-500 dark:border-slate-700 dark:bg-slate-900" />
            <input aria-label="Month" type="month" value={r.month} onChange={(e) => put(i, "month", e.target.value)} className={SELECT} />
          </div>
        ))}
        <p className="text-[12.5px] text-slate-500">Saved as your estimate. Add proof later if you have it.</p>
        <div className="flex flex-wrap items-center gap-2">
          <button type="submit" disabled={!ready} className={SAVE}>Save</button>
          <button type="button" className="rounded-lg border border-slate-300 px-3 py-2 text-[13px] font-semibold text-slate-700 hover:bg-slate-50 dark:text-slate-200" onClick={() => setCosts((rows) => [...rows, { label: "", amount: "", month: rows[0]?.month || "" }])}>Add another</button>
          <button type="button" className="rounded-lg border border-slate-300 px-3 py-2 text-[13px] font-semibold text-slate-700 hover:bg-slate-50 dark:text-slate-200" onClick={() => save({ commitments: [], no_commitments: true })}>There are none</button>
        </div>{oops}
      </form>
    );
  }
  // Lists answered line by line, never a single box (a list can't hold a sentence)
  if (onField && /delivery\.dependencies/.test(`${fieldHere} ${st.why || ""}`) || (onField && /depends on/i.test(st.title || "") && feature === "launch")) {
    const rows = rowsAt("delivery.dependencies");
    const open = rows.filter((r) => String(r.available) !== "yes" || [null, undefined, ""].includes(r.contingency));
    const ready = open.length > 0 && open.every((r) => val(`${r.id}:available`) && (val(`${r.id}:contingency`).trim() || r.contingency));
    if (open.length) {
      return (
        <form className="mt-2 space-y-2" onSubmit={(e) => { e.preventDefault(); if (ready) attempt(async () => onField("delivery", { ...(data?.delivery || {}), dependencies: rows.map((r) => (open.includes(r) ? { ...r, available: val(`${r.id}:available`), contingency: val(`${r.id}:contingency`).trim() || r.contingency } : r)) })); }}>
          {open.map((r) => (
            <div key={r.id} className="flex flex-wrap items-center gap-2">
              <span className="w-full text-[13.5px] font-medium text-slate-800 dark:text-slate-100">{r.name}</span>
              <select aria-label={`Will ${r.name} be available by launch?`} value={val(`${r.id}:available`)} onChange={(e) => set(`${r.id}:available`, e.target.value)} className={SELECT}>
                <option value="">Available by launch?</option><option value="yes">Yes</option><option value="no">No</option>
              </select>
              {[null, undefined, ""].includes(r.contingency) && <input aria-label={`Backup for ${r.name}`} placeholder="Your backup if it falls through" value={val(`${r.id}:contingency`)} onChange={(e) => set(`${r.id}:contingency`, e.target.value)} className={BOXED} />}
            </div>
          ))}
          <button type="submit" disabled={!ready} className={SAVE}>Save</button>{oops}
        </form>
      );
    }
  }
  if (onField && /operations\.dry_run/.test(fieldHere)) {
    const ready = val("date") && val("outcome");
    return (
      <form className="mt-2 flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (ready) attempt(async () => onField("operations", { ...(data?.operations || {}), dry_run: { ...(data?.operations?.dry_run || {}), date: val("date"), outcome: val("outcome") } })); }}>
        <UkDateInput aria-label="Test run date" value={val("date")} onChange={(v) => set("date", v)} className={BOXED} />
        <select aria-label="How did it go?" value={val("outcome")} onChange={(e) => set("outcome", e.target.value)} className={SELECT}>
          <option value="">How did it go?</option><option value="passed">Worked end to end</option><option value="failed">A critical step failed</option>
        </select>
        <button type="submit" disabled={!ready} className={SAVE}>Save</button>{oops}
      </form>
    );
  }
  if (onField && /prerequisites/.test(fieldHere) && rowsAt("prerequisites").length) {
    const rows = rowsAt("prerequisites");
    const open = rows.filter((r) => String(r.applicable) !== "no" && r.status !== "completed");
    if (open.length) {
      return (
        <ul className="mt-2 space-y-2">{open.map((r) => (
          <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 text-[13.5px] text-slate-800 dark:text-slate-100">
            <span className="min-w-0 flex-1">{r.name}</span>
            <button type="button" className="rounded-lg border border-brand-600 px-3 py-1.5 text-[13px] font-semibold text-brand-700 hover:bg-brand-50" onClick={() => onField("prerequisites", rows.map((x) => (x === r ? { ...x, status: "completed" } : x)))}>I have this</button>
            <button type="button" className="rounded-lg border border-slate-300 px-3 py-1.5 text-[13px] font-semibold text-slate-700 hover:bg-slate-50 dark:text-slate-200" onClick={() => onField("prerequisites", rows.map((x) => (x === r ? { ...x, applicable: "no" } : x)))}>Doesn't apply</button>
          </li>))}{oops && <li>{oops}</li>}</ul>
      );
    }
  }
  if (st.review) return <div className="mt-2">
    {st.review.includes("forecast") && subject?.forecast?.data && <ForecastSeen forecast={subject.forecast.data} currency={data?.currency} />}
    {st.review.includes("use_of_funds_schedule") && Array.isArray(data?.use_of_funds) && <ul className={SEEN} data-confirm-seen>{data.use_of_funds.map((r, i) => <li key={r.id || i}>{r.purpose || r.category}: {money(r.amount, data?.currency)}{r.period ? `, ${r.period}` : ""}</li>)}</ul>}
    <button type="button" className={`${SAVE} mt-2`} onClick={() => attempt(async () => { for (const key of st.review) await reviewDocument(businessId, subjectId, key, { reviewed: true }); })}>Mark reviewed</button>{oops}</div>;
  const uid = () => `c${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
  const boxes = (fields, submit, extra = null) => {
    const ready = fields.every(([k]) => val(k).trim());
    return (
      <form className="mt-2 flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (ready) attempt(async () => submit(Object.fromEntries(fields.map(([k]) => [k, val(k).trim()])))); }}>
        {fields.map(([k, label, kind]) => (kind === "date" ? <UkDateInput key={k} aria-label={label} value={val(k)} onChange={(v) => set(k, v)} className={BOXED} />
          : <input key={k} aria-label={label} placeholder={label} value={val(k)} onChange={(e) => set(k, e.target.value)} className={BOXED} />))}
        <button type="submit" disabled={!ready} className={SAVE}>Save</button>{extra}{oops}
      </form>
    );
  };
  const none = (label, path) => <button type="button" onClick={() => attempt(async () => onField(path, true))} className="rounded-lg border border-slate-300 px-3 py-2 text-[13px] font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-600 dark:text-slate-200">{label}</button>;
  const oneBox = (path, id, key, label) => boxes([["v", label]], ({ v }) => onField(path, rowsAt(path).map((r, i) => (String(r.id || i) === id ? { ...r, [key]: v } : r))));
  if (onField) {
    if (st.key === "team.who") return boxes([["delivers", "Who delivers the plan"], ["wins", "Who wins customers"]], ({ delivers, wins }) => onField("team.responsibilities", [{ id: uid(), area: "Delivering the plan", owner: delivers }, { id: uid(), area: "Winning customers", owner: wins }]));
    if (st.key === "team.gaps") return boxes([["gap", "What could slow delivery"], ["action", "What you'll do about it"]], (r) => onField("team.gaps", [{ id: uid(), ...r }]), none("There are none", "team.no_gaps"));
    if (st.key === "risks") return boxes([["risk", "A risk you know of"], ["action", "What you'll do about it"]], (r) => onField("risks", [{ id: uid(), ...r }]), none("There are none", "no_known_risks"));
    if (st.key.startsWith("team.owner.")) return oneBox("team.responsibilities", st.key.slice(11), "owner", "Who owns it");
    if (st.key.startsWith("team.gap.")) return oneBox("team.gaps", st.key.slice(9), "action", "What you'll do about it");
    if (st.key.startsWith("risk.")) return oneBox("risks", st.key.slice(5), "action", "What you'll do about it");
    if (st.key === "goal.milestone") return boxes([["outcome", "What the funding achieves"], ["measure", "How you'll measure it"], ["target", "The target"], ["due_date", "Due date", "date"]], (r) => { const id = uid(); onField("milestones", [{ id, ...r }]); onField("purpose_milestone_id", id); });
    if (st.key === "uof") return boxes([["purpose", "What it pays for"], ["amount", "How much"]], ({ purpose, amount }) => onField("use_of_funds", [{ id: uid(), category: "Other", purpose, amount: amount.replace(/[^0-9.]/g, "") }]));
    if (st.key === "uof.total") {
      const lines = rowsAt("use_of_funds");
      return boxes(lines.map((r, i) => [String(r.id || i), `${r.purpose || r.category || "Line"}: ${r.amount ?? ""}`]), (got) => onField("use_of_funds", lines.map((r, i) => ({ ...r, amount: got[String(r.id || i)].replace(/[^0-9.]/g, "") }))));
    }
    if (st.key === "uof.purpose") {
      const lines = rowsAt("use_of_funds");
      const open = lines.filter((r) => [null, undefined, ""].includes(r.purpose) && [null, undefined, ""].includes(r.rationale));
      return boxes(open.map((r, i) => [String(r.id || i), `What ${r.category || "this line"} pays for`]), (got) => onField("use_of_funds", lines.map((r, i) => (got[String(r.id || i)] ? { ...r, purpose: got[String(r.id || i)] } : r))));
    }
    if (st.key === "economics") {
      const words = { price: "Your price per sale", direct_cost: "Your direct cost per sale", fixed_costs_monthly: "Your fixed costs each month" };
      const open = Object.keys(words).filter((k) => [null, undefined, ""].includes(getPath(data || {}, `economics.${k}`)));
      return boxes(open.map((k) => [k, words[k]]), (got) => onField("economics", { ...(data?.economics || {}), ...Object.fromEntries(Object.entries(got).map(([k, v]) => [k, v.replace(/[^0-9.]/g, "")])) }));
    }
    if (st.key === "goal.link" || st.key === "market.milestone") {
      const path = st.key === "goal.link" ? "purpose_milestone_id" : "market.acquisition_milestone_id";
      const list = rowsAt("milestones");
      if (list.length) {
        return (
          <div className="mt-2 flex flex-wrap gap-2">{list.map((m) => <button key={m.id} type="button" className="rounded-lg border border-brand-600 px-3 py-1.5 text-[13px] font-semibold text-brand-700 hover:bg-brand-50" onClick={() => attempt(async () => onField(path, m.id))}>{m.outcome || "This milestone"}</button>)}{oops}</div>
        );
      }
    }
  }
  if (st.key === "uof.period" && onField) {
    const rows = Array.isArray(data?.use_of_funds) ? data.use_of_funds : [];
    const open = rows.filter((r) => !/^\d{4}-\d{2}/.test(String(r.period || "")));
    const ready = open.length > 0 && open.every((r) => val(r.id));
    return (
      <form className="mt-2 space-y-2" onSubmit={(e) => { e.preventDefault(); if (ready) attempt(async () => onField("use_of_funds", rows.map((r) => (val(r.id) ? { ...r, period: val(r.id) } : r)))); }}>
        {open.map((r) => <label key={r.id} className="flex flex-wrap items-center gap-2 text-[13px] text-slate-600 dark:text-slate-300"><span className="min-w-0 flex-1">{r.purpose || r.category || "Spending line"}</span>
          <input type="month" aria-label={`Month for ${r.purpose || r.category || "this line"}`} value={val(r.id)} onChange={(e) => set(r.id, e.target.value)} className="rounded-lg border border-slate-200 px-3 py-2 text-[14px] dark:border-slate-700 dark:bg-slate-900" /></label>)}
        <button type="submit" disabled={!ready} className={SAVE}>Save</button>{oops}
      </form>
    );
  }
  if (st.key === "goal.milestone.measure" && onField) {
    const rows = Array.isArray(data?.milestones) ? data.milestones : [];
    const lineLinked = (Array.isArray(data?.use_of_funds) ? data.use_of_funds : []).map((a) => a.milestone_id).find(Boolean);
    const mine = rows.find((m) => m.id === (data?.purpose_milestone_id || lineLinked));
    if (!mine) return otherwise;
    const lacks = [["measure", "How you'll measure it"], ["target", "The target"], ["due_date", "Due date"]].filter(([k]) => [null, undefined, ""].includes(mine[k]));
    const ready = lacks.length > 0 && lacks.every(([k]) => val(k).trim());
    return (
      <form className="mt-2 flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (ready) attempt(async () => onField("milestones", rows.map((m) => (m.id === mine.id ? { ...m, ...Object.fromEntries(lacks.map(([k]) => [k, val(k).trim()])) } : m)))); }}>
        {lacks.map(([k, label]) => (k === "due_date" ? <UkDateInput key={k} aria-label={label} value={val(k)} onChange={(v) => set(k, v)} className={BOXED} />
          : <input key={k} aria-label={label} placeholder={label} value={val(k)} onChange={(e) => set(k, e.target.value)} className={BOXED} />))}
        <button type="submit" disabled={!ready} className={SAVE}>Save</button>{oops}
      </form>
    );
  }
  if (["forecast", "forecast.opening", "forecast.months", "forecast.short"].includes(st.key) && subjectId) {
    const n = (k) => val(k).replace(/[^0-9.]/g, "");
    const had = subject?.forecast?.data || null;
    const ready = n("cash") !== "" && n("in") !== "" && n("out") !== "";
    const save = () => {
      const start = new Date();
      const months = Array.from({ length: 12 }, (_, i) => { const d = new Date(start.getFullYear(), start.getMonth() + i, 1);
        const month = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
        const old = (had?.months || []).find((m) => m.month === month) || {};
        return { ...old, month, receipts: old.receipts || n("in"), payments: old.payments || n("out"), basis: old.basis || "forecast" }; });
      const kept = (had?.months || []).filter((m) => !months.some((x) => x.month === m.month));
      return saveForecast(businessId, feature, subjectId, { ...(had || {}), currency: had?.currency || data?.currency, start_month: had?.start_month || months[0].month, opening_cash: had?.opening_cash || n("cash"),
        months: [...kept, ...months].sort((a, b) => String(a.month).localeCompare(String(b.month))) }, subject?.forecast?.revision ?? null);
    };
    return (
      <form className="mt-2 space-y-2" onSubmit={(e) => { e.preventDefault(); if (ready) attempt(save); }}>
        <p className="text-[12.5px] text-slate-500">Three figures make a simple 12-month forecast. You can change any month later.</p>
        <div className="flex flex-wrap gap-2">
          <input inputMode="decimal" aria-label="Cash you have now" placeholder="Cash you have now" value={val("cash")} onChange={(e) => set("cash", e.target.value)} className={BOXED} />
          <input inputMode="decimal" aria-label="Money in each month" placeholder="Money in each month" value={val("in")} onChange={(e) => set("in", e.target.value)} className={BOXED} />
          <input inputMode="decimal" aria-label="Money out each month" placeholder="Money out each month" value={val("out")} onChange={(e) => set("out", e.target.value)} className={BOXED} />
        </div>
        <button type="submit" disabled={!ready} className={SAVE}>Save forecast</button>{oops}
      </form>
    );
  }
  return otherwise;
}

function PendingCard({ steps, onField, onOpen, onReview, onDraft, draftFields = [], data, subject, subjectId, businessId, feature, onSaved, sections = [] }) {
  const boxRef = useRef(null);
  const [myself, setMyself] = useState(false);
  const [typed, setTyped] = useState({});
  const [saved, setSaved] = useState([]);
  const fieldOf = (st) => { try { return new URLSearchParams(String(st.to || "").split("?")[1] || "").get("field"); } catch { return null; } };
  const left = (steps || []).filter((st) => !saved.includes(st.key) && !st.drafted);
  const answered = (sections || []).reduce((t, x) => ({ done: t.done + (Number(x.answered) || 0), total: t.total + (Number(x.total) || 0) }), { done: 0, total: 0 });
  const approved = Object.values(data?.provenance || {}).filter((x) => /accepted by you/i.test(String(x?.source || ""))).length;
  const waitingNow = Object.keys(data?.agent_drafts || {}).length;
  if (waitingNow > 0) {
    return (
      <div className={`${BOX} p-5`} data-card="pending" data-pending-review>
        <p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">{waitingNow} draft{waitingNow === 1 ? "" : "s"} ready for you to approve</p>
        <p className="text-[13px] text-slate-500">Approve them first. Anything still left after that, I'll ask you here.</p>
        <button type="button" onClick={onReview} className="mt-3 rounded-lg bg-brand-600 px-4 py-2 text-[13px] font-bold text-white hover:bg-brand-700">Review drafts ({waitingNow})</button>
      </div>
    );
  }
  return (
    <div ref={boxRef} className={`${BOX} p-5`} data-card="pending">
      <p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">{left.length ? `What's left (${left.length})` : "Nothing left to fill in"}</p>
      {/* What's been done so far, from the case as it is now (the owner, 1 Nov: "are you not tracking and approving these things") */}
      {(answered.total > 0 || approved > 0 || waitingNow > 0) && (
        <p className="mt-1 text-[13.5px] font-medium text-emerald-800 dark:text-emerald-300" data-pending-done>
          {[answered.total > 0 && `Done so far: ${answered.done} of ${answered.total} answers on your ${feature === "launch" ? "plan" : "case"}`,
            approved > 0 && `${approved} from drafts you approved`, waitingNow > 0 && `${waitingNow} draft${waitingNow === 1 ? "" : "s"} waiting for you`].filter(Boolean).join(". ")}.
        </p>
      )}
      {left.length > 0 && <p className="text-[13px] text-slate-500">{canDraftAny(left, draftFields) ? "Answer here and I'll save it to your " + (feature === "launch" ? "plan" : "case") + ". A rough answer is fine; you can change it later." : "These only you can do: your own figures, proof or sign-off. I've drafted everything else."}</p>}
      {/* Done for them, or by hand: both always offered (the owner, 1 Nov: "what if the user wants to answer manually") */}
      {left.length > 0 && canDraftAny(left, draftFields) && (
        <div className="mt-3 flex flex-wrap gap-2">
          {onDraft && !myself && <button type="button" onClick={onDraft} className="rounded-lg bg-brand-600 px-4 py-2 text-[13px] font-bold text-white hover:bg-brand-700" data-pending-draft>Draft the rest for me</button>}
          {!myself && <button type="button" onClick={() => { setMyself(true); boxRef.current?.querySelector("input, textarea, select")?.focus?.(); }} className="rounded-lg border border-brand-600 px-4 py-2 text-[13px] font-semibold text-brand-700 hover:bg-brand-50" data-pending-manual>Fill it in myself</button>}
          {myself && <p className="text-[13.5px] font-medium text-slate-700 dark:text-slate-200" data-pending-myself>Go ahead: fill in each one below and press Save. It stays right here.</p>}
        </div>
      )}
      <ul className="mt-3 space-y-3">{left.map((st) => {
        const field = fieldOf(st);
        const canType = onField && field && !st.drafted && !NOT_TYPED.test(`${field} ${st.key}`);
        const value = typed[st.key] || "";
        const save = () => { if (!value.trim()) return; onField(field, value.trim()); setSaved((x) => [...x, st.key]); };
        const open = <button type="button" onClick={() => (st.drafted ? onReview() : onOpen(st.to || `/${feature === "launch" ? "launch" : "funding"}/${subjectId}?tab=answers`))} className="mt-2 rounded-lg border border-brand-600 px-3 py-1.5 text-[13px] font-semibold text-brand-700 hover:bg-brand-50">{st.cta || "Open"}</button>;
        return (
          <li key={st.key} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700" data-pending={st.key}>
            <p className="text-[14.5px] font-semibold text-slate-900 dark:text-slate-50">{st.title}</p>
            {st.why && <p className="text-[13px] text-slate-500">{st.why}</p>}
            {canType ? (
              <form className="mt-2 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); save(); }}>
                {/date/i.test(field) ? <UkDateInput aria-label={st.title} value={value} onChange={(v) => setTyped((t) => ({ ...t, [st.key]: v }))} className="min-w-0 flex-1 rounded-lg border border-slate-200 px-3 py-2 text-[14px] dark:border-slate-700 dark:bg-slate-900" />
                  : <input aria-label={st.title} value={value} onChange={(e) => setTyped((t) => ({ ...t, [st.key]: e.target.value }))} className="min-w-0 flex-1 rounded-lg border border-slate-200 px-3 py-2 text-[14px] outline-none focus:border-brand-500 dark:border-slate-700 dark:bg-slate-900" />}
                <button type="submit" disabled={!value.trim()} className="rounded-lg bg-brand-600 px-4 py-2 text-[13px] font-semibold text-white hover:bg-brand-700 disabled:opacity-50">Save</button>
              </form>
            ) : st.drafted ? open : <PendingInline st={st} data={data} typed={typed} setTyped={setTyped} done={() => setSaved((x) => [...x, st.key])} onField={onField} subject={subject} subjectId={subjectId} businessId={businessId} feature={feature} onSaved={onSaved} otherwise={open} />}
          </li>
        );
      })}</ul>
    </div>
  );
}

// A new search instead of the reused one, its own price said first (the owner, 28 Oct)
function ResearchAgainCard({ businessId, answers, busy, onStart }) {
  const [price, setPrice] = useState(null);
  useEffect(() => {
    let live = true;
    apiRequest(`/businesses/${businessId}/quick-check/test_idea/premium/quote`, "POST", { answers, fresh: true })
      .then((q) => live && setPrice(q?.allowed ? Number(q.max || q.cost || 0) : null), () => live && setPrice(null));
    return () => { live = false; };
  }, [businessId]);      // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className={`${BOX} flex flex-wrap items-center gap-3 p-4`} data-card="research_again">
      <span className="min-w-0 flex-1 text-[13.5px] text-slate-600 dark:text-slate-300">Want a new search instead? It looks again from scratch.</span>
      <button type="button" disabled={busy} onClick={onStart} className="shrink-0 rounded-lg border border-slate-300 px-3 py-1.5 text-[13px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60 dark:border-slate-600 dark:text-slate-200" data-research-again>
        {`Research again${price ? ` · up to ${price} credits` : price === 0 ? " · free" : ""}`}
      </button>
    </div>
  );
}

function IdeaNextCard({ businessId, idea, send, onTab }) {
  const navigate = useNavigate();
  const [added, setAdded] = useState(false);
  const [problem, setProblem] = useState("");
  const a = idea?.answers || {};
  const addToCatalogue = async () => {
    setProblem("");
    try {
      await apiRequest(`/businesses/${businessId}/catalogue/from-check`, "POST", { name: String(a.description || "New service").slice(0, 120),
        ...(Number(a.price) > 0 ? { base_price: Number(a.price) } : {}), ...(Number(a.cost) >= 0 && a.cost !== undefined && a.cost !== "" ? { cost_of_sales: Number(a.cost) } : {}) });
      setAdded(true);
    } catch (e) { setProblem(agentErrorMessage(e, "It couldn't be added just now.")); }
  };
  const rows = [
    { key: "catalogue", title: "Add it to your Product & Service Catalogue", text: "So quotations and listings use its approved price.", cta: added ? "Added" : "Add to catalogue", go: addToCatalogue, primary: true, done: added },
    { key: "launch", title: "Check if you're ready to launch", text: "Offer, pricing, capacity and real customers.", cta: "Check it", go: () => send("So, am I ready to launch?") },
    { key: "market", title: "Test it on the Marketplace", text: "Let potential customers request quotations.", cta: "Publish", go: () => send("Help me publish this service on the Marketplace") },
    { key: "quote", title: "Prepare a quotation", text: "From the approved service and price.", cta: "Create quotation", go: () => send("Draft a quotation for this service") },
  ];
  return (
    <div className={`${BOX} p-5`} data-card="next">
      <p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">Recommended next actions</p>
      <ul className="mt-3 space-y-3">{rows.map((r) => (
        <li key={r.key} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 p-4 dark:border-slate-700">
          <span className="min-w-0"><span className="block text-[14.5px] font-bold text-slate-900 dark:text-slate-50">{r.title}</span><span className="text-[13px] text-slate-500">{r.text}</span></span>
          <button type="button" disabled={r.done} onClick={r.go} className={`rounded-lg px-4 py-2 text-[13px] font-semibold disabled:opacity-70 ${r.primary ? "bg-brand-600 text-white hover:bg-brand-700" : "border border-brand-600 text-brand-700 hover:bg-brand-50"}`}>{r.cta}{r.done ? " ✓" : " →"}</button>
        </li>
      ))}</ul>
      {problem && <p role="alert" className="mt-2 text-[13px] font-semibold text-rose-600">{problem}</p>}
    </div>
  );
}

function SnapshotSide({ idea }) {
  const m = Object.fromEntries((idea?.metrics || []).map((x) => [x.label, x.value]));
  const tile = (title, value, ok, note) => (
    <div className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
      <p className="text-[13px] font-semibold text-slate-700 dark:text-slate-200">{title}</p>
      <p className="mt-1 text-[20px] font-bold text-slate-900 dark:text-slate-50">{value || "Not known"}</p>
      <span className={`mt-1 inline-block rounded-md px-2 py-0.5 text-[11.5px] font-semibold ${ok === true ? "bg-emerald-50 text-emerald-700" : ok === false ? "bg-amber-50 text-amber-800" : "bg-slate-100 text-slate-600"}`}>{ok === true ? "Strong" : ok === false ? "Weak" : "Unknown"}</span>
      <p className="mt-1 text-[11.5px] text-slate-500">{note}</p>
    </div>
  );
  const state = (k) => (met(idea, k) === "met" ? true : met(idea, k) === "unknown" || !met(idea, k) ? null : false);
  return (
    <div className={`${BOX} p-5`} data-side="snapshot">
      <p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">Viability Snapshot</p>
      <div className="mt-3 grid grid-cols-2 gap-3">
        {tile("Margin", m.Margin, state("margin"), "Contribution per sale")}
        {tile("Break-even", m["Break-even"], state("break_even"), "Sales needed a month")}
        {tile("Demand evidence", met(idea, "demand") === "met" ? "Proven" : met(idea, "demand") === "partial" ? "Early" : "Limited", state("demand"), "Market proof so far")}
        {tile("Capacity", met(idea, "capacity") === "met" ? "Feasible" : m["Capacity used"] || null, state("capacity"), "Can you deliver it")}
      </div>
    </div>
  );
}

function IdeaContextSide({ idea, onTab }) {
  const a = idea?.answers || {};
  const known = (idea?.inputs || []).filter((x) => x.available).length;
  const all = (idea?.inputs || []).length;
  return (
    <div className={`${BOX} p-5`} data-side="idea-context">
      <div className="flex items-center justify-between"><p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">Idea Context</p><button type="button" className={LINK} onClick={() => onTab("assessment")}>Edit →</button></div>
      <dl className="mt-3 space-y-2 text-[13.5px]">
        <div className="flex justify-between gap-3"><dt className="text-slate-500">Service</dt><dd className="text-right text-slate-900 dark:text-slate-100">{a.description || "Not set"}</dd></div>
        <div className="flex justify-between gap-3"><dt className="text-slate-500">Target customer</dt><dd className="text-right text-slate-900 dark:text-slate-100">{a.customer || "Not set"}</dd></div>
        <div className="flex justify-between gap-3"><dt className="text-slate-500">Data status</dt><dd className="flex items-center gap-1.5 text-slate-900 dark:text-slate-100"><span className={`h-2.5 w-2.5 rounded-full ${known === all && all ? "bg-emerald-500" : "bg-amber-500"}`} />{known === all && all ? "Available" : "Partially available"}</dd></div>
      </dl>
      <Info>I use your business data and market evidence to assess the idea. Nothing changes until you approve it.</Info>
    </div>
  );
}

// ── The side column ──────────────────────────────────────────────────────────

function WorkspaceCard({ ctx, onSheet }) {
  const b = ctx?.business || {};
  const rev = ctx?.revenue;
  const max = Math.max(1, ...(rev?.months || [0]));
  const Fact = ({ k, v }) => <div><p className="text-[12px] text-slate-500">{k}</p><p className="text-[14px] text-slate-900 dark:text-slate-100">{v || "Not set"}</p></div>;
  return (
    <div className={`${BOX} p-5`} data-side="workspace">
      <div className="flex items-center justify-between"><p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">Business Workspace</p><button type="button" onClick={() => onSheet("profile")} className={LINK}>View profile →</button></div>
      <div className="mt-3 flex items-center gap-3">
        {b.logo ? <img src={b.logo} alt="" className="h-14 w-14 rounded-xl object-cover" />
          : <span className="flex h-14 w-14 items-center justify-center rounded-xl bg-slate-100 text-[20px] font-bold text-slate-600 dark:bg-slate-800">{(b.name || "?").slice(0, 1)}</span>}
        <div className="min-w-0">
          <p className="flex items-center gap-2 text-[16px] font-bold text-slate-900 dark:text-slate-50"><span className="truncate">{b.name}</span><span className="rounded-md bg-emerald-50 px-1.5 py-0.5 text-[11.5px] font-semibold text-emerald-700">Active</span></p>
          {b.stage && <p className="text-[13px] text-slate-500">{b.stage} stage</p>}
        </div>
      </div>
      <div className="mt-4 grid grid-cols-2 gap-3"><Fact k="Sector" v={b.sector} /><Fact k="Location" v={b.location} /><Fact k="Founded" v={b.founded} /><Fact k="Employees" v={b.employees} /></div>
      {rev && (
        <div className="mt-4 border-t border-slate-100 pt-3 dark:border-slate-800">
          <p className="text-[12.5px] text-slate-500">Revenue, all time</p>
          <div className="flex items-end justify-between gap-3">
            <p className="text-[22px] font-bold tabular-nums text-slate-900 dark:text-slate-50">{money(rev.all_time ?? rev.total, rev.currency)}
              {rev.pct !== null && rev.pct !== undefined && <span className={`ml-2 text-[13px] font-semibold ${rev.pct >= 0 ? "text-emerald-600" : "text-rose-600"}`}>{rev.pct >= 0 ? "↗ +" : "↘ "}{rev.pct}%</span>}</p>
            <div className="flex h-11 items-end gap-1" aria-hidden="true">{rev.months.map((m, i) => <span key={i} className="w-2 rounded-sm bg-blue-500" style={{ height: `${Math.max(6, (m / max) * 100)}%`, opacity: m ? 1 : 0.25 }} />)}</div>
          </div>
          {/* All time, said as such (the owner, 28 Oct); the bars are the last 12 months */}
          <p className="text-[12px] text-slate-500">{rev.has_any ? "Bars: the last 12 months" : "No payments recorded yet"}</p>
        </div>
      )}
    </div>
  );
}

// A case's title is saved cut short ("...and set up the…"): on the card it's shown whole, from what the case says it's for (the owner, 1 Nov)
export function fullTitle(title, purpose) {
  const t = String(title || "");
  if (!t.endsWith("…") || !purpose) return t;
  const stem = t.slice(0, -1);
  const tail = stem.slice(-16);
  const at = String(purpose).indexOf(tail);
  return at < 0 ? t : `${stem}${String(purpose).slice(at + tail.length).replace(/\.\s*$/, "")}`;
}

function ScoreSide({ subject, score, words, onTab, before = null }) {
  const sm = subject.summary || {};
  const n = score === null || score === undefined ? null : pct(score);
  return (
    <div className={`${BOX} p-5`} data-side="score">
      <div className="flex items-center justify-between"><p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">{words.score}</p><button type="button" className={LINK} onClick={() => onTab("overview")}>View checklist →</button></div>
      <p className="mt-1 break-words text-[12.5px] text-slate-500" data-case-title>{fullTitle(subject.title, subject.data?.purpose)}</p>
      <div className="mt-2 flex items-center gap-3">
        <p className="text-[30px] font-bold tabular-nums text-slate-900 dark:text-slate-50">{n ?? "?"}<span className="text-[16px] font-semibold text-slate-500">/100</span></p>
        {sm.classification && <span className={`rounded-md px-2 py-0.5 text-[12.5px] font-semibold ${isReady({ ...sm, score: score ?? sm.score }) ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-800"}`}>{isReady({ ...sm, score: score ?? sm.score }) ? words.ready : "Not ready yet"}</span>}
      </div>
      {n !== null && <div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800"><div className={`h-full rounded-full ${BAR[tone(n)]}`} style={{ width: `${n}%` }} /></div>}
      {n === null && <p className="mt-1 text-[13px] text-slate-500">Not checked yet. Ask me, or run the check.</p>}
      {n !== null && before !== null && before !== n && (
        <div className="mt-4 flex items-center justify-between gap-3 border-t border-slate-100 pt-3 dark:border-slate-800" data-score-before-after>
          <span><span className="block text-[12px] text-slate-500">Previous score</span><span className="text-[18px] font-bold text-slate-900 dark:text-slate-50">{before}/100</span></span>
          <span aria-hidden="true" className="text-slate-400">→</span>
          <span><span className="block text-[12px] text-slate-500">Current score</span><span className={`text-[18px] font-bold ${n > before ? "text-emerald-600" : "text-slate-900"}`}>{n}/100</span></span>
          <span className={`rounded-lg px-2.5 py-1 text-[13px] font-semibold ${n > before ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-700"}`}>{n > before ? "↑ +" : ""}{n - before}</span>
        </div>
      )}
    </div>
  );
}

/** The launch at a glance (idea-06's "Readiness Snapshot"): the plan's own fields and its readiness. */
function LaunchSnapshotSide({ subject, score, onSheet, currency }) {
  const d = subject.data || {};
  const n = score === null || score === undefined ? null : pct(score);
  const price = d.offer?.price ?? d.economics?.price_per_unit;
  const status = { draft: "Draft", ready: "Ready", launched: "Launched", paused: "Paused" }[subject.summary?.lifecycle_status] || "Draft";
  const Fact = ({ k, v }) => <div><p className="text-[12px] text-slate-500">{k}</p><p className="text-[14px] text-slate-900 dark:text-slate-100">{v || "Not set"}</p></div>;
  return (
    <div className={`${BOX} p-5`} data-side="launch-snapshot">
      <div className="flex items-center justify-between"><p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">Readiness Snapshot</p><button type="button" className={LINK} onClick={() => onSheet("breakdown")}>View details →</button></div>
      <div className="mt-3 flex items-center gap-3">
        <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-xl bg-blue-50 text-blue-600 dark:bg-slate-800"><Glyph name="target" className="h-7 w-7" /></span>
        <div className="min-w-0">
          <p className="flex items-center gap-2 text-[16px] font-bold text-slate-900 dark:text-slate-50"><span className="truncate">{d.name || subject.title}</span>
            <span className="rounded-md bg-slate-100 px-1.5 py-0.5 text-[11.5px] font-semibold text-slate-700 dark:bg-slate-800 dark:text-slate-200">{status}</span></p>
          <p className="text-[13px] text-slate-500">Launch plan</p>
        </div>
      </div>
      <div className="mt-4 grid grid-cols-2 gap-3 border-b border-slate-100 pb-4 dark:border-slate-800">
        <Fact k="Target segment" v={d.customers?.target_segment || d.audience} /><Fact k="Price" v={price ? money(price, currency) : null} />
        <Fact k="Where" v={d.geography} /><Fact k="Target date" v={d.target_date ? new Date(d.target_date).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : null} />
      </div>
      <p className="mt-3 text-[12.5px] text-slate-500">Overall readiness</p>
      <div className="flex items-center gap-3">
        <p className="text-[28px] font-bold tabular-nums text-slate-900 dark:text-slate-50">{n === null ? "?" : `${n}%`}</p>
        {n !== null && <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800"><div className={`h-full rounded-full ${BAR[tone(n)]}`} style={{ width: `${n}%` }} /></div>}
      </div>
      {n === null && <p className="text-[13px] text-slate-500">Not checked yet. Ask me if you're ready to launch.</p>}
    </div>
  );
}

// One full stop where an older check wrote two ("is required.."); an ellipsis stays
const tidy = (t) => String(t || "").replace(/(?<!\.)\.\.(?!\.)/g, ".");

// What is left on a launch plan, said by who does it (the owner, 29 Oct: "the agent ask me the ones it needs from me and let
// me know it can do it"): what the Agent drafts, what only the owner has, and the one question it can save from the chat.
const AGENT_DRAFTS = { "C2.A": "the price, delivery terms and customer promise", "C2.B": "the price and costs", "C4.A": "your capacity and how long one order takes",
  "C4.B": "what the launch depends on", "C5.A": "how an order becomes a delivery and a payment", "C7.A": "the channel and launch message",
  "C7.B": "the channel's owner, budget and target", "C8.A": "the launch date and milestones", "C8.B": "the success measures, incident plan and review date",
  // fetched from Business Operations and the profile when they hold it (the owner, 29 Oct: "it can fetch these")
  "C1.A": "demand evidence from your sales and quotations", "C5.B": "a test run from a paid sale", "C6.B": "your registration as the permit to operate" };
// Only the owner's own word: never a field the Agent can draft or fetch (the owner, 29 Oct)
const OWNER_DOES = { "C1.B": "confirm you've reviewed the evidence", "C3.A": "confirm the cash forecast", "C3.B": "list your setup and running costs in the forecast",
  "C6.A": "confirm which permits apply" };
export function launchLeft(subject, ctx = null) {
  const open = (subject?.actions || []).filter((a) => a.status === "open");
  if (!open.length) return null;
  const losing = open.find((a) => /contribution of -/i.test(a.why || ""));
  const codes = new Set(open.flatMap((a) => [a.code, ...(a.also || [])]));
  if (losing) codes.add("C2.B");
  if (open.some((a) => a.criterion === "C6")) codes.add("C6.B");      // the permit's blocker counts as its check
  const data = subject?.data || {};
  const blank = (p) => [null, undefined, ""].includes(getPath(data, p)) && !(p in (data.agent_drafts || {})) && !(data.rejected_drafts || []).includes(p);
  // Offered only when something can still be drafted (the owner, 1 Nov: "I keep drafting the rest... why not draft once")
  const canDraft = (ctx?.draft_fields || []).some(blank);
  const mine = canDraft ? [...new Set(Object.entries(AGENT_DRAFTS).filter(([c]) => codes.has(c)).map(([, w]) => w))] : [];
  const yours = [...new Set(Object.entries(OWNER_DOES).filter(([c]) => codes.has(c)).map(([, w]) => w))];
  const ask = losing ? `Right now each sale loses money: ${tidy(losing.why).replace(/\.$/, "")}. I'll draft a price and cost that work, or tell me your real cost.` : "";
  const list = (xs) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);
  // Always ends on the one next step (the owner, 30 Oct: "we are assuming the user is clueless about the next steps")
  const next = mine.length ? "Next step: press Draft the rest and I'll prepare them for you to approve."
    : yours.length ? `Next step: ${yours[0]}.` : "";
  const text = [mine.length ? `I can draft ${list(mine)} for you.` : "",
    yours.length ? `Only you can ${list(yours)}.` : "", ask, next].filter(Boolean).join(" ");
  return { text, prompts: mine.length ? [{ label: "Draft the rest", prompt: "Fill the rest for me" }] : [] };
}

/** What stands between the plan and a full launch (idea-06's "Why not fully launch yet?"): its open actions, most urgent first. */
function LaunchWhyNotSide({ subject, onSheet }) {
  const open = (subject.actions || []).filter((a) => a.status === "open");
  const shown = open.slice(0, 3);
  const blocking = new Set((subject.summary?.blockers || []).map((b) => b.code));
  return (
    <div className={`${BOX} p-5`} data-side="launch-why-not">
      <div className="flex items-center justify-between"><p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">Why not fully launch yet?</p>
        {open.length > shown.length && <button type="button" className={LINK} onClick={() => onSheet("steps")}>View all →</button>}</div>
      {shown.length ? (
        <ul className="mt-3 divide-y divide-slate-100 dark:divide-slate-800">{shown.map((a) => {
          const hard = blocking.has(a.code) || /required evidence is missing/i.test(a.priority_reason || "");
          return (
            <li key={a.id} className="flex gap-3 py-3 first:pt-0 last:pb-0">
              <span className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-[13px] font-bold text-white ${hard ? "bg-rose-500" : "bg-amber-500"}`} aria-hidden="true">{hard ? "×" : "!"}</span>
              <span className="min-w-0"><span className="block text-[14px] font-semibold leading-snug text-slate-900 dark:text-slate-100">{tidy(a.why || a.title)}</span>
                <span className="block text-[13px] leading-snug text-slate-500">{tidy(a.title)}</span></span>
            </li>
          );
        })}</ul>
      ) : <p className="mt-2 text-[13px] text-slate-500">{subject.summary?.classification ? "Nothing open. The last check found nothing holding the launch back." : "Ask me if you're ready to launch and I'll check."}</p>}
    </div>
  );
}

/** The case's report, to download from Documents (funding-02's "Download results"). */
function DownloadSide({ onTab }) {
  return (
    <div className={`${BOX} p-5`} data-side="download">
      <p className="text-[17px] font-bold text-slate-900 dark:text-slate-50">Download results</p>
      <div className="mt-3 flex items-center gap-3">
        <span className="text-slate-600"><Glyph name="doc" className="h-8 w-8" /></span>
        <span className="min-w-0 flex-1"><span className="block text-[14px] font-semibold text-slate-900 dark:text-slate-100">Funding Readiness Report</span>
          <span className="text-[12.5px] text-slate-500">A summary of your check, findings and next steps.</span></span>
        <button type="button" onClick={() => onTab("documents")} className="shrink-0 rounded-lg border border-brand-600 px-3 py-2 text-[13px] font-semibold text-brand-700 hover:bg-brand-50">Open documents</button>
      </div>
    </div>
  );
}

/** While the research runs (the mockups' "Assessment context"): what is being assessed, for whom, where it stands. */
function ContextSide({ subject, ctx, score }) {
  const n = score === null || score === undefined ? null : pct(score);
  const Row = ({ icon, k, children }) => (
    <li className="flex items-center gap-3 py-2.5 text-[13.5px]"><span className="text-slate-500"><Glyph name={icon} className="h-[18px] w-[18px]" /></span>
      <span className="w-28 shrink-0 text-slate-500">{k}</span><span className="min-w-0 flex-1 text-slate-900 dark:text-slate-100">{children}</span></li>
  );
  return (
    <div className={`${BOX} p-5`} data-side="context">
      <p className="text-[17px] font-bold text-slate-900 dark:text-slate-50">Assessment context</p>
      <ul className="mt-2 divide-y divide-slate-100 dark:divide-slate-800">
        <Row icon="target" k="Goal">{subject.title}</Row>
        <Row icon="doc" k="Active business">{ctx?.business?.name || "Your business"}</Row>
        <Row icon="bars" k="Current score">{n === null ? "Not checked yet" : (
          <span className="flex items-center gap-3"><span className="font-semibold">{n}/100</span><span className="h-2 flex-1 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800"><span className={`block h-full ${BAR[tone(n)]}`} style={{ width: `${n}%` }} /></span></span>)}</Row>
      </ul>
    </div>
  );
}
const DOT = { invoice_paid: "bg-emerald-500", customer_added: "bg-blue-500", research: "bg-violet-500", quote_sent: "bg-slate-400", invoice_sent: "bg-slate-400" };
const ACT = { invoice_paid: ["invoice", "bg-emerald-50 text-emerald-600"], customer_added: ["users", "bg-blue-50 text-blue-600"], research: ["sparkles", "bg-violet-50 text-violet-600"],
  quote_sent: ["doc", "bg-slate-100 text-slate-600"], invoice_sent: ["mail", "bg-slate-100 text-slate-600"] };
function ActivitySide({ ctx, onSheet }) {
  const items = ctx?.activity || [];
  return (
    <div className={`${BOX} p-5`} data-side="activity">
      <div className="flex items-center justify-between"><p className="text-[17px] font-bold text-slate-900 dark:text-slate-50">Recent activity</p>
        {items.length > 0 && <button type="button" className={LINK} onClick={() => onSheet("activity")}>View all →</button>}</div>
      {items.length ? (
        <ul className="mt-3 space-y-3">{items.map((a, i) => (
          <li key={`${a.kind}${a.at}${i}`} className="flex items-start gap-3">
            <span className={`mt-3 h-2.5 w-2.5 shrink-0 rounded-full ${DOT[a.kind] || "bg-slate-400"}`} aria-hidden="true" />
            <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full ${(ACT[a.kind] || ACT.quote_sent)[1]}`}><Glyph name={(ACT[a.kind] || ACT.quote_sent)[0]} className="h-[18px] w-[18px]" /></span>
            <span className="min-w-0 flex-1"><span className="block text-[13.5px] font-semibold text-slate-800 dark:text-slate-100">{a.title}</span>{a.detail && <span className="block truncate text-[12.5px] text-slate-500">{a.detail}</span>}</span>
            <span className="shrink-0 text-[12px] text-slate-500">{ago(a.at)}</span>
          </li>
        ))}</ul>
      ) : <p className="mt-2 text-[13px] text-slate-500">Nothing yet. Invoices, customers and research show here as they happen.</p>}
    </div>
  );
}

function QuickSide({ onTab }) {
  const navigate = useNavigate();
  const Btn = ({ children, onClick, icon }) => <button type="button" onClick={onClick} className="flex flex-1 items-center justify-center gap-2 whitespace-nowrap rounded-xl border border-slate-200 px-2.5 py-2.5 text-[13px] font-medium text-slate-800 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"><Glyph name={icon} className="h-[18px] w-[18px]" />{children}</button>;
  return (
    <div className={`${BOX} p-5`} data-side="quick">
      <p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">Quick actions</p>
      <div className="mt-3 flex gap-2"><Btn icon="upload" onClick={() => onTab("evidence-add")}>Upload documents</Btn><Btn icon="plug" onClick={() => navigate("/integrations")}>Connect data</Btn></div>
    </div>
  );
}

// What another module was asked here before each page kept its own topic (the owner, 27 Oct: "remove the wrong-thread
// messages: the launch question in the funding chat and the launch score 0/100 reply in the idea chat"): such a question
// and the reply to it are left out of this page's conversation.
const TOPIC = { funding: /\b(fund(ing|ed)?|loan|grant|investor|invest(ment)?|raise|financ(e|ing))\b/i, launch: /\b(launch(ing|ed)?)\b/i, idea: /\b(idea|validat(e|ion))\b/i };
export function ownTopic(messages, feature) {
  const others = Object.keys(TOPIC).filter((k) => k !== feature);
  const foreign = (t) => others.some((k) => TOPIC[k].test(t)) && !TOPIC[feature]?.test(t);
  const out = [];
  let skipping = false;
  for (const m of messages || []) {
    const t = String(m?.content || "");
    if (m?.role === "user") { skipping = foreign(t); if (!skipping) out.push(m); continue; }
    if (skipping) continue;      // the reply to a question that belonged elsewhere
    // A launch score said in another module's chat: that sentence taken out, the rest of the reply kept
    const LAUNCH_SCORE = /\s*Your launch score is now \d+\/100[^.]*\./gi;
    out.push(feature !== "launch" && LAUNCH_SCORE.test(t) ? { ...m, content: t.replace(LAUNCH_SCORE, "").trim() } : m);
  }
  return out;
}

// ── The side column, the same on every tab (the owner's QA, 27 Oct: the Checklist and Documents tabs lost it) ──────────

/** The cards beside the case, and the sheets their "View …" links open. */
export function SideCards({ businessId, feature, subject, score, ctx, words = WORDS[feature] || WORDS.funding, onTab, send, lastChange = null, working = false, onIdeaForm = null }) {
  const [sheet, setSheet] = useState(null);      // a card's "View …", opened beside the page: profile, activity, breakdown or steps
  const closeSheet = useCallback(() => setSheet(null), []);
  return (
    <>
        {feature === "launch" ? <><LaunchSnapshotSide subject={subject} score={score} onSheet={setSheet} currency={ctx?.revenue?.currency} /><LaunchWhyNotSide subject={subject} onSheet={setSheet} /></> : <WorkspaceCard ctx={ctx} onSheet={setSheet} />}
        {feature === "idea" && <><SnapshotSide idea={ctx?.idea} /><IdeaContextSide idea={ctx?.idea} onTab={onTab} /></>}
        {/* Funding, as funding-01 to 08: the score always, its before and after once a check moved it, then the report */}
        {feature === "funding" && <>{working && <ContextSide subject={subject} ctx={ctx} score={score} />}<ScoreSide subject={subject} score={score} words={words} onTab={onTab} before={lastChange?.before ?? null} />
          {score !== null && score !== undefined && <DownloadSide onTab={onTab} />}</>}
        {feature !== "launch" && <ActivitySide ctx={ctx} onSheet={setSheet} />}
        {feature === "launch" ? (
          <div className={`${BOX} p-5`} data-side="quick">
            <p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">Quick actions</p>
            <div className="mt-3 flex gap-2">
              <button type="button" onClick={() => send("Help me publish this service on the Marketplace")} className="flex-1 rounded-xl border border-slate-200 px-3 py-2.5 text-[13px] font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200">Publish to marketplace</button>
              <button type="button" onClick={() => send("Create a test plan for this launch")} className="flex-1 rounded-xl border border-slate-200 px-3 py-2.5 text-[13px] font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200">Create test plan</button>
            </div>
          </div>
        ) : feature === "idea" ? (
          <div className={`${BOX} p-5`} data-side="quick">
            <p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">Quick actions</p>
            <div className="mt-3 flex gap-2">
              <button type="button" onClick={() => (onIdeaForm ? onIdeaForm() : onTab("assessment"))} className="flex-1 rounded-xl border border-slate-200 px-3 py-2.5 text-[13px] font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200">Add idea details</button>
              <button type="button" onClick={() => send("Research it for me")} className="flex-1 rounded-xl border border-slate-200 px-3 py-2.5 text-[13px] font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200">Run market research</button>
            </div>
          </div>
        ) : onTab ? <QuickSide onTab={onTab} /> : null}
      {sheet === "profile" && <ProfileSheet business={ctx?.business} businessId={businessId} onClose={closeSheet} />}
      {sheet === "activity" && <ActivitySheet businessId={businessId} first={ctx?.activity || []} onClose={closeSheet} />}
      {sheet === "breakdown" && <BreakdownSheet subject={subject} score={score} onClose={closeSheet} />}
      {sheet === "steps" && <StepsSheet subject={subject} title="Why not fully launch yet?" onClose={closeSheet} />}
    </>
  );
}

/** The side column on a tab without the conversation: the same cards, read on their own. */
export function CaseSide({ businessId, feature, subject, score, onTab, onSend }) {
  const [ctx, setCtx] = useState(null);
  useEffect(() => {
    let live = true;
    apiRequest(`/businesses/${businessId}/agent/assistant-context?kind=${feature}&case_id=${subject.id}`, "GET").then((c) => live && setCtx(c || {}), () => live && setCtx({}));
    return () => { live = false; };
  }, [businessId, feature, subject.id]);
  return (
    <aside className="hidden min-h-0 min-w-0 space-y-4 xl:block" aria-label="Your business" data-case-side>
      {ctx ? <SideCards businessId={businessId} feature={feature} subject={subject} score={score} ctx={ctx} onTab={onTab} send={onSend} />
        : [160, 120, 140].map((h, i) => <div key={i} className={`${BOX} animate-pulse`} style={{ height: h }} />)}
    </aside>
  );
}

// ── The tab ──────────────────────────────────────────────────────────────────

export default function CaseAssistant({ businessId, feature, subject, steps = [], score, checking = false, saveState = null, onTab, onChanged, onField = null, onResearch = null, researching = false, autoRun = false, onAutoRun = null,
  initialCtx = null, initialMessages = null, loading = false }) {
  const words = WORDS[feature] || WORDS.funding;
  const chatId = feature === "idea" ? "idea-check" : `case-${subject.id}`;
  // Handed in when the page already read them (the idea page reads both at once), so neither is asked for twice
  const [ctx, setCtx] = useState(initialCtx);
  const [messages, setMessages] = useState(() => (initialMessages ? ownTopic(initialMessages, feature) : null));
  const messagesRef = useRef(messages);
  messagesRef.current = messages;
  const asking = useRef("");      // the message being answered, shown at once whatever else is still loading
  const [queued, setQueued] = useState([]);      // typed while a reply is coming, sent once it has come
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const end = useRef(null);
  const fresh = useRef(new Set());      // cards added in this visit animate; reopened ones are shown as they ended
  const [params, setParams] = useSearchParams();
  const reviewing = params.get("review") === "1";
  const setReviewing = (on) => { const p = new URLSearchParams(params); if (on) p.set("review", "1"); else p.delete("review"); setParams(p, { replace: true }); };
  const drafts = useMemo(() => waitingDrafts(subject), [subject]);
  const [edits, setEdits] = useState({});
  const [decided, setDecided] = useState([]);      // [{ kind, d, before }]: folded in the review, each with Undo
  // Every draft decided: the review closes by itself a moment later (time for an Undo), never "0 drafts waiting" left open
  const leftOpen = drafts.filter((d) => !decided.some((x) => x.d.path === d.path)).length;
  useEffect(() => {
    if (!reviewing || leftOpen > 0 || !decided.length) return undefined;
    const t = setTimeout(() => {
      if (feature !== "idea" && decided.some((x) => x.kind === "approved") && !adopted.current) {
        adopted.current = { before: score === null || score === undefined ? null : Math.round(score), saw: false, saving: true };
        setRechecking(true);
        setAdoptTick((x) => x + 1);
      }
      setReviewing(false); setDecided([]);
    }, 4000);
    return () => clearTimeout(t);
  }, [reviewing, leftOpen, decided.length]);      // eslint-disable-line react-hooks/exhaustive-deps
  // The "drafts waiting" bar, put away for these drafts only: a new or changed draft brings it back
  const draftsKey = drafts.map((d) => d.path).sort().join("|");
  const hideKey = `ea_drafts_hidden:${subject.id}`;
  const [hiddenFor, setHiddenFor] = useState(() => { try { return localStorage.getItem(hideKey); } catch { return null; } });
  const hideDrafts = () => { setHiddenFor(draftsKey); try { localStorage.setItem(hideKey, draftsKey); } catch { /* hidden for this visit */ } };
  const firstField = useRef(null);
  const input = useRef(null);
  const ctxRead = useRef(initialCtx ? Date.now() : 0);      // when the latest context was asked for
  const adopted = useRef(null);      // { before, saw }: the drafts were approved, waiting for the check to finish
  const [rechecking, setRechecking] = useState(false);      // the spinner under "running your check again…"
  const confirming = useRef(null);      // a task whose price was just said, waiting for Start or Not now
  // Another task's question asked here ("What should this invoice include?"): the next message answers it, never starts the
  // task again (the owner, 31 Oct: the invoice asked the same question after every answer)
  const asked = useRef(null);
  const [adoptTick, setAdoptTick] = useState(0);      // starts the wait (and its fallback) the moment drafts are approved
  const [ownResearch, setOwnResearch] = useState(false);
  const [details, setDetails] = useState(false);      // the side column as a sheet, below 1280px
  // The conversation full screen, one press, Esc or the backdrop to come back (the owner, 31 Oct: "there should be a
  // maximizing button for the chat")
  const [wide, setWide] = useState(false);
  useEffect(() => {
    if (!wide) return undefined;
    const onKey = (e) => { if (e.key === "Escape") setWide(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [wide]);
  // What its buttons do, said here in this conversation (the owner, 27 Oct: "you're not supposed to give me a CTA to leave the chat")
  const act = useMemo(() => chatActions(businessId), [businessId]);
  const [editing, setEditing] = useState(null);
  const fileRef = useRef(null);
  useFollowRuns(messages, (fn) => setMessages((prev) => { const next = fn(prev || []); saveChat(businessId, chatId, next).catch(() => {}); return next; }));
  const push = (...said) => setMessages((prev) => { const next = [...(prev || []), ...said]; saveChat(businessId, chatId, next).catch(() => {}); return next; });
  // What is left, said in the chat with its steps and buttons (the owner, 30 Oct: "for next action or clear the pendings"):
  // the drafts still waiting first, then the plan's own next steps
  const showNext = () => {
    const left = feature === "launch" ? launchLeft(subject, ctx) : null;
    const waitingNow = waitingDrafts(subject).length;
    const first = waitingNow ? `First, review the ${waitingNow} draft${waitingNow === 1 ? "" : "s"} still waiting: approving them clears them from your list and raises your score.` : "";
    push({ role: "assistant", at: new Date().toISOString(), cards: [{ type: "steps", case_id: subject.id }],
      prompts: [...(waitingNow ? [] : left?.prompts || [])],
      content: [first || "Here's what's left on your plan, most important first.", waitingNow ? "" : left?.text || ""].filter(Boolean).join(" ") });
    if (waitingNow) setReviewing(true);
  };
  // The drafts when there are any, else the findings in the chat, never another tab (the owner, 28 Oct), and never nothing (1 Nov:
  // "clicked on review findings and nothing")
  // A funding or launch Do all puts what it finds into drafts: once they're decided, its leftover questions are never shown as blank
  // findings (the owner, 1 Nov: "why empty, you answered and approved these before"); the idea's research and a search for funding
  // options are reviewed in that list
  const usedFindings = (out) => {
    const at = out?.assessment?.score ?? null;
    onChanged?.();
    loadCtx();
    push({ role: "assistant", at: new Date().toISOString(), content: `I've used what you accepted.${typeof at === "number" ? ` You're at ${Math.round(at)}/100.` : ""} Next step: answer what's left below, or pick one of the recommended actions.`,
      cards: feature === "idea" ? [{ type: "next", case_id: subject.id }] : [{ type: "pending", case_id: subject.id }, { type: "next", case_id: subject.id }] });
  };
  const openReview = () => {
    if (waitingDrafts(subject).length) { setReviewing(true); return; }
    const lastRun = [...(messages || [])].reverse().flatMap((m) => m.cards || []).find((c) => c.type === "progress");
    if (ctx?.research?.findings && (feature === "idea" || lastRun?.options)) {
      push({ role: "assistant", at: new Date().toISOString(), content: "Here's what the research found. Accept, edit or reject each finding.", cards: [{ type: "findings" }] });
      return;
    }
    push({ role: "assistant", at: new Date().toISOString(), content: "There's nothing waiting for your review: you've dealt with all the drafts. Next step: answer what's left below, or let me draft it.",
      cards: [{ type: "pending", case_id: subject.id }, { type: "next", case_id: subject.id }] });
  };
  const mine = (content) => ({ role: "user", content, at: new Date().toISOString() });
  const startEdit = (item) => {
    const it = { ...item, draft_id: item.draft_id || (() => { try { return new URLSearchParams(String(item.to || "").split("?")[1] || "").get("review"); } catch { return null; } })() };
    setEditing(it);
    push({ role: "assistant", at: new Date().toISOString(), content: `What would you like to change in ${it.title}? Tell me and I'll show you the updated draft before anything is sent.` });
  };
  const reviewItem = async (item) => {
    const it = { ...item, draft_id: item.draft_id || (() => { try { return new URLSearchParams(String(item.to || "").split("?")[1] || "").get("review"); } catch { return null; } })() };
    push(mine(`Show me ${it.title}`));
    try { push({ role: "assistant", at: new Date().toISOString(), content: "Here it is.", cards: [{ type: "preview", item: it, preview: await act.preview(it) }] }); }
    catch (e) { push({ role: "assistant", at: new Date().toISOString(), content: agentErrorMessage(e, "I couldn't open it just now.") }); }
  };
  const runScenario = async (kind, label) => { push(mine(label)); setBusy(true); try { push(await act.scenario(kind, { onWaiting: () => push(SLOW()) })); } finally { setBusy(false); } };
  const attachFile = async (file) => { if (!file) return; push(mine(`Attached ${file.name}`)); setBusy(true); try { push(await act.attach(file)); } finally { setBusy(false); loadCtx(); } };

  const loadCtx = useCallback(() => { const asked = Date.now(); return apiRequest(`/businesses/${businessId}/agent/assistant-context?kind=${feature}&case_id=${subject.id}`, "GET").then((c) => { ctxRead.current = asked; setCtx(c); }, () => setCtx((c) => c || {})); }, [businessId, feature, subject.id]);
  const given = useRef({ ctx: Boolean(initialCtx), chat: Boolean(initialMessages) });
  useEffect(() => { if (loading) return; if (given.current.ctx) { given.current.ctx = false; return; } loadCtx(); }, [loadCtx, loading]);
  useEffect(() => {
    if (loading) return undefined;
    if (given.current.chat) {
      given.current.chat = false;
      const kept = initialMessages ? ownTopic(initialMessages, feature) : [];
      if (initialMessages && (kept.length !== initialMessages.length || kept.some((m, i) => m !== initialMessages[i]))) saveChat(businessId, chatId, ownTopic(initialMessages, feature)).catch(() => {});
      return undefined;
    }
    let live = true;
    getChat(businessId, chatId).then((c) => {
      if (!live) return;
      const all = c?.messages || [];
      const kept = ownTopic(all, feature);
      setMessages(kept);
      if (!getConversation(businessId).length) continueConversation(businessId, kept);
      if (kept.length !== all.length || kept.some((m, i) => m !== all[i])) saveChat(businessId, chatId, kept).catch(() => {});      // put right once, for good
    }, () => live && setMessages([]));
    return () => { live = false; };
  }, [businessId, chatId]);
  // "Do all for me" working: checked again every few seconds until it ends, then the case is read again
  const waiting = Boolean(ctx?.working) || (messages || []).some((m) => (m.cards || []).some((c) => c.type === "progress")) && ctx?.research?.state !== "review" && ctx?.research?.state !== "adopted" && !ctx?.failed;
  // The score moved with no reply (saved on a card, on Inputs, a check run again): said here, so the chat and the side card always
  // agree, and the side card's "previous" is the score the chat last gave (the owner, 1 Nov: "the scores are not matching")
  useEffect(() => {
    if (!messages?.length || feature === "idea" || typeof score !== "number" || checking || rechecking || adopted.current || busy) return;
    if (["pending", "saving"].includes(saveState?.state)) return;
    const said = [...messages].reverse().flatMap((m) => m.cards || []).find((c) => c.type === "score_change");
    if (!said || !Number.isFinite(Number(said.after))) return;
    const before = Math.round(Number(said.after));
    const after = Math.round(score);
    if (before === after) return;
    keep([...messages, { role: "assistant", at: new Date().toISOString(), cards: [{ type: "score_change", case_id: subject.id, before, after }],
      content: `Your score is now ${after}/100, ${after > before ? "up" : "down"} from ${before}.${(steps || []).length ? " Next step: carry on with what's left, or ask me what's next." : ""}` }]);
  }, [score, checking, rechecking, busy, saveState?.state, messages?.length]);      // eslint-disable-line react-hooks/exhaustive-deps
  // Do all for me finished: said here once, with its next step, never only the card changing above (the owner, 1 Nov: "update
  // and respond after processing"); the progress message is marked so a reload never says it twice
  useEffect(() => {
    if (!messages?.length || !ctx || ctx.working || feature === "idea") return;
    const at = messages.map((m, i) => ((m.cards || []).some((c) => c.type === "progress") ? i : -1)).reduce((x, y) => Math.max(x, y), -1);
    const started = at >= 0 ? messages[at] : null;
    if (started && ctxRead.current <= (Date.parse(started.at || "") || 0)) return;      // the owner, 1 Nov: "why are you saying done when you're still processing"
    // Never said twice, even if the mark on the progress message was lost; a run already dealt with isn't announced as "nothing found"
    // (the owner, 1 Nov: "Nothing new was found... nothing was charged", twice, after a paid run)
    const untrue = (m) => m.role === "assistant" && /^Done\. Nothing new was found for your (?:funding case|launch plan)/.test(m.content || "");
    if (messages.some(untrue)) {
      keep([...messages.filter((m) => !untrue(m)), { role: "assistant", at: new Date().toISOString(), content: "Here's what's left on your case. Answer what you can here, or let me draft the rest for you to approve.", cards: [{ type: "pending", case_id: subject.id }, { type: "next", case_id: subject.id }] }]);
      return;
    }
    if (!started || started.announced || messages.slice(at + 1).some((m) => m.role === "assistant" && /^Done\./.test(m.content || "")) || Date.now() - (Date.parse(started.at || "") || 0) > 3 * 3600000) return;
    const n = drafts.length;
    const found = ctx.research?.findings || 0;
    const noun = feature === "launch" ? "launch plan" : "funding case";
    let said = null;
    // A search for funding options ends with the options it found, never with drafts that were already waiting (the owner, 11 Nov)
    const searched = (started.cards || []).some((c) => c.type === "progress" && c.options);
    const options = ctx.funding_options || [];
    if (ctx.failed) said = { content: `${String(ctx.failed).replace(/\.?$/, ".")} Next step: press Retry on the card above when you're ready.` };
    else if (searched) said = options.length
      ? { content: `Done. I found ${options.length} funding option${options.length === 1 ? "" : "s"} that fit${options.length === 1 ? "s" : ""} your case, each with its source. Next step: open the one that fits best and check its terms.`,
        cards: [{ type: "options", case_id: subject.id, options }] }
      : { content: "Done. I couldn't find a programme, lender or investor with a source I could check this time. Next step: try again later, or change the amount or kind of funding on your case." };
    else if (n) said = { content: `Done. I've drafted ${n} thing${n === 1 ? "" : "s"} for your ${noun} from your records and research, and they're open below. Next step: check them and press Approve all; your score goes up when you do.` };
    else if (ctx.research?.state === "review" && found && (started.cards || []).some((c) => c.options)) said = { content: `Done. I found ${found} thing${found === 1 ? "" : "s"} for your ${noun}. Next step: review ${found === 1 ? "it" : "them"} and accept what's right.`,
      links: [{ label: "Review findings", to: `/${feature === "launch" ? "launch" : "funding"}/${subject.id}?review=1` }] };
    else if (ctx.research?.state === "review") said = { content: `Done. There's nothing new to approve on your ${noun}. Next step: answer what's left below, or let me draft it.`, cards: [{ type: "pending", case_id: subject.id }] };
    if (!said) return;
    const next = messages.map((m, i) => (i === at ? { ...m, announced: true } : m));
    keep([...next, { role: "assistant", at: new Date().toISOString(), ...said }]);
    if (n && !searched) setReviewing(true);
  }, [ctx, drafts.length, messages?.length]);      // eslint-disable-line react-hooks/exhaustive-deps
  // A validation started here whose reply never arrived (the page was left while it ran): followed now, its result posted (31 Oct)
  const resumed = useRef(false);
  useEffect(() => {
    if (resumed.current || feature !== "idea" || !messages?.length) return;
    resumed.current = true;
    const last = messages[messages.length - 1];
    if (last?.role === "user" && /^\s*(?:yes[, ]+)?start the idea validation/i.test(last.content || "")) {
      keep([...messages, { role: "assistant", at: new Date().toISOString(), content: "Your idea validation is running. I'll put its result here as soon as it's ready.",
        wait: { kind: "idea_validation", history_id: "latest", since: last.at || new Date(Date.now() - 600000).toISOString() } }]);
    }
  }, [messages]);      // eslint-disable-line react-hooks/exhaustive-deps
  // An idea validation still running: checked here until it ends, its result then said in this chat with its buttons (the
  // owner, 30 Oct: "already showing CTA for form when it's still running")
  const pending = (messages || []).findIndex((m) => m.wait && !m.wait.done);
  useEffect(() => {
    if (pending < 0) return undefined;
    const w = messages[pending].wait;
    let live = true;
    let t;
    const settle = (said) => {
      const list = [...(messagesRef.current || [])];
      const i = list.findIndex((m) => m.wait && m.wait.history_id === w.history_id && !m.wait.done);
      if (i < 0) return;
      list[i] = { ...list[i], wait: { ...w, done: true } };
      keep([...list, { role: "assistant", at: new Date().toISOString(), content: said.message, links: said.links || [] }]);
      onChanged?.();
    };
    const tick = async () => {
      const r = await apiRequest(`/businesses/${businessId}/agent/idea-validation/${encodeURIComponent(w.history_id)}?since=${encodeURIComponent(w.since || "")}`, "GET").catch(() => null);
      if (!live) return;
      if (r?.state === "done" || r?.state === "failed") { settle(r); return; }
      if (Date.now() - new Date(w.since || Date.now()).getTime() > 15 * 60 * 1000) {
        settle({ message: "Your idea validation is taking much longer than usual. Its result will be in Validation history when it's done.", links: [{ label: "Open Validation history", to: "/validation" }] });
        return;
      }
      t = setTimeout(tick, 15000);
    };
    t = setTimeout(tick, 5000);
    return () => { live = false; clearTimeout(t); };
  }, [pending, businessId]);      // eslint-disable-line react-hooks/exhaustive-deps
  // One check at a time, the next only once the last has answered, and the page read again only when the research moved on
  // (the owner, 30 Oct: "taking forever": a check every 6 s, each with the whole plan read again, piled up on a slow database)
  useEffect(() => {
    if (!waiting) return undefined;
    let live = true;
    let t;
    const stage = (c) => JSON.stringify([Boolean(c?.working), c?.research?.state, c?.research?.run_id, c?.failed]);
    let last = stage(ctx);
    let misses = 0;
    const tick = async () => {
      const c = await apiRequest(`/businesses/${businessId}/agent/assistant-context?kind=${feature}&case_id=${subject.id}`, "GET").catch(() => null);
      if (!live) return;
      if (c) {
        misses = 0;
        setCtx(c);
        if (stage(c) !== last) { last = stage(c); onChanged?.(); }
      } else if (++misses >= 5) {
        // Never a spinner for ever on a status it can't read (the owner, 1 Nov: "it's just spinning"): said, with Retry
        setCtx((x) => ({ ...(x || {}), working: false, failed: "I lost touch with that run, so it may not have finished. Nothing is charged unless it finds something. Press Retry to run it again." }));
        return;
      }
      t = setTimeout(tick, 8000);
    };
    t = setTimeout(tick, 8000);
    return () => { live = false; clearTimeout(t); };
  }, [waiting, businessId, feature, subject.id]);      // eslint-disable-line react-hooks/exhaustive-deps
  // The newest message in view inside the conversation, never the whole page scrolled
  // Once the conversation is drawn too (it waits for the business), and again as its cards finish drawing (the owner, 28 Oct:
  // "why didn't it scroll to the latest chat, on coming here from the landing page")
  const drawn = !loading && messages !== null && ctx !== null;
  useEffect(() => {
    if (!drawn) return undefined;
    // The review, from its top (its first draft); otherwise the newest message
    const down = () => (reviewing && document.querySelector("[data-review-screen]")
      ? document.querySelector("[data-review-screen]").scrollIntoView?.({ block: "start" }) : end.current?.scrollIntoView?.({ block: "nearest" }));
    down();
    const later = [setTimeout(down, 250), setTimeout(down, 900)];
    return () => later.forEach(clearTimeout);
  }, [messages?.length, busy, drawn, reviewing]);      // the review opened: in view at once (the owner, 29 Oct)
  const handed = useRef(false);
  const startFresh = useRef(false);      // the next message begins a new conversation (a handed-over request)
  useEffect(() => {
    const said = params.get("message");      // its own handover, so the side panel never answers it too
    if (!said || messages === null || handed.current) return;
    handed.current = true;
    const p = new URLSearchParams(params);
    p.delete("message");
    setParams(p, { replace: true });
    // A new request handed over (from the landing page) starts a new conversation here; the one before is kept, never shown
    // under it (the owner, 29 Oct: "I just came from the landing page and landed on previous chats")
    if ((messages || []).length) {
      saveChat(businessId, `${chatId}-${Date.now().toString(36)}`, messages).catch(() => {});
      startFresh.current = true;
    }
    send(said);
  }, [messages]);      // eslint-disable-line react-hooks/exhaustive-deps
  // After Approve all: the check runs again by itself once the case is saved; its result is said in the conversation
  useEffect(() => {
    const a = adopted.current;
    if (!a) return undefined;
    if (checking) { a.saw = true; return undefined; }
    if (["pending", "saving"].includes(saveState?.state)) a.saving = true;      // this approval's own save, never an older error
    if (a.signing) return undefined;      // the sign-off is on its way: one score message, after it
    if (a.saving && !a.signed && !a.signing && saveState?.state === "saved" && feature !== "idea") {
      a.signing = true;
      apiRequest(`/businesses/${businessId}/cases/${subject.id}/sign-off`, "POST", { kind: feature === "launch" ? "launch" : "funding" }, { timeoutMs: 60000 })
        .then((detail) => onChanged?.(detail?.id ? detail : undefined), () => onChanged?.())
        .finally(() => { a.signing = false; a.signed = true; a.saw = true; loadCtx(); setAdoptTick((x) => x + 1); });
      return undefined;
    }
    const failed = a.saving && ["error", "conflict"].includes(saveState?.state);
    if (failed) {
      // The save didn't go through: said plainly with what to do, never "running the check" for ever (the owner, 30 Oct:
      // "no progress spinner, I'm supposed to fold my hands and be in the dark?")
      adopted.current = null;
      setRechecking(false);
      keep([...(messages || []), { role: "assistant", at: new Date().toISOString(), links: [{ label: "Open Inputs", to: `/${feature === "launch" ? "launch" : "funding"}/${subject.id}?tab=answers` }],
        content: `I couldn't save those to your ${feature === "launch" ? "plan" : "case"}:${String(saveState?.message || "something went wrong").replace(/\.$/, "")}. Next step: open Inputs, fix the answers marked there, and they save by themselves.` }]);
      return undefined;
    }
    const finish = () => {
      if (adopted.current !== a) return;
      adopted.current = null;
      setRechecking(false);
      const after = score === null || score === undefined ? null : Math.round(score);
      const cards = [...(after !== null && a.before !== null && after !== a.before ? [{ type: "score_change", case_id: subject.id, before: a.before, after }] : []),
        { type: "next", case_id: subject.id }];      // approvals waiting only when asked for (the owner, 29 Oct)
      cards.forEach((c, i) => fresh.current.add(`${(messages || []).length}:${i}`));
      const left = feature === "launch" ? launchLeft(subject, ctx) : null;      // what's left, by who does it, and the next question
      // Funding not researched yet: offered, with its price (the owner, 1 Nov: "Should I help you to become more funding ready?")
      const offer = feature === "funding" && !["review", "adopted"].includes(ctx?.research?.state) && !ctx?.working && after !== null;
      if (feature === "funding" && !offer && (steps || []).length) cards.unshift({ type: "pending", case_id: subject.id });
      keep([...(messages || []), { role: "assistant", at: new Date().toISOString(), cards: left ? [...cards.filter((c) => c.type !== "next"), { type: "steps", case_id: subject.id }, ...(left.prompts?.length ? [] : [{ type: "next", case_id: subject.id }])] : cards,
        ...(left?.prompts?.length ? { prompts: left.prompts } : offer && ctx?.can_do_all !== false ? { prompts: [{ label: "Do all for me", prompt: "Yes, do it all for me" }] } : {}),
        ...(offer && ctx?.can_do_all === false ? { links: [{ label: "See Decision Engine", to: "/pricing" }] } : {}),
        content: (after === null ? "I've saved everything to your case. Run the check when you're ready to see your score." : `I've run your ${words.area} check again. You're at ${after}/100.`)
          + (left?.text ? ` ${left.text}` : "")
          + (offer ? ` Should I help you become more funding ready? I'll research what's missing and draft it for you to approve.${ctx?.can_do_all === false ? " That's part of the Decision Engine plan. You can also keep filling it in yourself: ask me what's left." : ctx?.do_all_price ? ` It costs ${ctx.do_all_price} credits.` : ""}` : "") }]);
    };
    if (a.saw) { finish(); return undefined; }
    const t = setTimeout(finish, 30000);      // never waiting for ever: said once the save is done
    return () => clearTimeout(t);
  }, [checking, score, saveState?.state, adoptTick]);      // eslint-disable-line react-hooks/exhaustive-deps
  // One draft approved or rejected on its own: saved like Approve all, only that field, so the score moves for it alone
  const allDrafts = () => subject.data?.agent_drafts || {};
  // The owner's approval is the sign-off: the date counts as final, and the milestones approved are what the money and winning
  // customers are linked to, so the score moves on approval (the owner, 1 Nov: "my score should be coming up well after the do all")
  const afterApproved = (path, value) => {
    if (path === "receipt_date") onField("timing_confirmed", true);
    const first = path === "milestones" && Array.isArray(value) ? value.find((m) => m?.id)?.id : null;
    if (first && !subject.data?.purpose_milestone_id) onField("purpose_milestone_id", first);
    if (first && !getPath(subject.data || {}, "market.acquisition_milestone_id")) onField("market.acquisition_milestone_id", first);
  };
  const decideOne = (d, kind) => {
    if (!onField) return;
    const before = getPath(subject.data || {}, d.path);
    if (kind === "approved") {
      let v = d.path in edits ? edits[d.path] : d.draft.value;
      if (typeof d.draft.value === "number") v = Number(v) || d.draft.value;
      onField(d.path, v);
      afterApproved(d.path, v);
    } else onField("rejected_drafts", [...new Set([...(subject.data?.rejected_drafts || []), d.path])]);
    onField("agent_drafts", Object.fromEntries(Object.entries(allDrafts()).filter(([p]) => p !== d.path)));
    setDecided((x) => [...x.filter((y) => y.d.path !== d.path), { kind, d, before }]);
  };
  const undoOne = (path) => {
    const x = decided.find((y) => y.d.path === path);
    if (!x || !onField) return;
    if (x.kind === "approved") onField(path, x.before ?? null);
    else onField("rejected_drafts", (subject.data?.rejected_drafts || []).filter((p) => p !== path));
    onField("agent_drafts", { ...allDrafts(), [path]: x.d.draft });
    setDecided((all) => all.filter((y) => y.d.path !== path));
  };
  const approveAll = () => {
    const rest = drafts.filter((d) => !decided.some((x) => x.d.path === d.path));
    if (!onField || !rest.length) return;
    const n = rest.length;
    rest.forEach((d) => {
      let v = d.path in edits ? edits[d.path] : d.draft.value;
      if (typeof d.draft.value === "number") v = Number(v) || d.draft.value;
      onField(d.path, v);
      afterApproved(d.path, v);
    });
    const left = Object.fromEntries(Object.entries(subject.data?.agent_drafts || {}).filter(([p]) => !rest.some((d) => d.path === p) && !decided.some((x) => x.d.path === p)));
    onField("agent_drafts", left);
    adopted.current = { before: score === null || score === undefined ? null : Math.round(score), saw: false };
    setRechecking(true);
    setAdoptTick((x) => x + 1);
    keep([...(messages || []), { role: "user", content: "That looks right. Adopt it.", at: new Date().toISOString() },
      { role: "assistant", content: `I've added ${n} draft${n === 1 ? "" : "s"} to your ${feature === "launch" ? "plan" : "case"}. Running your ${words.area} check again…`, at: new Date().toISOString(),
        cards: [{ type: "rechecking", case_id: subject.id }] }]);
    setEdits({});
    setDecided([]);
    setReviewing(false);
  };
  // The idea's research, started from its card in the conversation (its price was on the button): the progress card until
  // it is back, then its findings to review
  // Every finding still waiting, accepted or rejected at once through the review the findings use one by one; questions stay
  // for the owner to answer
  const decideAll = async (decision) => {
    const runId = ctx?.research?.run_id;
    if (!runId) return;
    try {
      const run = await apiRequest(`/businesses/${businessId}/research/${runId}`, "GET");
      const items = ((run?.research || run)?.items || []).filter((x) => x && x.id && x.kind !== "question" && !x.decision);
      if (!items.length) { push({ role: "assistant", at: new Date().toISOString(), content: "There's nothing left to decide in this research." }); return; }
      await apiRequest(`/businesses/${businessId}/research/${runId}/review`, "POST", { decisions: Object.fromEntries(items.map((x) => [x.id, { decision }])) });
      push({ role: "assistant", at: new Date().toISOString(), content: decision === "accept"
        ? `Accepted ${items.length} finding${items.length === 1 ? "" : "s"}. Your idea's result is worked out again from them.`
        : `Rejected ${items.length} finding${items.length === 1 ? "" : "s"}. Nothing was changed.` });
    } catch (e) {
      push({ role: "assistant", at: new Date().toISOString(), content: agentErrorMessage(e, "That couldn't be done just now. Nothing was changed.") });
    } finally { loadCtx(); onChanged?.(); }
  };
  const startResearch = async (opts = {}) => {
    if (!onResearch || ownResearch) return;
    const at = new Date().toISOString();
    const base = messages || [];
    const asked = { role: "user", content: "Go ahead.", at };
    fresh.current.add(`${base.length + 1}:0`);
    keep([...base, asked,
      { role: "assistant", at, content: "Understood. I'll research comparable services, competitor pricing and market demand, then show you what I find for your approval.", cards: [{ type: "progress", case_id: subject.id }] }]);
    setOwnResearch(true);
    try {
      const r = await onResearch(opts);
      if (r?.repeat) {
        // The earlier research, shown again in place of the progress card: never "didn't finish" beside "this is the research
        // from 28 Oct" (the owner, 28 Oct)
        const day = typeof r.repeat === "string" ? new Date(r.repeat).toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : "earlier";
        keep([...base, asked, { role: "assistant", at: new Date().toISOString(), content: `This is the research from ${day}: nothing it depends on has changed since, so I didn't search again and nothing was charged.`,
          prompts: VALIDATE_NEXT, cards: [{ type: "findings", case_id: "idea" }, { type: "research_again", case_id: "idea" }] }]);
      } else if (!r?.problem && r?.completed) {
        // One line and where to go, here on this page (the owner, 30 Oct: never Agent tasks)
        keep([...base, asked, { role: "assistant", at: new Date().toISOString(), content: r.message || "Done. Your findings are in the Research tab for you to accept or reject.",
          // what it found, here in the chat, and the validation next: the way off the page comes with its result (31 Oct)
          prompts: VALIDATE_NEXT, cards: [{ type: "findings", case_id: "idea" }] }]);
      } else if (r?.problem) {
        keep([...base, asked, { role: "assistant", at: new Date().toISOString(), content: r.problem }]);
      }
    } catch (e) {
      const message = agentErrorMessage(e, "I couldn't finish that research just now, so nothing was charged. Your idea and chat are saved; try again when you're ready.");
      setProblem(message);
      keep([...base, asked, { role: "assistant", at: new Date().toISOString(), content: message }]);
    } finally {
      setOwnResearch(false); loadCtx(); onChanged?.();
      try { window.dispatchEvent(new CustomEvent("ea:credits:refresh")); } catch { /* read on the next page */ }
    }
  };
  // Run the idea validation, pressed on the Assessment tab: asked here once the chat is ready, its price said before it starts
  const autoRan = useRef(false);
  useEffect(() => {
    if (!autoRun || autoRan.current || loading || messages === null || ctx === null) return;
    autoRan.current = true;
    onAutoRun?.();
    send("Run the idea validation");
  }, [autoRun, loading, messages, ctx]);      // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (busy || !queued.length) return;
    const [next, ...rest] = queued;
    setQueued(rest);
    send(next);
  }, [busy, queued]);      // eslint-disable-line react-hooks/exhaustive-deps
  const removeAt = (i) => {
    const next = [...(messages || [])];
    next.splice(i, next[i + 1]?.role === "assistant" ? 2 : 1);
    keep(next);
  };
  const requestChanges = () => { setText("Please change "); setTimeout(() => input.current?.focus(), 30); };

  const keep = (next) => { setMessages(next); saveChat(businessId, chatId, next).catch(() => {}); };
  // A link to the case already open is no link (the owner, 27 Oct: "Open your funding case" inside the funding case)
  // Another tab of this case ("See the Launch Readiness form": its Checklist) is a tab switch, never hidden (the owner, 29 Oct:
  // "where's the launch readiness form that it's populating")
  const tabOf = (to) => { try { const t = new URLSearchParams(String(to || "").split("?")[1] || "").get("tab"); return t && t !== "assistant" ? t : null; } catch { return null; } };
  // A link to review the drafts is a step here, never hidden as "this page" (the owner, 30 Oct: no button after "Fill the rest")
  const opensReview = (to) => /[?&]review=1\b/.test(String(to || ""));
  const isHere = (to) => String(to || "").split("?")[0] === `/${feature === "launch" ? "launch" : "funding"}/${subject.id}` && !tabOf(to) && !opensReview(to);
  // Never a link to the case from inside it, saved replies included (the owner, 27 Oct: "remove 'Open your funding case' when already in the case")
  const stay = (links) => (links || []).filter((l) => !isHere(l.to) && !/^Open your (funding case|launch plan)$/i.test(l.label || ""));
  const send = async (said) => {
    const t = String(said || "").trim();
    if (!t) return;
    if (busy) {
      // Typed while I'm still answering: held and sent straight after, never dropped (the owner, 30 Oct)
      setQueued((q) => [...q, t]);
      setText("");
      return;
    }
    asking.current = t;
    // The conversation carries on: the review steps aside, never left in its way (the owner, 28 Oct: "why is the review
    // enrich card blocking my current chat"); the drafts still waiting keep their small bar
    if (reviewing) { setReviewing(false); setDecided([]); }
    if (/^\s*(?:what'?s|what is)\s+(?:left|pending|remaining)\b|^\s*(?:show|list)(?: me)?\s+(?:what'?s left|(?:the |my )?pendings?)\b|^\s*fill in what'?s left\b/i.test(t) && feature !== "idea") {
      setText("");
      push({ role: "user", content: t, at: new Date().toISOString() }, { role: "assistant", at: new Date().toISOString(), content: "Here's what's left. Answer what you can here, or let me draft the rest for you to approve.", cards: [{ type: "pending", case_id: subject.id }] });
      return;
    }
    if (editing) {
      const item = editing;
      setEditing(null);
      setText("");
      push(mine(t));
      setBusy(true);
      try { push(await act.revise(item, t)); } finally { setBusy(false); loadCtx(); }
      return;
    }
    if (/\b(?:find|explore|research|look for|show me)\b.{0,20}\b(?:new )?customer segments?\b/i.test(t)) {      // typed, as its button does
      setText("");
      push({ role: "user", content: t, at: new Date().toISOString() }, { role: "assistant", at: new Date().toISOString(), content: "I can research new customer segments for you.", cards: [{ type: "segments" }] });
      return;
    }
    const mine = { role: "user", content: t, at: new Date().toISOString() };
    const before = [...(startFresh.current ? [] : messages || []), mine];
    startFresh.current = false;
    keep(before);      // saved at once: a slow reply or a refresh never loses what was said (QA F4, 30 Oct)
    setText("");
    setBusy(true);
    setProblem("");
    try {
      // A price just said: Start, "go ahead" or "yes" starts it, anything else leaves it (the owner, 30 Oct: "it should add a
      // go ahead or start button"; "go ahead" became "I couldn't write an answer")
      const fresh_ask = !YES.test(t) && NEW_REQUEST.test(t);      // a new request leaves what was waiting and is answered itself
      const askedHere = before[before.length - 2];
      const priced = fresh_ask ? null : confirming.current || askedHere?.confirm || null;
      confirming.current = null;
      if (priced && !YES.test(t)) {
        keep([...before, { role: "assistant", at: new Date().toISOString(), content: "No problem, nothing was started or charged." }]);
        return;
      }
      const task = !priced && !fresh_ask ? asked.current || askedHere?.task || null : null;
      asked.current = null;
      const q = task ? questionOf(task.fields, task.params) : null;
      const field = q?.field || null;
      const answer = q?.options.find((o) => o.label === t)?.value ?? t;
      const res = priced
        ? await submitAgentRequest({ businessId, capability: priced.capability, params: priced.params || {}, sourceChannel: "ui_action", background: true, confirmed: true })
        : task && field
        ? await submitAgentRequest({ businessId, capability: task.capability, params: { ...(task.params || {}), [field.key]: answer }, sourceChannel: "ui_action", background: true })
        : await submitAgentRequest({ businessId, text: t, page: feature === "idea" ? "idea" : feature === "launch" ? "launch" : "funding",
          ...(feature === "launch" && subject.id !== "launch-home" ? { caseId: subject.id } : {}) });
      if (res?.elsewhere) {
        // Another module's: taken to its own page and conversation, never kept in this thread (the owner, 27 Oct)
        keep(messages || []);
        const key = res.elsewhere.startsWith("/agent") ? "chat" : "message";      // the Agent Centre takes it as "chat"
        navigate(`${res.elsewhere}${res.elsewhere.includes("?") ? "&" : "?"}${key}=${encodeURIComponent(res.handoff_text || t)}`);
        return;
      }
      const acts = res?.actions || [];
      // The score the reply says ("now at 60/100"), never the page's older one beside it (the owner, 30 Oct: 53 on the card, 60 in the words)
      const saidScore = (() => { const m = /\b(?:at|is|now)\s+(\d{1,3})\/100\b/i.exec(replyText(res) || ""); return m ? Number(m[1]) : null; })();
      const reply = { role: "assistant", content: replyText(res) || "Done.", at: new Date().toISOString(),
        links: acts.filter((a) => a.to && !isHere(a.to)).map((a) => ({ label: a.label, to: a.to })), prompts: acts.filter((a) => a.prompt).map((a) => ({ label: a.label, prompt: a.prompt })),
        ...(res?.wait ? { wait: res.wait } : {}),
        // A result keeps the score it was said with: a later check never rewrites what was said (the owner, 28 Oct)
        cards: (res?.cards || []).filter((c) => !c.case_id || String(c.case_id) === String(subject.id)).map((c) => (c.type === "result" && c.score === undefined && (saidScore !== null || typeof score === "number") ? { ...c, score: saidScore ?? Math.round(score) } : c)) };
      if (res?.kind === "check" && (feature === "funding" || feature === "launch") && subject.id !== "launch-home") {
        // The dashboard's guided check has nothing to draw here: the case's own score and its next steps instead (QA, 30 Oct:
        // "Answer anything I still need below" with nothing below)
        const first = (subject.actions || []).find((a) => a.status === "open");
        reply.content = `Here's where your ${words.area} stands.${first ? ` Next step: ${tidy(first.title).replace(/\.$/, "")}.` : ""}`;
        reply.cards = [{ type: "result", case_id: subject.id }, { type: "steps", case_id: subject.id }];
        reply.prompts = [];
      }
      (res?.offers || []).forEach((o) => { if (o.to) reply.links.push({ label: o.label, to: o.to }); else reply.prompts.push({ label: o.label, prompt: o.label }); });
      if (res?.kind === "needs_input" && res.capability && (res.fields || []).length) {
        asked.current = { capability: res.capability, params: res.params || {}, fields: res.fields };      // the next message answers it
        // The question itself, with its choices (the owner, 1 Nov: "One quick question so it fits" with no question)
        const next = questionOf(res.fields, res.params);
        if (next) { reply.content = `${reply.content} ${next.label}`; reply.prompts = next.prompts; reply.task = asked.current; }
      }
      if (res?.kind === "needs_confirmation" && res.capability) {
        confirming.current = res;      // the price is in the sentence; Start or Not now below it
        reply.confirm = { capability: res.capability, params: res.params || {} };
        reply.prompts = [{ label: "Start", prompt: "Start" }, { label: "Not now", prompt: "Not now" }];
      }
      if (subject.id === "launch-home" && res?.case_id) {
        // The launch it is about is known now: the conversation goes on on that plan's own page, its thread kept whole
        const there = `case-${res.case_id}`;
        const had = await getChat(businessId, there).then((c) => c?.messages || [], () => []);
        await saveChat(businessId, there, [...had, ...before, { ...reply, cards: res.cards || [] }]).catch(() => {});
        keep([]);
        navigate(`/launch/${res.case_id}?tab=assistant`);
        return;
      }
      if (res?.kind === "workflow" && res.run?.id && !res.run.pending_question && ["queued", "running"].includes(res.run.status)) {
        reply.follow = { run_id: res.run.id };      // said here when it ends
        reply.content = "Started. I'll tell you here as soon as it's ready.";
      }
      reply.cards.forEach((c, i) => fresh.current.add(`${before.length}:${i}`));
      keep([...before, reply]);
      // Read again after every turn (the owner, 27 Oct: the idea's inputs and score stayed "Not found" until a reload): what
      // the Agent saved shows at once in the cards, the snapshot and the score
      // Refresh the case before the reply's draft count is shown beside the persistent review banner.
      await onChanged?.();
      loadCtx();
      try { window.dispatchEvent(new CustomEvent("ea:credits:refresh")); } catch { /* the balance is read on the next page */ }      // a research start uses credits
    } catch (e) {
      // Said in the conversation, never only a line under it (the owner, 1 Nov: "no response")
      keep([...before, { role: "assistant", at: new Date().toISOString(), content: agentErrorMessage(e, "That didn't go through. Nothing was charged; please try again.") }]);
    } finally {
      setBusy(false);
    }
  };
  const navigate = useNavigate();
  const records = ctx?.records || [];
  const card = (c, key, live, last = false) => {
    const idea = ctx?.idea;
    if (c.type === "change") return <ChangeCard key={key} card={c} live={last} busy={busy} onApply={() => send("Apply")} onCancel={() => send("Cancel")} />;
    if (c.type === "research_again") return <ResearchAgainCard key={key} businessId={businessId} answers={idea?.answers || {}} busy={busy || ownResearch} onStart={() => startResearch({ fresh: true })} />;
    if (c.type === "idea_form") return <IdeaFormCard key={key} businessId={businessId} idea={idea} currency={ctx?.revenue?.currency || idea?.currency}
      say={(line) => push({ role: "assistant", at: new Date().toISOString(), content: line, prompts: VALIDATE_NEXT })}
      onBack={() => push({ role: "assistant", at: new Date().toISOString(), content: "No problem. I can fill these in for you, or you can enter them yourself.", cards: [{ type: "choose", case_id: "idea" }] })} onSaved={() => { loadCtx(); onChanged?.(); }} />;
    if (c.type === "idea_inputs") return (idea?.inputs || []).length ? <RecordsCard key={key} records={idea.inputs} live={live} words={words} title={["Reviewing service idea inputs", "Service idea inputs reviewed"]} /> : null;
    if (c.type === "viability") return <ViabilityCard key={key} idea={idea} score={score} />;
    if (c.type === "launch_fit") return <LaunchFitCard key={key} idea={idea} onMarket={() => send("Help me publish this service on the Marketplace")} />;
    if (c.type === "risk") return <RiskCard key={key} risk={ctx?.risk} onScenario={runScenario}
      onSegments={() => push(mine("Find new customer segments"), { role: "assistant", at: new Date().toISOString(), content: "I can research new customer segments for you.", cards: [{ type: "segments" }] })} />;
    if (c.type === "scenario") return <ScenarioCard key={key} card={c} />;
    if (c.type === "preview") return <PreviewCard key={key} businessId={businessId} item={c.item} preview={c.preview} go={navigate} onEdit={startEdit}
      onDone={(m) => { sayDone(m); loadCtx(); }} />;
    if (c.type === "segments") return <SegmentsCard key={key} businessId={businessId} onDone={(m) => push({ role: "assistant", at: new Date().toISOString(), content: m })} onChanges={() => setText("For the customer segments, please change ")} />;
    if (c.type === "choose" && feature === "idea") return <IdeaChooseCard key={key} reuse={Boolean(c.reuse)} price={c.price || ctx?.research?.max} busy={busy || researching || ownResearch} onStart={() => send("Run the idea validation")} onSelf={() => openIdeaForm("I'll enter it myself")} />;      // in the chat, never another tab (the owner, 29 Oct)
    if (c.type === "next" && feature === "idea") return <IdeaNextCard key={key} businessId={businessId} idea={idea} send={send} onTab={onTab} />;
    if (c.type === "records") return records.length ? <RecordsCard key={key} records={records} live={live} words={words} /> : null;
    if (c.type === "result") return <ResultCard key={key} subject={subject} steps={steps} records={records} words={words} score={typeof c.score === "number" ? c.score : score} onOpen={(k) => send(`What's needed for ${(subject.sections || []).find((x) => x.key === k)?.title || "this"}?`)} />;
    if (c.type === "choose") return <ChooseCard key={key} subject={subject} steps={steps} price={c.price} reuse={Boolean(c.reuse)} options={Boolean(c.options)} topics={c.topics || []} fixed={Boolean(c.fixed)} busy={busy} onHelp={() => send("Yes, start")} onSelf={() => onTab("answers")} />;
    if (c.type === "progress") return <ProgressCard key={key} options={Boolean(c.options)} onDecideAll={feature === "idea" ? decideAll : null}
      onResults={feature === "idea" ? () => send("Run the idea validation and fill the form") : null}
      onNext={feature === "idea" ? null : showNext} subject={subject} steps={steps} ctx={researching || ownResearch ? { ...ctx, working: true } : ctx} words={words} onReview={openReview}
      onRetry={() => send(c.options ? "Search for funding options again" : "Help me complete it")} draftsOnly={feature !== "idea" && !c.options} justStarted={live} drafts={c.options ? 0 : drafts.length} />;
    // What is left on the plan, as the Checklist lists it, each with its own button, in the chat (the owner, 30 Oct:
    // "recommend these on the chat, lay users don't even know")
    // Funding options found by the research, one card each: name, amount, fit, link (QA, 30 Oct: one long block of text)
    if (c.type === "options") return (
      <div key={key} className="grid gap-3 sm:grid-cols-2" data-card="options">
        {(c.options || []).map((o, j) => (
          <div key={`${o.title}-${j}`} className={`${BOX} flex flex-col gap-2 p-4`} data-option>
            <div className="flex items-start justify-between gap-2">
              <p className="text-[15px] font-bold text-slate-900 dark:text-slate-50">{o.title}</p>
              {o.fit && <span className={`shrink-0 rounded-md px-2 py-0.5 text-[12px] font-semibold ${o.fit === "Likely" ? "bg-emerald-50 text-emerald-700" : o.fit === "Unlikely" ? "bg-rose-50 text-rose-700" : "bg-amber-50 text-amber-800"}`}>{o.fit} fit</span>}
            </div>
            <p className="text-[12.5px] font-semibold uppercase tracking-wide text-slate-500">{[o.route, o.amount != null ? new Intl.NumberFormat("en-GB", { style: "currency", currency: subject.data?.currency || "GBP", maximumFractionDigits: 0 }).format(o.amount) : null].filter(Boolean).join(" · ")}</p>
            {o.text && <p className="text-[13.5px] text-slate-700 dark:text-slate-200">{o.text}</p>}
            {o.why && <p className="text-[12.5px] text-slate-500">{o.why}</p>}
            {o.url && <a href={o.url} target="_blank" rel="noopener noreferrer nofollow" className={`${LINK} mt-auto`}>{o.site ? `Open on ${o.site}` : "Open the source"} →</a>}
          </div>
        ))}
      </div>
    );
    // Saving and checking, seen while it happens; gone once the result is said
    if (c.type === "rechecking") return rechecking ? (
      <div key={key} role="status" className={`${BOX} flex items-center gap-3 p-4 text-[14px] text-slate-700 dark:text-slate-200`} data-card="rechecking">
        <Spinner className="h-4 w-4" />{saveState?.state === "saving" || saveState?.state === "pending" ? "Saving your answers…" : "Running your check…"}
      </div>) : null;
    if (c.type === "pending" || (c.type === "steps" && (steps || []).length > 0)) return (
      <PendingCard key={key} steps={steps} sections={subject.sections} onField={onField} data={subject.data} subject={subject} subjectId={subject.id} businessId={businessId} feature={feature} onSaved={() => { loadCtx(); onChanged?.({ recheck: true }); }} onReview={() => setReviewing(true)} onOpen={(to) => { const here = String(to || "").split("?")[0] === `/${feature === "launch" ? "launch" : "funding"}/${subject.id}`; if (here && tabOf(to) && onTab) onTab(tabOf(to)); else { noteCameFrom(null, to); navigate(to); } }}
        draftFields={ctx?.draft_fields || []} onDraft={() => send("Fill the rest for me")} />
    );
    if (c.type === "steps") return (
      <div key={key} className={`${BOX} p-5`} data-card="steps">
        <p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">Your next steps</p>
        <div className="mt-3"><ActionsPanel businessId={businessId} feature={feature} subject={subject} onChanged={() => { loadCtx(); onChanged?.(); }}
          onOpenSection={(section) => onTab?.("answers", section)} limit={3} /></div>
        {(subject.actions || []).filter((a) => a.status === "open").length > 3 && (
          <button type="button" onClick={() => onTab?.("overview")} className={`mt-3 ${LINK}`}>See all on the Checklist →</button>)}
      </div>
    );
    if (c.type === "findings") return <div key={key} className={`${BOX} p-4`} data-card="findings"><SavedResearch businessId={businessId} goal={feature === "idea" ? "test_idea" : feature === "launch" ? "launch" : "need_funding"} onUsed={usedFindings} /></div>;
    if (c.type === "approvals") return <ApprovalsCard key={key} ctx={ctx} onDone={loadCtx} onReview={reviewItem} onEdit={startEdit} />;
    if (c.type === "score_change") return <ScoreChangeCard key={key} subject={subject} steps={steps} before={c.before} after={c.after} words={words} current={c === lastChange} />;
    if (c.type === "next") return (<div key={key} className="space-y-3">
      {subject.summary?.classification === "ready" && feature !== "idea" && <ReadyCard subject={subject} score={score} words={words} />}
      <NextCard steps={steps} feature={feature} ctx={ctx} onTab={onTab} send={send} score={score} name={subject.data?.name || subject.title} /></div>);
    return null;
  };
  const ready = !loading && messages !== null && ctx !== null;
  const list = ready ? messages : [];
  const shownCards = (i) => cardsToShow(list, i, Boolean(ctx?.working));
  // The score beside the conversation once the conversation has given it (the mockups: not while the records are checked)
  const seen = (...types) => list.some((m) => (m.cards || []).some((c) => types.includes(c.type)));
  // A review block is drawn once, at its newest: asking again never stacks copies in the chat (the owner, 28 Oct)
  const newest = {};
  list.forEach((m, i) => (m.cards || []).forEach((c) => { if (ONCE.has(c.type)) newest[c.type] = i; }));
  // The drafts block sits above the newest offer or progress, never hiding it below (the owner, 28 Oct); else at the foot
  const lastAt = list.length - 1;
  const offered = lastAt >= 0 && list[lastAt].role !== "user" && (list[lastAt].cards || []).some((c) => c.type === "choose" || c.type === "progress");
  const cut = offered && !reviewing ? (lastAt > 0 && list[lastAt - 1].role === "user" ? lastAt - 1 : lastAt) : -1;
  const reviewBlock = (
    <>
      {reviewing && (drafts.length > 0 || decided.length > 0) && onField && (
        <ReviewScreen forecast={subject.forecast?.data || null} drafts={drafts} edits={edits} setEdits={setEdits} onApproveAll={approveAll} onRequest={requestChanges} busy={busy} firstField={firstField}
          currency={subject.data?.currency || ctx?.revenue?.currency} target={subject.data?.target_amount}
          decided={decided} onDecide={decideOne} onUndo={undoOne} />
      )}
      {!reviewing && drafts.length > 0 && onField && hiddenFor !== draftsKey && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-brand-200 bg-brand-50 px-4 py-3 text-[13.5px] text-brand-900 dark:border-brand-900 dark:bg-brand-950/40 dark:text-brand-100" data-drafts-waiting>
          <span className="min-w-0 flex-1">{drafts.length} draft{drafts.length === 1 ? " is" : "s are"} waiting for your review. Nothing counts until you approve.</span>
          <span className="flex shrink-0 items-center gap-2">
            <button type="button" onClick={() => setReviewing(true)} className="rounded-lg bg-brand-600 px-3 py-1.5 text-[13px] font-semibold text-white hover:bg-brand-700">Review them</button>
            {/* Put away until the drafts change; they stay waiting (the owner, 28 Oct: "there should be a way to remove this") */}
            <button type="button" aria-label="Hide this" title="Hide until the drafts change" onClick={hideDrafts} className="rounded-lg p-1.5 text-brand-700 hover:bg-brand-100 dark:text-brand-200 dark:hover:bg-brand-900/40" data-drafts-hide>
              <span aria-hidden="true" className="block text-[18px] leading-none">×</span>
            </button>
          </span>
        </div>
      )}
    </>
  );
  const scoreShown = seen("score_change", "next", "approvals", "change");
  const lastChange = [...list].reverse().flatMap((m) => m.cards || []).find((c) => c.type === "score_change") || null;
  const working = !scoreShown && (seen("progress") || Boolean(ctx?.working)) && ctx?.research?.state !== "review";
  const me = (useAuthStore.getState().name || useAuthStore.getState().email || "?").split(/[\s@.]+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("");
  // The last reply's buttons, but never Apply and Cancel twice: a change card has its own
  const lastPrompts = useMemo(() => {
    const m = [...list].reverse().find((x) => x.role === "assistant");
    const own = (m?.cards || []).some((c) => c.type === "change");
    return (m?.prompts || []).filter((p) => !own || !["Apply", "Cancel"].includes(p.label));
  }, [list]);

  // As tall as the screen allows, the messages scrolling inside it, so the box to type in is always in view (the owner,
  // 27 Oct: "the typing box, action is not in view"); on a wide screen it stays put while the side column scrolls
  const conversation = (
      <>
      {wide && <div className="fixed inset-0 z-[55] bg-slate-900/50" onClick={() => setWide(false)} aria-hidden="true" data-chat-backdrop />}
      <section aria-label="Conversation" className={`${BOX} flex min-h-0 min-w-0 flex-col ${wide ? "fixed inset-0 z-[60] rounded-none sm:inset-4 sm:rounded-2xl shadow-2xl" : "relative h-full"}`} data-chat-wide={wide || undefined}>
        <button type="button" onClick={() => setWide((w) => !w)} aria-label={wide ? "Minimise the chat" : "Expand the chat"} title={wide ? "Minimise (Esc)" : "Expand"}
          className="absolute right-3 top-3 z-10 rounded-lg border border-slate-200 bg-white/90 p-1.5 text-slate-500 shadow-sm hover:text-brand-700 dark:border-slate-700 dark:bg-slate-900/90" data-chat-expand>
          {wide
            ? <svg aria-hidden="true" viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2"><path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5" /></svg>
            : <svg aria-hidden="true" viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" /></svg>}
        </button>
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-5" aria-live="polite">
          {!ready && (
            // Nothing is shown until the business and the conversation are both read: never a result that then changes
            <div className="space-y-4" aria-label="Loading your conversation" data-assistant-loading>
              {[72, 56, 88].map((w, i) => (
                <div key={i} className="flex items-start gap-3"><span className="h-12 w-12 shrink-0 animate-pulse rounded-full bg-slate-100 dark:bg-slate-800" />
                  <span className="h-16 animate-pulse rounded-2xl bg-slate-100 dark:bg-slate-800" style={{ width: `${w}%` }} /></div>
              ))}
            </div>
          )}
          {ready && !list.length && busy && asking.current && (
            <div className="flex justify-end"><p className="max-w-[80%] rounded-2xl bg-blue-50 px-4 py-3 text-[15px] text-slate-900 dark:bg-brand-950/50 dark:text-slate-50">{asking.current}</p></div>
          )}
          {/* The greeting only in an empty, quiet chat: never a question beside one already being answered (the owner, 30 Oct) */}
          {ready && !list.length && !busy && !params.get("message") && (
            <div className="flex items-start gap-3">
              <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-blue-50 dark:bg-brand-950/40"><Spark /></span>
              <div>
                <p className="rounded-2xl bg-slate-100 px-4 py-3 text-[14.5px] text-slate-800 dark:bg-slate-800 dark:text-slate-100">Tell me what you need, or ask me where your {words.area} stands. I'll start with what I already know about your business.</p>
                <div className="mt-2 flex flex-wrap gap-2">{words.start.map((s) => <button key={s} type="button" onClick={() => send(s)} className="rounded-full border border-slate-200 px-3 py-1.5 text-[13px] font-semibold text-slate-700 hover:border-brand-400 hover:text-brand-700 dark:border-slate-700 dark:text-slate-200">{s}</button>)}</div>
              </div>
            </div>
          )}
          {list.map((m, i) => <Fragment key={i}>{i === cut && reviewBlock}{m.role === "user" ? (
            <div className="group flex flex-col items-end">
              <div className="flex max-w-full items-start justify-end gap-3">
                <p className="max-w-[80%] rounded-2xl bg-blue-50 px-4 py-3 text-[15px] text-slate-900 dark:bg-brand-950/50 dark:text-slate-50">{m.content}</p>
                <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-slate-800 text-[13px] font-semibold text-white" aria-hidden="true">{me}</span>
              </div>
              <span className="mr-[3.25rem] mt-1 flex items-center gap-2 text-[11.5px] text-slate-500">
                {m.at && clock(m.at)}
                {/* A message that doesn't belong here goes, with its reply (the owner, 27 Oct: a launch question in the funding chat) */}
                <button type="button" onClick={() => removeAt(i)} className="font-semibold text-slate-400 hover:text-rose-600 sm:opacity-0 sm:group-hover:opacity-100 sm:focus:opacity-100" data-remove-message>Remove</button>
              </span>
            </div>
          ) : (
            // A reply's cards first, then its words and the next question under them (the owner, 1 Nov: "should be after the card",
            // "same with other responses that comes with card")
            <div className={`flex gap-3 ${shownCards(i).length ? "flex-col-reverse" : "flex-col"}`}>
              {/* Recommended next actions come after the reply's words (the owner, 1 Nov) */}
              {shownCards(i).some((c) => AFTER_WORDS.has(c.type)) && <div className="space-y-3">{shownCards(i).map((c, j) => (!AFTER_WORDS.has(c.type) || (ONCE.has(c.type) && newest[c.type] !== i) ? null
                : <div key={j} className="md:pl-[3.25rem]">{card(c, `${i}:${j}`, fresh.current.has(`${i}:${j}`), i === list.length - 1)}</div>))}</div>}
              <div className="flex items-start gap-3">
                <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-blue-50 dark:bg-brand-950/40"><Spark /></span>
                <div className="min-w-0">
                  <div className="rounded-2xl bg-slate-100 px-4 py-3 text-[15px] text-slate-800 dark:bg-slate-800 dark:text-slate-100"><Markdown text={m.content} /></div>
                  {m.at && <span className="mt-1 block text-[11.5px] text-slate-500">{clock(m.at)}</span>}
                  {m.follow && !m.follow.done && <span className="mt-2 flex items-center gap-2 text-[12.5px] text-brand-700" data-run-following><Spinner className="h-3.5 w-3.5" />Working on it…</span>}
                  {m.wait && !m.wait.done && <span className="mt-2 flex items-center gap-2 text-[12.5px] text-brand-700" data-validation-running><Spinner className="h-3.5 w-3.5" />Validating your idea…</span>}
                  {stay(m.links).length > 0 && <div className="mt-2 flex flex-wrap gap-2">{stay(m.links).map((l) => <button key={l.label + l.to} type="button" onClick={() => { const sameCase = String(l.to || "").split("?")[0] === (feature === "idea" ? "/check/idea" : `/${feature === "launch" ? "launch" : "funding"}/${subject.id}`); if (sameCase && opensReview(l.to)) openReview(); else if (sameCase && tabOf(l.to) && onTab) onTab(tabOf(l.to)); else { noteCameFrom(null, l.to); navigate(l.to); } }} className="rounded-lg border border-brand-600 px-3 py-1.5 text-[13px] font-semibold text-brand-700 hover:bg-brand-50">{l.label}</button>)}</div>}
                </div>
              </div>
              {shownCards(i).some((c) => !AFTER_WORDS.has(c.type)) && <div className="space-y-3">{shownCards(i).map((c, j) => (AFTER_WORDS.has(c.type) || (ONCE.has(c.type) && newest[c.type] !== i) ? null
                : <div key={j} className="md:pl-[3.25rem]">{card(c, `${i}:${j}`, fresh.current.has(`${i}:${j}`), i === list.length - 1)}</div>))}</div>}
            </div>
          )}</Fragment>)}
          {busy && <div className="flex items-center gap-3"><span className="flex h-10 w-10 items-center justify-center rounded-full bg-brand-50"><Spark /></span><span className="inline-flex items-center gap-2 text-[13px] text-slate-500"><Spinner />Thinking…</span></div>}
          {queued.map((q, i) => (
            <div key={`q${i}`} className="flex flex-col items-end opacity-70" data-queued>
              <p className="max-w-[80%] rounded-2xl bg-blue-50 px-4 py-3 text-[15px] text-slate-900 dark:bg-brand-950/50 dark:text-slate-50">{q}</p>
              <span className="mt-1 text-[11.5px] text-slate-500">Sending after my reply…</span>
            </div>
          ))}
          {problem && <p role="alert" className="text-[13px] font-semibold text-rose-600">{problem}</p>}
          {cut < 0 && reviewBlock}
          <div ref={end} />
        </div>
        <div className="flex shrink-0 items-center gap-2 px-5 pb-2 empty:hidden">
          <button type="button" onClick={() => setDetails(true)} data-details-button
            className="shrink-0 rounded-full border border-slate-200 px-3 py-1.5 text-[13px] font-semibold text-slate-700 hover:bg-slate-50 xl:hidden dark:border-slate-700 dark:text-slate-200">Details</button>
          {lastPrompts.length > 0 && !busy && (
          <div className="no-scrollbar flex min-w-0 gap-2 overflow-x-auto sm:flex-wrap">{doesItFirst(lastPrompts).map((p) => <button key={p.label} type="button" onClick={() => send(p.prompt)} data-does-it={DOES_IT.test(p.label) || undefined}
            className={DOES_IT.test(p.label) ? "shrink-0 whitespace-nowrap rounded-full bg-brand-600 px-4 py-1.5 text-[13px] font-bold text-white shadow-sm hover:bg-brand-700"
              : "shrink-0 whitespace-nowrap rounded-full border border-brand-300 px-3 py-1.5 text-[13px] font-semibold text-brand-700 hover:bg-brand-50"}>{p.label}</button>)}</div>
          )}
        </div>
        <form className="m-4 mt-1 flex shrink-0 items-center gap-2 rounded-2xl border border-slate-200 px-3 py-2 dark:border-slate-700" onSubmit={(e) => { e.preventDefault(); send(text); }}>
          <input ref={fileRef} type="file" className="hidden" accept=".pdf,.png,.jpg,.jpeg,.txt,.csv,.docx,.xlsx" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; void attachFile(f); }} data-chat-file />
          <button type="button" aria-label="Upload documents" onClick={() => fileRef.current?.click()} className="p-1 text-slate-500 hover:text-slate-800">
            <svg aria-hidden="true" viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 12.5l-8.5 8.5a6 6 0 01-8.5-8.5l9-9a4 4 0 015.7 5.7l-9 9a2 2 0 01-2.8-2.8l8.3-8.3" /></svg>
          </button>
          <label className="sr-only" htmlFor="case-assistant-input">Message</label>
          <ChatMessageInput ref={input} id="case-assistant-input" value={text} onChange={(e) => setText(e.target.value)} placeholder={editing ? `What should change in ${editing.title}?` : "Ask EnterprateAI anything…"} maxLength={2000}
            className="min-w-0 flex-1 bg-transparent py-1.5 text-[15px] text-slate-900 outline-none placeholder:text-slate-400 dark:text-slate-100" />
          <button type="submit" aria-label="Send" disabled={!text.trim()} className="rounded-xl bg-brand-600 p-2 text-white hover:bg-brand-700 disabled:bg-brand-200">
            <svg aria-hidden="true" viewBox="0 0 24 24" className="h-4 w-4" fill="currentColor"><path d="M3 20l18-8L3 4v6l12 2-12 2z" /></svg>
          </button>
        </form>
      </section>
      </>
  );

  const openIdeaForm = (said = "Add idea details") => { push(mine(said), { role: "assistant", at: new Date().toISOString(), content: "Here's what I have for your idea. Change what's wrong or missing, then save.", cards: [{ type: "idea_form", case_id: "idea" }] }); };
  const side = <SideCards businessId={businessId} feature={feature} subject={subject} score={score} ctx={ctx} words={words} onTab={onTab} send={send} lastChange={lastChange} working={working}
    onIdeaForm={feature === "idea" ? openIdeaForm : null} />;
  return (
    <div className="grid h-full min-h-0 grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1fr)_25rem]" data-case-assistant>
      {/* Expanded: drawn on the page itself, over everything, never inside a frame that would hold it (31 Oct: "it should
          cover the screen"); a placeholder keeps the grid's place */}
      {wide ? <>{createPortal(conversation, document.body)}<div className={`${BOX} h-full`} aria-hidden="true" /></> : conversation}
      <aside className="hidden min-h-0 min-w-0 space-y-4 overflow-y-auto pr-0.5 xl:block" aria-label="Your business">
        {ctx && !loading ? side : [160, 120, 140].map((h, i) => <div key={i} className={`${BOX} animate-pulse`} style={{ height: h }} />)}</aside>
      {details && (
        <div className="fixed inset-0 z-50 flex flex-col justify-end bg-slate-900/40 xl:hidden" role="dialog" aria-modal="true" aria-label="Details"
          onClick={(e) => { if (e.target === e.currentTarget) setDetails(false); }} data-details-sheet>
          <div className="flex max-h-[85dvh] flex-col rounded-t-2xl bg-white p-3 pb-[calc(env(safe-area-inset-bottom,0px)+0.75rem)] dark:bg-slate-900">
            <div className="mb-2 flex items-center justify-between px-1">
              <p className="text-[16px] font-bold text-slate-900 dark:text-slate-50">Details</p>
              <button type="button" onClick={() => setDetails(false)} aria-label="Close details" className="rounded-lg p-2 text-slate-500 hover:bg-slate-50">✕</button>
            </div>
            <div className="min-h-0 flex-1 space-y-4 overflow-y-auto">{side}</div>
          </div>
        </div>
      )}
    </div>
  );
}


