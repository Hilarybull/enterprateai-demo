import useActionProgress from "../lib/useActionProgress";

export default function Button({
  variant = "primary",
  size = "md",
  className = "",
  children,
  onClick,
  busyLabel,
  loading = false,
  ...props
}) {
  const { pending, label, click } = useActionProgress(onClick, children, busyLabel);
  const working = loading || pending;
  const base =
    "inline-flex items-center justify-center gap-2 rounded-xl font-medium shadow-sm transition focus:outline-none focus:ring-2 focus:ring-brand-200 disabled:cursor-not-allowed disabled:opacity-60";

  const sizes =
    size === "sm"
      ? "px-3 py-1.5 text-xs"
      : size === "lg"
        ? "px-5 py-3 text-base"
        : "px-4 py-2.5 text-sm";

  const styles =
    variant === "secondary"
      ? "border border-slate-200 bg-white text-slate-800 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
      : variant === "danger"
        ? "bg-rose-600 text-white hover:bg-rose-700 focus:ring-rose-200"
        : variant === "success"
          ? "bg-emerald-600 text-white hover:bg-emerald-700 focus:ring-emerald-200"
          : variant === "ghost"
            ? "bg-transparent text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800 shadow-none"
            : "bg-gradient-to-r from-brand-600 to-accent-600 text-white hover:from-brand-700 hover:to-accent-700";

  return (
    <button
      {...props}
      onClick={click}
      disabled={props.disabled || working}
      aria-busy={working || undefined}
      className={`${base} ${sizes} ${styles} ${className}`}
    >{working ? <><span aria-hidden="true" className="h-4 w-4 shrink-0 animate-spin rounded-full border-2 border-current border-r-transparent" />{label}</> : children}</button>
  );
}
