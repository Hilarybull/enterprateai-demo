// Presentation metadata is never part of the visible, copied or spoken reply.
export function replyMarkup(value) {
  const actions = [];
  const links = [];
  let text = String(value || "").replace(/<invoke\s+name=["']quick_actions["']\s*>([\s\S]*?)(?:<\/invoke>|$)/gi, (_, body) => {
    const parameter = body.match(/<parameter\s+name=["']actions["']\s*>([\s\S]*?)(?:<\/parameter>|$)/i);
    try {
      const values = JSON.parse(parameter?.[1] || "null");
      if (Array.isArray(values)) actions.push(...values.filter(x => typeof x === "string"));
    } catch { /* Hide incomplete metadata too. */ }
    return "";
  }).replace(/<quick_actions>([\s\S]*?)(?:<\/quick_actions>|$)/gi, (_, body) => {
    actions.push(...body.split("\n").map(x => x.replace(/^\s*(?:[-*•]|\d+[.)])\s*/, "")));
    return "";
  }).trim();
  const options = [];
  text = text.replace(/<reply_options>([\s\S]*?)(?:<\/reply_options>|$)/gi, (_, body) => {
    options.push(...body.split("\n").map(x => x.replace(/^\s*(?:[-*•]|\d+[.)])\s*/, "")));
    return "";
  }).trim();
  text = text.replace(/\[([^\]]+)\]\(([^\s)]+)\)/g, (raw,label,to) => {
    if (!/^(?:\/(?!\/)|https?:\/\/)/i.test(to)) return label;
    const internal = /^\/(?!\/)/.test(to);
    const pack = /^\/(funding|launch)\/[^/?]+\?tab=documents/.exec(to);
    const name = pack ? `Open ${pack[1]} pack` : /^(here|this|link)$/i.test(label.trim()) ? "Open details" : label.trim();
    links.push({label:name,to});
    return pack ? `${pack[1] === "funding" ? "Funding" : "Launch"} pack` : label;
  });
  const answersQuestion = options.some(x => x.trim());
  const choices = answersQuestion ? options : text.includes("?") ? [] : actions;
  return { text, links, answersQuestion, prompts: [...new Set(choices.map(x => x.trim()).filter(x => x && !/[<>]/.test(x)))].slice(0, 3)
    .map(x => ({ label: x.slice(0, 80), prompt: x.slice(0, 300) })) };
}
