import { useState } from "react";
import { apiRequest } from "../../api/client";
import ActionButton from "../ActionButton";

const button = "min-h-11 rounded-lg border border-brand-300 px-3 py-2 text-sm font-semibold text-brand-700 disabled:opacity-50";
const fieldLabel = (field) => field.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());

export default function IdeaInputReview({ businessId, draftId, busy }) {
  const [suggestions, setSuggestions] = useState([]);
  const [selected, setSelected] = useState([]);
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState("");
  const path = `/businesses/${encodeURIComponent(businessId)}/agent-drafts/${encodeURIComponent(draftId)}/idea-inputs`;

  async function suggest() {
    setSaving(true);
    setStatus("");
    try {
      const result = await apiRequest(path, "POST", {}, { timeoutMs: 60000 });
      setSuggestions(result.suggestions || []);
      setSelected((result.suggestions || []).map(({step, field}) => `${step}.${field}`));
      if (!result.suggestions?.length) setStatus("No additional drafts are available. Review your form or add supporting evidence.");
    } catch (error) {
      setStatus(error.message || "Suggestions couldn't load. Try again.");
    } finally {
      setSaving(false);
    }
  }

  async function adopt() {
    setSaving(true);
    setStatus("");
    const fields = {};
    for (const {step, field, value} of suggestions) {
      if (selected.includes(`${step}.${field}`)) (fields[step] ||= {})[field] = value;
    }
    try {
      const result = await apiRequest(path, "POST", { fields });
      setSuggestions([]);
      setSelected([]);
      setStatus(result.adopted?.length ? "Your selected inputs are saved. Open the form to review them before your next validation." : "Those fields already have values. Open the form to review them.");
    } catch (error) {
      setStatus(error.message || "The inputs couldn't be saved. Try again.");
    } finally {
      setSaving(false);
    }
  }

  return <div className="space-y-2">
    {!suggestions.length && <ActionButton type="button" className={button} disabled={busy || saving} onClick={suggest}>{saving ? "Drafting fields…" : "Suggest missing form inputs"}</ActionButton>}
    {!!suggestions.length && <fieldset className="space-y-2 rounded-lg border border-slate-200 p-3">
      <legend className="px-1 text-sm font-semibold">Review suggested form inputs</legend>
      {suggestions.map(({step, field, value}) => {
        const key = `${step}.${field}`;
        return <label key={key} className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-1" checked={selected.includes(key)} disabled={saving}
            onChange={(event) => setSelected(current => event.target.checked ? [...current, key] : current.filter(item => item !== key))} />
          <span className="min-w-0 break-words"><span className="block font-semibold">{fieldLabel(field)}</span>{Array.isArray(value) ? value.join(", ") : value}</span>
        </label>;
      })}
      <ActionButton type="button" className={button} disabled={busy || saving || !selected.length} onClick={adopt}>{saving ? "Saving…" : "Adopt selected inputs"}</ActionButton>
    </fieldset>}
    {status && <p role="status" className="text-sm text-slate-600">{status}</p>}
  </div>;
}
