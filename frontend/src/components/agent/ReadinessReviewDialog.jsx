import { useEffect, useId, useRef } from "react";
import { createPortal } from "react-dom";

export default function ReadinessReviewDialog({ title, viewKey, returnFocus, busy, onClose, children }) {
  const titleId = useId();
  const dialog = useRef(null);
  const scroll = useRef(null);
  useEffect(() => {
    const opener = returnFocus || document.activeElement;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = overflow;
      if (opener?.isConnected) opener.focus({ preventScroll: true });
    };
  }, []);
  useEffect(() => {
    dialog.current?.focus({ preventScroll: true });
    if (scroll.current) scroll.current.scrollTop = 0;
  }, [viewKey]);
  function keyDown(event) {
    if (event.key === "Escape") {
      event.stopPropagation();
      if (!busy) onClose();
    }
    if (event.key !== "Tab") return;
    const controls = [...dialog.current.querySelectorAll('button:not(:disabled), a[href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex="0"]')]
      .filter(element => !element.hidden && element.getAttribute("aria-hidden") !== "true" && element.getClientRects().length);
    const first = controls[0], last = controls.at(-1);
    if (!first) { event.preventDefault(); return; }
    if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog.current)) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && (document.activeElement === last || document.activeElement === dialog.current)) { event.preventDefault(); first.focus(); }
  }
  return createPortal(<div className="fixed inset-0 z-[80] flex items-center justify-center bg-slate-950/50 p-2 sm:p-6" onKeyDown={keyDown}>
    <div ref={dialog} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1}
      className="flex max-h-[calc(100dvh-1rem)] w-full min-w-0 max-w-4xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white text-sm shadow-2xl outline-none sm:max-h-[calc(100dvh-3rem)]">
      <header className="flex shrink-0 items-start justify-between gap-3 border-b border-slate-200 px-4 py-3 sm:px-6 sm:py-4">
        <div className="min-w-0"><p className="mb-1 text-xs font-medium text-slate-500">Your place in the conversation is saved</p><h2 id={titleId} className="break-words text-lg font-semibold text-slate-900">{title}</h2></div>
        <button type="button" aria-label="Close item popup" disabled={busy} onClick={onClose} className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-slate-500 hover:bg-slate-100 disabled:opacity-50">
          <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
        </button>
      </header>
      <div ref={scroll} className="min-h-0 overflow-y-auto overscroll-contain p-4 [overflow-wrap:anywhere] sm:p-6" data-review-scroll>{children}</div>
    </div>
  </div>, document.body);
}
