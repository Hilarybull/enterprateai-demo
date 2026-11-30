import { useRef, useState } from "react";

export default function useActionProgress(onClick, children, busyLabel) {
  const [pending, setPending] = useState(false);
  const running = useRef(false);
  const text = typeof children === "string" ? children : "";
  const label = busyLabel || (/(?:…|\.\.\.)$/.test(text) ? text : /download/i.test(text) ? "Downloading…" : /mark.*review|back to draft/i.test(text) ? "Saving review…" : /open|view|review/i.test(text) ? "Opening…" : /save/i.test(text) ? "Saving…" : /prepar|generat/i.test(text) ? "Preparing…" : /approv|adopt/i.test(text) ? "Applying…" : /search/i.test(text) ? "Searching…" : /refresh|retry|load/i.test(text) ? "Loading…" : "Working…");
  async function click(event) {
    if (running.current) return;
    const result = onClick?.(event);
    if (result && typeof result.then === "function") {
      running.current = true;
      setPending(true);
      try { await result; } finally { running.current = false; setPending(false); }
    }
  }
  return { pending, label, click };
}
