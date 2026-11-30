import useActionProgress from "../lib/useActionProgress";

/** Native styling with shared progress feedback for actions in chat cards. */
export default function ActionButton({ children, onClick, busyLabel, disabled, type = "button", ...props }) {
  const { pending, label, click } = useActionProgress(onClick, children, busyLabel);
  return <button {...props} type={type} onClick={click} disabled={disabled || pending} aria-busy={pending || undefined}>
    {pending ? <span className="inline-flex items-center gap-2"><span aria-hidden="true" className="h-4 w-4 shrink-0 animate-spin rounded-full border-2 border-current border-r-transparent" />{label}</span> : children}
  </button>;
}
