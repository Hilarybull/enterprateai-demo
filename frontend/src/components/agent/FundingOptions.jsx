import ActionButton from "../ActionButton";

export default function FundingOptions({ item, onSend, busy }) {
  const routes = { loan: "Loans", grant: "Grants", equity: "Equity investment" };
  const caseName=item.case_title || "my current funding case";
  return <section aria-label="Funding options" className="w-full max-w-2xl space-y-3">
    <h3 className="text-base font-semibold text-slate-900">{item.title || "Funding options for your business"}</h3>
    {!!item.routes?.length && <p className="text-sm text-slate-500">{item.routes.map(route => routes[route] || route).join(" · ")}</p>}
    {!item.options?.length && <p className="rounded-xl border border-slate-200 bg-white p-4 text-sm text-slate-600">{item.message || "No funding options with a checked source were found for this case. Ask me to search again."}</p>}
    {!item.options?.length && onSend && <div className="space-y-3 rounded-xl border border-blue-100 bg-blue-50 p-4 text-sm text-slate-700">
      <p>No verified match from this search does not mean no funding is available. Try a broader search, or review the amount, timing and eligibility before choosing another route.</p>
      <div className="flex flex-wrap gap-2">{[
        ["Find other funding options",`Search for funding options again for ${caseName}. Broaden the search to suitable lenders, grants and investment alternatives. Use my saved country, sector and funding needs; show verified sources and explain any eligibility limits.`],
        ["Check funding requirements",`Review the eligibility gaps for ${caseName} and suggest the most useful next action using my saved business information.`],
        ["Try a smaller funding amount",`Help me test a smaller or phased funding requirement for ${caseName} using my saved cash forecast and stock plans. Show proposed scenarios for review without changing my case.`],
      ].map(([label,prompt])=><ActionButton key={label} type="button" disabled={busy} className="min-h-11 rounded-lg border border-blue-200 bg-white px-3 py-2 font-medium text-blue-700" onClick={()=>onSend(prompt,{caseId:item.case_id})}>{label}</ActionButton>)}</div>
    </div>}
    <div className="grid min-w-0 gap-3 sm:grid-cols-2">{(item.options || []).map((option, i) => <article key={i} className="flex min-w-0 flex-col gap-3 rounded-xl border border-slate-200 bg-white p-4">
      <span className="text-xs font-semibold text-brand-600">{routes[option.route] || "Funding option"}</span>
      <h4 className="break-words font-semibold text-slate-900">{option.title}</h4>
      {option.fit && <p className="text-xs font-medium text-slate-500">{option.fit} fit</p>}
      {option.text && <p className="break-words text-sm leading-6 text-slate-700">{option.text}</p>}
      {option.why && <p className="text-sm text-slate-500">{option.why}</p>}
      {option.site && <p className="break-words text-xs text-slate-500">Source: {option.site}</p>}
      {/^https?:\/\//i.test(option.url || "") && <a href={option.url} target="_blank" rel="noopener noreferrer" className="mt-auto inline-flex min-h-11 items-center justify-center rounded-lg bg-brand-600 px-3 py-2 text-center text-sm font-semibold text-white">View funding source ↗</a>}
    </article>)}</div>
    {onSend && item.case_id && <div className="space-y-2 rounded-xl border border-blue-100 bg-blue-50 p-4 text-sm text-slate-700">
      <p>Work through the missing evidence and draft what you can before applying.</p>
      <ActionButton type="button" disabled={busy} className="min-h-11 rounded-lg border border-blue-200 bg-white px-3 py-2 font-medium text-blue-700"
        onClick={() => onSend(`Show me what to improve for ${caseName}.`, { readinessList: { topic: "funding", caseId: item.case_id } })}>Improve funding readiness</ActionButton>
    </div>}
  </section>;
}
