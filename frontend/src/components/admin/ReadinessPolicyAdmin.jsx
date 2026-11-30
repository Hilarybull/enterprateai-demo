import {useEffect,useState} from "react";
import {apiRequest} from "../../api/client";
export default function ReadinessPolicyAdmin(){
 const [policy,setPolicy]=useState(null),[error,setError]=useState(""),[saved,setSaved]=useState(false),[busy,setBusy]=useState(false);
 useEffect(()=>{apiRequest("/admin/agent/readiness-policy").then(setPolicy).catch(()=>setError("Drafting settings could not load."));},[]);
 async function save(){setBusy(true);setError("");setSaved(false);try{setPolicy(await apiRequest("/admin/agent/readiness-policy","PUT",policy));setSaved(true);}catch(e){setError(e.message);}finally{setBusy(false);}}
 return <section className="rounded-2xl border border-slate-200 bg-white p-5"><h2 className="font-semibold">Agent filling and suggestions</h2><p className="mt-1 text-sm text-slate-500">Applies to funding and launch readiness. Users adopt suggestions themselves; evidence and reviewer confirmations are never invented.</p>
 {policy && <div className="mt-4 grid gap-4 sm:grid-cols-2"><label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={policy.suggestions_enabled} onChange={e=>{setPolicy({...policy,suggestions_enabled:e.target.checked});setSaved(false);}}/>Offer AI suggestions</label>
 <label className="text-sm">Sources allowed for drafts<select aria-label="Drafting mode" className="mt-1 w-full rounded-xl border border-slate-200 p-2" value={policy.drafting_mode} onChange={e=>{setPolicy({...policy,drafting_mode:e.target.value});setSaved(false);}}><option value="records_only">Business records only</option><option value="sourced_research">Records and sourced research</option><option value="labelled_estimates">Records, research and labelled estimates</option></select></label>
 <button type="button" disabled={busy} onClick={save} className="min-h-11 rounded-xl bg-indigo-600 px-4 py-2 font-semibold text-white disabled:opacity-50">{busy?"Saving…":"Save drafting settings"}</button></div>}
 {saved && <p role="status" className="mt-3 text-sm text-emerald-700">Drafting settings saved.</p>}{error && <p role="alert" className="mt-3 text-sm text-rose-700">{error}</p>}
 <p className="mt-4 text-xs text-slate-500">Monday messages are controlled separately under Emails → Monday claim reminders.</p></section>;
}
