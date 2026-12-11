// The Agent's replies, laid out as a business document: headings, paragraphs, bullet and numbered lists, tables, quotes and
// emphasis. Built as React elements from the text (never read as HTML), so nothing in a reply can inject markup. Links are
// kept only to the app's own pages ("/…") and https sites; anything else stays as words.

const SAFE_LINK = /^(?:\/(?!\/)|https:\/\/)/;

function inline(text, keyBase = "i") {
  // **bold**, *italic* / _italic_, `code`, [label](url)
  const out = [];
  const rx = /(\*\*([^*]+?)\*\*)|(`([^`]+?)`)|(\[([^\]]+?)\]\(([^)\s]+?)\))|((^|[\s(])[*_]([^*_\s][^*_]*?)[*_](?=[\s.,;:!?)]|$))/g;
  let last = 0;
  let m;
  let n = 0;
  const s = String(text ?? "");
  while ((m = rx.exec(s))) {
    if (m.index > last) out.push(s.slice(last, m.index));
    const key = `${keyBase}-${n++}`;
    if (m[1]) out.push(<strong key={key} className="font-semibold text-slate-900 dark:text-white">{inline(m[2], key)}</strong>);
    else if (m[3]) out.push(<code key={key} className="rounded bg-slate-200/70 px-1 py-0.5 font-mono text-[0.9em] dark:bg-slate-700">{m[4]}</code>);
    else if (m[5]) {
      out.push(SAFE_LINK.test(m[7])
        ? <a key={key} href={m[7]} className="font-medium text-brand-700 underline underline-offset-2 hover:text-brand-800 dark:text-brand-300"
            {...(m[7].startsWith("https://") ? { target: "_blank", rel: "noreferrer noopener" } : {})}>{inline(m[6], key)}</a>
        : <span key={key}>{m[6]}</span>);
    } else if (m[8]) { if (m[9]) out.push(m[9]); out.push(<em key={key}>{m[10]}</em>); }
    last = m.index + m[0].length;
  }
  if (last < s.length) out.push(s.slice(last));
  return out;
}

const isTableRow = (line) => /^\s*\|.*\|\s*$/.test(line);
const isTableRule = (line) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(line);
const cells = (line) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
const BULLET = /^\s*[-*•]\s+(.*)$/;
const NUMBER = /^\s*(\d{1,3})[.)]\s+(.*)$/;
const HEADING = /^\s*(#{1,4})\s+(.*?)\s*#*\s*$/;
const numeric = (c) => /^[-−+]?\s*[£$€₦]?\s?-?[\d,]+(?:\.\d+)?\s*%?$|^[-−]?[£$€₦][\d,]+(?:\.\d+)?$/.test(String(c).replace(/\*\*/g, "").trim());

/** Splits the text into blocks: heading, table, list, quote, rule, paragraph. */
export function blocks(text) {
  const lines = String(text ?? "").replace(/\r\n?/g, "\n").split("\n");
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i += 1; continue; }
    const h = HEADING.exec(line);
    if (h) { out.push({ type: "heading", level: h[1].length, text: h[2] }); i += 1; continue; }
    if (/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)) { out.push({ type: "rule" }); i += 1; continue; }
    if (isTableRow(line) && i + 1 < lines.length && isTableRule(lines[i + 1])) {
      const head = cells(line);
      const rows = [];
      i += 2;
      while (i < lines.length && isTableRow(lines[i])) { rows.push(cells(lines[i])); i += 1; }
      out.push({ type: "table", head, rows });
      continue;
    }
    if (BULLET.test(line) || NUMBER.test(line)) {
      const ordered = !BULLET.test(line);
      const items = [];
      while (i < lines.length && (ordered ? NUMBER.test(lines[i]) : BULLET.test(lines[i]))) {
        const m = ordered ? NUMBER.exec(lines[i]) : BULLET.exec(lines[i]);
        const item = { text: ordered ? m[2] : m[1], start: ordered ? Number(m[1]) : undefined, sub: [] };
        i += 1;
        // a continuation line or an indented sub-bullet belongs to this item
        while (i < lines.length && lines[i].trim() && /^\s{2,}/.test(lines[i]) && !HEADING.test(lines[i])) {
          const sub = BULLET.exec(lines[i]) || NUMBER.exec(lines[i]);
          if (sub) item.sub.push(sub[sub.length - 1]);
          else item.text += " " + lines[i].trim();
          i += 1;
        }
        items.push(item);
      }
      out.push({ type: ordered ? "ol" : "ul", items, start: items[0]?.start });
      continue;
    }
    if (/^\s*>\s?/.test(line)) {
      const quote = [];
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) { quote.push(lines[i].replace(/^\s*>\s?/, "")); i += 1; }
      out.push({ type: "quote", text: quote.join("\n") });
      continue;
    }
    const para = [];
    while (i < lines.length && lines[i].trim() && !HEADING.test(lines[i]) && !BULLET.test(lines[i]) && !NUMBER.test(lines[i])
           && !(isTableRow(lines[i]) && i + 1 < lines.length && isTableRule(lines[i + 1])) && !/^\s*>/.test(lines[i])) {
      para.push(lines[i].trim());
      i += 1;
    }
    out.push({ type: "p", lines: para });
  }
  return out;
}

const HEAD_CLASS = { 1: "text-[17px]", 2: "text-[16px]", 3: "text-[15px]", 4: "text-[15px]" };

export default function Markdown({ text, className = "" }) {
  const parts = blocks(text);
  return (
    <div className={`space-y-2.5 break-words text-[15px] leading-relaxed ${className}`} data-markdown>
      {parts.map((b, k) => {
        if (b.type === "heading") {
          const Tag = `h${Math.min(6, b.level + 2)}`;
          return <Tag key={k} className={`${HEAD_CLASS[b.level] || "text-[15px]"} font-semibold text-slate-900 dark:text-white ${k ? "pt-1" : ""}`}>{inline(b.text, `h${k}`)}</Tag>;
        }
        if (b.type === "rule") return <hr key={k} className="border-slate-200 dark:border-slate-700" />;
        if (b.type === "quote") return <blockquote key={k} className="border-l-4 border-brand-300 pl-3 text-slate-700 dark:border-brand-700 dark:text-slate-200">{inline(b.text, `q${k}`)}</blockquote>;
        if (b.type === "table") {
          const right = b.head.map((_h, c) => b.rows.length > 0 && b.rows.every((r) => !r[c] || numeric(r[c])));
          return (
            <div key={k} className="-mx-1 overflow-x-auto" data-markdown-table>
              <table className="min-w-full border-collapse text-[13.5px]">
                <thead><tr>{b.head.map((h, c) => <th key={c} scope="col" className={`border-b border-slate-300 px-2.5 py-1.5 font-semibold text-slate-700 dark:border-slate-600 dark:text-slate-200 ${right[c] ? "text-right" : "text-left"}`}>{inline(h, `th${k}${c}`)}</th>)}</tr></thead>
                <tbody>{b.rows.map((r, j) => (
                  <tr key={j} className="border-b border-slate-200 last:border-0 dark:border-slate-700">
                    {b.head.map((_h, c) => <td key={c} className={`px-2.5 py-1.5 align-top ${right[c] ? "text-right tabular-nums" : ""}`}>{inline(r[c] ?? "", `td${k}${j}${c}`)}</td>)}
                  </tr>))}</tbody>
              </table>
            </div>
          );
        }
        if (b.type === "ul" || b.type === "ol") {
          const List = b.type;
          return (
            <List key={k} start={b.type === "ol" && b.start > 1 ? b.start : undefined}
              className={`space-y-1 pl-5 ${b.type === "ol" ? "list-decimal" : "list-disc"} marker:text-slate-400`}>
              {b.items.map((it, j) => (
                <li key={j} className="pl-0.5">{inline(it.text, `l${k}${j}`)}
                  {it.sub.length > 0 && <ul className="mt-1 list-[circle] space-y-0.5 pl-5">{it.sub.map((s, x) => <li key={x}>{inline(s, `s${k}${j}${x}`)}</li>)}</ul>}
                </li>))}
            </List>
          );
        }
        return <p key={k}>{b.lines.map((l, j) => <span key={j}>{j > 0 && <br />}{inline(l, `p${k}${j}`)}</span>)}</p>;
      })}
    </div>
  );
}
