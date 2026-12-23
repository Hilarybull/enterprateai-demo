import { useEffect, useRef, useState } from "react";
import { apiRequest, apiRequestCached } from "../../api/client";
import ReadinessReviewDialog from "./ReadinessReviewDialog";
import { getPath, setPath } from "../../lib/readiness";
import { READINESS_TARGET } from "../../lib/related";
import { readinessApprovalReply, relatedServices } from "../../lib/readinessApprovalReply";
import { Field } from "../readiness/Fields";
import ThinkingProgress from "./ThinkingProgress";
import ActionButton from "../ActionButton";
import { RequiredDocuments, MaterialsPanel } from "../readiness/Panels";
import ForecastEditor from "../readiness/ForecastEditor";
import { Attestation, EvidenceList } from "../readiness/Evidence";

const button = "min-h-11 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50";
const primary = "min-h-11 rounded-lg bg-brand-600 px-3 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-50";
const cardStyle = "min-w-0 overflow-hidden rounded-xl border border-slate-200 bg-white";
const headerStyle = "border-b border-slate-100 bg-slate-50 px-4 py-3";
const bodyStyle = "whitespace-pre-line break-words px-4 py-3 leading-6 text-slate-700";
const footerStyle = "flex flex-wrap items-center gap-2 border-t border-slate-100 px-4 py-3";
const clean = text => String(text || "").replace(/\bId:\s*[a-f\d-]{10,};?\s*/gi, "");
const normalized = text => String(text || "").toLowerCase().replace(/[_\s]+/g, " ").trim();
const approvalSnapshot = card => card.approval_token || JSON.stringify([card.drafts || [], card.items || []]);
const draftPath = (subject, draft) => draft.path || (subject.profile_definition?.sections || []).flatMap(s => s.fields || [])
  .find(field => normalized(field.label) === normalized(draft.label) || normalized(field.key.split(".").at(-1)) === normalized(draft.label))?.key;

const FOLDED = 3;

export default function ReadinessTasks({ item: initialItem, businessId, busy, onSend, onUpdated, onResponse }) {
  const [hydrated, setHydratedState] = useState(null);
  const setHydrated = card => setHydratedState(previous => previous?.revision && card?.revision && card.revision < previous.revision ? previous : card);
  const [packSubject, setPackSubject] = useState(null);
  const [packOpen, setPackOpen] = useState(false);
  const [panel, setPanel] = useState(null);
  const popupOpener = useRef(null);
  const draftController = useRef(null);
  useEffect(() => () => draftController.current?.abort(), []);
  const item = hydrated && (!initialItem.revision || hydrated.revision >= initialItem.revision) ? hydrated : initialItem;
  const [approvedSnapshot, setApprovedSnapshot] = useState(initialItem.approval_receipt || null);
  const approvalUnchanged = item.bulk_approved === true || (approvedSnapshot || item.approval_receipt || initialItem.approval_receipt) === approvalSnapshot(item);
  useEffect(() => {
    let live = true;
    // Read for this card's own score and revision, never an older copy from the page cache (the QA, 22 Dec: the reply said
    // 78/100 and this card, read from the cache, still said 85/100)
    const version = `?v=${encodeURIComponent(`${initialItem.revision ?? ""}-${initialItem.score ?? ""}`)}`;
    apiRequestCached(`/businesses/${encodeURIComponent(businessId)}/agent/readiness-items/${initialItem.topic}/${encodeURIComponent(initialItem.case_id)}${version}`)
      .then(card => { if (live && card?.type === "readiness_tasks") setHydrated(card); }).catch(() => {});
    const updated=e=>{if(e.detail?.businessId===businessId && e.detail?.card?.case_id===initialItem.case_id)setHydrated(e.detail.card);};
    window.addEventListener("ea:readiness-updated",updated);
    return () => { live = false; window.removeEventListener("ea:readiness-updated",updated); };
  }, [businessId, initialItem.case_id, initialItem.topic, initialItem.revision, initialItem.score]);
  const keyFor = (target, draft = false) => draft ? `draft:${target.path || target.label}` : `step:${target.code || target.title}`;
  const [editor, setEditor] = useState(null);
  // A long list is folded: the first few items, the rest one tap away (the team, 20 Dec: 16 items in the chat was overwhelming)
  const [showAll, setShowAll] = useState(false);
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState("");
  const [note, setNote] = useState("");
  const [drafting, setDrafting] = useState(null);
  const base = `/businesses/${encodeURIComponent(businessId)}/${item.topic === "launch" ? "launch-initiatives" : "funding-cases"}/${encodeURIComponent(item.case_id)}`;
  const locked = busy || saving || drafting !== null;
  const fundingPackBelowThreshold = item.topic === "funding" && !(Number(item.score) >= 50)
    && ["not_prepared", "partial", "interrupted"].includes(item.pack?.status);
  async function agentHelp(step, index, draft = false) {
    popupOpener.current = document.activeElement;
    draftController.current = new AbortController();
    setProblem(""); setNote(""); setDrafting(index);
    setPanel(null);setEditor(null);
    if (draft) step = { ...step, title: `Edit ${step.label}`, detail: `Current proposed value: ${step.value}` };
    try {
      const result = await apiRequest(`/businesses/${encodeURIComponent(businessId)}/agent/readiness-items/${item.topic}/${encodeURIComponent(item.case_id)}/draft-item`, "POST", {
        revision: item.revision, code: step.code || null, title: step.title || "", path: draft ? step.path : null,
      }, { timeoutMs: 90000, signal: draftController.current.signal });
      const card = result.card || result.cards?.find(card => card.type === "readiness_tasks");
      setNote(result.message || "");
      if (card) {
        setHydrated(card); onUpdated?.(card);
        window.dispatchEvent(new CustomEvent("ea:readiness-updated", { detail: { businessId, card } }));
        const proposed = card.drafts?.find(entry => result.draft_paths?.includes(entry.path));
        if (proposed) setPanel({key: keyFor(proposed, true), mode: "review"});
      }
    } catch (error) { if (error.code === "CANCELLED") setNote("Drafting stopped. Any draft already saved remains available for review."); else setProblem(error.message || "I couldn't start work on this item. Try again."); }
    finally { setDrafting(null); }
  }
  async function openPack(prepare = true) {
    popupOpener.current = document.activeElement;
    setPackOpen(true); setProblem("");
    try {
      if (prepare && !fundingPackBelowThreshold && ["not_prepared","partial","interrupted"].includes(item.pack?.status)) {
        const result = await apiRequest(`/businesses/${encodeURIComponent(businessId)}/agent/readiness-items/${item.topic}/${encodeURIComponent(item.case_id)}/prepare-pack`, "POST", {}, {timeoutMs:60000});
        if (result.card) {
          setHydrated(result.card); onUpdated?.(result.card);
          window.dispatchEvent(new CustomEvent("ea:readiness-updated",{detail:{businessId,card:result.card}}));
        }
      }
      setPackSubject(await apiRequest(base));
    } catch (error) { setProblem(error.message || "Documents couldn't load. Try again."); }
  }
  useEffect(() => {
    if (item.pack?.status !== "preparing") return;
    let running = false;
    const poll = async () => {
      if (running) return;
      running = true;
      try { await refresh({notify:false}); } catch { /* Keep progress and retry without discarding saved documents. */ }
      finally { running = false; }
    };
    const timer = setInterval(poll,2500);
    return () => clearInterval(timer);
  }, [item.pack?.status,businessId,item.case_id]);
  async function refresh({notify=true} = {}) {
    const card = await apiRequest(`/businesses/${encodeURIComponent(businessId)}/agent/readiness-items/${item.topic}/${encodeURIComponent(item.case_id)}`);
    if (card?.type === "readiness_tasks") setHydrated(card);
    if (card?.type === "readiness_tasks") window.dispatchEvent(new CustomEvent("ea:readiness-updated",{detail:{businessId,card}}));
    if (notify || item.pack?.status === "preparing" && card?.pack?.status !== "preparing") onUpdated?.(card);
  }
  useEffect(() => {
    if (saving || drafting !== null || panel || editor || packOpen || item.pack?.status === "preparing") return undefined;
    let live = true, running = false;
    const poll = async () => {
      if (running || document.visibilityState === "hidden") return;
      running = true;
      try {
        const card = await apiRequest(`/businesses/${encodeURIComponent(businessId)}/agent/readiness-items/${item.topic}/${encodeURIComponent(item.case_id)}`);
        if (live && card?.type === "readiness_tasks" && (card.revision > item.revision || card.pack?.status !== item.pack?.status || card.pack?.prepared !== item.pack?.prepared)) {
          setHydrated(card); onUpdated?.(card);
          window.dispatchEvent(new CustomEvent("ea:readiness-updated", {detail:{businessId,card}}));
        }
      } catch { /* Retry while visible; a failed read never replaces the saved card. */ }
      finally { running = false; }
    };
    const timer = setInterval(poll,12000);
    window.addEventListener("focus",poll);
    return () => {live=false; clearInterval(timer); window.removeEventListener("focus",poll);};
  }, [businessId,item.case_id,item.topic,item.revision,item.pack?.status,item.pack?.prepared,saving,drafting,panel,editor,packOpen]);
  async function openReview(target, draft = false) {
    popupOpener.current=document.activeElement;
    setSaving(true); setProblem(""); setEditor(null);
    try {
      const card = await apiRequest(`/businesses/${encodeURIComponent(businessId)}/agent/readiness-items/${item.topic}/${encodeURIComponent(item.case_id)}`);
      if (card?.type === "readiness_tasks") { setHydrated(card); onUpdated?.(card); }
      setPanel({key:keyFor(target,draft),mode:"review"});
    } catch (error) { setProblem(error.message || "The latest values couldn't load. Try again."); }
    finally { setSaving(false); }
  }
  async function edit(target, draft = false) {
    if(!panel && !editor)popupOpener.current=document.activeElement;
    setProblem(""); setNote(""); setSaving(true);
    try {
      const editorKey = keyFor(target, draft);
      const subject = await apiRequest(base);
      const sections = subject.profile_definition?.sections || [];
      const liveItem = (subject.actions || []).find(action => action.title === target.title);
      const section = target.section || liveItem?.section || liveItem?.tool?.section;
      const code = liveItem?.code || target.code;
      let review = item.topic === "funding" && ["C8.A", "G4"].includes(code) ? "documents"
        : ["C3.A", "C3.B", "G3"].includes(code) || section === "cash" ? "forecast"
        : sections.some(s => (s.attest || []).includes(code)) ? "attestation"
        : sections.some(s => (s.evidence || []).includes(code)) ? "evidence" : null;
      if (review === "attestation" && !target.has_values && !sections.some(s => (s.attest || []).includes(code) && s.evidence?.length)) review = null;
      if (!draft && review) {
        setEditor({ key: editorKey, target, subject, review, code, fields: [], changes: {} }); setPanel(null); return;
      }
      if (draft) target = { ...target, path: draftPath(subject, target) };
      const fields = draft ? sections.flatMap(s => s.fields || []).filter(f => f.key === target.path)
        : sections.filter(s => s.key === section).flatMap(s => s.fields || []);
      if (!fields.length) throw new Error("These details need a guided answer. Tell me which part you want to update in the chat.");
      let data = { ...subject.data, agent_drafts: {} };
      const draftPaths=fields.map(f=>f.key).filter(path=>Object.hasOwn(subject.data?.agent_drafts||{},path));
      for(const path of draftPaths)data=setPath(data,path,subject.data.agent_drafts[path].value);
      setEditor({ key: editorKey, target, subject, fields, data, changes: {}, draft, draftPaths }); setPanel(null);
    } catch (e) { setProblem(e.message || "The inputs couldn't load. Try again."); }
    finally { setSaving(false); }
  }
  async function save() {
    setSaving(true); setProblem("");
    try {
      const drafts = editor.subject.data?.agent_drafts || {};
      let changes={},pending={...drafts};
      for(const field of editor.fields){if(getPath(editor.changes,field.key)===undefined)continue;const value=getPath(editor.data,field.key);if(editor.draft||editor.draftPaths.includes(field.key))pending[field.key]={...drafts[field.key],value,source:"Edited by you; awaiting approval"};else changes=setPath(changes,field.key,value);}
      changes.agent_drafts=pending;
      await apiRequest(base, "PATCH", { revision: editor.subject.revision, changes });
      setEditor(null); setNote(editor.draft ? "Draft updated. Review it before approving." : "Your changes are saved.");
      if (!editor.draft) await apiRequest(`${base}/assessments`, "POST", {});
      await refresh();
    } catch (e) { setProblem(e.message || "Your changes couldn't be saved. Try again."); }
    finally { setSaving(false); }
  }
  async function decide(draft, approve) {
    setSaving(true); setProblem(""); setNote("");
    try {
      const subject = await apiRequest(base);
      if (item.revision != null && item.revision !== subject.revision) throw new Error("These values changed. Refresh and review the latest draft before deciding.");
      draft = { ...draft, path: draftPath(subject, draft) };
      if (!draft.path) { onSend(`${approve ? "Approve" : "Reject"} the ${draft.label} draft on my ${item.topic} case`); return; }
      const held = subject.data?.agent_drafts || {};
      if (!held[draft.path]) { await refresh(); return; }
      let changes = { agent_drafts: Object.fromEntries(Object.entries(held).filter(([p]) => p !== draft.path)) };
      if (approve) {
        changes = setPath(changes, draft.path, held[draft.path].value);
        if (draft.path === "receipt_date") changes.timing_confirmed = true;
        if (draft.path === "milestones") {
          const first = (held[draft.path].value || []).find(m => m?.id)?.id;
          if (first && !subject.data.purpose_milestone_id) changes.purpose_milestone_id = first;
          if (first && !subject.data.market?.acquisition_milestone_id) changes = setPath(changes, "market.acquisition_milestone_id", first);
        }
      } else changes.rejected_drafts = [...new Set([...(subject.data.rejected_drafts || []), draft.path])];
      await apiRequest(base, "PATCH", { revision: subject.revision, changes });
      setNote(approve ? "Draft approved and saved." : "Draft rejected.");
      await apiRequest(`${base}/assessments`, "POST", {});
      await refresh();
    } catch (e) { setProblem(e.message || "That decision couldn't be saved. Try again."); }
    finally { setSaving(false); }
  }
  const approvableSteps = (item.items || []).filter(step => step.code && step.has_values && step.values?.length);
  async function adoptAll() {
    setSaving(true); setProblem(""); setNote("");
    try {
      const result = await apiRequest(`/businesses/${encodeURIComponent(businessId)}/agent/readiness-items/${item.topic}/${encodeURIComponent(item.case_id)}/approve-all`, "POST", {
        revision: item.revision,
        paths: (item.drafts || []).map(draft => draft.path).filter(Boolean),
        codes: approvableSteps.map(step => step.code),
      }, { timeoutMs: 120000 });
      let response = readinessApprovalReply(result, item.topic);
      setPanel(null); setEditor(null); setNote(response.content);
      if (result.card) {
        const receipt = approvalSnapshot(result.card);
        const card = {...result.card, approval_receipt:receipt};
        response = {...response, cards:[card]};
        setApprovedSnapshot(receipt);
        setHydrated(card); onUpdated?.(card);
        window.dispatchEvent(new CustomEvent("ea:readiness-updated", { detail: { businessId, card } }));
      }
      onResponse?.(response);
    } catch (error) {
      if (error.status === 409) {
        try { await refresh(); setNote("The values changed while you were reviewing. The list is refreshed; review the latest values before approving."); }
        catch { setProblem("The values changed, and the latest list couldn't load. Try Refresh before approving."); }
      } else {
        // A response can fail after a save. Reload what was actually committed
        // instead of leaving every old suggestion looking unapproved.
        try { await refresh(); }
        catch { /* Keep the error and retry the saved state on the next refresh. */ }
        setProblem(error.message || "I couldn't confirm every approval. The latest saved items are shown; use Refresh to check again.");
      }
    }
    finally { setSaving(false); }
  }
  async function decideStep(step, approve) {
    setSaving(true); setProblem(""); setNote("");
    try {
      const result = await apiRequest(`/businesses/${encodeURIComponent(businessId)}/agent/readiness-items/${item.topic}/${encodeURIComponent(item.case_id)}/decision`, "POST", {code: step.code, revision: item.revision, approve},{timeoutMs:120000});
      setPanel(null); setEditor(null); setNote(result.message);
      if (result.card) { setHydrated(result.card); onUpdated?.(result.card); }
      if(result.card)window.dispatchEvent(new CustomEvent("ea:readiness-updated",{detail:{businessId,card:result.card}}));
    } catch (error) { setProblem(error.message || "That decision couldn't be saved. Review the latest values and try again."); }
    finally { setSaving(false); }
  }
  function reviewPanel(target, draft, key) {
    if (panel?.key !== key) return null;
    if (!draft && (!target.has_values || !target.values?.length)) return null;
    if (panel.mode === "choose") return <div className="space-y-3 border-t border-slate-100 bg-slate-50 p-4" aria-label="Choose how to edit">
      <p className="font-medium">How would you like to edit this?</p><div className="flex flex-wrap gap-2">
        <ActionButton type="button" disabled={locked} onClick={() => edit(target, draft)} className={button}>I’ll edit it myself</ActionButton>
        <ActionButton type="button" disabled={locked} onClick={() => agentHelp(target, key, draft)} className={primary}>Help me edit this</ActionButton>
      </div><ActionButton type="button" onClick={() => setPanel({key,mode:"review"})} className="min-h-11 text-sm text-slate-500">Back to review</ActionButton></div>;
    const values = draft ? [{label: target.label, value: target.value}] : target.values || [];
    return <div className="space-y-4 border-t border-slate-100 bg-slate-50 p-4" aria-label="Review values">
      {target.review === "forecast" && target.forecast_table ? <div className="min-w-0 space-y-3">
        <p className="text-sm text-slate-700">Opening cash: <strong>{target.forecast_table.currency} {target.forecast_table.opening_cash ?? "Not entered"}</strong> · recorded {target.forecast_table.opening_cash_as_of || "date not entered"}</p>
        <p className="text-xs text-slate-600">Approving confirms these forecast inputs, including opening cash for its recorded date. The original source date is kept.</p>
        <p className="text-xs text-slate-500 sm:hidden">Swipe across to see all columns.</p>
        <div className="max-w-full overflow-x-auto rounded-lg border border-slate-200 bg-white" role="region" aria-label="Monthly cash forecast table" tabIndex={0}>
          <table className="w-full min-w-[430px] text-sm"><thead className="bg-slate-100 text-left text-slate-600"><tr>{["Month", `Receipts (${target.forecast_table.currency})`, `Payments (${target.forecast_table.currency})`, "Basis"].map(label=><th scope="col" key={label} className="whitespace-nowrap px-3 py-3 font-semibold">{label}</th>)}</tr></thead>
          <tbody>{target.forecast_table.months.map((row,index)=><tr key={row.month || index} className="border-t border-slate-100"><th scope="row" className="whitespace-nowrap px-3 py-3 text-left font-medium">{row.month || "Not entered"}</th><td className="whitespace-nowrap px-3 py-3 text-right tabular-nums">{row.receipts ?? "Not entered"}</td><td className="whitespace-nowrap px-3 py-3 text-right tabular-nums">{row.payments ?? "Not entered"}</td><td className="px-3 py-3">{row.basis || "Forecast"}</td></tr>)}</tbody>
          </table>
        </div>
      </div> : <dl className="space-y-3">{values.map((value, i) => <div key={value.path || i}><dt className="text-xs font-semibold text-slate-500">{value.label}</dt><dd className="mt-1 whitespace-pre-line break-words text-sm text-slate-800">{clean(value.value)}</dd></div>)}</dl>}
      {target.detail && <p className="text-sm text-slate-500">Still needed: {target.detail}</p>}
      {target.review === "documents" && <ActionButton type="button" disabled={locked} className={primary} onClick={() => {setPanel(null); void openPack(false);}}>Open documents to review</ActionButton>}
      <div className="sticky -bottom-4 flex flex-wrap gap-2 border-t bg-white py-4"><ActionButton type="button" disabled={locked} onClick={()=>draft?decide(target,true):decideStep(target,true)} className={primary}>{draft||target.values?.some(v=>v.draft)?"Adopt suggestion":"Approve"}</ActionButton><ActionButton type="button" disabled={locked} onClick={()=>draft?decide(target,false):decideStep(target,false)} className={button}>Reject</ActionButton><ActionButton type="button" disabled={locked} onClick={() => edit(target, draft)} className={button}>Edit</ActionButton><ActionButton type="button" disabled={locked} onClick={() => setPanel(null)} className={button}>Leave for now</ActionButton></div>
    </div>;
  }
  async function reviewUpdated() {
    try {
      await apiRequest(`${base}/assessments`, "POST", {});
      const subject = await apiRequest(base);
      setEditor(old => old ? { ...old, subject } : old);
      await refresh();
    } catch (error) { setProblem(error.message || "The review couldn't refresh. Try again."); }
  }
  const editorPanel = editor && <div className="space-y-4 rounded-xl border border-brand-200 bg-brand-50/30 p-4" aria-label="Update this item">
      {editor.review === "forecast" && <ForecastEditor businessId={businessId} feature={item.topic} subject={editor.subject} evidence={editor.subject.evidence} disabled={locked} onSaved={reviewUpdated} />}
      {editor.review === "documents" && <RequiredDocuments businessId={businessId} subject={editor.subject} onChanged={reviewUpdated} />}
      {(editor.review === "attestation" || editor.review === "evidence") && <>
        <EvidenceList startAdding={!editor.target.has_values} businessId={businessId} feature={item.topic} subject={editor.subject} checks={(editor.subject.profile_definition?.sections || []).find(s => [...(s.attest || []), ...(s.evidence || [])].includes(editor.code))?.evidence || []} onChanged={reviewUpdated} />
        {editor.review === "attestation" && editor.target.has_values && <Attestation businessId={businessId} feature={item.topic} subject={editor.subject} code={editor.code} onChanged={reviewUpdated} />}
      </>}
      {editor.fields.map(field => <Field key={field.key} field={field} data={editor.data} evidence={editor.subject.evidence} disabled={locked}
        idBase={`chat-${item.case_id}`} onChange={(path, value) => setEditor(old => ({ ...old, data: setPath(old.data, path, value), changes: setPath(old.changes, path, value) }))} />)}
      <div className="flex flex-wrap gap-2">{!editor.review && <ActionButton type="button" disabled={locked || !Object.keys(editor.changes).length} onClick={save} className={primary}>{saving ? "Saving…" : "Save changes"}</ActionButton>}
        {!editor.review && <ActionButton type="button" disabled={locked} onClick={() => agentHelp(editor.target, editor.key, editor.draft)} className={button}>Help me edit this</ActionButton>}
        <ActionButton type="button" disabled={locked} onClick={() => setEditor(null)} className={button}>{editor.review ? "Close review" : "Cancel"}</ActionButton></div>
    </div>;
  const selectedDraft=(item.drafts||[]).find(t=>keyFor(t,true)===panel?.key);
  const selected=selectedDraft||(item.items||[]).find(t=>keyFor(t)===panel?.key);
  const popupBody=editor?editorPanel:selected?reviewPanel(selected,!!selectedDraft,panel.key):null;
  const nextStep = item.items?.[0];
  const nextDraft = item.drafts?.[0];
  const populated = nextStep?.has_values && nextStep.values?.length > 0;
  const needsEvidence = nextStep && ["attestation", "evidence", "documents"].includes(nextStep.review);
  const canDraftNext = nextStep && !populated && !needsEvidence && nextStep.can_suggest !== false;
  const services = relatedServices((item.items || []).map(step => `${step.title || ""} ${step.detail || ""}`).join(" "));
  return <section data-readiness-tasks aria-label={item.title} className="w-full max-w-2xl space-y-4 rounded-2xl border border-slate-200 bg-white p-4 text-sm sm:p-5">
    <div className="flex items-start justify-between gap-3"><h3 className="text-base font-semibold text-slate-900">{item.title}</h3><ActionButton type="button" disabled={locked} aria-label="Refresh pending items" onClick={async () => { setSaving(true); setProblem(""); try { await refresh(); } catch (error) { setProblem(error.message || "The list couldn't refresh."); } finally { setSaving(false); } }} className="flex min-h-11 shrink-0 items-center rounded-lg px-2 text-xs font-semibold text-brand-700 hover:bg-brand-50">Refresh</ActionButton></div>
    {problem && !popupBody && <p role="alert" className="rounded-lg bg-rose-50 p-3 text-rose-700">{problem}</p>}
    {note && <p role="status" className="text-emerald-700">{note}</p>}
    {(nextStep || nextDraft) && <section aria-label="Improve readiness" className="space-y-3 rounded-xl border border-blue-200 bg-blue-50/60 p-4">
      <h4 className="font-semibold text-slate-900">Improve your readiness{typeof item.score === "number" && ` · ${item.score}/100`}</h4>
      {typeof item.score === "number" && item.score < READINESS_TARGET && <p className="text-slate-700">
        Aim for {READINESS_TARGET}/100. Start with the first outstanding item below and review the supporting evidence.
      </p>}
      <ActionButton type="button" disabled={locked} className={primary} onClick={() => {
        if (!nextStep) return openReview(nextDraft, true);
        if (populated) return openReview(nextStep);
        if (canDraftNext) return agentHelp(nextStep, keyFor(nextStep));
        if (nextStep.review === "documents" && item.pack) return openPack(false);
        return edit(nextStep);
      }}>{!nextStep || populated ? "Review the next item" : canDraftNext ? "Ask the agent to draft the next item" : "Add or review what’s needed"}</ActionButton>
      <p className="text-xs text-slate-600">Saving changes or reviewing evidence updates the score when the check criteria are met.</p>
    </section>}
    {onSend && services.length > 0 && <section aria-label="Related services" className="space-y-3 rounded-xl border border-slate-200 p-4">
      <h4 className="font-semibold text-slate-900">Related services</h4>
      {services.map(([, label, reason, prompt]) => <div key={label} className="flex flex-wrap items-center justify-between gap-2">
        <p className="min-w-0 flex-1 text-slate-600">{reason}</p>
        <ActionButton type="button" disabled={locked} className={button} onClick={() => onSend(prompt, { caseId: item.case_id })}>{label}</ActionButton>
      </div>)}
    </section>}
    {(item.approval_errors || item.draft_errors) && <aside role="status" className="space-y-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-amber-900">
      <p className="font-semibold">{item.approval_errors ? "Other valid suggestions were saved. These values need correction:" : "These suggestions need correction. Other suggestions can still be approved:"}</p>
      {Object.entries({...item.draft_errors,...item.approval_errors}).map(([path,message]) => {
        const draft = item.drafts?.find(value => value.path === path || path.startsWith(`${value.path}.`));
        const step = item.items?.find(value => value.values?.some(field => field.path === path));
        return <div key={path} className="flex flex-wrap items-center justify-between gap-2"><p>{String(message)}</p>{(draft || step) && <ActionButton type="button" className={button} disabled={locked} onClick={() => edit(draft || step, Boolean(draft))}>Edit {draft?.label || "these values"}</ActionButton>}</div>;
      })}
    </aside>}
    {packOpen && <ReadinessReviewDialog title="Pack documents" viewKey="pack" returnFocus={popupOpener.current} onClose={() => {setPackOpen(false); setPackSubject(null);}}>
      {packSubject ? <MaterialsPanel businessId={businessId} feature={item.topic} subject={packSubject} refreshKey={item.pack?.prepared} onChanged={() => void refresh()} /> : <div className="p-4">{problem ? <><p role="alert">{problem}</p><ActionButton type="button" className={button} onClick={openPack}>Try again</ActionButton></> : <p role="status" className="flex items-center gap-2"><span aria-hidden="true" className="h-4 w-4 animate-spin rounded-full border-2 border-brand-600 border-r-transparent" />Loading pack documents…</p>}</div>}
    </ReadinessReviewDialog>}
    {item.pack && <aside aria-label="Your pack status" className="rounded-xl border border-blue-200 bg-blue-50 p-4">
      <h4 className="font-semibold text-slate-900">{item.pack.title}{typeof item.score === "number" ? ` · ${item.score}/100` : ""}</h4>
      <p className="mt-2 text-sm text-slate-700">{item.pack.message}</p>
      {item.filling_included && <p className="mt-2 text-xs text-slate-600">Completing these drafts and preparing this pack is included in your paid preparation.</p>}
      {!!item.pack.documents?.length && <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-700">{item.pack.documents.map((doc,index)=><li key={index}>{doc.title} · {doc.status === "reviewed" ? "Reviewed" : "Draft to review"}</li>)}</ul>}
      {!!item.pack.missing?.length && <p className="mt-2 text-xs text-slate-600">Still to prepare: {item.pack.missing.join(", ")}.</p>}
      {fundingPackBelowThreshold && <div className="mt-3 text-sm text-slate-700">
        <p>Reach 50% funding readiness to prepare your pack. Use the agent to fill missing details from your saved business information, then review its suggestions.</p>
        <ActionButton type="button" disabled={locked || !onSend} className={`${button} mt-3`} onClick={() => onSend("Help me fill the missing funding readiness details for my current funding case using my saved business information. Show suggestions for review and ask me for anything missing.",{caseId:item.case_id})}>Use agent to fill missing details</ActionButton>
        {!!item.pack.documents?.length && <ActionButton type="button" disabled={locked} className={`${button} mt-3 ml-2`} onClick={openPack}>Open pack documents</ActionButton>}
      </div>}
      {!fundingPackBelowThreshold && /^\/(funding|launch)\//.test(item.pack.to || "") && <ActionButton type="button" disabled={locked} className={`${button} mt-3 inline-flex items-center`} onClick={openPack}>{item.pack.status === "preparing" ? "View documents being prepared" : ["not_prepared","partial","interrupted"].includes(item.pack.status) ? "Prepare pack documents" : "Open pack documents"}</ActionButton>}
    </aside>}
    {!!item.drafts?.length && <div className="space-y-3"><p className="text-sm font-medium text-slate-500">Ready for your review</p>
      {item.drafts.map((draft, i) => <article key={draft.path || i} aria-label={draft.label} className={cardStyle}>
        <div className={headerStyle}><h4 className="break-words font-semibold text-slate-900">{draft.label}</h4></div>
        <p className={bodyStyle} aria-label="Suggestion preview">{clean(draft.value).slice(0, 320)}{clean(draft.value).length > 320 ? "…" : ""}</p>
        {clean(draft.value).length > 320 && <p className="px-4 pb-3 text-xs text-slate-500">Review to see the full suggestion.</p>}
        <div className={footerStyle}>
          <ActionButton type="button" disabled={locked} onClick={() => openReview(draft,true)} className={button}>Review</ActionButton>
          <ActionButton type="button" disabled={locked} onClick={() => decide(draft, true)} className={primary}>Adopt suggestion</ActionButton>
          <ActionButton type="button" disabled={locked} onClick={() => decide(draft, false)} className="min-h-11 rounded-lg px-3 py-2 font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-50">Reject</ActionButton>
          {drafting === keyFor(draft,true) && <ThinkingProgress label="Working on this draft…" />}
          <span className="w-full text-xs text-slate-500 sm:ml-auto sm:w-auto">{draft.source || "Suggested by the agent"}</span>
        </div>
      </article>)}
    </div>}
    {!!item.items?.length && <ol className="space-y-3">{item.items.slice(0, showAll ? item.items.length : FOLDED).map((step, i) => <li key={i} className={cardStyle}>
      <div className={headerStyle}><h4 className="break-words font-semibold text-slate-900">{i + 1}. {step.title}</h4></div>
      {step.detail && <p className={bodyStyle}>{step.detail}</p>}
      {step.has_values && step.values?.length > 0 && <div className="space-y-2 px-4 pb-3 text-sm text-slate-700" aria-label="Available information">
        <p className="font-medium">{step.values.some(value => value.draft) ? "Proposed information to review" : "Saved information to review"}</p>
        {step.values.slice(0, 2).map((value,index) => <p key={index} className="break-words"><span className="font-medium">{value.label}: </span>{String(value.value).slice(0,240)}{String(value.value).length > 240 ? "…" : ""}</p>)}
        {(step.values.length > 2 || step.values.some(value => String(value.value).length > 240)) && <p className="text-slate-500">Review to see all the information.</p>}
      </div>}
      <div className={footerStyle}>
        {step.has_values && step.values?.length ? <>
          <ActionButton type="button" disabled={locked} onClick={() => openReview(step)} className={button}>Review</ActionButton>
          <ActionButton type="button" disabled={locked} onClick={() => decideStep(step,true)} className={primary}>{step.values.some(v=>v.draft)?"Adopt suggestion":"Approve"}</ActionButton>
          <ActionButton type="button" disabled={locked} onClick={() => decideStep(step,false)} className="min-h-11 rounded-lg px-3 py-2 font-semibold text-rose-700 hover:bg-rose-50">Reject</ActionButton>
        </> : <>
          {step.can_suggest!==false && !["attestation", "evidence", "documents"].includes(step.review) && <ActionButton type="button" disabled={locked} onClick={() => agentHelp(step, i)} className={primary}>{item.filling_included?"Complete included draft":"Help me fill this"}</ActionButton>}
          {step.manual_reason && <p className="w-full text-xs text-slate-600">{step.manual_reason}</p>}
          <ActionButton type="button" disabled={locked} onClick={() => edit(step)} className={button}>{step.review === "evidence" ? "Add evidence" : step.manual_action||"I’ll fill it myself"}</ActionButton>
        </>}
        {(drafting === i || drafting === keyFor(step)) && <><ThinkingProgress label="Working on this item…" /><ActionButton type="button" className={button} onClick={() => draftController.current?.abort()}>Stop drafting</ActionButton></>}
      </div>
    </li>)}</ol>}
    {item.items?.length > FOLDED && <ActionButton type="button" aria-expanded={showAll} onClick={() => setShowAll(v => !v)} className={button}>{showAll ? "Show fewer" : `Show all ${item.items.length} items`}</ActionButton>}
    {(!!item.drafts?.length || !!approvableSteps.length || approvalUnchanged) && <div className="border-t border-slate-200 pt-4">
      <ActionButton type="button" disabled={locked || approvalUnchanged || (!item.drafts?.length && !approvableSteps.length)} onClick={adoptAll} className={primary}>{saving ? "Saving…" : "Adopt and approve all"}</ActionButton>
      {approvalUnchanged && <p role="status" className="mt-2 text-sm text-emerald-700">Approval saved.</p>}
      <p className="mt-2 text-xs text-slate-500">Adopts the displayed suggestions and approves the populated review items, including your reviewer confirmations. Empty items and missing evidence remain pending.</p>
    </div>}
    {!item.items?.length && !item.drafts?.length && <p className="text-slate-500">No outstanding items on this check.</p>}

    {popupBody && <ReadinessReviewDialog title={editor?`Edit ${editor.target.label||(editor.target.values?.length===1?editor.target.values[0].label:editor.target.title)}`:selected.label||(selected.values?.length===1?selected.values[0].label:selected.title)} viewKey={editor?`edit:${editor.key}`:`${panel.key}:${panel.mode}`} returnFocus={popupOpener.current} busy={locked} onClose={()=>{setPanel(null);setEditor(null);}}>{problem&&<p role="alert" className="mb-4 rounded-lg bg-rose-50 p-3 text-rose-700">{problem}</p>}{saving&&<p role="status">Saving your decision and updating the remaining items…</p>}{popupBody}</ReadinessReviewDialog>}
  </section>;
}
