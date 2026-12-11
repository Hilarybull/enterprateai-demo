// Recommend work against current gaps, rather than advertising a fixed pair of services.
export function relatedServices(text) {
  const gaps=String(text || "").toLowerCase();
  return [
    [/cash|forecast|runway|break.even/, "Check my cash flow", "See whether your expected income covers your upcoming bills.", "Run a cash-flow scenario using my saved business figures and explain the remaining cash risks."],
    [/customer|traction|demand|interview|market evidence/, "Research my customers", "Find out who may buy from you and how to test their interest.", "Help me research customers and demand for the business or idea in this result. Draft a practical test for review, cite sources for research, and flag the evidence I still need."],
    [/pricing|price|margin|unit cost/, "Check my prices", "Check whether your prices cover costs and leave a profit.", "Review my pricing and margins using my saved products, sales and costs."],
    [/acquisition|sales channel|marketing/, "Find more customers", "Make a practical plan to reach customers and win sales.", "Help me plan how to win customers using my saved business information and current readiness gaps."],
    [/registration|compliance|legal/, "Check business requirements", "Check which registrations and rules apply to your business.", "Help me review my business registration and compliance requirements using my saved business location and activity."],
    [/supplier|procurement|stock/, "Find suppliers", "Find suppliers for the stock or services your business needs.", "Help me find suitable suppliers for my current business needs using my saved information."],
    [/capacity|delivery|operation|team|staffing/, "Check my delivery capacity", "Check whether your team and resources can handle the work.", "Help me test my operating capacity and delivery assumptions using saved business figures."],
    [/competition|competitor|market size/, "Research competitors", "See how similar businesses price and position their offers.", "Help me compare competitors for the business or idea in this result. Show which prices and offers are sourced and which still need checking."],
    [/milestone|business plan|growth plan/, "Plan the next milestone", "Turn your target into a milestone with a measure and a date.", "Draft the next measurable milestone using my saved goals and figures. Show it here for review before making changes."],
  ].filter(([pattern]) => pattern.test(gaps)).slice(0, 2);
}

export function servicePrompts(text) {
  return relatedServices(text).map(([, label, reason, prompt]) => ({ label, reason, prompt }));
}

export function workflowServicePrompts(run) {
  const outcome = run?.outcome || {};
  const suggested = servicePrompts([...(outcome.risks || []), ...(outcome.next_steps || []), ...(outcome.gaps || [])].join(" "));
  if (suggested.length) return suggested;
  const context = {
    idea_validation: "demand competitor",
    business_plan_draft: "milestone cash flow",
    sales_letter_draft: "sales channel",
    market_size: "demand pricing",
    price_test: "sales channel",
    risk_concentration: "customer cash flow",
    scenario_help: "runway",
    payment_followup: "cash flow",
    receipt_send: "cash flow",
    new_invoice: "cash flow",
    quote_to_cash: "cash flow",
    enquiry_to_quote: "pricing",
    launch_readiness: "milestone delivery",
    funding_readiness: "forecast traction",
  }[run?.workflow_key];
  return context ? servicePrompts(context) : [];
}

export function readinessApprovalReply(result, topic) {
  const card = result.card;
  const recommendations=relatedServices((card?.items || []).map(item => `${item.title || ""} ${item.detail || ""}`).join(" "));
  const content = [result.message || "Your approval has been saved.",
    typeof card?.score === "number" ? `Your ${topic} readiness score is now ${card.score}/100.` : "",
    card?.pack?.message || "",
    card ? `${card.items?.length || 0} readiness items and ${card.drafts?.length || 0} suggestions remain for review.` : "",
    ...recommendations.map(([, , reason]) => reason),
  ].filter(Boolean).join("\n\n");
  return {role:"assistant", at:new Date().toISOString(), content,
    cards:card ? [card] : [], prompts:recommendations.map(([, label, , prompt])=>({label,prompt}))};
}
