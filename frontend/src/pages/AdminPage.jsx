import { safeHtml } from "../lib/safeHtml";
import ResearchDiagnostics from "../components/admin/ResearchDiagnostics";
import { createPortal } from "react-dom";
import { alertDialog } from "../lib/dialog";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useAuthStore } from "../store/auth";
import { apiRequest } from "../api/client";
import { EXTRA_GRANTS, MODULES, FEATURES } from "../lib/permissions";
import { normalisePlanKey, planLabel } from "../lib/plans";
import logoUrl from "../enterprate-logo.png";
import ConfirmDialog from "../components/ConfirmDialog";
import AdminClaims from "../components/marketplace/AdminClaims";
import TenderSyncAdmin from "../components/admin/TenderSyncAdmin";
import ActivationAdmin from "../components/admin/ActivationAdmin";
import SimulationAccuracyAdmin from "../components/admin/SimulationAccuracyAdmin";
import EmailsAdmin from "../components/admin/EmailsAdmin";
import DiscountsAdmin from "../components/admin/DiscountsAdmin";
import AgentSpend from "../components/admin/AgentSpend";
import ReadinessPolicyAdmin from "../components/admin/ReadinessPolicyAdmin";
import { ADMIN_NAV, AdminDateFilter, AdminDrawer, AdminHeader, AdminInsight, AdminSidebar, AdminTable, KpiTile, weeklySeries } from "../components/admin/AdminUI";
import { moderatorAccess } from "../lib/directory";

function fmtAdminDate(iso) {
  if (!iso) return null;
  const d = new Date(iso);
  if (isNaN(d)) return null;
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

const ADMIN_EMAIL = "tech.support@enterprateai.com";

// ── Icons ─────────────────────────────────────────────────────────────────────

function TrashIcon() {
  return (
    <svg viewBox="0 0 20 20" fill="currentColor" className="h-4 w-4">
      <path fillRule="evenodd" d="M8.75 1A2.75 2.75 0 006 3.75v.443c-.795.077-1.584.176-2.365.298a.75.75 0 10.23 1.482l.149-.022.841 10.518A2.75 2.75 0 007.596 19h4.807a2.75 2.75 0 002.742-2.53l.841-10.52.149.023a.75.75 0 00.23-1.482A41.03 41.03 0 0014 4.193V3.75A2.75 2.75 0 0011.25 1h-2.5zM10 4c.84 0 1.673.025 2.5.075V3.75c0-.69-.56-1.25-1.25-1.25h-2.5c-.69 0-1.25.56-1.25 1.25v.325C8.327 4.025 9.16 4 10 4zM8.58 7.72a.75.75 0 00-1.5.06l.3 7.5a.75.75 0 101.5-.06l-.3-7.5zm4.34.06a.75.75 0 10-1.5-.06l-.3 7.5a.75.75 0 101.5.06l.3-7.5z" clipRule="evenodd" />
    </svg>
  );
}

function EyeIcon() {
  return (
    <svg viewBox="0 0 20 20" fill="currentColor" className="h-4 w-4">
      <path d="M10 12.5a2.5 2.5 0 100-5 2.5 2.5 0 000 5z" />
      <path fillRule="evenodd" d="M.664 10.59a1.651 1.651 0 010-1.186A10.004 10.004 0 0110 3c4.257 0 7.893 2.66 9.336 6.41.147.381.146.804 0 1.186A10.004 10.004 0 0110 17c-4.257 0-7.893-2.66-9.336-6.41zM14 10a4 4 0 11-8 0 4 4 0 018 0z" clipRule="evenodd" />
    </svg>
  );
}

function XIcon({ className = "h-4 w-4" }) {
  return (
    <svg viewBox="0 0 20 20" fill="currentColor" className={className}>
      <path d="M6.28 5.22a.75.75 0 00-1.06 1.06L8.94 10l-3.72 3.72a.75.75 0 101.06 1.06L10 11.06l3.72 3.72a.75.75 0 101.06-1.06L11.06 10l3.72-3.72a.75.75 0 00-1.06-1.06L10 8.94 6.28 5.22z" />
    </svg>
  );
}

// eslint-disable-next-line no-unused-vars
function RefreshIcon() {
  return (
    <svg viewBox="0 0 20 20" fill="currentColor" className="h-4 w-4">
      <path fillRule="evenodd" d="M15.312 11.424a5.5 5.5 0 01-9.201 2.466l-.312-.311h2.433a.75.75 0 000-1.5H3.989a.75.75 0 00-.75.75v4.242a.75.75 0 001.5 0v-2.43l.31.31a7 7 0 0011.712-3.138.75.75 0 00-1.449-.39zm1.23-3.723a.75.75 0 00.219-.53V2.929a.75.75 0 00-1.5 0V5.36l-.31-.31A7 7 0 003.239 8.188a.75.75 0 101.448.389A5.5 5.5 0 0113.89 6.11l.311.31h-2.432a.75.75 0 000 1.5h4.243a.75.75 0 00.53-.219z" clipRule="evenodd" />
    </svg>
  );
}

function BanIcon() {
  return (
    <svg viewBox="0 0 20 20" fill="currentColor" className="h-4 w-4">
      <path fillRule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zM8.28 7.22a.75.75 0 00-1.06 1.06L8.94 10l-1.72 1.72a.75.75 0 101.06 1.06L10 11.06l1.72 1.72a.75.75 0 101.06-1.06L11.06 10l1.72-1.72a.75.75 0 00-1.06-1.06L10 8.94 8.28 7.22z" clipRule="evenodd" />
    </svg>
  );
}

function DownloadIcon() {
  return (
    <svg viewBox="0 0 20 20" fill="currentColor" className="h-4 w-4">
      <path d="M10.75 2.75a.75.75 0 00-1.5 0v8.614L6.295 8.235a.75.75 0 10-1.09 1.03l4.25 4.5a.75.75 0 001.09 0l4.25-4.5a.75.75 0 00-1.09-1.03l-2.955 3.129V2.75z" />
      <path d="M3.5 12.75a.75.75 0 00-1.5 0v2.5A2.75 2.75 0 004.75 18h10.5A2.75 2.75 0 0018 15.25v-2.5a.75.75 0 00-1.5 0v2.5c0 .69-.56 1.25-1.25 1.25H4.75c-.69 0-1.25-.56-1.25-1.25v-2.5z" />
    </svg>
  );
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function formatDate(iso) {
  if (!iso) return "—";
  return new Date(iso).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

function formatDateTime(iso) {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(undefined, { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

function downloadCSV(rows, columns, filename) {
  const header = columns.map((c) => `"${c.label}"`).join(",");
  const body = rows.map((row) =>
    columns.map((c) => {
      const val = row[c.key] ?? "";
      return `"${String(val).replace(/"/g, '""')}"`;
    }).join(",")
  );
  const csv = [header, ...body].join("\n");
  const blob = new Blob([csv], { type: "text/csv" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

// ── Small components ──────────────────────────────────────────────────────────

function StatusBadge({ status }) {
  const cls =
    status === "accepted" ? "bg-emerald-100 text-emerald-700"
    : status === "pending" ? "bg-amber-100 text-amber-700"
    : status === "revoked" ? "bg-slate-100 text-slate-500 line-through"
    : "bg-slate-100 text-slate-500";
  return (
    <span className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-semibold ${cls}`}>
      {status || "—"}
    </span>
  );
}

function ProfileSection({ title, children }) {
  const hasContent = Array.isArray(children)
    ? children.some((c) => c && c.props && (c.props.value || c.props.children))
    : !!children;
  if (!hasContent) return null;
  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 bg-slate-50">
      <div className="border-b border-slate-200 bg-slate-100 px-3 py-1.5">
        <span className="text-[10px] font-bold uppercase tracking-wide text-slate-500">{title}</span>
      </div>
      {children}
    </div>
  );
}

function ProfileRow({ label, value, long = false, italic = false }) {
  if (!value && value !== 0) return null;
  return (
    <div className="flex items-start gap-2 border-b border-slate-100 px-3 py-2 last:border-0">
      <span className="w-24 shrink-0 pt-px text-[10px] font-semibold uppercase tracking-wide text-slate-400">{label}</span>
      <span className={`min-w-0 break-words text-[12px] leading-relaxed ${italic ? "italic text-slate-500" : "text-slate-800"} ${long ? "whitespace-pre-wrap" : ""}`}>{value}</span>
    </div>
  );
}

function PermBadge({ type }) {
  const cls = type === "module" ? "bg-brand-100 text-brand-700"
    : type === "feature" ? "bg-violet-100 text-violet-700"
    : "bg-slate-100 text-slate-500";
  return (
    <span className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-semibold ${cls}`}>
      {type || "—"}
    </span>
  );
}

function ActionBtn({ onClick, title, variant = "danger", disabled = false }) {
  const cls = variant === "danger"
    ? "text-rose-400 hover:text-rose-600 hover:bg-rose-50"
    : variant === "warn"
    ? "text-amber-400 hover:text-amber-600 hover:bg-amber-50"
    : "text-slate-400 hover:text-slate-600 hover:bg-slate-100";
  return (
    <button
      type="button"
      title={title}
      disabled={disabled}
      onClick={onClick}
      className={`flex h-7 w-7 items-center justify-center rounded-lg transition disabled:opacity-30 ${cls}`}
    >
      {variant === "danger" ? <TrashIcon /> : variant === "warn" ? <BanIcon /> : <EyeIcon />}
    </button>
  );
}

function SearchBar({ value, onChange, placeholder = "Search…" }) {
  return (
    <div className="relative w-full sm:w-auto sm:min-w-[180px] sm:max-w-xs">
      <svg viewBox="0 0 20 20" fill="currentColor" className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400">
        <path fillRule="evenodd" d="M9 3.5a5.5 5.5 0 100 11 5.5 5.5 0 000-11zM2 9a7 7 0 1112.452 4.391l3.328 3.329a.75.75 0 11-1.06 1.06l-3.329-3.328A7 7 0 012 9z" clipRule="evenodd" />
      </svg>
      <input
        type="text"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        className="w-full rounded-xl border border-slate-200 bg-slate-50 py-2 pl-8 pr-3 text-[13px] text-slate-800 placeholder-slate-400 outline-none focus:border-brand-300 focus:ring-2 focus:ring-brand-100 transition"
      />
      {value && (
        <button type="button" onClick={() => onChange("")} className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600">
          <XIcon className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
}

// ── Toast notification ────────────────────────────────────────────────────────

function Toast({ toast, onDismiss }) {
  if (!toast) return null;
  return (
    <div className={`fixed bottom-5 right-5 z-50 flex items-center gap-3 rounded-2xl border px-4 py-3 shadow-lg transition-all ${
      toast.kind === "error"
        ? "border-rose-200 bg-rose-50 text-rose-700"
        : "border-emerald-200 bg-emerald-50 text-emerald-700"
    }`}>
      <span className="text-sm font-medium">{toast.msg}</span>
      <button type="button" onClick={onDismiss} className="ml-1 opacity-60 hover:opacity-100">
        <XIcon className="h-3.5 w-3.5" />
      </button>
    </div>
  );
}

// ── Confirm modal ─────────────────────────────────────────────────────────────

function ConfirmModal({ confirm, onCancel, onConfirm, loading }) {
  if (!confirm) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 backdrop-blur-sm px-4">
      <div className="w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-6 shadow-xl">
        <div className="flex h-11 w-11 items-center justify-center rounded-full bg-rose-100">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="h-5 w-5 text-rose-600">
            <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m-9.303 3.376c-.866 1.5.217 3.374 1.948 3.374h14.71c1.73 0 2.813-1.874 1.948-3.374L13.949 3.378c-.866-1.5-3.032-1.5-3.898 0L2.697 16.126zM12 15.75h.007v.008H12v-.008z" />
          </svg>
        </div>
        <h3 className="mt-3 text-base font-semibold text-slate-900">{confirm.title}</h3>
        <p className="mt-1 text-sm text-slate-500">{confirm.description}</p>
        <div className="mt-5 flex gap-2">
          <button
            type="button"
            onClick={onCancel}
            disabled={loading}
            className="flex-1 rounded-xl border border-slate-200 py-2.5 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={loading}
            className="flex-1 rounded-xl bg-rose-600 py-2.5 text-sm font-semibold text-white transition hover:bg-rose-700 disabled:opacity-50"
          >
            {loading ? "Working…" : confirm.label}
          </button>
        </div>
      </div>
    </div>
  );
}

// ── Workspace detail panel ────────────────────────────────────────────────────

function WorkspaceDetailPanel({ detail, onClose, onDeleteMember, onRevokeInvitation, actionLoading, onRestore, onRename }) {
  const backdropRef = useRef(null);
  const [snapshots, setSnapshots] = useState(null);
  const [snapshotsLoading, setSnapshotsLoading] = useState(false);
  const [restoring, setRestoring] = useState(false);
  const [dataDiag, setDataDiag] = useState(null);
  const [dataDiagLoading, setDataDiagLoading] = useState(false);
  const [confirmDialog, setConfirmDialog] = useState(null);
  const [editingName, setEditingName] = useState(false);
  const [nameValue, setNameValue] = useState("");
  const [nameSaving, setNameSaving] = useState(false);

  useEffect(() => {
    function onKey(e) { if (e.key === "Escape") onClose(); }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    if (!detail?.id) return;
    setSnapshots(null);
    setSnapshotsLoading(true);
    setDataDiag(null);
    apiRequest(`/admin/workspaces/${detail.id}/snapshots`, "GET")
      .then(setSnapshots)
      .catch(() => setSnapshots([]))
      .finally(() => setSnapshotsLoading(false));
  }, [detail?.id]);

  async function handleDiagnose() {
    setDataDiagLoading(true);
    setDataDiag(null);
    try {
      const res = await apiRequest(`/admin/workspaces/${detail.id}/data-diagnostic`, "GET");
      setDataDiag(res);
    } catch (e) {
      setDataDiag({ error: e.message || "Failed to load diagnostic." });
    } finally {
      setDataDiagLoading(false);
    }
  }

  function handleRestore(snap) {
    const snapTime = snap.saved_at ? new Date(snap.saved_at).toLocaleString() : "unknown time";
    setConfirmDialog({
      message: `Restore to snapshot from ${snapTime} ("${snap.ws_name}")? The current state will be saved as a new snapshot first so you can undo.`,
      confirmLabel: "Restore",
      onConfirm: async () => {
        setConfirmDialog(null);
        setRestoring(true);
        try {
          const res = await apiRequest(`/admin/workspaces/${detail.id}/restore`, "POST", { snapshot_id: snap.snapshot_id });
          onRestore && onRestore(res);
        } catch (e) {
          alertDialog(e.message || "Restore failed.");
        } finally {
          setRestoring(false);
        }
      },
      onCancel: () => setConfirmDialog(null),
    });
  }

  async function handleRenameSave() {
    if (!nameValue.trim()) return;
    setNameSaving(true);
    try {
      await apiRequest(`/admin/workspaces/${detail.id}`, "PATCH", { name: nameValue.trim() });
      onRename && onRename(detail.id, nameValue.trim());
      setEditingName(false);
    } catch (e) {
      alertDialog(e.message || "Rename failed.");
    } finally {
      setNameSaving(false);
    }
  }

  if (!detail) return null;

  return (
    <>
    <div
      ref={backdropRef}
      className="fixed inset-0 z-40 flex justify-end bg-slate-900/30 backdrop-blur-sm"
      onClick={(e) => { if (e.target === backdropRef.current) onClose(); }}
    >
      <div className="flex h-full w-full flex-col overflow-hidden border-l border-slate-200 bg-white shadow-2xl sm:max-w-md">
        <div className="flex shrink-0 items-start justify-between border-b border-slate-100 px-5 py-4">
          <div className="min-w-0 flex-1 pr-3">
            {editingName ? (
              <div className="flex items-center gap-2">
                <input
                  autoFocus
                  className="flex-1 rounded-lg border border-slate-300 px-2 py-1 text-sm font-semibold text-slate-900 outline-none focus:border-brand-500 focus:ring-1 focus:ring-brand-200"
                  value={nameValue}
                  onChange={(e) => setNameValue(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter") handleRenameSave(); if (e.key === "Escape") setEditingName(false); }}
                />
                <button onClick={handleRenameSave} disabled={nameSaving} className="rounded-lg bg-brand-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-brand-700 disabled:opacity-50">
                  {nameSaving ? "…" : "Save"}
                </button>
                <button onClick={() => setEditingName(false)} className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs text-slate-500 hover:bg-slate-50">Cancel</button>
              </div>
            ) : (
              <div className="flex items-center gap-2">
                <h2 className="truncate text-base font-semibold text-slate-900">{detail.name}</h2>
                <button onClick={() => { setNameValue(detail.name || ""); setEditingName(true); }} className="shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold text-slate-400 hover:bg-slate-100 hover:text-slate-600">Edit</button>
              </div>
            )}
            <p className="mt-0.5 font-mono text-[11px] text-slate-400">{detail.id}</p>
          </div>
          <button type="button" onClick={onClose} className="flex h-8 w-8 items-center justify-center rounded-xl text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition">
            <XIcon />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-5">
          <div className="grid grid-cols-2 gap-3">
            {[
              { label: "Owner", value: detail.owner_email || "—" },
              { label: "Created", value: formatDate(detail.created_at) },
              { label: "Members", value: detail.member_count ?? 0 },
              { label: "Invitations", value: detail.invitation_count ?? 0 },
            ].map(({ label, value }) => (
              <div key={label} className="rounded-xl border border-slate-100 bg-slate-50 px-3 py-2.5">
                <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">{label}</div>
                <div className="mt-0.5 truncate text-sm font-semibold text-slate-800">{String(value)}</div>
              </div>
            ))}
          </div>

          <div className="flex flex-wrap gap-2">
            {detail.has_validation && (
              <span className="rounded-full bg-teal-100 px-2.5 py-1 text-[11px] font-semibold text-teal-700">✓ Validated</span>
            )}
            {detail.has_simulation && (
              <span className="rounded-full bg-sky-100 px-2.5 py-1 text-[11px] font-semibold text-sky-700">✓ Simulated</span>
            )}
            {detail.profile?.decision_status === "accepted" && (
              <span className="rounded-full bg-emerald-100 px-2.5 py-1 text-[11px] font-semibold text-emerald-700">✓ Idea accepted</span>
            )}
            {detail.profile?.decision_status === "rejected" && (
              <span className="rounded-full bg-rose-100 px-2.5 py-1 text-[11px] font-semibold text-rose-700">✗ Idea rejected</span>
            )}
            {!detail.has_validation && !detail.has_simulation && (
              <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-semibold text-slate-500">No activity</span>
            )}
          </div>

          {/* Workspace profile */}
          <div>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">Workspace profile</h3>
            {!detail.profile ? (
              <p className="text-xs text-slate-400">No profile saved yet.</p>
            ) : (
              <div className="space-y-3">
                {/* Identity */}
                <ProfileSection title="Company identity">
                  <ProfileRow label="Company" value={detail.profile.company_name} />
                  <ProfileRow label="Legal name" value={detail.profile.legal_name} />
                  <ProfileRow label="Reg. number" value={detail.profile.registration_number} />
                  <ProfileRow label="Business type" value={detail.profile.business_type} />
                  <ProfileRow label="Industry" value={detail.profile.primary_industry} />
                  <ProfileRow label="Other industries" value={(detail.profile.secondary_industries || []).join(", ")} />
                  <ProfileRow label="Logo" value={detail.profile.has_logo ? "Uploaded" : null} />
                  <ProfileRow label="Last saved" value={detail.updated_at ? new Date(detail.updated_at).toLocaleString() : null} />
                </ProfileSection>

                {/* Description */}
                <ProfileSection title="Description">
                  <ProfileRow label="Tagline" value={detail.profile.tagline} italic />
                  <ProfileRow label="About" value={detail.profile.about_company} long />
                  <ProfileRow label="Year est." value={detail.profile.year_established} />
                  <ProfileRow label="Company size" value={detail.profile.company_size} />
                </ProfileSection>

                {/* Services */}
                {(detail.profile.services || []).length > 0 && (
                  <ProfileSection title={`Services (${detail.profile.services.length})`}>
                    {detail.profile.services.map((s, i) => (
                      <div key={i} className="border-b border-slate-100 px-3 py-2 last:border-0">
                        <div className="text-[13px] font-semibold text-slate-800">{s.service_name}</div>
                        <div className="text-[11px] text-slate-400">{s.service_category}</div>
                        {s.service_description && <div className="mt-0.5 text-[12px] text-slate-600 leading-relaxed">{s.service_description}</div>}
                      </div>
                    ))}
                  </ProfileSection>
                )}

                {/* Location */}
                <ProfileSection title="Location">
                  <ProfileRow label="Country" value={detail.profile.country} />
                  <ProfileRow label="City" value={detail.profile.city} />
                  <ProfileRow label="Region" value={detail.profile.state_or_region} />
                  <ProfileRow label="Postcode" value={detail.profile.postcode} />
                  <ProfileRow label="Address" value={[detail.profile.address_line_1, detail.profile.address_line_2].filter(Boolean).join(", ")} />
                </ProfileSection>

                {/* Contact */}
                <ProfileSection title="Contact">
                  <ProfileRow label="Email" value={detail.profile.email} />
                  <ProfileRow label="Phone" value={detail.profile.phone_number} />
                  <ProfileRow label="Website" value={detail.profile.website} />
                  <ProfileRow label="LinkedIn" value={detail.profile.linkedin_url} />
                  <ProfileRow label="Twitter/X" value={detail.profile.twitter_url} />
                  <ProfileRow label="Instagram" value={detail.profile.instagram_url} />
                  <ProfileRow label="Facebook" value={detail.profile.facebook_url} />
                </ProfileSection>

                {/* Operations */}
                <ProfileSection title="Operations">
                  <ProfileRow label="Stage" value={detail.profile.operating_stage} />
                  <ProfileRow label="Revenue range" value={detail.profile.monthly_revenue_range} />
                  <ProfileRow label="Employees" value={detail.profile.employee_count != null ? String(detail.profile.employee_count) : null} />
                  <ProfileRow label="Delivery" value={detail.profile.delivery_model} />
                  <ProfileRow label="Revenue model" value={detail.profile.primary_revenue_model} />
                  <ProfileRow label="Target customer" value={detail.profile.target_customer_type} />
                  <ProfileRow label="Key offering" value={detail.profile.key_offering_focus} />
                </ProfileSection>

                {/* Vision */}
                {(detail.profile.vision || detail.profile.mission || (detail.profile.core_values || []).length > 0) && (
                  <ProfileSection title="Vision & mission">
                    <ProfileRow label="Vision" value={detail.profile.vision} long />
                    <ProfileRow label="Mission" value={detail.profile.mission} long />
                    <ProfileRow label="Core values" value={(detail.profile.core_values || []).join(", ")} />
                  </ProfileSection>
                )}
              </div>
            )}
          </div>

          <div>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">
              Members ({detail.members?.length ?? 0})
            </h3>
            {detail.members?.length > 0 ? (
              <div className="divide-y divide-slate-50 overflow-hidden rounded-xl border border-slate-200">
                {detail.members.map((m) => (
                  <div key={m.id} className="flex items-center gap-3 px-3 py-2.5">
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-[13px] font-medium text-slate-800">{m.email}</div>
                      <div className="mt-0.5 text-[10px] text-slate-400">{formatDate(m.created_at)}</div>
                    </div>
                    <PermBadge type={m.permission_type} />
                    <ActionBtn title="Remove member" disabled={actionLoading} onClick={() => onDeleteMember(m.id)} />
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-xs text-slate-400">No members.</p>
            )}
          </div>

          <div>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">
              Invitations ({detail.invitations?.length ?? 0})
            </h3>
            {detail.invitations?.length > 0 ? (
              <div className="divide-y divide-slate-50 overflow-hidden rounded-xl border border-slate-200">
                {detail.invitations.map((inv) => (
                  <div key={inv.id} className="flex items-center gap-3 px-3 py-2.5">
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-[13px] font-medium text-slate-800">{inv.email || "Link-only"}</div>
                      <div className="mt-0.5 text-[10px] text-slate-400">{formatDate(inv.created_at)}</div>
                    </div>
                    <StatusBadge status={inv.status} />
                    {inv.status === "pending" && (
                      <ActionBtn title="Revoke invitation" variant="warn" disabled={actionLoading} onClick={() => onRevokeInvitation(inv.id)} />
                    )}
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-xs text-slate-400">No invitations.</p>
            )}
          </div>

          <div>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">
              Snapshots (restore points)
            </h3>
            {snapshotsLoading ? (
              <p className="text-xs text-slate-400">Loading…</p>
            ) : !snapshots || snapshots.length === 0 ? (
              <p className="text-xs text-slate-400">No snapshots yet. Snapshots are created automatically on each workspace save.</p>
            ) : (
              <div className="divide-y divide-slate-50 overflow-hidden rounded-xl border border-slate-200">
                {snapshots.map((snap) => (
                  <div key={snap.snapshot_id} className="px-3 py-2.5">
                    <div className="flex items-center gap-3">
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-[13px] font-medium text-slate-800">{snap.ws_name}</div>
                        <div className="mt-0.5 flex items-center gap-2 text-[10px] text-slate-400">
                          <span>{snap.saved_at ? new Date(snap.saved_at).toLocaleString() : "Unknown time"}</span>
                          {snap.has_profile ? (
                            <span className="rounded-full bg-emerald-100 px-1.5 py-0.5 text-[9px] font-bold uppercase text-emerald-700">Has profile</span>
                          ) : (
                            <span className="rounded-full bg-rose-100 px-1.5 py-0.5 text-[9px] font-bold uppercase text-rose-600">No profile</span>
                          )}
                        </div>
                        {snap.data_keys && snap.data_keys.length > 0 && (
                          <div className="mt-1 flex flex-wrap gap-1">
                            {snap.data_keys.map((k) => (
                              <span key={k} className="rounded bg-slate-100 px-1 py-0.5 text-[9px] text-slate-500">{k}</span>
                            ))}
                          </div>
                        )}
                      </div>
                      <button
                        onClick={() => handleRestore(snap)}
                        disabled={restoring}
                        className="shrink-0 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-700 hover:bg-emerald-100 disabled:opacity-50 transition"
                      >
                        {restoring ? "…" : "Restore"}
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {/* Live data diagnostic */}
            <div className="mt-4">
              <div className="mb-2 flex items-center gap-3">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">Live data diagnostic</h3>
                <button
                  onClick={handleDiagnose}
                  disabled={dataDiagLoading}
                  className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-semibold text-slate-600 hover:bg-slate-100 disabled:opacity-50 transition"
                >
                  {dataDiagLoading ? "Checking…" : "Run check"}
                </button>
              </div>
              {dataDiag && (
                dataDiag.error ? (
                  <p className="text-[11px] text-rose-600">{dataDiag.error}</p>
                ) : (
                  <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50 p-3 text-[11px]">
                    <div className="font-semibold text-slate-600 uppercase tracking-wide text-[9px]">Supabase (live)</div>
                    <div className="flex flex-wrap gap-x-4 gap-y-1 text-slate-700">
                      <span>Data null: <strong className={dataDiag.supabase?.data_is_null ? "text-rose-600" : "text-emerald-600"}>{dataDiag.supabase?.data_is_null ? "YES" : "no"}</strong></span>
                      <span>Has profile: <strong className={dataDiag.supabase?.has_workspace_profile ? "text-emerald-600" : "text-rose-600"}>{dataDiag.supabase?.has_workspace_profile ? "YES" : "NO"}</strong></span>
                      <span>Has financials: <strong>{dataDiag.supabase?.has_financials ? "yes" : "no"}</strong></span>
                    </div>
                    {dataDiag.supabase?.workspace_profile_keys?.length > 0 && (
                      <div className="flex flex-wrap gap-1">
                        <span className="text-slate-400 text-[9px] uppercase">Profile fields:</span>
                        {dataDiag.supabase.workspace_profile_keys.map((k) => (
                          <span key={k} className="rounded bg-white px-1 py-0.5 text-[9px] text-slate-600 border border-slate-200">{k}</span>
                        ))}
                      </div>
                    )}
                    {dataDiag.supabase?.updated_at && (
                      <div className="text-slate-400 text-[9px]">Last updated: {new Date(dataDiag.supabase.updated_at).toLocaleString()}</div>
                    )}
                    <div className="mt-2 border-t border-slate-200 pt-2 font-semibold text-slate-600 uppercase tracking-wide text-[9px]">MongoDB snapshots</div>
                    {dataDiag.mongodb?.error ? (
                      <p className="text-rose-500">{dataDiag.mongodb.error}</p>
                    ) : (
                      <div className="flex flex-wrap gap-x-4 gap-y-1 text-slate-700">
                        <span>Total: <strong>{dataDiag.mongodb?.total_snapshots ?? "?"}</strong></span>
                        <span>With profile: <strong className={dataDiag.mongodb?.snapshots_with_profile_data > 0 ? "text-emerald-600" : "text-rose-600"}>{dataDiag.mongodb?.snapshots_with_profile_data ?? "?"}</strong></span>
                        {dataDiag.mongodb?.latest_snapshot_saved_at && (
                          <span>Latest: {new Date(dataDiag.mongodb.latest_snapshot_saved_at).toLocaleString()}</span>
                        )}
                        {dataDiag.mongodb?.latest_snapshot_has_profile != null && (
                          <span>Latest has profile: <strong className={dataDiag.mongodb.latest_snapshot_has_profile ? "text-emerald-600" : "text-rose-600"}>{dataDiag.mongodb.latest_snapshot_has_profile ? "YES" : "NO"}</strong></span>
                        )}
                      </div>
                    )}
                    {dataDiag.mongodb?.latest_snapshot_data_keys?.length > 0 && (
                      <div className="flex flex-wrap gap-1">
                        <span className="text-slate-400 text-[9px] uppercase">Latest snapshot keys:</span>
                        {dataDiag.mongodb.latest_snapshot_data_keys.map((k) => (
                          <span key={k} className="rounded bg-white px-1 py-0.5 text-[9px] text-slate-600 border border-slate-200">{k}</span>
                        ))}
                      </div>
                    )}
                  </div>
                )
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
    {confirmDialog ? (
      <ConfirmDialog
        message={confirmDialog.message}
        confirmLabel={confirmDialog.confirmLabel || "Confirm"}
        onConfirm={confirmDialog.onConfirm}
        onCancel={confirmDialog.onCancel}
      />
    ) : null}
    </>
  );
}

// ── User detail panel ─────────────────────────────────────────────────────────

const PANEL_TABS = [
  { key: "profile", label: "Profile" },
  { key: "access", label: "Access Controls" },
  { key: "activity", label: "Activity & Data" },
];

function UserDetailPanel({ user, stats, upgrades, onClose, onDeleteUser, onDeleteWorkspace, onUserUpdated, showToast, actionLoading }) {
  const backdropRef = useRef(null);
  const [panelTab, setPanelTab] = useState("profile");

  // Access tab state
  const [restrictions, setRestrictions] = useState([]);
  const [restrictionsLoading, setRestrictionsLoading] = useState(false);
  const [addModule, setAddModule] = useState("");
  const [addFeature, setAddFeature] = useState("");
  const [addingRestriction, setAddingRestriction] = useState(false);
  const [removingId, setRemovingId] = useState(null);
  const [grants, setGrants] = useState([]);
  const [grantsLoading, setGrantsLoading] = useState(false);
  const [grantModule, setGrantModule] = useState("");
  const [access, setAccess] = useState(null);      // effective access: plan in force, Agent tasks, RFQs
  const accessUserId = user?.id;
  useEffect(() => {      // re-read whenever the grants change, so the summary always matches them
    if (!accessUserId) return;
    apiRequest(`/admin/users/${encodeURIComponent(accessUserId)}/access`, "GET").then(setAccess).catch(() => setAccess(null));
  }, [accessUserId, grants.length]);
  const [addingGrant, setAddingGrant] = useState(false);
  const [removingGrantId, setRemovingGrantId] = useState(null);
  const [grantingFullAccess, setGrantingFullAccess] = useState(false);
  const [revokingFullAccess, setRevokingFullAccess] = useState(false);
  const [blockLoading, setBlockLoading] = useState(false);
  const [showBlockForm, setShowBlockForm] = useState(false);
  const [blockReasonInput, setBlockReasonInput] = useState("");
  const [subscription, setSubscription] = useState(null);
  const [subscriptionLoading, setSubscriptionLoading] = useState(false);
  const [trialLoading, setTrialLoading] = useState(false);

  // Credits state
  const [credits, setCredits] = useState(null);
  const [creditsLoading, setCreditsLoading] = useState(false);
  const [grantAmount, setGrantAmount] = useState("");
  const [reduceConfirm, setReduceConfirm] = useState(null);      // { amount, message, confirmLabel }
  const [grantReason, setGrantReason] = useState("");
  const [grantLoading, setGrantLoading] = useState(false);
  const [provisionLoading, setProvisionLoading] = useState(false);

  // Activity tab state
  const [fullData, setFullData] = useState(null);
  const [fullDataLoading, setFullDataLoading] = useState(false);

  useEffect(() => {
    function onKey(e) { if (e.key === "Escape") onClose(); }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    if (!user) return;
    setPanelTab("access");
    setRestrictions([]);
    setFullData(null);
    setSubscription(null);
    setSubscriptionLoading(true);
    setGrants([]);
    setShowBlockForm(false);
    setBlockReasonInput("");
    setCredits(null);
    setGrantAmount("");
    setGrantReason("");
    loadRestrictions(user.id);
    loadSubscription(user.id);
    loadGrants(user.id);
    loadCredits(user.id);
  }, [user?.id]);

  useEffect(() => {
    if (panelTab === "activity" && !fullData && !fullDataLoading && user) {
      loadFullData(user.id);
    }
  }, [panelTab]);

  async function loadRestrictions(userId) {
    setRestrictionsLoading(true);
    try {
      const data = await apiRequest(`/admin/users/${encodeURIComponent(userId)}/restrictions`, "GET");
      setRestrictions(data || []);
    } catch {
      setRestrictions([]);
    } finally {
      setRestrictionsLoading(false);
    }
  }

  async function loadGrants(userId) {
    setGrantsLoading(true);
    try {
      const data = await apiRequest(`/admin/users/${encodeURIComponent(userId)}/grants`, "GET");
      setGrants(data || []);
    } catch {
      setGrants([]);
    } finally {
      setGrantsLoading(false);
    }
  }

  async function handleAddGrant() {
    if (!grantModule || addingGrant) return;
    setAddingGrant(true);
    try {
      const g = await apiRequest(`/admin/users/${encodeURIComponent(user.id)}/grants`, "POST", { module_key: grantModule, feature_key: "" });
      setGrants((prev) => [...prev, g]);
      setGrantModule("");
      showToast("success", `Access granted to ${grantModule}.`);
    } catch (e) {
      showToast("error", e.message || "Failed to add grant.");
    } finally {
      setAddingGrant(false);
    }
  }

  async function handleRemoveGrant(id) {
    setRemovingGrantId(id);
    try {
      await apiRequest(`/admin/users/${encodeURIComponent(user.id)}/grants/${id}`, "DELETE");
      setGrants((prev) => prev.filter((g) => g.id !== id));
      showToast("success", "Grant removed.");
    } catch (e) {
      showToast("error", e.message || "Failed to remove grant.");
    } finally {
      setRemovingGrantId(null);
    }
  }

  async function handleGrantFullAccess() {
    if (grantingFullAccess) return;
    setGrantingFullAccess(true);
    try {
      const res = await apiRequest(`/admin/users/${encodeURIComponent(user.id)}/grants/full-access`, "POST");
      await loadGrants(user.id);
      const added = (res?.added || []).length;
      showToast("success", added > 0 ? `Full access granted (${added} modules unlocked).` : "All modules were already granted.");
    } catch (e) {
      showToast("error", e.message || "Failed to grant full access.");
    } finally {
      setGrantingFullAccess(false);
    }
  }

  async function handleRevokeFullAccess() {
    if (revokingFullAccess) return;
    setRevokingFullAccess(true);
    try {
      await apiRequest(`/admin/users/${encodeURIComponent(user.id)}/grants/full-access`, "DELETE");
      setGrants([]);
      showToast("success", "All module grants removed.");
    } catch (e) {
      showToast("error", e.message || "Failed to revoke access.");
    } finally {
      setRevokingFullAccess(false);
    }
  }

  async function loadSubscription(userId) {
    setSubscriptionLoading(true);
    try {
      const data = await apiRequest(`/admin/users/${encodeURIComponent(userId)}/subscription`, "GET");
      setSubscription(data);
    } catch {
      setSubscription(false);
    } finally {
      setSubscriptionLoading(false);
    }
  }

  async function handleRenewTrial() {
    if (!user || trialLoading) return;
    setTrialLoading(true);
    try {
      const res = await apiRequest(`/admin/users/${encodeURIComponent(user.id)}/renew-trial`, "POST");
      setSubscription((s) => ({ ...s, status: "trial", current_period_end: res.trial_end }));
      showToast("success", `Free trial renewed — expires ${new Date(res.trial_end).toLocaleDateString()}`);
    } catch (e) {
      showToast("error", e.message || "Failed to renew trial.");
    } finally {
      setTrialLoading(false);
    }
  }

  async function loadCredits(userId) {
    setCreditsLoading(true);
    try {
      const data = await apiRequest(`/admin/users/${encodeURIComponent(userId)}/credits`, "GET");
      setCredits(data);
    } catch {
      setCredits(null);
    } finally {
      setCreditsLoading(false);
    }
  }

  async function handleGrantCredits() {
    const amount = parseInt(grantAmount, 10);
    if (!amount || amount <= 0 || grantLoading) return;
    setGrantLoading(true);
    try {
      await apiRequest(`/admin/users/${encodeURIComponent(user.id)}/credits/grant`, "POST", {
        amount,
        reason: grantReason.trim() || "Admin credit grant",
        grant_type: "admin_adjustment",
      });
      showToast("success", `${amount} credits granted.`);
      setGrantAmount("");
      setGrantReason("");
      loadCredits(user.id);
    } catch (e) {
      showToast("error", e.message || "Failed to grant credits.");
    } finally {
      setGrantLoading(false);
    }
  }

  // Asks first, in the app's own dialog (not the browser's).
  function askReduceCredits() {
    const amount = parseInt(grantAmount, 10);
    if (!amount || amount <= 0 || grantLoading) return;
    const available = Number(credits?.available_credits ?? 0);
    const taking = Math.min(amount, available);
    const note = amount > available ? ` Only ${available} are available, so ${taking} will be removed.` : "";
    setReduceConfirm({
      amount,
      message: `Remove ${taking} credit${taking === 1 ? "" : "s"} from ${user.email || user.id}?${note} The balance will be ${available - taking}.`,
      confirmLabel: `Remove ${taking} credit${taking === 1 ? "" : "s"}`,
    });
  }

  async function handleReduceCredits(amount) {
    setReduceConfirm(null);
    if (!amount || amount <= 0 || grantLoading) return;
    setGrantLoading(true);
    try {
      const res = await apiRequest(`/admin/users/${encodeURIComponent(user.id)}/credits/deduct`, "POST", {
        amount,
        reason: grantReason.trim() || "Admin credit reduction",
      });
      const removed = res?.deducted ?? amount;
      showToast("success", `${removed} credit${removed === 1 ? "" : "s"} removed.${res?.balance != null ? ` Balance: ${res.balance}.` : ""}`);
      setGrantAmount("");
      setGrantReason("");
      loadCredits(user.id);
    } catch (e) {
      showToast("error", e?.data?.detail || e.message || "Failed to reduce credits.");
    } finally {
      setGrantLoading(false);
    }
  }

  async function handleProvisionCredits() {
    if (provisionLoading) return;
    setProvisionLoading(true);
    try {
      const res = await apiRequest(`/admin/users/${encodeURIComponent(user.id)}/credits/provision`, "POST");
      showToast("success", `Plan allocation issued for ${res.plan_code || "user"}.`);
      loadCredits(user.id);
    } catch (e) {
      showToast("error", e.message || "Failed to provision credits.");
    } finally {
      setProvisionLoading(false);
    }
  }

  async function loadFullData(userId) {
    setFullDataLoading(true);
    try {
      const data = await apiRequest(`/admin/users/${encodeURIComponent(userId)}/full-data`, "GET");
      setFullData(data);
    } catch (e) {
      showToast("error", e.message || "Failed to load user data.");
    } finally {
      setFullDataLoading(false);
    }
  }

  async function handleBlock() {
    if (!user || blockLoading) return;
    setBlockLoading(true);
    try {
      const updated = await apiRequest(`/admin/users/${encodeURIComponent(user.id)}/block`, "PATCH", { reason: blockReasonInput || "Blocked by administrator" });
      onUserUpdated(updated);
      showToast("success", `${user.email} has been blocked.`);
      setShowBlockForm(false);
      setBlockReasonInput("");
    } catch (e) {
      showToast("error", e.message || "Failed to block user.");
    } finally {
      setBlockLoading(false);
    }
  }

  async function handleUnblock() {
    if (!user || blockLoading) return;
    setBlockLoading(true);
    try {
      const updated = await apiRequest(`/admin/users/${encodeURIComponent(user.id)}/unblock`, "PATCH");
      onUserUpdated(updated);
      showToast("success", `${user.email} has been unblocked.`);
    } catch (e) {
      showToast("error", e.message || "Failed to unblock user.");
    } finally {
      setBlockLoading(false);
    }
  }

  async function handleAddRestriction() {
    if (!addModule || addingRestriction) return;
    setAddingRestriction(true);
    try {
      const r = await apiRequest(`/admin/users/${encodeURIComponent(user.id)}/restrictions`, "POST", {
        module_key: addModule,
        feature_key: addFeature || null,
      });
      setRestrictions((prev) => [...prev.filter((x) => x.id !== r.id), r]);
      setAddModule("");
      setAddFeature("");
      showToast("success", "Restriction added.");
    } catch (e) {
      showToast("error", e.message || "Failed to add restriction.");
    } finally {
      setAddingRestriction(false);
    }
  }

  async function handleRemoveRestriction(id) {
    setRemovingId(id);
    try {
      await apiRequest(`/admin/users/${encodeURIComponent(user.id)}/restrictions/${id}`, "DELETE");
      setRestrictions((prev) => prev.filter((r) => r.id !== id));
      showToast("success", "Restriction removed.");
    } catch (e) {
      showToast("error", e.message || "Failed to remove restriction.");
    } finally {
      setRemovingId(null);
    }
  }

  const ownedWorkspaces = useMemo(() =>
    (stats?.workspaces || []).filter((w) => w.owner_email === user?.email),
    [stats, user]
  );
  const memberships = useMemo(() =>
    (stats?.members || []).filter((m) => m.user_email === user?.email),
    [stats, user]
  );
  const userUpgrades = useMemo(() =>
    (upgrades || []).filter((u) => u.email === user?.email),
    [upgrades, user]
  );

  if (!user) return null;

  const availableFeatures = addModule ? (FEATURES[addModule] || []) : [];
  const moduleLabel = (key) => [...MODULES, ...EXTRA_GRANTS].find((m) => m.key === key)?.label || key;
  const featureLabel = (modKey, featKey) => (FEATURES[modKey] || []).find((f) => f.key === featKey)?.label || featKey;

  return (
    <div
      ref={backdropRef}
      className="fixed inset-0 z-40 flex justify-end bg-slate-900/30 backdrop-blur-sm"
      onClick={(e) => { if (e.target === backdropRef.current) onClose(); }}
    >
      <div className="flex h-full w-full flex-col overflow-hidden border-l border-slate-200 bg-white shadow-2xl sm:max-w-lg">

        {/* Header */}
        <div className="flex shrink-0 items-start justify-between border-b border-slate-100 px-5 py-4">
          <div className="flex items-center gap-3">
            <div className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-sm font-bold ${user.is_blocked ? "bg-rose-100 text-rose-700" : "bg-brand-100 text-brand-700"}`}>
              {user.email?.[0]?.toUpperCase() || "?"}
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-sm font-semibold text-slate-900 truncate max-w-[200px]">{user.email}</h2>
                {user.is_blocked && (
                  <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-semibold text-rose-600">Blocked</span>
                )}
              </div>
              <p className="mt-0.5 font-mono text-[11px] text-slate-400">{user.id?.slice(0, 16)}…</p>
            </div>
          </div>
          <button type="button" onClick={onClose} className="flex h-8 w-8 items-center justify-center rounded-xl text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition">
            <XIcon />
          </button>
        </div>

        {/* Tab nav */}
        <div className="shrink-0 flex gap-1 border-b border-slate-100 bg-slate-50/80 px-4 py-2">
          {PANEL_TABS.map((t) => (
            <button
              key={t.key}
              type="button"
              onClick={() => setPanelTab(t.key)}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${panelTab === t.key ? "bg-white text-slate-900 shadow-sm border border-slate-200" : "text-slate-500 hover:text-slate-700"}`}
            >
              {t.label}
              {t.key === "access" && restrictions.length > 0 && (
                <span className="ml-1.5 rounded-full bg-amber-100 px-1.5 py-0.5 text-[10px] font-bold text-amber-700">{restrictions.length}</span>
              )}
            </button>
          ))}
        </div>

        {/* ── Profile tab ── */}
        {panelTab === "profile" && (
          <div className="flex-1 overflow-y-auto px-5 py-4 space-y-5">
            <div className="grid grid-cols-3 gap-3">
              {[
                { label: "Joined", value: formatDate(user.created_at) },
                { label: "Workspaces", value: ownedWorkspaces.length },
                { label: "Memberships", value: memberships.length },
              ].map(({ label, value }) => (
                <div key={label} className="rounded-xl border border-slate-100 bg-slate-50 px-3 py-2.5">
                  <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">{label}</div>
                  <div className="mt-0.5 text-sm font-bold text-slate-800">{String(value)}</div>
                </div>
              ))}
            </div>

            {(user.name || user.phone || user.company || user.email_verified != null) && (
              <div className="rounded-xl border border-slate-100 bg-slate-50 px-3 py-3 space-y-1.5">
                <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-400 mb-2">Account details</div>
                {user.name && <div className="flex gap-2 text-xs"><span className="text-slate-400 w-20 shrink-0">Full name</span><span className="font-medium text-slate-700">{user.name}</span></div>}
                {user.phone && <div className="flex gap-2 text-xs"><span className="text-slate-400 w-20 shrink-0">Phone</span><span className="font-medium text-slate-700">{user.phone}</span></div>}
                {user.company && <div className="flex gap-2 text-xs"><span className="text-slate-400 w-20 shrink-0">Company</span><span className="font-medium text-slate-700">{user.company}</span></div>}
                <div className="flex gap-2 text-xs">
                  <span className="text-slate-400 w-20 shrink-0">Email verified</span>
                  {user.email_verified === true ? (
                    <span className="font-semibold text-emerald-600">Yes</span>
                  ) : user.email_verified === false ? (
                    <span className="font-semibold text-rose-600">No — awaiting verification</span>
                  ) : (
                    <span className="text-slate-400">Legacy (pre-verification)</span>
                  )}
                </div>
              </div>
            )}

            <div>
              <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">Owned workspaces ({ownedWorkspaces.length})</h3>
              {ownedWorkspaces.length > 0 ? (
                <div className="divide-y divide-slate-50 overflow-hidden rounded-xl border border-slate-200">
                  {ownedWorkspaces.map((w) => (
                    <div key={w.id} className="flex items-center gap-3 px-3 py-2.5">
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-[13px] font-medium text-slate-800">{w.name || "Unnamed"}</div>
                        <div className="mt-0.5 flex gap-2 text-[10px] text-slate-400">
                          <span>{w.member_count ?? 0} members</span>
                          <span>·</span>
                          <span>{formatDate(w.created_at)}</span>
                        </div>
                      </div>
                      <div className="flex shrink-0 gap-1">
                        {w.has_validation && <span className="rounded-full bg-teal-100 px-2 py-0.5 text-[10px] font-semibold text-teal-700">V</span>}
                        {w.has_simulation && <span className="rounded-full bg-sky-100 px-2 py-0.5 text-[10px] font-semibold text-sky-700">S</span>}
                      </div>
                    </div>
                  ))}
                </div>
              ) : <p className="text-xs text-slate-400">No owned workspaces.</p>}
            </div>

            <div>
              <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">Team memberships ({memberships.length})</h3>
              {memberships.length > 0 ? (
                <div className="divide-y divide-slate-50 overflow-hidden rounded-xl border border-slate-200">
                  {memberships.map((m) => (
                    <div key={m.id} className="flex items-center gap-3 px-3 py-2.5">
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-[13px] font-medium text-slate-800">{m.workspace_name || m.workspace_id?.slice(0, 12) + "…"}</div>
                        <div className="mt-0.5 text-[10px] text-slate-400">{formatDate(m.created_at)}</div>
                      </div>
                      <PermBadge type={m.permission_type} />
                    </div>
                  ))}
                </div>
              ) : <p className="text-xs text-slate-400">No team memberships.</p>}
            </div>

            <div>
              <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">
                Upgrade intent {upgrades !== null ? `(${userUpgrades.length})` : ""}
              </h3>
              {upgrades === null ? (
                <p className="text-xs text-slate-400">Visit the Upgrade Clicks tab first to load intent data.</p>
              ) : userUpgrades.length > 0 ? (
                <div className="divide-y divide-slate-50 overflow-hidden rounded-xl border border-slate-200">
                  {userUpgrades.map((u, i) => (
                    <div key={i} className="flex items-center gap-3 px-3 py-2.5">
                      <div className="min-w-0 flex-1">
                        <div className="text-[13px] font-medium text-slate-800">{u.feature || "—"}</div>
                        <div className="mt-0.5 text-[10px] text-slate-400">{formatDateTime(u.clicked_at)}</div>
                      </div>
                      <span className="text-[11px] text-slate-400">{u.source || "—"}</span>
                    </div>
                  ))}
                </div>
              ) : <p className="text-xs text-slate-400">No upgrade clicks recorded.</p>}
            </div>
          </div>
        )}

        {/* ── Access Controls tab ── */}
        {panelTab === "access" && (
          <div className="flex-1 overflow-y-auto px-5 py-4 space-y-6">

            {/* Account status */}
            <div>
              <h3 className="mb-3 text-xs font-semibold uppercase tracking-wide text-slate-400">Account status</h3>
              {user.is_blocked ? (
                <div className="rounded-xl border border-rose-200 bg-rose-50 p-4">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="h-2 w-2 rounded-full bg-rose-500" />
                        <span className="text-sm font-semibold text-rose-700">Account blocked</span>
                      </div>
                      {user.block_reason && (
                        <p className="mt-1 text-xs text-rose-600">Reason: {user.block_reason}</p>
                      )}
                      <p className="mt-1 text-[11px] text-rose-500">This user cannot log in or make any API requests.</p>
                    </div>
                    <button
                      type="button"
                      disabled={blockLoading}
                      onClick={handleUnblock}
                      className="shrink-0 rounded-xl bg-white border border-rose-200 px-3 py-1.5 text-xs font-semibold text-rose-700 transition hover:bg-rose-100 disabled:opacity-40"
                    >
                      {blockLoading ? "Working…" : "Unblock"}
                    </button>
                  </div>
                </div>
              ) : (
                <div className="rounded-xl border border-emerald-100 bg-emerald-50 p-4">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="h-2 w-2 rounded-full bg-emerald-500" />
                        <span className="text-sm font-semibold text-emerald-700">Active</span>
                      </div>
                      <p className="mt-1 text-[11px] text-emerald-600">User can log in and access their account normally.</p>
                    </div>
                    {user.email !== ADMIN_EMAIL && !showBlockForm && (
                      <button
                        type="button"
                        onClick={() => setShowBlockForm(true)}
                        className="shrink-0 rounded-xl border border-rose-200 bg-white px-3 py-1.5 text-xs font-semibold text-rose-600 transition hover:bg-rose-50"
                      >
                        Block account
                      </button>
                    )}
                  </div>
                  {showBlockForm && (
                    <div className="mt-3 border-t border-emerald-100 pt-3">
                      <label className="block text-[11px] font-semibold text-slate-500 mb-1">Reason (shown to support, not user)</label>
                      <input
                        type="text"
                        value={blockReasonInput}
                        onChange={(e) => setBlockReasonInput(e.target.value)}
                        placeholder="Spam, policy violation, fraud…"
                        className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 placeholder-slate-400 outline-none focus:border-rose-300 focus:ring-2 focus:ring-rose-100"
                      />
                      <div className="mt-2 flex gap-2">
                        <button type="button" onClick={() => setShowBlockForm(false)} className="flex-1 rounded-xl border border-slate-200 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50">
                          Cancel
                        </button>
                        <button
                          type="button"
                          disabled={blockLoading}
                          onClick={handleBlock}
                          className="flex-1 rounded-xl bg-rose-600 py-2 text-xs font-semibold text-white transition hover:bg-rose-700 disabled:opacity-40"
                        >
                          {blockLoading ? "Blocking…" : "Confirm block"}
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>


            {/* AI Credits */}
            <div>
              <div className="mb-3 flex items-center justify-between">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">AI Credits</h3>
                {creditsLoading && <div className="h-3.5 w-3.5 animate-spin rounded-full border border-slate-300 border-t-slate-600" />}
              </div>
              <p className="mb-3 text-[11px] text-slate-500 leading-relaxed">
                Explorer plan users receive 50 credits once. Only admin can allocate more or renew the plan allocation.
              </p>

              {credits ? (
                <div className="mb-3 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
                  <div className="flex items-center justify-between">
                    <div>
                      <p className="text-[11px] text-slate-500 uppercase tracking-wide font-semibold">Available</p>
                      <p className="text-xl font-bold text-slate-800">{credits.available_credits ?? 0}</p>
                    </div>
                    <div className="text-right">
                      <p className="text-[11px] text-slate-400">Held: {credits.held_credits ?? 0}</p>
                      <p className="text-[11px] text-slate-400">Used: {credits.lifetime_credits_used ?? 0}</p>
                      <p className="text-[11px] text-slate-400 capitalize">Plan: {credits.plan_code ?? "explorer"}</p>
                    </div>
                  </div>
                </div>
              ) : !creditsLoading && (
                <p className="mb-3 text-[11px] text-slate-400 italic">No wallet found. User has not used AI features yet.</p>
              )}

              {/* Grant or reduce credits */}
              <div className="flex items-end gap-2 mb-2">
                <div className="flex-1 min-w-0">
                  <label className="mb-1 block text-[10px] font-semibold uppercase tracking-wide text-slate-400">Amount</label>
                  <input
                    type="number"
                    min="1"
                    value={grantAmount}
                    onChange={(e) => setGrantAmount(e.target.value)}
                    placeholder="e.g. 50"
                    className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 placeholder-slate-300 focus:border-brand-400 focus:outline-none"
                  />
                </div>
                <div className="flex-[2] min-w-0">
                  <label className="mb-1 block text-[10px] font-semibold uppercase tracking-wide text-slate-400">Reason (optional)</label>
                  <input
                    type="text"
                    value={grantReason}
                    onChange={(e) => setGrantReason(e.target.value)}
                    placeholder="e.g. Support top-up"
                    className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 placeholder-slate-300 focus:border-brand-400 focus:outline-none"
                  />
                </div>
                <button
                  type="button"
                  disabled={!grantAmount || parseInt(grantAmount) <= 0 || grantLoading}
                  onClick={handleGrantCredits}
                  className="shrink-0 rounded-xl bg-brand-600 px-3 py-2 text-xs font-semibold text-white transition hover:bg-brand-700 disabled:opacity-40"
                >
                  {grantLoading ? "…" : "Grant"}
                </button>
                <button
                  type="button"
                  disabled={!grantAmount || parseInt(grantAmount) <= 0 || grantLoading || !(Number(credits?.available_credits ?? 0) > 0)}
                  onClick={askReduceCredits}
                  title="Remove this many credits from the available balance"
                  className="shrink-0 rounded-xl border border-rose-200 bg-white px-3 py-2 text-xs font-semibold text-rose-600 transition hover:bg-rose-50 disabled:opacity-40"
                >
                  {grantLoading ? "…" : "Reduce"}
                </button>
              </div>
              <p className="mb-2 text-[10px] text-slate-400">Enter an amount, then Grant to add or Reduce to remove. The balance never goes below zero.</p>
              {reduceConfirm && createPortal(
                // Above the user panel, whatever its stacking order.
                <div className="relative z-[200]">
                  <ConfirmDialog danger message={reduceConfirm.message} confirmLabel={reduceConfirm.confirmLabel}
                    onConfirm={() => handleReduceCredits(reduceConfirm.amount)} onCancel={() => setReduceConfirm(null)} />
                </div>,
                document.body,
              )}

              {/* Provision plan allocation */}
              <button
                type="button"
                disabled={provisionLoading}
                onClick={handleProvisionCredits}
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-600 transition hover:bg-slate-50 disabled:opacity-40"
              >
                {provisionLoading ? "Provisioning…" : "Renew plan allocation"}
              </button>
            </div>

            {/* Platform restrictions */}
            <div>
              <div className="mb-3 flex items-center justify-between">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">Module & feature restrictions</h3>
                {restrictionsLoading && <div className="h-3.5 w-3.5 animate-spin rounded-full border border-slate-300 border-t-slate-600" />}
              </div>
              <p className="mb-3 text-[11px] text-slate-500 leading-relaxed">
                Restrictions block access to specific modules or features across all this user's workspaces, overriding workspace-level permissions.
              </p>

              {/* Current restrictions */}
              {restrictions.length > 0 ? (
                <div className="mb-3 divide-y divide-slate-50 overflow-hidden rounded-xl border border-slate-200">
                  {restrictions.map((r) => (
                    <div key={r.id} className="flex items-center gap-3 px-3 py-2.5">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <span className="rounded-full bg-brand-100 px-2 py-0.5 text-[11px] font-semibold text-brand-700">
                            {moduleLabel(r.module_key)}
                          </span>
                          {r.feature_key ? (
                            <span className="rounded-full bg-violet-100 px-2 py-0.5 text-[11px] font-semibold text-violet-700">
                              {featureLabel(r.module_key, r.feature_key)}
                            </span>
                          ) : (
                            <span className="text-[11px] text-slate-400">entire module</span>
                          )}
                        </div>
                      </div>
                      <button
                        type="button"
                        disabled={removingId === r.id}
                        onClick={() => handleRemoveRestriction(r.id)}
                        className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-slate-400 hover:bg-rose-50 hover:text-rose-500 transition disabled:opacity-30"
                      >
                        <XIcon className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="mb-3 text-xs text-slate-400">No restrictions. Full access based on workspace permissions.</p>
              )}

              {/* Add restriction form */}
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 space-y-2">
                <div className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide">Add restriction</div>
                <select
                  value={addModule}
                  onChange={(e) => { setAddModule(e.target.value); setAddFeature(""); }}
                  className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 outline-none focus:border-brand-300 focus:ring-2 focus:ring-brand-100"
                >
                  <option value="">Select module…</option>
                  {MODULES.filter((m) => m.key !== "dashboard").map((m) => (
                    <option key={m.key} value={m.key}>{m.label}</option>
                  ))}
                </select>
                {addModule && (
                  <select
                    value={addFeature}
                    onChange={(e) => setAddFeature(e.target.value)}
                    className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 outline-none focus:border-brand-300 focus:ring-2 focus:ring-brand-100"
                  >
                    <option value="">Entire module</option>
                    {availableFeatures.map((f) => (
                      <option key={f.key} value={f.key}>{f.label}</option>
                    ))}
                  </select>
                )}
                <button
                  type="button"
                  disabled={!addModule || addingRestriction}
                  onClick={handleAddRestriction}
                  className="w-full rounded-xl bg-brand-600 py-2 text-xs font-semibold text-white transition hover:bg-brand-700 disabled:opacity-40"
                >
                  {addingRestriction ? "Adding…" : "Add restriction"}
                </button>
              </div>
            </div>

            {/* Module access grants */}
            <div>
              <div className="mb-3 flex items-center justify-between">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">Module access grants</h3>
                {grantsLoading && <div className="h-3.5 w-3.5 animate-spin rounded-full border border-slate-300 border-t-slate-600" />}
              </div>
              <p className="mb-3 text-[11px] text-slate-500 leading-relaxed">
                Grants unlock plan-locked modules for this user, overriding their current subscription limits.
                Full access counts as the top plan: Agent tasks, automatic drafts and Marketplace RFQs included.
              </p>
              {access && (
                <dl aria-label="Effective access" className="mb-3 grid grid-cols-2 gap-x-3 gap-y-1 rounded-xl border border-slate-200 bg-slate-50 p-3 text-[12px] dark:border-slate-700 dark:bg-slate-800/50">
                  <dt className="font-semibold text-slate-600 dark:text-slate-300">Subscription</dt>
                  <dd className="text-slate-700 dark:text-slate-200">{planLabel(access.subscription_plan, access.subscription_status)}</dd>
                  <dt className="font-semibold text-slate-600 dark:text-slate-300">Effective plan</dt>
                  <dd className="text-slate-700 dark:text-slate-200">{planLabel(access.effective_plan)} <span className="text-slate-500">({access.source})</span></dd>
                  <dt className="font-semibold text-slate-600 dark:text-slate-300">Agent tasks</dt>
                  <dd className={access.agent_tasks ? "font-semibold text-emerald-700" : "text-slate-500"}>{access.agent_tasks ? "Yes" : "No"}</dd>
                  <dt className="font-semibold text-slate-600 dark:text-slate-300">Marketplace RFQs</dt>
                  <dd className={access.marketplace_rfqs ? "font-semibold text-emerald-700" : "text-slate-500"}>{access.marketplace_rfqs ? "Unlocked" : "Locked"}</dd>
                </dl>
              )}

              {/* Full access actions */}
              <div className="mb-3 flex gap-2">
                <button
                  type="button"
                  disabled={grantingFullAccess}
                  onClick={handleGrantFullAccess}
                  className="flex-1 rounded-xl bg-emerald-600 py-2 text-xs font-semibold text-white transition hover:bg-emerald-700 disabled:opacity-40"
                >
                  {grantingFullAccess ? "Granting…" : "Grant Full Access"}
                </button>
                {grants.length > 0 && (
                  <button
                    type="button"
                    disabled={revokingFullAccess}
                    onClick={handleRevokeFullAccess}
                    className="flex-1 rounded-xl border border-rose-200 bg-rose-50 py-2 text-xs font-semibold text-rose-600 transition hover:bg-rose-100 disabled:opacity-40"
                  >
                    {revokingFullAccess ? "Revoking…" : "Revoke All"}
                  </button>
                )}
              </div>

              {/* Current grants */}
              {grants.length > 0 ? (
                <div className="mb-3 divide-y divide-slate-50 overflow-hidden rounded-xl border border-slate-200">
                  {grants.map((g) => (
                    <div key={g.id} className="flex items-center gap-3 px-3 py-2.5">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                            {moduleLabel(g.module_key)}
                          </span>
                          {g.feature_key ? (
                            <span className="rounded-full bg-teal-100 px-2 py-0.5 text-[11px] font-semibold text-teal-700">
                              {featureLabel(g.module_key, g.feature_key)}
                            </span>
                          ) : (
                            <span className="text-[11px] text-slate-400">entire module</span>
                          )}
                        </div>
                      </div>
                      <button
                        type="button"
                        disabled={removingGrantId === g.id}
                        onClick={() => handleRemoveGrant(g.id)}
                        className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-slate-400 hover:bg-rose-50 hover:text-rose-500 transition disabled:opacity-30"
                      >
                        <XIcon className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="mb-3 text-xs text-slate-400">No grants. Access follows the user's plan.</p>
              )}

              {/* Add grant form */}
              <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 space-y-2">
                <div className="text-[11px] font-semibold text-emerald-600 uppercase tracking-wide">Grant module access</div>
                <select
                  value={grantModule}
                  onChange={(e) => setGrantModule(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 outline-none focus:border-emerald-300 focus:ring-2 focus:ring-emerald-100"
                >
                  <option value="">Select module…</option>
                  {[...MODULES.filter((m) => m.key !== "dashboard"), ...EXTRA_GRANTS].map((m) => (
                    <option key={m.key} value={m.key}>{m.label}</option>
                  ))}
                </select>
                <button
                  type="button"
                  disabled={!grantModule || addingGrant}
                  onClick={handleAddGrant}
                  className="w-full rounded-xl bg-emerald-600 py-2 text-xs font-semibold text-white transition hover:bg-emerald-700 disabled:opacity-40"
                >
                  {addingGrant ? "Granting…" : "Grant access"}
                </button>
              </div>
            </div>
          </div>
        )}

        {/* ── Activity & Data tab ── */}
        {panelTab === "activity" && (
          <div className="flex-1 overflow-y-auto px-5 py-4">
            {fullDataLoading ? (
              <div className="flex flex-col items-center justify-center py-16 gap-3">
                <div className="h-6 w-6 animate-spin rounded-full border-2 border-brand-200 border-t-brand-600" />
                <p className="text-xs text-slate-400">Loading user data…</p>
              </div>
            ) : !fullData ? (
              <div className="flex flex-col items-center justify-center py-16">
                <p className="text-xs text-slate-400">Failed to load data.</p>
                <button type="button" onClick={() => loadFullData(user.id)} className="mt-3 text-xs text-brand-600 hover:text-brand-700 font-medium">Retry</button>
              </div>
            ) : (
              <div className="space-y-5">
                {/* Summary metrics */}
                <div className="grid grid-cols-2 gap-3">
                  {[
                    { label: "Workspaces owned", value: fullData.owned_workspaces.length },
                    { label: "Team memberships", value: fullData.memberships.length },
                    { label: "Blueprint docs", value: fullData.blueprint_documents.length },
                    { label: "Upgrade clicks", value: fullData.upgrade_clicks.length },
                  ].map(({ label, value }) => (
                    <div key={label} className="rounded-xl border border-slate-100 bg-slate-50 px-3 py-2.5">
                      <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">{label}</div>
                      <div className="mt-0.5 text-xl font-bold tabular-nums text-slate-900">{value}</div>
                    </div>
                  ))}
                </div>

                {/* Workspaces with data breakdown */}
                <div>
                  <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">Workspaces ({fullData.owned_workspaces.length})</h3>
                  {fullData.owned_workspaces.length > 0 ? (
                    <div className="space-y-2">
                      {fullData.owned_workspaces.map((ws) => (
                        <div key={ws.id} className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                          <div className="flex items-center justify-between gap-3 px-3 py-3">
                            <div className="min-w-0 flex-1">
                              <div className="truncate text-[13px] font-semibold text-slate-800">{ws.name}</div>
                              <div className="mt-1 flex flex-wrap gap-2">
                                <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-600">{ws.sim_count} simulations</span>
                                <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-600">{ws.blueprint_count} blueprints</span>
                                {ws.has_validation && <span className="rounded-full bg-teal-100 px-2 py-0.5 text-[10px] font-semibold text-teal-700">Validated</span>}
                                {ws.has_service_validation && <span className="rounded-full bg-sky-100 px-2 py-0.5 text-[10px] font-semibold text-sky-700">Service validated</span>}
                              </div>
                              <div className="mt-1 text-[10px] text-slate-400">Updated {formatDate(ws.updated_at)} · Created {formatDate(ws.created_at)}</div>
                            </div>
                            <ActionBtn
                              variant="danger"
                              title="Delete workspace"
                              disabled={actionLoading}
                              onClick={() => onDeleteWorkspace(ws.id, ws.name)}
                            />
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : <p className="text-xs text-slate-400">No owned workspaces.</p>}
                </div>

                {/* Blueprint documents */}
                <div>
                  <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">Blueprint documents ({fullData.blueprint_documents.length})</h3>
                  {fullData.blueprint_documents.length > 0 ? (
                    <div className="divide-y divide-slate-50 overflow-hidden rounded-xl border border-slate-200">
                      {fullData.blueprint_documents.map((doc) => (
                        <div key={doc.id} className="flex items-center gap-3 px-3 py-2.5">
                          <div className="min-w-0 flex-1">
                            <div className="truncate text-[13px] font-medium text-slate-800">{doc.title || "Untitled"}</div>
                            <div className="mt-0.5 flex gap-2 text-[10px] text-slate-400">
                              <span className="capitalize">{doc.type?.replace(/_/g, " ") || "—"}</span>
                              {doc.company_name && <><span>·</span><span>{doc.company_name}</span></>}
                            </div>
                          </div>
                          <span className="text-[11px] text-slate-400">{formatDate(doc.created_at)}</span>
                        </div>
                      ))}
                    </div>
                  ) : <p className="text-xs text-slate-400">No blueprint documents.</p>}
                </div>

                {/* Upgrade clicks */}
                {fullData.upgrade_clicks.length > 0 && (
                  <div>
                    <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">Upgrade intent ({fullData.upgrade_clicks.length})</h3>
                    <div className="divide-y divide-slate-50 overflow-hidden rounded-xl border border-slate-200">
                      {fullData.upgrade_clicks.slice(0, 10).map((u, i) => (
                        <div key={i} className="flex items-center gap-3 px-3 py-2.5">
                          <div className="min-w-0 flex-1">
                            <div className="text-[13px] font-medium text-slate-800">{u.feature || "—"}</div>
                            <div className="mt-0.5 text-[10px] text-slate-400">{u.source || "—"}</div>
                          </div>
                          <span className="text-[11px] text-slate-400">{formatDateTime(u.clicked_at)}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* Footer */}
        {user.email !== ADMIN_EMAIL && (
          <div className="shrink-0 border-t border-slate-100 px-5 py-3">
            <button
              type="button"
              disabled={actionLoading}
              onClick={() => onDeleteUser(user.id, user.email)}
              className="flex w-full items-center justify-center gap-2 rounded-xl border border-rose-200 bg-rose-50 py-2.5 text-sm font-semibold text-rose-600 transition hover:bg-rose-100 disabled:opacity-40"
            >
              <TrashIcon />
              Delete account permanently
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

// ── Insight card ──────────────────────────────────────────────────────────────

// Insight cards, tables and KPI tiles are the shared admin pieces (components/admin/AdminUI).
function InsightCard(props) {
  return <AdminInsight {...props} />;
}

/** Every section's table: the shared AdminTable. */
function DataTable({ columns, rows, emptyText = "No data" }) {
  return <AdminTable columns={columns} rows={rows || []} emptyText={emptyText} />;
}

// The five headline figures. Blueprints and validated workspaces sit with the health metrics below.
const STAT_CONFIG = [
  { key: "total_workspaces", label: "Workspaces", targetTab: "workspaces", list: "workspaces" },
  { key: "total_users", label: "Total users", targetTab: "users", list: "users" },
  { key: "total_members", label: "Members", targetTab: "members", list: "members" },
  { key: "total_invitations", label: "Invitations", targetTab: "invitations", list: "invitations" },
  { key: "total_simulations", label: "Simulations", targetTab: null, list: null },
];

// ── Tab config ────────────────────────────────────────────────────────────────

// Title (one brand-coloured word) and subtitle for each section's header.
const PAGE_TITLE = {
  "simulation-accuracy": ["Simulation", "Accuracy", "Forecasts against actual results, confidence and model versions."],
  "tender-sync": ["Public tender", "sync", "Manage the Find a Tender import and automatic schedule."],
  overview: ["Platform", "Overview", "How the platform is doing, and what needs attention."],
  "ai-usage": ["AI", "Usage", "Calls, tokens and estimated cost."],
  workspaces: ["All", "Workspaces", "Every business on the platform."],
  users: ["All", "Users", "Accounts, plans and access."],
  members: ["Team", "Members", "Who belongs to which workspace."],
  invitations: ["Team", "Invitations", "Invitations sent, accepted and revoked."],
  upgrades: ["Upgrade", "Clicks", "People who showed interest in a paid plan."],
  discounts: ["Pricing", "Discounts", "Create and manage the codes customers can use at checkout."],
  "module-interest": ["Module", "Interest", "Tools people asked to hear about."],
  activation: ["Activation", "Emails", "Getting-started and education journeys: who gets what, and what it changes."],
  contacts: ["All", "Contacts", "Everyone's name and email, how they came, and their marketing choice."],
  "mailing-list": ["Mailing", "List", "Newsletter sign-ups."],
  support: ["Support", "Messages", "Messages sent from inside the app."],
  "demo-requests": ["Demo", "Requests", "People who asked for a demonstration."],
  referrals: ["Referral", "Programme", "Referral links, sign-ups and rewards."],
  blog: ["Blog", "Articles", "Articles, categories and tags."],
  research: ["Research &", "Development", "Research notes and experiments."],
  marketplace: ["Marketplace", "Claims", "Claims, unclaimed profiles, reports and who can see what."],
};
const ALL_KEYS = ADMIN_NAV.flatMap((g) => g.items.map((i) => i.key));

const INV_FILTERS = ["all", "pending", "accepted", "revoked"];

// ── Main page ─────────────────────────────────────────────────────────────────

const CONTACT_SOURCES = { homepage_agent: "Homepage Agent", start_goal: "Homepage goal", direct_signup: "Direct sign-up", marketplace_rfq: "Marketplace request" };

/** Superadmin: everyone with an account, with their marketing choice. Filters, search and a CSV export (which the server writes to the audit log). */
export function ContactsSection() {
  const [filters, setFilters] = useState({ q: "", consent: "", plan: "", source: "", since: "", until: "" });
  const [state, setState] = useState({ loading: true, items: [], total: 0, can_be_sent_marketing: 0 });
  const query = new URLSearchParams(Object.entries(filters).filter(([, v]) => v)).toString();
  useEffect(() => {
    let live = true;
    setState((st) => ({ ...st, loading: true, problem: "" }));
    const timer = setTimeout(() => {
      apiRequest(`/admin/contacts${query ? `?${query}` : ""}`, "GET")
        .then((res) => { if (live) setState({ loading: false, items: res.items || [], total: res.total || 0, can_be_sent_marketing: res.can_be_sent_marketing || 0 }); })
        .catch(() => { if (live) setState({ loading: false, items: [], total: 0, can_be_sent_marketing: 0, problem: "Contacts couldn't be loaded. Please try again." }); });
    }, 250);
    return () => { live = false; clearTimeout(timer); };
  }, [query]);
  const set = (key) => (e) => setFilters((f) => ({ ...f, [key]: e.target.value }));
  const day = (iso) => (iso ? new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : "");
  async function exportCsv() {
    try {
      const text = await apiRequest(`/admin/contacts/export${query ? `?${query}` : ""}`, "GET", undefined, { raw: true });
      const blob = new Blob([typeof text === "string" ? text : await text.text()], { type: "text/csv" });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = "contacts.csv";
      link.click();
      URL.revokeObjectURL(link.href);
    } catch { setState((st) => ({ ...st, problem: "The export couldn't be made. Please try again." })); }
  }
  const field = "rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[13px] text-slate-800";
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5" data-contacts>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-800">Contacts <span className="ml-1 font-normal text-slate-400">({state.total})</span></h2>
          <p className="mt-0.5 text-[11px] text-slate-400">{state.can_be_sent_marketing} of these agreed to marketing and have not unsubscribed. Only they may be sent tips or the newsletter.</p>
        </div>
        <button type="button" onClick={exportCsv} className="rounded-lg border border-slate-200 px-3 py-1.5 text-[13px] font-semibold text-slate-700 hover:bg-slate-50">Export CSV</button>
      </div>
      <div className="mb-3 flex flex-wrap gap-2" role="group" aria-label="Filter contacts">
        <input aria-label="Search by name or email" placeholder="Search name or email" value={filters.q} onChange={set("q")} className={`${field} min-w-[12rem] flex-1`} />
        <select aria-label="Marketing consent" value={filters.consent} onChange={set("consent")} className={field}><option value="">Any consent</option><option value="yes">Can be sent marketing</option><option value="no">Cannot be sent marketing</option></select>
        <select aria-label="Plan" value={filters.plan} onChange={set("plan")} className={field}><option value="">Any plan</option><option value="explorer">Explorer</option><option value="starter_insight">Starter</option><option value="decision_engine">Decision Engine</option></select>
        <select aria-label="Sign-up source" value={filters.source} onChange={set("source")} className={field}><option value="">Any source</option>{Object.entries(CONTACT_SOURCES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        <AdminDateFilter label="Date joined" start={filters.since} end={filters.until}
          onApply={(since, until) => setFilters((current) => ({ ...current, since, until }))} />
      </div>
      {state.problem && <p role="alert" className="mb-2 text-[13px] text-rose-600">{state.problem}</p>}
      {state.loading ? <p role="status" className="py-6 text-center text-[13px] text-slate-400">Loading contacts…</p> : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[980px] text-left text-[13px]">
            <thead className="text-[11px] uppercase tracking-wide text-slate-400">
              <tr>{["Name", "Email", "Source", "First goal or task", "Plan", "Joined", "Last active", "Marketing", "Verified", "Unsubscribed"].map((h) => <th key={h} className="px-2 py-2 font-semibold">{h}</th>)}</tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {state.items.map((c) => (
                <tr key={c.id}>
                  <td className="px-2 py-2 font-medium text-slate-800">{c.name || ""}</td>
                  <td className="px-2 py-2 text-slate-600">{c.email}</td>
                  <td className="px-2 py-2 text-slate-600">{CONTACT_SOURCES[c.signup_source] || c.signup_source}</td>
                  <td className="px-2 py-2 text-slate-600">{String(c.first_goal || "").replace(/_/g, " ")}</td>
                  <td className="px-2 py-2 text-slate-600">{c.plan}</td>
                  <td className="px-2 py-2 text-slate-600">{day(c.created_at)}</td>
                  <td className="px-2 py-2 text-slate-600">{day(c.last_active)}</td>
                  <td className="px-2 py-2 text-slate-600">{c.marketing_consent ? `Yes${c.consent_at ? `, ${day(c.consent_at)}` : ""}` : "No"}</td>
                  <td className="px-2 py-2 text-slate-600">{c.email_verified === false ? "No" : c.email_verified ? "Yes" : ""}</td>
                  <td className="px-2 py-2 text-slate-600">{c.unsubscribed ? "Yes" : "No"}</td>
                </tr>
              ))}
              {state.items.length === 0 && <tr><td colSpan={10} className="px-2 py-6 text-center text-slate-400">No contacts match.</td></tr>}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export default function AdminPage() {
  const navigate = useNavigate();
  const email = useAuthStore((s) => s.email);

  const [stats, setStats] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState(null);
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useState(() => {
    const wanted = params.get("tab");
    if (ALL_KEYS.includes(wanted) || wanted === "marketplace-reports") return wanted;
    return params.get("section") === "marketplace" ? "marketplace-index" : "overview";
  });
  const [menuOpen, setMenuOpen] = useState(false);
  const [updatedAt, setUpdatedAt] = useState(null);
  const [moderator, setModerator] = useState(null);      // a Marketplace moderator who isn't an administrator sees only that section
  const [onTeam, setOnTeam] = useState(false);           // an internal team member: the same section, without the directory-wide settings
  const [search, setSearch] = useState("");
  const [invitationFilter, setInvitationFilter] = useState("all");
  const [aiModelFilter, setAiModelFilter] = useState("");
  const [aiDateFilter, setAiDateFilter] = useState("all");
  const [aiUserFilter, setAiUserFilter] = useState("");
  const [aiFeatureFilter, setAiFeatureFilter] = useState("");
  const [aiPage, setAiPage] = useState(1);

  const [confirm, setConfirm] = useState(null);
  const [actionLoading, setActionLoading] = useState(false);

  const [detail, setDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);

  const [userDetail, setUserDetail] = useState(null);

  const [upgrades, setUpgrades] = useState(null);
  const [upgradesLoaded, setUpgradesLoaded] = useState(false);

  const [toast, setToast] = useState(null);

  const isAdmin = email === ADMIN_EMAIL;

  // ── Data loading ──────────────────────────────────────────────────────────

  const loadStats = useCallback(async (quiet = false) => {
    if (!quiet) setLoading(true);
    else setRefreshing(true);
    setError(null);
    try {
      const data = await apiRequest("/admin/stats", "GET", undefined, { timeoutMs: 90000 });
      setStats(data);
      setUpdatedAt(Date.now());
    } catch (e) {
      setError(e.message || "Failed to load admin stats.");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    if (!isAdmin) return;
    loadStats();
  }, [isAdmin, loadStats]);

  // Not an administrator: the server says whether this account moderates the Marketplace.
  useEffect(() => {
    if (isAdmin) return;
    moderatorAccess().then((r) => { setModerator(Boolean(r.moderator)); setOnTeam(Boolean(r.team)); }).catch(() => setModerator(false));
  }, [isAdmin]);
  const marketplaceOnly = !isAdmin && moderator === true;
  useEffect(() => { if (marketplaceOnly && !tab.startsWith("marketplace-")) setTab("marketplace-index"); }, [marketplaceOnly, tab]);

  const loadUpgrades = useCallback(() => {
    if (upgradesLoaded) return;
    apiRequest("/admin/upgrade-clicks", "GET")
      .then((data) => { setUpgrades(data); setUpgradesLoaded(true); })
      .catch(() => { setUpgrades([]); setUpgradesLoaded(true); });
  }, [upgradesLoaded]);

  useEffect(() => {
    if (tab === "upgrades") loadUpgrades();
  }, [tab, loadUpgrades]);

  const [moduleInterest, setModuleInterest] = useState(null);
  const [moduleInterestLoaded, setModuleInterestLoaded] = useState(false);

  const loadModuleInterest = useCallback(() => {
    if (moduleInterestLoaded) return;
    apiRequest("/admin/module-interest", "GET")
      .then((data) => { setModuleInterest(data); setModuleInterestLoaded(true); })
      .catch(() => { setModuleInterest([]); setModuleInterestLoaded(true); });
  }, [moduleInterestLoaded]);

  useEffect(() => {
    if (tab === "module-interest") loadModuleInterest();
  }, [tab, loadModuleInterest]);

  const [supportMessages, setSupportMessages] = useState(null);
  const [supportLoaded, setSupportLoaded] = useState(false);

  const loadSupportMessages = useCallback(() => {
    if (supportLoaded) return;
    apiRequest("/admin/support-messages", "GET")
      .then((data) => { setSupportMessages(data); setSupportLoaded(true); })
      .catch(() => { setSupportMessages([]); setSupportLoaded(true); });
  }, [supportLoaded]);

  useEffect(() => {
    if (tab === "support") loadSupportMessages();
  }, [tab, loadSupportMessages]);

  const [mailingList, setMailingList] = useState(null);
  const [mailingListLoaded, setMailingListLoaded] = useState(false);

  const loadMailingList = useCallback(() => {
    if (mailingListLoaded) return;
    apiRequest("/admin/mailing-list", "GET")
      .then((data) => { setMailingList(data); setMailingListLoaded(true); })
      .catch(() => { setMailingList([]); setMailingListLoaded(true); });
  }, [mailingListLoaded]);

  useEffect(() => {
    if (tab === "mailing-list") loadMailingList();
  }, [tab, loadMailingList]);

  // ── Demo requests ─────────────────────────────────────────────────────────
  const [demoRequests, setDemoRequests] = useState(null);
  const [demoRequestsLoaded, setDemoRequestsLoaded] = useState(false);

  const loadDemoRequests = useCallback(() => {
    if (demoRequestsLoaded) return;
    apiRequest("/demo/requests", "GET")
      .then((data) => { setDemoRequests(data); setDemoRequestsLoaded(true); })
      .catch(() => { setDemoRequests([]); setDemoRequestsLoaded(true); });
  }, [demoRequestsLoaded]);

  useEffect(() => {
    if (tab === "demo-requests") loadDemoRequests();
  }, [tab, loadDemoRequests]);

  // ── Referrals admin ───────────────────────────────────────────────────────
  const [refStats, setRefStats] = useState(null);
  const [refPayouts, setRefPayouts] = useState(null);
  const [refParticipants, setRefParticipants] = useState(null);
  const [refLoaded, setRefLoaded] = useState(false);
  const [refPayoutAction, setRefPayoutAction] = useState(null); // { payout, action }
  const [refActionReason, setRefActionReason] = useState("");
  const [refActionRef, setRefActionRef] = useState("");
  const [refActionBusy, setRefActionBusy] = useState(false);
  const [refRateEdit, setRefRateEdit] = useState(null); // { userId, current_rate_bps }
  const [refRateInput, setRefRateInput] = useState("");
  const [refRateBusy, setRefRateBusy] = useState(false);

  const loadReferrals = useCallback(async () => {
    if (refLoaded) return;
    try {
      const [stats, payouts, parts] = await Promise.all([
        apiRequest("/referrals/admin/stats", "GET"),
        apiRequest("/referrals/admin/payouts", "GET"),
        apiRequest("/referrals/admin/participants", "GET"),
      ]);
      setRefStats(stats);
      setRefPayouts(payouts.items || []);
      setRefParticipants(parts.items || []);
      setRefLoaded(true);
    } catch (e) {
      showToast("error", e.message || "Failed to load referral data.");
    }
  }, [refLoaded]);

  useEffect(() => {
    if (tab === "referrals") loadReferrals();
  }, [tab, loadReferrals]);

  // ── Blog state ────────────────────────────────────────────────────────────

  const [blogTab, setBlogTab] = useState("articles");
  const [blogArticles, setBlogArticles] = useState([]);
  const [blogCategories, setBlogCategories] = useState([]);
  const [blogTags, setBlogTags] = useState([]);
  const [blogLoaded, setBlogLoaded] = useState(false);
  const [blogLoading, setBlogLoading] = useState(false);
  const [blogForm, setBlogForm] = useState(null); // null = closed, {} = new, {...} = edit
  const [blogFormBusy, setBlogFormBusy] = useState(false);
  const [catForm, setCatForm] = useState(null);
  const [catFormBusy, setCatFormBusy] = useState(false);
  const [tagForm, setTagForm] = useState(null);
  const [tagFormBusy, setTagFormBusy] = useState(false);

  const loadBlog = useCallback(async () => {
    setBlogLoading(true);
    try {
      const [arts, cats, tgs] = await Promise.all([
        apiRequest("/blog/admin/articles", "GET"),
        apiRequest("/blog/categories", "GET"),
        apiRequest("/blog/tags", "GET"),
      ]);
      setBlogArticles(arts || []);
      setBlogCategories(cats || []);
      setBlogTags(tgs || []);
      setBlogLoaded(true);
    } catch (e) {
      showToast("error", e.message || "Failed to load blog data.");
    } finally {
      setBlogLoading(false);
    }
  }, []);

  useEffect(() => {
    if (tab === "blog" && !blogLoaded) loadBlog();
  }, [tab, blogLoaded, loadBlog]);

  async function saveBlogArticle(data) {
    setBlogFormBusy(true);
    try {
      if (data.id) {
        const updated = await apiRequest(`/blog/admin/articles/${data.id}`, "PUT", data);
        setBlogArticles((prev) => prev.map((a) => a.id === data.id ? { ...a, ...updated } : a));
        showToast("success", "Article updated.");
      } else {
        const created = await apiRequest("/blog/admin/articles", "POST", data);
        setBlogArticles((prev) => [created, ...prev]);
        showToast("success", "Article created.");
      }
      setBlogForm(null);
    } catch (e) {
      showToast("error", e.message || "Failed to save article.");
    } finally {
      setBlogFormBusy(false);
    }
  }

  async function deleteBlogArticle(id, title) {
    askConfirm({
      title: "Delete article?",
      description: `Permanently delete "${title}". This cannot be undone.`,
      label: "Delete",
      successMsg: "Article deleted.",
      action: async () => {
        await apiRequest(`/blog/admin/articles/${id}`, "DELETE");
        setBlogArticles((prev) => prev.filter((a) => a.id !== id));
      },
    });
  }

  async function saveBlogCategory(data) {
    setCatFormBusy(true);
    try {
      if (data.id) {
        const updated = await apiRequest(`/blog/admin/categories/${data.id}`, "PUT", data);
        setBlogCategories((prev) => prev.map((c) => c.id === data.id ? { ...c, ...updated } : c));
        showToast("success", "Category updated.");
      } else {
        const created = await apiRequest("/blog/admin/categories", "POST", data);
        setBlogCategories((prev) => [...prev, created]);
        showToast("success", "Category created.");
      }
      setCatForm(null);
    } catch (e) {
      showToast("error", e.message || "Failed to save category.");
    } finally {
      setCatFormBusy(false);
    }
  }

  async function deleteBlogCategory(id, name) {
    askConfirm({
      title: "Delete category?",
      description: `Delete category "${name}".`,
      label: "Delete",
      successMsg: "Category deleted.",
      action: async () => {
        await apiRequest(`/blog/admin/categories/${id}`, "DELETE");
        setBlogCategories((prev) => prev.filter((c) => c.id !== id));
      },
    });
  }

  async function saveBlogTag(data) {
    setTagFormBusy(true);
    try {
      if (data.id) {
        const updated = await apiRequest(`/blog/admin/tags/${data.id}`, "PUT", data);
        setBlogTags((prev) => prev.map((t) => t.id === data.id ? { ...t, ...updated } : t));
        showToast("success", "Tag updated.");
      } else {
        const created = await apiRequest("/blog/admin/tags", "POST", data);
        setBlogTags((prev) => [...prev, created]);
        showToast("success", "Tag created.");
      }
      setTagForm(null);
    } catch (e) {
      showToast("error", e.message || "Failed to save tag.");
    } finally {
      setTagFormBusy(false);
    }
  }

  async function deleteBlogTag(id, name) {
    askConfirm({
      title: "Delete tag?",
      description: `Delete tag "#${name}".`,
      label: "Delete",
      successMsg: "Tag deleted.",
      action: async () => {
        await apiRequest(`/blog/admin/tags/${id}`, "DELETE");
        setBlogTags((prev) => prev.filter((t) => t.id !== id));
      },
    });
  }

  // ── Research & Development state ──────────────────────────────────────────

  const [rdItems, setRdItems] = useState([]);
  const [rdLoaded, setRdLoaded] = useState(false);
  const [rdLoading, setRdLoading] = useState(false);
  const [rdForm, setRdForm] = useState(null);
  const [rdFormBusy, setRdFormBusy] = useState(false);

  const loadRd = useCallback(async () => {
    setRdLoading(true);
    try {
      const items = await apiRequest("/research/admin/items", "GET");
      setRdItems(items || []);
      setRdLoaded(true);
    } catch (e) {
      showToast("error", e.message || "Failed to load R&D items.");
    } finally {
      setRdLoading(false);
    }
  }, []);

  useEffect(() => {
    if (tab === "research" && !rdLoaded) loadRd();
  }, [tab, rdLoaded, loadRd]);

  async function saveRdItem(data) {
    setRdFormBusy(true);
    try {
      if (data.id) {
        const updated = await apiRequest(`/research/admin/items/${data.id}`, "PUT", data);
        setRdItems((prev) => prev.map((i) => i.id === data.id ? { ...i, ...updated } : i));
        showToast("success", "Item updated.");
      } else {
        const created = await apiRequest("/research/admin/items", "POST", data);
        setRdItems((prev) => [created, ...prev]);
        showToast("success", "Item created.");
      }
      setRdForm(null);
    } catch (e) {
      showToast("error", e.message || "Failed to save item.");
    } finally {
      setRdFormBusy(false);
    }
  }

  async function deleteRdItem(id, title) {
    askConfirm({
      title: "Delete R&D item?",
      description: `Permanently delete "${title}". This cannot be undone.`,
      label: "Delete",
      successMsg: "Item deleted.",
      action: async () => {
        await apiRequest(`/research/admin/items/${id}`, "DELETE");
        setRdItems((prev) => prev.filter((i) => i.id !== id));
      },
    });
  }

  async function submitRefPayoutAction() {
    if (!refPayoutAction || !refActionReason.trim()) return;
    setRefActionBusy(true);
    try {
      await apiRequest(`/referrals/admin/payouts/${refPayoutAction.payout.id}`, "PATCH", {
        action: refPayoutAction.action,
        reason: refActionReason.trim(),
        provider_reference: refActionRef.trim() || undefined,
      });
      setRefPayouts((prev) =>
        (prev || []).map((p) =>
          p.id === refPayoutAction.payout.id
            ? { ...p, status: refPayoutAction.action === "approve" ? "approved" : refPayoutAction.action === "mark_paid" ? "paid" : refPayoutAction.action === "reject" ? "rejected" : "action_required" }
            : p
        )
      );
      showToast("success", "Payout updated.");
      setRefPayoutAction(null);
      setRefActionReason("");
      setRefActionRef("");
    } catch (e) {
      showToast("error", e.message || "Action failed.");
    } finally {
      setRefActionBusy(false);
    }
  }

  async function submitRefRate() {
    if (!refRateEdit) return;
    const pct = parseFloat(refRateInput);
    if (isNaN(pct) || pct < 0 || pct > 100) {
      showToast("error", "Enter a rate between 0 and 100.");
      return;
    }
    const rate_bps = Math.round(pct * 100);
    setRefRateBusy(true);
    try {
      await apiRequest(`/referrals/admin/participants/${encodeURIComponent(refRateEdit.userId)}/rate`, "PATCH", { rate_bps });
      setRefParticipants((prev) =>
        (prev || []).map((p) =>
          p.user_id === refRateEdit.userId ? { ...p, custom_rate_bps: rate_bps } : p
        )
      );
      showToast("success", "Commission rate updated.");
      setRefRateEdit(null);
      setRefRateInput("");
    } catch (e) {
      showToast("error", e.message || "Failed to update rate.");
    } finally {
      setRefRateBusy(false);
    }
  }

  async function clearRefRate(userId) {
    try {
      await apiRequest(`/referrals/admin/participants/${encodeURIComponent(userId)}/rate`, "PATCH", { rate_bps: null });
      setRefParticipants((prev) =>
        (prev || []).map((p) =>
          p.user_id === userId ? { ...p, custom_rate_bps: null } : p
        )
      );
      showToast("success", "Rate reset to default.");
    } catch (e) {
      showToast("error", e.message || "Failed to reset rate.");
    }
  }

  // ── Toast helpers ─────────────────────────────────────────────────────────

  const showToast = useCallback((kind, msg) => {
    setToast({ kind, msg });
    setTimeout(() => setToast(null), 4000);
  }, []);

  // ── Workspace detail panel ────────────────────────────────────────────────

  async function openDetail(workspaceId) {
    setDetailLoading(true);
    try {
      const data = await apiRequest(`/admin/workspaces/${workspaceId}`, "GET");
      setDetail(data);
    } catch (e) {
      showToast("error", e.message || "Failed to load workspace detail.");
    } finally {
      setDetailLoading(false);
    }
  }

  function refreshDetail() {
    if (detail?.id) openDetail(detail.id);
  }

  // ── Confirm + action execution ────────────────────────────────────────────

  function askConfirm(payload) {
    setConfirm(payload);
  }

  async function executeConfirm() {
    if (!confirm) return;
    setActionLoading(true);
    try {
      await confirm.action();
      showToast("success", confirm.successMsg || "Done.");
      setConfirm(null);
      loadStats(true);
      if (detail) refreshDetail();
      if (confirm.afterAction) confirm.afterAction();
    } catch (e) {
      showToast("error", e.message || "Action failed.");
      setConfirm(null);
    } finally {
      setActionLoading(false);
    }
  }

  // ── Per-entity actions ────────────────────────────────────────────────────

  function deleteUser(userId, userEmail) {
    askConfirm({
      title: "Delete user account?",
      description: `This permanently deletes "${userEmail}" and all their workspace data. This cannot be undone.`,
      label: "Delete user",
      successMsg: `User "${userEmail}" deleted.`,
      afterAction: () => setUserDetail(null),
      action: () => apiRequest(`/admin/users/${encodeURIComponent(userId)}`, "DELETE"),
    });
  }

  // The business's own "Open for proposals" setting. Never publishes its Marketplace listing.
  function switchProposals(ws) {
    const name = ws.name || "Unnamed";
    const opening = !ws.proposals_open;
    askConfirm({
      title: opening ? "Open for proposals?" : "Close to proposals?",
      description: opening
        ? `Businesses on the Marketplace will be able to send proposals to "${name}". Its Marketplace listing isn't changed${ws.listing_live ? "." : ": it isn't live, so proposals reach it only once the owner publishes it."}`
        : `"${name}" will stop receiving new proposals. Proposals it already has are kept.`,
      label: opening ? "Open for proposals" : "Close to proposals",
      successMsg: opening ? `"${name}" is open for proposals.` : `"${name}" is closed to proposals.`,
      action: () => apiRequest(`/admin/workspaces/${ws.id}/proposals`, "PATCH", { enabled: opening }),
    });
  }

  // A user's proposals state in words, for sorting and filtering the Users table.
  const userProposals = (u) => {
    const owned = (stats?.workspaces || []).filter((w) => w.owner_id === u.id);
    return !owned.length ? "No business" : owned.some((w) => w.proposals_open) ? "Open" : "Closed";
  };

  // The same switch for a user: every business they own opens or closes together.
  function switchUserProposals(u, owned) {
    const opening = !owned.some((w) => w.proposals_open);
    const who = u.email || "this user";
    const count = owned.length === 1 ? `"${owned[0].name || "Unnamed"}"` : `their ${owned.length} businesses`;
    askConfirm({
      title: opening ? "Open for proposals?" : "Close to proposals?",
      description: opening
        ? `${count} will be open for proposals. Marketplace listings aren't changed.`
        : `${count} will stop receiving new proposals. Proposals already received are kept.`,
      label: opening ? "Open for proposals" : "Close to proposals",
      successMsg: opening ? `${who} is open for proposals.` : `${who} is closed to proposals.`,
      action: () => Promise.all(owned.map((w) => apiRequest(`/admin/workspaces/${w.id}/proposals`, "PATCH", { enabled: opening }))),
    });
  }

  function deleteWorkspace(workspaceId, workspaceName) {
    askConfirm({
      title: "Delete workspace?",
      description: `This permanently deletes "${workspaceName}" including all members, invitations, and workspace data.`,
      label: "Delete workspace",
      successMsg: `Workspace "${workspaceName}" deleted.`,
      action: async () => {
        await apiRequest(`/admin/workspaces/${workspaceId}`, "DELETE");
        if (detail?.id === workspaceId) setDetail(null);
      },
    });
  }

  function removeMember(memberId, memberEmail) {
    askConfirm({
      title: "Remove workspace member?",
      description: `Remove "${memberEmail || memberId}" from this workspace. They will lose access immediately.`,
      label: "Remove member",
      successMsg: "Member removed.",
      action: () => apiRequest(`/admin/members/${memberId}`, "DELETE"),
    });
  }

  function revokeInvitation(invitationId, invEmail) {
    askConfirm({
      title: "Revoke invitation?",
      description: `Revoke the pending invitation${invEmail ? ` for "${invEmail}"` : ""}. The link will stop working immediately.`,
      label: "Revoke",
      successMsg: "Invitation revoked.",
      action: () => apiRequest(`/admin/invitations/${invitationId}/revoke`, "PATCH"),
    });
  }

  function bulkRevokePending() {
    const pending = (stats?.invitations || []).filter((i) => i.status === "pending");
    if (!pending.length) return;
    askConfirm({
      title: `Revoke all ${pending.length} pending invitation${pending.length > 1 ? "s" : ""}?`,
      description: "All pending invitation links will stop working immediately. Members who haven't accepted yet will lose their links.",
      label: `Revoke all ${pending.length}`,
      successMsg: `Revoked ${pending.length} pending invitation${pending.length > 1 ? "s" : ""}.`,
      action: async () => {
        await Promise.all(pending.map((i) => apiRequest(`/admin/invitations/${i.id}/revoke`, "PATCH")));
      },
    });
  }

  // ── Navigation helper ─────────────────────────────────────────────────────

  function goToTab(tabKey) {
    setTab(tabKey);
    setSearch("");
    setMenuOpen(false);
    setParams({ tab: tabKey }, { replace: true });      // a refresh or a shared link opens the same section
  }

  // ── Derived / filtered data ───────────────────────────────────────────────

  const q = search.trim().toLowerCase();

  const filteredWorkspaces = useMemo(() =>
    (stats?.workspaces || []).filter((w) =>
      !q || w.name?.toLowerCase().includes(q) || w.id?.toLowerCase().includes(q) || w.owner_email?.toLowerCase().includes(q)
    ), [stats?.workspaces, q]);

  const filteredUsers = useMemo(() =>
    (stats?.users || []).filter((u) =>
      !q || u.email?.toLowerCase().includes(q) || u.id?.toLowerCase().includes(q) ||
      u.name?.toLowerCase().includes(q) || u.company?.toLowerCase().includes(q)
    ), [stats?.users, q]);

  const filteredMembers = useMemo(() =>
    (stats?.members || []).filter((m) =>
      !q || m.user_email?.toLowerCase().includes(q) || m.workspace_name?.toLowerCase().includes(q)
    ), [stats?.members, q]);

  const filteredInvitations = useMemo(() => {
    const statusMatch = (i) => invitationFilter === "all" || i.status === invitationFilter;
    return (stats?.invitations || []).filter((i) =>
      statusMatch(i) &&
      (!q || i.invited_email?.toLowerCase().includes(q) || i.workspace_name?.toLowerCase().includes(q) || i.status?.includes(q))
    );
  }, [stats?.invitations, q, invitationFilter]);

  const filteredUpgrades = useMemo(() =>
    (upgrades || []).filter((u) =>
      !q || u.email?.toLowerCase().includes(q) || u.feature?.toLowerCase().includes(q) || u.source?.toLowerCase().includes(q)
    ), [upgrades, q]);

  const filteredModuleInterest = useMemo(() =>
    (moduleInterest || []).filter((m) =>
      !q || m.email?.toLowerCase().includes(q) || m.feature?.toLowerCase().includes(q)
    ), [moduleInterest, q]);

  const filteredSupport = useMemo(() =>
    (supportMessages || []).filter((m) =>
      !q || m.name?.toLowerCase().includes(q) || m.email?.toLowerCase().includes(q) || m.message?.toLowerCase().includes(q) || m.type?.toLowerCase().includes(q)
    ), [supportMessages, q]);

  const filteredMailingList = useMemo(() =>
    (mailingList || []).filter((m) =>
      !q || m.email?.toLowerCase().includes(q) || m.source?.toLowerCase().includes(q)
    ), [mailingList, q]);

  const filteredDemoRequests = useMemo(() =>
    (demoRequests || []).filter((m) =>
      !q || m.name?.toLowerCase().includes(q) || m.email?.toLowerCase().includes(q) || m.company?.toLowerCase().includes(q) || m.role?.toLowerCase().includes(q)
    ), [demoRequests, q]);

  const tabCounts = {
    workspaces: stats?.total_workspaces ?? 0,
    users: stats?.total_users ?? 0,
    members: stats?.total_members ?? 0,
    invitations: stats?.total_invitations ?? 0,
  };

  const invStatusCounts = useMemo(() => {
    const all = stats?.invitations || [];
    return {
      all: all.length,
      pending: all.filter((i) => i.status === "pending").length,
      accepted: all.filter((i) => i.status === "accepted").length,
      revoked: all.filter((i) => i.status === "revoked").length,
    };
  }, [stats?.invitations]);

  const insights = useMemo(() => {
    if (!stats) return [];
    const ownedEmails = new Set((stats.workspaces || []).map((w) => w.owner_email));
    const memberEmails = new Set((stats.members || []).map((m) => m.user_email));
    const orphaned = (stats.users || []).filter((u) => !ownedEmails.has(u.email) && !memberEmails.has(u.email));
    const pendingInv = (stats.invitations || []).filter((i) => i.status === "pending");
    const soloWs = (stats.workspaces || []).filter((w) => (w.member_count ?? 0) === 0);
    return [
      {
        id: "orphaned", color: "amber", label: "Users without a workspace", count: orphaned.length,
        description: "Accounts with no owned workspace and no memberships. These users may have dropped off during onboarding.",
        onAction: () => goToTab("users"), actionLabel: "View users →",
      },
      {
        id: "pending", color: "sky", label: "Pending invitations", count: pendingInv.length,
        description: "Open invitation links still waiting to be claimed. Consider following up or revoking stale links.",
        onAction: () => { goToTab("invitations"); setInvitationFilter("pending"); }, actionLabel: "View pending →",
      },
      {
        id: "solo", color: "violet", label: "Solo workspaces", count: soloWs.length,
        description: "Workspaces with no team members yet. These owners may benefit from guided activation.",
        onAction: () => goToTab("workspaces"), actionLabel: "View workspaces →",
      },
      {
        id: "upgrades", color: "emerald", label: "Upgrade intent clicks", count: stats.total_upgrade_clicks ?? 0,
        description: "Users who clicked an upgrade prompt. Warm leads for outreach or product feedback.",
        onAction: () => goToTab("upgrades"), actionLabel: "View upgrade clicks →",
      },
    ];
  }, [stats]);

  const platformMetrics = useMemo(() => {
    if (!stats) return [];
    const ws = stats.workspaces || [];
    const inv = stats.invitations || [];
    const accepted = inv.filter((i) => i.status === "accepted").length;
    const wsWithMembers = ws.filter((w) => (w.member_count ?? 0) > 0).length;
    const pct = (n, d) => (d > 0 ? `${Math.round((n / d) * 100)}%` : "—");
    return [
      { label: "Invitation acceptance rate", value: pct(accepted, inv.length), sub: `${accepted} of ${inv.length} invitations accepted` },
      { label: "Team adoption rate", value: pct(wsWithMembers, ws.length), sub: `${wsWithMembers} of ${ws.length} workspaces have team members` },
      { label: "Avg. members / workspace", value: ws.length > 0 ? (stats.total_members / ws.length).toFixed(1) : "—", sub: `${stats.total_members} members across ${ws.length} workspaces` },
      { label: "Validation completion rate", value: pct(stats.total_validated_workspaces, ws.length), sub: `${stats.total_validated_workspaces} of ${ws.length} workspaces validated` },
      { label: "Simulation usage rate", value: pct(stats.total_simulations, ws.length), sub: `${stats.total_simulations} simulation runs total` },
      { label: "Blueprint generation rate", value: pct(stats.total_blueprints, ws.length), sub: `${stats.total_blueprints} blueprints generated` },
      { label: "Blueprints", value: stats.total_blueprints ?? "—", sub: "Generated in total" },
      { label: "Validated workspaces", value: stats.total_validated_workspaces ?? "—", sub: "Completed idea validation" },
    ];
  }, [stats]);

  // ── Guard states ──────────────────────────────────────────────────────────

  if (!isAdmin && moderator === null) {
    return <div className="flex min-h-screen items-center justify-center bg-slate-50"><p role="status" className="text-sm text-slate-500">Loading…</p></div>;
  }

  if (!isAdmin && !moderator) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center bg-slate-50 px-4 text-center">
        <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-slate-100">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="h-8 w-8 text-slate-400">
            <path strokeLinecap="round" strokeLinejoin="round" d="M16.5 10.5V6.75a4.5 4.5 0 10-9 0v3.75m-.75 11.25h10.5a2.25 2.25 0 002.25-2.25v-6.75a2.25 2.25 0 00-2.25-2.25H6.75a2.25 2.25 0 00-2.25 2.25v6.75a2.25 2.25 0 002.25 2.25z" />
          </svg>
        </div>
        <h2 className="mt-4 text-lg font-semibold text-slate-900">Access restricted</h2>
        <p className="mt-2 max-w-xs text-sm text-slate-500">This page is restricted to system administrators only.</p>
        <button type="button" onClick={() => navigate("/dashboard")}
          className="mt-6 rounded-xl bg-brand-600 px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-brand-700">
          Back to dashboard
        </button>
      </div>
    );
  }

  if (loading && isAdmin) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-3 bg-slate-50">
        <img src={logoUrl} alt="EnterprateAI" className="h-8 w-auto opacity-60" />
        <div className="h-6 w-6 animate-spin rounded-full border-2 border-brand-200 border-t-brand-600" />
        <p className="text-xs text-slate-400">Loading system data…</p>
      </div>
    );
  }

  if (error && isAdmin) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-3 bg-slate-50 px-4 text-center">
        <p className="text-sm font-medium text-slate-700">Failed to load data</p>
        <p className="text-xs text-slate-400">{error}</p>
        <button type="button" onClick={() => loadStats()}
          className="mt-2 rounded-xl bg-brand-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-brand-700">
          Retry
        </button>
      </div>
    );
  }

  // ── Render ────────────────────────────────────────────────────────────────

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-slate-50">

      <ConfirmModal confirm={confirm} onCancel={() => setConfirm(null)} onConfirm={executeConfirm} loading={actionLoading} />

      {(detail || detailLoading) && (
        <WorkspaceDetailPanel
          detail={detail}
          onClose={() => setDetail(null)}
          onDeleteMember={(id) => removeMember(id, detail?.members?.find((m) => m.id === id)?.email)}
          onRevokeInvitation={(id) => revokeInvitation(id, detail?.invitations?.find((i) => i.id === id)?.email)}
          actionLoading={actionLoading}
          onRestore={() => { loadStats(true); refreshDetail(); }}
          onRename={(wsId, newName) => {
            setDetail((d) => d ? { ...d, name: newName } : d);
            loadStats(true);
          }}
        />
      )}

      {userDetail && (
        <UserDetailPanel
          user={userDetail}
          stats={stats}
          upgrades={upgrades}
          onClose={() => setUserDetail(null)}
          onDeleteUser={deleteUser}
          onDeleteWorkspace={deleteWorkspace}
          onUserUpdated={(updatedUser) => {
            setUserDetail((prev) => prev ? { ...prev, ...updatedUser } : prev);
            loadStats(true);
          }}
          showToast={showToast}
          actionLoading={actionLoading}
        />
      )}

      <Toast toast={toast} onDismiss={() => setToast(null)} />

      {/* Top bar */}
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="flex items-center gap-3 px-4 py-3 sm:px-6">
          <button type="button" aria-label="Menu" aria-haspopup="dialog" aria-expanded={menuOpen} onClick={() => setMenuOpen(true)}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-slate-200 text-slate-700 lg:hidden">
            <svg className="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16" /></svg>
          </button>
          <Link to="/" aria-label="EnterprateAI home" className="shrink-0"><img src={logoUrl} alt="EnterprateAI" className="h-7 w-auto sm:h-8" /></Link>
          <div className="h-5 w-px bg-slate-200" />
          <div className="flex items-center gap-2">
            <span className="whitespace-nowrap text-sm font-semibold text-slate-800">{marketplaceOnly ? "Marketplace moderation" : "System Admin"}</span>
            <span className="hidden rounded-full bg-brand-100 px-2.5 py-0.5 text-[11px] font-semibold text-brand-700 sm:inline">
              Control Panel
            </span>
          </div>
          <div className="ml-auto flex items-center gap-3">
            <Link to="/dashboard" className="whitespace-nowrap rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-50">Dashboard</Link>
            <span className="hidden text-xs text-slate-400 sm:block">{email}</span>
            <span className="hidden rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700 sm:inline">{marketplaceOnly ? "Moderator" : "Admin"}</span>
          </div>
        </div>
      </header>

      <div className="flex flex-1 overflow-hidden">

        {/* Sidebar: the app sidebar's item style, in groups. Below 1024px the same list opens from the menu button. */}
        <aside className="hidden w-64 shrink-0 flex-col border-r border-slate-200 bg-white lg:flex">
          <div className="flex-1 overflow-y-auto py-4 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            <AdminSidebar current={tab} onGo={goToTab} counts={tabCounts} only={marketplaceOnly ? (i) => i.marketplace : null} />
          </div>
        </aside>
        <AdminDrawer open={menuOpen} onClose={() => setMenuOpen(false)}>
          <AdminSidebar current={tab} onGo={goToTab} counts={tabCounts} only={marketplaceOnly ? (i) => i.marketplace : null} />
        </AdminDrawer>

        <div className="ea-scroll flex-1 overflow-y-auto overflow-x-hidden">
        <main className="mx-auto max-w-6xl space-y-5 px-4 py-6 pb-10 sm:px-6">

        {(() => {
          const [lead, accent, subtitle] = PAGE_TITLE[tab.startsWith("marketplace-") ? "marketplace" : tab] || PAGE_TITLE.overview;
          return <AdminHeader lead={lead} accent={accent} subtitle={subtitle} updatedAt={isAdmin ? updatedAt : null} onRefresh={isAdmin ? () => loadStats(true) : null} refreshing={refreshing} />;
        })()}

        {tab.startsWith("marketplace-") && <AdminClaims section={tab.slice("marketplace-".length)} onSection={(key) => goToTab(`marketplace-${key}`)} superadmin={isAdmin} onTeam={onTeam} />}

        {tab === "overview" && isAdmin && (
          <div className="space-y-5">

            {/* Platform health: the headline figures, each with new records per week where there is a history */}
            <section aria-label="Platform health">
              <h2 className="mb-3 text-base font-bold text-slate-900">Platform health</h2>
              <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
                {STAT_CONFIG.map((cfg, n) => (
                  <KpiTile key={cfg.key} label={cfg.label} value={stats[cfg.key]} series={cfg.list ? weeklySeries(stats[cfg.list]) : null}
                    className={n === STAT_CONFIG.length - 1 ? "col-span-2 md:col-span-1" : ""}
                    hint={cfg.list ? "New per week, last 8 weeks" : null} onClick={cfg.targetTab ? () => goToTab(cfg.targetTab) : undefined} />
                ))}
              </div>
            </section>

            {/* 1 — Actionable insights */}
            <section>
              <h2 className="mb-3 text-base font-bold text-slate-900">Actionable insights</h2>
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
                {insights.map((ins) => (
                  <InsightCard
                    key={ins.id}
                    label={ins.label}
                    count={ins.count}
                    description={ins.description}
                    color={ins.color}
                    onAction={ins.onAction}
                    actionLabel={ins.actionLabel}
                  />
                ))}
              </div>
            </section>

            {/* 2 — Platform health metrics */}
            <section className="rounded-2xl border border-slate-200 bg-white p-5">
              <h2 className="mb-4 text-base font-bold text-slate-900">Health metrics</h2>
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                {platformMetrics.map((m) => (
                  <div key={m.label} className="rounded-xl border border-slate-100 bg-slate-50 px-3 py-3">
                    <div className="text-xl font-bold tabular-nums text-slate-900">{m.value}</div>
                    <div className="mt-0.5 text-[11px] font-semibold text-slate-700 leading-tight">{m.label}</div>
                    <div className="mt-1 text-[10px] text-slate-400 leading-tight">{m.sub}</div>
                  </div>
                ))}
              </div>
            </section>

            {/* 3 — AI usage snapshot */}
            {stats?.ai_usage && (
              <section className="rounded-2xl border border-slate-200 bg-white p-5">
                <div className="mb-4 flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-slate-800">AI usage snapshot</h2>
                  <button type="button" onClick={() => goToTab("ai-usage")} className="text-xs font-medium text-brand-600 hover:text-brand-700">Full report →</button>
                </div>
                <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
                  {[
                    { label: "Total calls", value: (stats.ai_usage.total_calls ?? 0).toLocaleString() },
                    { label: "Total tokens", value: (stats.ai_usage.total_tokens ?? 0).toLocaleString() },
                    { label: "Input tokens", value: (stats.ai_usage.input_tokens ?? 0).toLocaleString() },
                    { label: "Est. cost (USD)", value: stats.ai_usage.estimated_cost_usd != null ? `$${Number(stats.ai_usage.estimated_cost_usd).toFixed(4)}` : "—" },
                  ].map((m) => (
                    <div key={m.label} className="rounded-xl border border-slate-100 bg-slate-50 px-3 py-3">
                      <div className="text-xl font-bold tabular-nums text-slate-900">{m.value}</div>
                      <div className="mt-0.5 text-[11px] font-semibold text-slate-500">{m.label}</div>
                    </div>
                  ))}
                </div>
                {(stats.ai_usage.by_feature || []).length > 0 && (
                  <div className="divide-y divide-slate-50">
                    <div className="flex items-center justify-between pb-1 text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                      <span>Feature</span>
                      <span className="flex gap-6">
                        <span>Calls</span>
                        <span>Tokens</span>
                        <span>Cost (USD)</span>
                      </span>
                    </div>
                    {(stats.ai_usage.by_feature || []).slice(0, 8).map((row) => (
                      <div key={row.label} className="flex items-center justify-between gap-3 py-1.5 text-[12px]">
                        <span className="truncate text-slate-700">{row.label}</span>
                        <span className="flex shrink-0 gap-6 tabular-nums text-slate-500">
                          <span className="w-10 text-right">{row.calls}</span>
                          <span className="w-16 text-right">{(row.tokens || 0).toLocaleString()}</span>
                          <span className="w-20 text-right">{row.estimated_cost_usd == null ? "Rate unavailable" : "$" + Number(row.estimated_cost_usd).toFixed(5)}</span>
                        </span>
                      </div>
                    ))}
                  </div>
                )}
                {!(stats.ai_usage.by_feature || []).length && (
                  <p className="text-xs text-slate-400">No AI usage recorded yet. Apply migration <code className="font-mono text-[11px]">041_ai_usage_events</code> to start tracking.</p>
                )}
              </section>
            )}
            {stats?.ai_usage?.agent && <AgentSpend usage={stats.ai_usage} compact />}

            {/* 4 — Recent workspaces + users (compact reference) */}
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
              <section className="rounded-2xl border border-slate-200 bg-white p-4">
                <div className="mb-3 flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-slate-800">Recent workspaces</h2>
                  <button type="button" onClick={() => goToTab("workspaces")} className="text-xs font-medium text-brand-600 hover:text-brand-700">View all →</button>
                </div>
                <div className="divide-y divide-slate-50">
                  {(stats.workspaces || []).slice(0, 5).map((r) => (
                    <div key={r.id} className="flex items-center justify-between gap-3 py-2">
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-[13px] font-medium text-slate-800">{r.name || "Unnamed"}</div>
                        <div className="truncate text-[11px] text-slate-400">{r.owner_email || "—"}</div>
                      </div>
                      <span className="shrink-0 text-[11px] text-slate-400 whitespace-nowrap">{formatDate(r.created_at)}</span>
                    </div>
                  ))}
                  {!(stats.workspaces || []).length && <p className="py-3 text-xs text-slate-400">No workspaces yet</p>}
                </div>
              </section>

              <section className="rounded-2xl border border-slate-200 bg-white p-4">
                <div className="mb-3 flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-slate-800">Recent users</h2>
                  <button type="button" onClick={() => goToTab("users")} className="text-xs font-medium text-brand-600 hover:text-brand-700">View all →</button>
                </div>
                <div className="divide-y divide-slate-50">
                  {(stats.users || []).slice(0, 5).map((r) => (
                    <div key={r.id} className="flex items-center justify-between gap-3 py-2">
                      <div className="min-w-0 flex-1 flex items-center gap-2">
                        <span className="truncate text-[13px] font-medium text-slate-800">{r.email}</span>
                        {r.is_blocked && <span className="shrink-0 rounded-full bg-rose-100 px-1.5 py-0.5 text-[10px] font-semibold text-rose-600">Blocked</span>}
                      </div>
                      <button
                        type="button"
                        onClick={() => setUserDetail(r)}
                        className="shrink-0 rounded-lg border border-brand-200 bg-brand-50 px-2 py-0.5 text-[11px] font-semibold text-brand-700 transition hover:bg-brand-100"
                      >
                        Manage
                      </button>
                    </div>
                  ))}
                  {!(stats.users || []).length && <p className="py-3 text-xs text-slate-400">No users yet</p>}
                </div>
              </section>
            </div>

            {/* 5 — Data exports + Bulk ops */}
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
              <section className="rounded-2xl border border-slate-200 bg-white p-5">
                <h2 className="mb-1 text-sm font-semibold text-slate-800">Data exports</h2>
                <p className="mb-4 text-[12px] text-slate-400">Download platform data as CSV for analytics or offline reporting.</p>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {[
                    {
                      label: "All users", sub: `${stats?.total_users ?? 0} records`,
                      onClick: () => downloadCSV(stats?.users || [], [
                        { key: "id", label: "ID" }, { key: "email", label: "Email" }, { key: "created_at", label: "Joined" },
                      ], "users.csv"),
                    },
                    {
                      label: "All workspaces", sub: `${stats?.total_workspaces ?? 0} records`,
                      onClick: () => downloadCSV(stats?.workspaces || [], [
                        { key: "id", label: "ID" }, { key: "name", label: "Name" }, { key: "owner_email", label: "Owner" },
                        { key: "member_count", label: "Members" }, { key: "created_at", label: "Created" },
                      ], "workspaces.csv"),
                    },
                    {
                      label: "All members", sub: `${stats?.total_members ?? 0} records`,
                      onClick: () => downloadCSV(stats?.members || [], [
                        { key: "id", label: "ID" }, { key: "user_email", label: "User Email" }, { key: "workspace_name", label: "Workspace" },
                        { key: "permission_type", label: "Permission" }, { key: "created_at", label: "Added" },
                      ], "members.csv"),
                    },
                    {
                      label: "All invitations", sub: `${stats?.total_invitations ?? 0} records`,
                      onClick: () => downloadCSV(stats?.invitations || [], [
                        { key: "id", label: "ID" }, { key: "workspace_name", label: "Workspace" }, { key: "invited_email", label: "Email" },
                        { key: "status", label: "Status" }, { key: "created_at", label: "Sent" },
                      ], "invitations.csv"),
                    },
                    {
                      label: "Upgrade clicks", sub: upgradesLoaded ? `${upgrades?.length ?? 0} records` : "Load required",
                      onClick: upgradesLoaded
                        ? () => downloadCSV(upgrades || [], [
                            { key: "email", label: "Email" }, { key: "feature", label: "Feature" },
                            { key: "source", label: "Source" }, { key: "clicked_at", label: "Clicked At" },
                          ], "upgrade-clicks.csv")
                        : () => { loadUpgrades(); showToast("success", "Upgrade data loading — try again in a moment."); },
                    },
                  ].map((item) => (
                    <button
                      key={item.label}
                      type="button"
                      onClick={item.onClick}
                      className="flex items-center gap-3 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-left transition hover:border-brand-200 hover:bg-brand-50 group"
                    >
                      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-white border border-slate-200 text-slate-500 group-hover:border-brand-200 group-hover:text-brand-600 transition">
                        <DownloadIcon />
                      </div>
                      <div className="min-w-0">
                        <div className="text-[13px] font-semibold text-slate-800">{item.label}</div>
                        <div className="text-[11px] text-slate-400">{item.sub}</div>
                      </div>
                    </button>
                  ))}
                </div>
              </section>

              <section className="rounded-2xl border border-slate-200 bg-white p-5">
                <h2 className="mb-1 text-sm font-semibold text-slate-800">Bulk operations</h2>
                <p className="mb-4 text-[12px] text-slate-400">Platform-wide actions that affect multiple records at once. Use with care.</p>
                <div className="flex items-start gap-4 rounded-xl border border-amber-100 bg-amber-50 p-4">
                  <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-amber-100 text-amber-700">
                    <BanIcon />
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="text-[13px] font-semibold text-slate-800">Revoke all pending invitations</div>
                    <div className="mt-0.5 text-[11px] text-slate-500">
                      Immediately invalidates all {invStatusCounts.pending} pending invitation link{invStatusCounts.pending !== 1 ? "s" : ""} across the platform.
                    </div>
                    <button
                      type="button"
                      disabled={invStatusCounts.pending === 0}
                      onClick={bulkRevokePending}
                      className="mt-3 rounded-xl bg-amber-600 px-4 py-2 text-[12px] font-semibold text-white transition hover:bg-amber-700 disabled:opacity-40"
                    >
                      Revoke {invStatusCounts.pending} pending
                    </button>
                  </div>
                </div>
              </section>
            </div>

          </div>
        )}

        {/* ── AI Usage ── */}
        {tab === "ai-usage" && isAdmin && (
          <div className="space-y-5">
            {/* Summary metrics */}
            <section className="rounded-2xl border border-slate-200 bg-white p-5">
              <h2 className="mb-4 text-sm font-semibold text-slate-800">AI usage summary</h2>
              {stats?.ai_usage ? (
                <>
                  <div className="mb-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
                    {[
                      { label: "Total calls", value: (stats.ai_usage.total_calls ?? 0).toLocaleString() },
                      { label: "Total tokens", value: (stats.ai_usage.total_tokens ?? 0).toLocaleString() },
                      { label: "Input tokens", value: (stats.ai_usage.input_tokens ?? 0).toLocaleString() },
                      { label: "Output tokens", value: (stats.ai_usage.output_tokens ?? 0).toLocaleString() },
                    ].map((m) => (
                      <div key={m.label} className="rounded-xl border border-slate-100 bg-slate-50 px-3 py-3">
                        <div className="text-xl font-bold tabular-nums text-slate-900">{m.value}</div>
                        <div className="mt-0.5 text-[11px] font-semibold text-slate-500">{m.label}</div>
                      </div>
                    ))}
                  </div>
                  <div className="rounded-xl border border-emerald-100 bg-emerald-50 px-4 py-3 inline-flex items-baseline gap-2">
                    <span className="text-2xl font-bold tabular-nums text-emerald-800">
                      {stats.ai_usage.estimated_cost_usd != null ? `$${Number(stats.ai_usage.estimated_cost_usd).toFixed(4)}` : "—"}
                    </span>
                    <span className="text-xs font-semibold text-emerald-600">estimated total cost (USD)</span>
                  </div>
                  <p className="mt-2 text-[11px] text-slate-400">Prices based on published OpenAI / Anthropic / Gemini rates. Actual invoices may differ.</p>
                </>
              ) : (
                <p className="text-sm text-slate-400">No AI usage data yet. Run any AI feature to start tracking.</p>
              )}
            </section>

            <ReadinessPolicyAdmin />
            <AgentSpend usage={stats?.ai_usage} />

            {/* By feature + By model side by side */}
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
              <section className="rounded-2xl border border-slate-200 bg-white p-5">
                <h2 className="mb-3 text-sm font-semibold text-slate-800">By feature</h2>
                {(stats?.ai_usage?.by_feature || []).length ? (
                  <div className="divide-y divide-slate-50">
                    <div className="flex items-center justify-between pb-1 text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                      <span>Feature</span>
                      <span className="flex gap-5 pr-1">
                        <span>Calls</span>
                        <span>Tokens</span>
                        <span>Cost</span>
                      </span>
                    </div>
                    {(stats.ai_usage.by_feature || []).map((row) => (
                      <div key={row.label} className="flex items-center justify-between gap-2 py-1.5 text-[12px]">
                        <span className="truncate text-slate-700 font-mono text-[11px]">{row.label}</span>
                        <span className="flex shrink-0 gap-5 tabular-nums text-slate-500">
                          <span className="w-8 text-right">{row.calls}</span>
                          <span className="w-16 text-right">{(row.tokens || 0).toLocaleString()}</span>
                          <span className="w-16 text-right">{row.estimated_cost_usd == null ? "Rate unavailable" : "$" + Number(row.estimated_cost_usd).toFixed(5)}</span>
                        </span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-slate-400">No data yet.</p>
                )}
              </section>

              <section className="rounded-2xl border border-slate-200 bg-white p-5">
                <h2 className="mb-3 text-sm font-semibold text-slate-800">By provider / model</h2>
                {(stats?.ai_usage?.by_model || []).length ? (
                  <div className="divide-y divide-slate-50">
                    <div className="flex items-center justify-between pb-1 text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                      <span>Provider / Model</span>
                      <span className="flex gap-5 pr-1">
                        <span>Calls</span>
                        <span>Tokens</span>
                        <span>Cost</span>
                      </span>
                    </div>
                    {(stats.ai_usage.by_model || []).map((row) => (
                      <div key={row.label} className="flex items-center justify-between gap-2 py-1.5 text-[12px]">
                        <span className="truncate font-mono text-[11px] text-slate-700">{row.label}</span>
                        <span className="flex shrink-0 gap-5 tabular-nums text-slate-500">
                          <span className="w-8 text-right">{row.calls}</span>
                          <span className="w-16 text-right">{(row.tokens || 0).toLocaleString()}</span>
                          <span className="w-16 text-right">{row.estimated_cost_usd == null ? "Rate unavailable" : "$" + Number(row.estimated_cost_usd).toFixed(5)}</span>
                        </span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-slate-400">No data yet.</p>
                )}
              </section>
            </div>

            {/* Top users by cost */}
            <section className="rounded-2xl border border-slate-200 bg-white p-5">
              <h2 className="mb-3 text-sm font-semibold text-slate-800">Top users by AI cost</h2>
              {(stats?.ai_usage?.by_user || []).length ? (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-max text-sm">
                    <thead>
                      <tr className="border-b border-slate-100 text-left text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                        <th className="pb-2 pr-4">User</th>
                        <th className="pb-2 pr-4 text-right">Calls</th>
                        <th className="pb-2 pr-4 text-right">Tokens</th>
                        <th className="pb-2 text-right">Est. Cost (USD)</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-50">
                      {(stats.ai_usage.by_user || []).map((row) => (
                        <tr key={row.user_id || row.email}>
                          <td className="py-2 pr-4 text-[12px] text-slate-700 font-mono">{row.email}</td>
                          <td className="py-2 pr-4 text-right text-[12px] tabular-nums text-slate-500">{row.calls}</td>
                          <td className="py-2 pr-4 text-right text-[12px] tabular-nums text-slate-500">{(row.tokens || 0).toLocaleString()}</td>
                          <td className="py-2 text-right text-[12px] tabular-nums text-slate-700 font-semibold">{row.estimated_cost_usd == null ? "Rate unavailable" : "$" + Number(row.estimated_cost_usd).toFixed(5)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="text-xs text-slate-400">No data yet.</p>
              )}
            </section>

            {/* Recent events */}
            <section className="rounded-2xl border border-slate-200 bg-white p-5">
              {(() => {
                const AI_PAGE_SIZE = 25;
                const allRecent = stats?.ai_usage?.recent || [];
                const now = new Date();

                const modelOptions = [...new Set(allRecent.map((r) => `${r.provider} / ${r.model}`).filter(Boolean))].sort();
                const userOptions = [...new Set(allRecent.map((r) => r.user_email || r.user_id).filter(Boolean))].sort();
                const featureOptions = [...new Set(allRecent.map((r) => r.feature).filter(Boolean))].sort();

                const filteredRecent = allRecent.filter((r) => {
                  if (aiModelFilter && `${r.provider} / ${r.model}` !== aiModelFilter) return false;
                  if (aiUserFilter && (r.user_email || r.user_id) !== aiUserFilter) return false;
                  if (aiFeatureFilter && r.feature !== aiFeatureFilter) return false;
                  if (aiDateFilter !== "all") {
                    const created = new Date(r.created_at);
                    if (aiDateFilter === "today") {
                      const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
                      if (created < today) return false;
                    } else if (aiDateFilter === "7d") {
                      if (created < new Date(now - 7 * 24 * 60 * 60 * 1000)) return false;
                    } else if (aiDateFilter === "30d") {
                      if (created < new Date(now - 30 * 24 * 60 * 60 * 1000)) return false;
                    }
                  }
                  return true;
                });

                const totalPages = Math.max(1, Math.ceil(filteredRecent.length / AI_PAGE_SIZE));
                const safePage = Math.min(aiPage, totalPages);
                const pagedRecent = filteredRecent.slice((safePage - 1) * AI_PAGE_SIZE, safePage * AI_PAGE_SIZE);
                const hasFilters = aiModelFilter || aiUserFilter || aiFeatureFilter || aiDateFilter !== "all";

                function clearFilters() {
                  setAiModelFilter(""); setAiUserFilter(""); setAiFeatureFilter(""); setAiDateFilter("all"); setAiPage(1);
                }

                const selCls = "rounded-lg border border-slate-200 bg-slate-50 px-2 py-1.5 text-[12px] text-slate-700 outline-none focus:border-brand-300 focus:ring-1 focus:ring-brand-100";

                return (
                  <>
                    <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <h2 className="text-sm font-semibold text-slate-800">Recent AI calls</h2>
                        {hasFilters && (
                          <span className="text-[11px] text-slate-400">{filteredRecent.length} of {allRecent.length}</span>
                        )}
                      </div>
                      <button
                        type="button"
                        onClick={() => downloadCSV(filteredRecent, [
                          { key: "created_at", label: "Time" },
                          { key: "user_email", label: "User" },
                          { key: "feature", label: "Feature" },
                          { key: "provider", label: "Provider" },
                          { key: "model", label: "Model" },
                          { key: "input_tokens", label: "Input Tokens" },
                          { key: "output_tokens", label: "Output Tokens" },
                          { key: "total_tokens", label: "Total Tokens" },
                          { key: "estimated_cost_usd", label: "Cost (USD)" },
                        ], "ai-usage-recent.csv")}
                        className="flex items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 py-1.5 text-[12px] font-medium text-slate-600 transition hover:bg-slate-50"
                      >
                        <DownloadIcon />
                        Export{hasFilters ? " (filtered)" : ""}
                      </button>
                    </div>

                    {allRecent.length > 0 && (
                      <div className="mb-3 flex flex-wrap items-center gap-2">
                        <select value={aiDateFilter} onChange={(e) => { setAiDateFilter(e.target.value); setAiPage(1); }} className={selCls}>
                          <option value="all">All time</option>
                          <option value="today">Today</option>
                          <option value="7d">Last 7 days</option>
                          <option value="30d">Last 30 days</option>
                        </select>
                        {userOptions.length > 0 && (
                          <select value={aiUserFilter} onChange={(e) => { setAiUserFilter(e.target.value); setAiPage(1); }} className={selCls}>
                            <option value="">All users</option>
                            {userOptions.map((u) => <option key={u} value={u}>{u}</option>)}
                          </select>
                        )}
                        {featureOptions.length > 0 && (
                          <select value={aiFeatureFilter} onChange={(e) => { setAiFeatureFilter(e.target.value); setAiPage(1); }} className={selCls}>
                            <option value="">All features</option>
                            {featureOptions.map((f) => <option key={f} value={f}>{f}</option>)}
                          </select>
                        )}
                        {modelOptions.length > 0 && (
                          <select value={aiModelFilter} onChange={(e) => { setAiModelFilter(e.target.value); setAiPage(1); }} className={selCls}>
                            <option value="">All models</option>
                            {modelOptions.map((m) => <option key={m} value={m}>{m}</option>)}
                          </select>
                        )}
                        {hasFilters && (
                          <button type="button" onClick={clearFilters} className="text-[12px] font-medium text-brand-600 hover:text-brand-700">
                            Clear filters
                          </button>
                        )}
                      </div>
                    )}

                    {pagedRecent.length ? (
                      <>
                        <div className="overflow-x-auto">
                          <table className="w-full min-w-max text-[12px]">
                            <thead>
                              <tr className="border-b border-slate-100 text-left text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                                <th className="pb-2 pr-3">Time</th>
                                <th className="pb-2 pr-3">User</th>
                                <th className="pb-2 pr-3">Feature</th>
                                <th className="pb-2 pr-3">Provider</th>
                                <th className="pb-2 pr-3 text-right">In</th>
                                <th className="pb-2 pr-3 text-right">Out</th>
                                <th className="pb-2 text-right">Cost</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-50">
                              {pagedRecent.map((row) => (
                                <tr key={row.id}>
                                  <td className="py-1.5 pr-3 whitespace-nowrap text-slate-400">{formatDateTime(row.created_at)}</td>
                                  <td className="py-1.5 pr-3 max-w-[160px] truncate font-mono text-slate-600">{row.user_email || row.user_id || "—"}</td>
                                  <td className="py-1.5 pr-3 font-mono text-slate-700">{row.feature}</td>
                                  <td className="py-1.5 pr-3 text-slate-500">{row.provider} / {row.model}</td>
                                  <td className="py-1.5 pr-3 text-right tabular-nums text-slate-500">{(row.input_tokens || 0).toLocaleString()}</td>
                                  <td className="py-1.5 pr-3 text-right tabular-nums text-slate-500">{(row.output_tokens || 0).toLocaleString()}</td>
                                  <td className="py-1.5 text-right tabular-nums font-semibold text-slate-700">{row.estimated_cost_usd == null ? "Rate unavailable" : "$" + Number(row.estimated_cost_usd).toFixed(5)}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                        {totalPages > 1 && (
                          <div className="mt-3 flex items-center justify-between border-t border-slate-100 pt-3">
                            <span className="text-[11px] text-slate-400">
                              {(safePage - 1) * AI_PAGE_SIZE + 1}–{Math.min(safePage * AI_PAGE_SIZE, filteredRecent.length)} of {filteredRecent.length}
                            </span>
                            <div className="flex items-center gap-1">
                              <button type="button" disabled={safePage <= 1} onClick={() => setAiPage((p) => Math.max(1, p - 1))}
                                className="rounded-lg border border-slate-200 px-2.5 py-1 text-[12px] font-medium text-slate-600 transition hover:bg-slate-50 disabled:opacity-40">←</button>
                              <span className="px-2 text-[12px] text-slate-500">{safePage} / {totalPages}</span>
                              <button type="button" disabled={safePage >= totalPages} onClick={() => setAiPage((p) => Math.min(totalPages, p + 1))}
                                className="rounded-lg border border-slate-200 px-2.5 py-1 text-[12px] font-medium text-slate-600 transition hover:bg-slate-50 disabled:opacity-40">→</button>
                            </div>
                          </div>
                        )}
                      </>
                    ) : (
                      <p className="text-xs text-slate-400">
                        {allRecent.length ? "No calls match the current filters." : "No AI calls recorded yet. Run any AI feature to see events here."}
                      </p>
                    )}
                  </>
                );
              })()}
            </section>

          </div>
        )}

        {/* ── Workspaces ── */}
        {tab === "workspaces" && isAdmin && (
          <div className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
            <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
              <h2 className="text-sm font-semibold text-slate-800">
                All workspaces <span className="ml-1 text-slate-400 font-normal">({filteredWorkspaces.length})</span>
              </h2>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => downloadCSV(stats?.workspaces || [], [
                    { key: "id", label: "ID" },
                    { key: "name", label: "Name" },
                    { key: "owner_email", label: "Owner" },
                    { key: "member_count", label: "Members" },
                    { key: "invitation_count", label: "Invitations" },
                    { key: "created_at", label: "Created" },
                  ], "workspaces.csv")}
                  className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-[12px] font-semibold text-slate-600 transition hover:bg-slate-50"
                >
                  <DownloadIcon /> <span className="hidden sm:inline">Export CSV</span>
                </button>
                <SearchBar value={search} onChange={setSearch} placeholder="Search by name, owner…" />
              </div>
            </div>
            <DataTable
              columns={[
                { key: "name", label: "Workspace", render: (r) => (
                  <div>
                    <div className="font-medium text-slate-800">{r.name || "Unnamed"}</div>
                    <div className="text-[11px] text-slate-400">{r.owner_email || "—"}</div>
                  </div>
                )},
                { key: "id", label: "ID", render: (r) => <span className="font-mono text-[11px] text-slate-400">{r.id.slice(0, 12)}…</span> },
                { key: "member_count", label: "Members", render: (r) => <span className="text-xs tabular-nums">{r.member_count ?? 0}</span> },
                { key: "views", label: "Listing visits", sortValue: (r) => r.views || 0, filterable: false, render: (r) => (
                  <span className="block whitespace-nowrap"><span className="text-xs font-semibold tabular-nums text-slate-800">{(r.views || 0).toLocaleString()}</span>
                    <span className="block text-[10px] text-slate-500">{r.views_30 || 0} in 30 days</span></span>) },
                { key: "created_at", label: "Created", render: (r) => <span className="text-xs">{formatDate(r.created_at)}</span> },
                { key: "proposals", label: "Proposals", sortValue: (r) => (r.proposals_open ? "Open" : "Closed"), filterValue: (r) => (r.proposals_open ? "Open" : "Closed"), render: (r) => (
                  <div className="flex flex-col items-start gap-0.5">
                    <button type="button" onClick={() => switchProposals(r)} aria-pressed={Boolean(r.proposals_open)} aria-label={`${r.proposals_open ? "Close" : "Open"} ${r.name || "Unnamed"} for proposals`}
                      className={`rounded-full px-2.5 py-1 text-[11px] font-semibold transition ${r.proposals_open ? "bg-emerald-50 text-emerald-700 hover:bg-emerald-100" : "bg-slate-100 text-slate-600 hover:bg-slate-200"}`}>
                      {r.proposals_open ? "Open" : "Closed"}
                    </button>
                    {r.proposals_open && !r.listing_live && <span className="text-[10px] text-amber-700">Listing not live</span>}
                  </div>
                )},
                { key: "actions", label: "", tdClass: "w-20", render: (r) => (
                  <div className="flex items-center gap-1">
                    <ActionBtn variant="view" title="View details" onClick={() => openDetail(r.id)} disabled={detailLoading} />
                    <ActionBtn variant="danger" title="Delete workspace" onClick={() => deleteWorkspace(r.id, r.name || "Unnamed")} />
                  </div>
                )},
              ]}
              rows={filteredWorkspaces}
              emptyText={search ? "No workspaces match your search" : "No workspaces"}
            />
          </div>
        )}

        {/* ── Users ── */}
        {tab === "users" && isAdmin && (
          <div className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
            <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
              <h2 className="text-sm font-semibold text-slate-800">
                All users <span className="ml-1 text-slate-400 font-normal">({filteredUsers.length})</span>
              </h2>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => downloadCSV(stats?.users || [], [
                    { key: "id", label: "ID" },
                    { key: "email", label: "Email" },
                    { key: "name", label: "Name" },
                    { key: "phone", label: "Phone" },
                    { key: "company", label: "Company" },
                    { key: "email_verified", label: "Email Verified" },
                    { key: "created_at", label: "Joined" },
                  ], "users.csv")}
                  className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-[12px] font-semibold text-slate-600 transition hover:bg-slate-50"
                >
                  <DownloadIcon /> <span className="hidden sm:inline">Export CSV</span>
                </button>
                <SearchBar value={search} onChange={setSearch} placeholder="Search by email or ID…" />
              </div>
            </div>
            <DataTable
              columns={[
                { key: "email", label: "Email", render: (r) => (
                  <>
                    <div className="flex items-center gap-2">
                      <span className={`font-medium ${r.email === ADMIN_EMAIL ? "text-rose-600" : "text-slate-800"}`}>{r.email}</span>
                      {r.email === ADMIN_EMAIL && <span className="rounded-full bg-rose-100 px-1.5 py-0.5 text-[10px] font-semibold text-rose-600">admin</span>}
                      {r.is_blocked && <span className="rounded-full bg-rose-100 px-1.5 py-0.5 text-[10px] font-semibold text-rose-600">Blocked</span>}
                      {r.email_verified === false && <span className="rounded-full bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-700">Unverified</span>}
                    </div>
                    {r.name && <div className="text-[11px] text-slate-400">{r.name}{r.company ? ` · ${r.company}` : ""}</div>}
                  </>
                )},
                { key: "id", label: "ID", render: (r) => <span className="font-mono text-[11px] text-slate-400">{r.id.slice(0, 12)}…</span> },
                { key: "created_at", label: "Joined", render: (r) => <span className="text-xs">{formatDate(r.created_at)}</span> },
                { key: "proposals", label: "Proposals", sortValue: (r) => userProposals(r), filterValue: (r) => userProposals(r), render: (r) => {
                  const owned = (stats?.workspaces || []).filter((w) => w.owner_id === r.id);
                  if (!owned.length) return <span className="text-[11px] text-slate-400">No business</span>;
                  const open = owned.some((w) => w.proposals_open);
                  return (
                    <button type="button" onClick={() => switchUserProposals(r, owned)} aria-pressed={open} aria-label={`${open ? "Close" : "Open"} ${r.email} for proposals`}
                      className={`rounded-full px-2.5 py-1 text-[11px] font-semibold transition ${open ? "bg-emerald-50 text-emerald-700 hover:bg-emerald-100" : "bg-slate-100 text-slate-600 hover:bg-slate-200"}`}>
                      {open ? "Open" : "Closed"}
                    </button>
                  );
                }},
                { key: "actions", label: "", tdClass: "w-40", render: (r) => (
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => setUserDetail(r)}
                      className="rounded-lg border border-brand-200 bg-brand-50 px-2.5 py-1 text-[11px] font-semibold text-brand-700 transition hover:bg-brand-100 whitespace-nowrap"
                    >
                      Manage
                    </button>
                    {r.email !== ADMIN_EMAIL && (
                      <ActionBtn variant="danger" title="Delete user" onClick={() => deleteUser(r.id, r.email)} />
                    )}
                  </div>
                )},
              ]}
              rows={filteredUsers}
              emptyText={search ? "No users match your search" : "No users"}
            />
          </div>
        )}

        {/* ── Members ── */}
        {tab === "members" && isAdmin && (
          <div className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
            <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
              <h2 className="text-sm font-semibold text-slate-800">
                Workspace members <span className="ml-1 text-slate-400 font-normal">({filteredMembers.length})</span>
              </h2>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => downloadCSV(stats?.members || [], [
                    { key: "id", label: "ID" },
                    { key: "user_email", label: "User Email" },
                    { key: "workspace_name", label: "Workspace" },
                    { key: "permission_type", label: "Permission Type" },
                    { key: "created_at", label: "Added" },
                  ], "members.csv")}
                  className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-[12px] font-semibold text-slate-600 transition hover:bg-slate-50"
                >
                  <DownloadIcon /> <span className="hidden sm:inline">Export CSV</span>
                </button>
                <SearchBar value={search} onChange={setSearch} placeholder="Search by email or workspace…" />
              </div>
            </div>
            <DataTable
              columns={[
                { key: "user_email", label: "User", render: (r) => <span className="font-medium text-slate-800">{r.user_email || r.user_id?.slice(0, 10) + "…"}</span> },
                { key: "workspace_name", label: "Workspace", render: (r) => <span className="text-slate-600">{r.workspace_name || r.workspace_id?.slice(0, 10) + "…"}</span> },
                { key: "permission_type", label: "Permission", render: (r) => <PermBadge type={r.permission_type} /> },
                { key: "created_at", label: "Added", render: (r) => <span className="text-xs">{formatDate(r.created_at)}</span> },
                { key: "actions", label: "", tdClass: "w-16", render: (r) => (
                  <ActionBtn variant="danger" title="Remove member" onClick={() => removeMember(r.id, r.user_email)} />
                )},
              ]}
              rows={filteredMembers}
              emptyText={search ? "No members match your search" : "No members"}
            />
          </div>
        )}

        {/* ── Invitations ── */}
        {tab === "invitations" && isAdmin && (
          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-semibold text-slate-800">
                  Workspace invitations <span className="ml-1 text-slate-400 font-normal">({filteredInvitations.length})</span>
                </h2>
                {/* Status filter pills */}
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {INV_FILTERS.map((f) => (
                    <button
                      key={f}
                      type="button"
                      onClick={() => setInvitationFilter(f)}
                      className={`rounded-full px-2.5 py-1 text-[11px] font-semibold capitalize transition ${
                        invitationFilter === f
                          ? f === "pending" ? "bg-amber-500 text-white"
                            : f === "accepted" ? "bg-emerald-500 text-white"
                            : f === "revoked" ? "bg-slate-500 text-white"
                            : "bg-brand-600 text-white"
                          : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                      }`}
                    >
                      {f} <span className="opacity-70">({invStatusCounts[f]})</span>
                    </button>
                  ))}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {invStatusCounts.pending > 0 && (
                  <button
                    type="button"
                    onClick={bulkRevokePending}
                    className="flex items-center gap-1.5 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-[12px] font-semibold text-amber-700 transition hover:bg-amber-100"
                  >
                    <BanIcon /> Revoke all pending ({invStatusCounts.pending})
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => downloadCSV(stats?.invitations || [], [
                    { key: "id", label: "ID" },
                    { key: "workspace_name", label: "Workspace" },
                    { key: "invited_email", label: "Email" },
                    { key: "status", label: "Status" },
                    { key: "created_at", label: "Sent" },
                  ], "invitations.csv")}
                  className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-[12px] font-semibold text-slate-600 transition hover:bg-slate-50"
                >
                  <DownloadIcon /> <span className="hidden sm:inline">Export CSV</span>
                </button>
                <SearchBar value={search} onChange={setSearch} placeholder="Search by email or workspace…" />
              </div>
            </div>
            <DataTable
              columns={[
                { key: "workspace_name", label: "Workspace", render: (r) => <span className="font-medium text-slate-800">{r.workspace_name || r.workspace_id?.slice(0, 10) + "…"}</span> },
                { key: "invited_email", label: "Email", render: (r) => <span className="text-slate-700">{r.invited_email || <span className="text-slate-400 italic">Link-only</span>}</span> },
                { key: "status", label: "Status", render: (r) => <StatusBadge status={r.status} /> },
                { key: "created_at", label: "Sent", render: (r) => <span className="text-xs">{formatDate(r.created_at)}</span> },
                { key: "actions", label: "", tdClass: "w-16", render: (r) => (
                  r.status === "pending" ? (
                    <ActionBtn variant="warn" title="Revoke invitation" onClick={() => revokeInvitation(r.id, r.invited_email)} />
                  ) : null
                )},
              ]}
              rows={filteredInvitations}
              emptyText={search || invitationFilter !== "all" ? "No invitations match your filter" : "No invitations"}
            />
          </div>
        )}

        {/* ── Upgrade Clicks ── */}
        {tab === "upgrades" && isAdmin && (
          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-semibold text-slate-800">
                  Upgrade intent clicks <span className="ml-1 text-slate-400 font-normal">({filteredUpgrades.length})</span>
                </h2>
                <p className="mt-0.5 text-[11px] text-slate-400">Users who clicked an upgrade prompt. Potential leads for outreach.</p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {upgradesLoaded && (
                  <button
                    type="button"
                    onClick={() => downloadCSV(upgrades || [], [
                      { key: "email", label: "Email" },
                      { key: "feature", label: "Feature" },
                      { key: "source", label: "Source" },
                      { key: "clicked_at", label: "Clicked At" },
                    ], "upgrade-clicks.csv")}
                    className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-[12px] font-semibold text-slate-600 transition hover:bg-slate-50"
                  >
                    <DownloadIcon /> Export CSV
                  </button>
                )}
                <SearchBar value={search} onChange={setSearch} placeholder="Search by email or feature…" />
              </div>
            </div>
            {!upgradesLoaded ? (
              <div className="flex items-center justify-center py-12">
                <div className="h-5 w-5 animate-spin rounded-full border-2 border-brand-200 border-t-brand-600" />
              </div>
            ) : (
              <DataTable
                columns={[
                  { key: "email", label: "Email", render: (r) => <span className="font-medium text-slate-800">{r.email || r.user_id?.slice(0, 12) + "…" || "—"}</span> },
                  { key: "feature", label: "Feature", render: (r) => (
                    <span className="rounded-full bg-brand-50 px-2 py-0.5 text-[11px] font-semibold text-brand-700">{r.feature || "—"}</span>
                  )},
                  { key: "source", label: "Source", render: (r) => <span className="text-xs text-slate-500">{r.source || "—"}</span> },
                  { key: "clicked_at", label: "When", render: (r) => <span className="text-xs">{formatDateTime(r.clicked_at)}</span> },
                  { key: "actions", label: "", tdClass: "w-12", render: (r) => (
                    <ActionBtn variant="danger" title="Delete record" onClick={() => askConfirm({
                      title: "Delete upgrade click?",
                      description: `Remove this record for "${r.email || "unknown"}" clicking "${r.feature || "—"}".`,
                      label: "Delete",
                      successMsg: "Record deleted.",
                      action: () => apiRequest(`/admin/upgrade-clicks/${r.id}`, "DELETE"),
                      afterAction: () => setUpgrades((prev) => (prev || []).filter((x) => x.id !== r.id)),
                    })} />
                  )},
                ]}
                rows={filteredUpgrades}
                emptyText="No upgrade clicks recorded"
              />
            )}
          </div>
        )}

        {tab === "module-interest" && isAdmin && (
          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-semibold text-slate-800">
                  Module interest <span className="ml-1 text-slate-400 font-normal">({filteredModuleInterest.length})</span>
                </h2>
                <p className="mt-0.5 text-[11px] text-slate-400">Users who clicked "Coming Soon" features. One row per email per feature.</p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {moduleInterestLoaded && (
                  <button
                    type="button"
                    onClick={() => downloadCSV(moduleInterest || [], [
                      { key: "email", label: "Email" },
                      { key: "feature", label: "Feature" },
                      { key: "clicked_at", label: "Last Clicked" },
                    ], "module-interest.csv")}
                    className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-[12px] font-semibold text-slate-600 transition hover:bg-slate-50"
                  >
                    <DownloadIcon /> Export CSV
                  </button>
                )}
                <SearchBar value={search} onChange={setSearch} placeholder="Search by email or feature…" />
              </div>
            </div>
            {!moduleInterestLoaded ? (
              <div className="flex items-center justify-center py-12">
                <div className="h-5 w-5 animate-spin rounded-full border-2 border-brand-200 border-t-brand-600" />
              </div>
            ) : (
              <DataTable
                columns={[
                  { key: "email", label: "Email", render: (r) => <span className="font-medium text-slate-800">{r.email}</span> },
                  { key: "feature", label: "Feature", render: (r) => (
                    <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-700">{r.feature}</span>
                  )},
                  { key: "clicked_at", label: "Last Clicked", render: (r) => <span className="text-xs">{formatDateTime(r.clicked_at)}</span> },
                  { key: "actions", label: "", tdClass: "w-12", render: (r) => (
                    <ActionBtn variant="danger" title="Delete record" onClick={() => askConfirm({
                      title: "Delete module interest record?",
                      description: `Remove the interest record for "${r.email}" on "${r.feature}".`,
                      label: "Delete",
                      successMsg: "Record deleted.",
                      action: () => apiRequest(`/admin/module-interest/${r.id}`, "DELETE"),
                      afterAction: () => setModuleInterest((prev) => (prev || []).filter((x) => x.id !== r.id)),
                    })} />
                  )},
                ]}
                rows={filteredModuleInterest}
                emptyText="No module interest clicks yet"
              />
            )}
          </div>
        )}

        {tab === "tender-sync" && isAdmin && <TenderSyncAdmin />}
        {tab === "activation" && isAdmin && <ActivationAdmin />}
        {tab === "simulation-accuracy" && isAdmin && <SimulationAccuracyAdmin />}
        {tab === "emails" && isAdmin && <EmailsAdmin onOpenTab={setTab} />}
        {tab === "discounts" && isAdmin && <DiscountsAdmin />}

        {tab === "contacts" && isAdmin && <ContactsSection />}

        {tab === "mailing-list" && isAdmin && (
          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-semibold text-slate-800">
                  Mailing list <span className="ml-1 text-slate-400 font-normal">({filteredMailingList.length})</span>
                </h2>
                <p className="mt-0.5 text-[11px] text-slate-400">Emails collected from marketplace reviews and other sources.</p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {mailingListLoaded && (
                  <button
                    type="button"
                    onClick={() => downloadCSV(mailingList || [], [
                      { key: "email", label: "Email" },
                      { key: "source", label: "Source" },
                      { key: "subscribed_at", label: "Subscribed At" },
                    ], "mailing-list.csv")}
                    className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-[12px] font-semibold text-slate-600 transition hover:bg-slate-50"
                  >
                    <DownloadIcon /> Export CSV
                  </button>
                )}
                <SearchBar value={search} onChange={setSearch} placeholder="Search by email or source…" />
              </div>
            </div>
            {!mailingListLoaded ? (
              <div className="flex items-center justify-center py-12">
                <div className="h-5 w-5 animate-spin rounded-full border-2 border-brand-200 border-t-brand-600" />
              </div>
            ) : (
              <DataTable
                columns={[
                  { key: "email", label: "Email", render: (r) => <span className="font-medium text-slate-800">{r.email}</span> },
                  { key: "source", label: "Source", render: (r) => (
                    <span className="rounded-full bg-sky-50 px-2 py-0.5 text-[11px] font-semibold text-sky-700">{r.source || "—"}</span>
                  )},
                  { key: "subscribed_at", label: "Subscribed", render: (r) => <span className="text-xs">{formatDateTime(r.subscribed_at)}</span> },
                  { key: "actions", label: "", tdClass: "w-12", render: (r) => (
                    <ActionBtn variant="danger" title="Remove from mailing list" onClick={() => askConfirm({
                      title: "Remove from mailing list?",
                      description: `Remove "${r.email}" from the mailing list. This cannot be undone.`,
                      label: "Remove",
                      successMsg: `"${r.email}" removed from mailing list.`,
                      action: () => apiRequest(`/admin/mailing-list/${r.id}`, "DELETE"),
                      afterAction: () => setMailingList((prev) => (prev || []).filter((x) => x.id !== r.id)),
                    })} />
                  )},
                ]}
                rows={filteredMailingList}
                emptyText="No subscribers yet"
              />
            )}
          </div>
        )}

        {tab === "support" && isAdmin && (
          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-semibold text-slate-800">
                  Support &amp; Feedback <span className="ml-1 text-slate-400 font-normal">({filteredSupport.length})</span>
                </h2>
                <p className="mt-0.5 text-[11px] text-slate-400">Messages submitted via the Feedback and Help &amp; Support forms.</p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {supportLoaded && (
                  <button
                    type="button"
                    onClick={() => downloadCSV(supportMessages || [], [
                      { key: "type", label: "Type" },
                      { key: "name", label: "Name" },
                      { key: "email", label: "Email" },
                      { key: "message", label: "Message" },
                      { key: "created_at", label: "Submitted At" },
                    ], "support-feedback-messages.csv")}
                    className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-[12px] font-semibold text-slate-600 transition hover:bg-slate-50"
                  >
                    <DownloadIcon /> Export CSV
                  </button>
                )}
                <SearchBar value={search} onChange={setSearch} placeholder="Search by name, email or message…" />
              </div>
            </div>
            {!supportLoaded ? (
              <div className="flex items-center justify-center py-12">
                <div className="h-5 w-5 animate-spin rounded-full border-2 border-brand-200 border-t-brand-600" />
              </div>
            ) : (
              <DataTable
                columns={[
                  { key: "type", label: "Type", render: (r) => (
                    <span className={
                      "inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide " +
                      (r.type === "feedback"
                        ? "bg-purple-50 text-purple-700 dark:bg-purple-900/20 dark:text-purple-400"
                        : "bg-sky-50 text-sky-700 dark:bg-sky-900/20 dark:text-sky-400")
                    }>
                      {r.type === "feedback" ? "Feedback" : "Support"}
                    </span>
                  )},
                  { key: "name", label: "Name", render: (r) => <span className="font-medium text-slate-800">{r.name || "—"}</span> },
                  { key: "email", label: "Email", render: (r) => <span className="text-xs text-slate-600">{r.email || "—"}</span> },
                  { key: "message", label: "Message", render: (r) => (
                    <span className="block max-w-xs truncate text-xs text-slate-700" title={r.message}>{r.message}</span>
                  )},
                  { key: "created_at", label: "Submitted", render: (r) => <span className="text-xs">{formatDateTime(r.created_at)}</span> },
                  { key: "actions", label: "", tdClass: "w-12", render: (r) => (
                    <ActionBtn variant="danger" title="Delete message" onClick={() => askConfirm({
                      title: "Delete message?",
                      description: `Permanently delete this ${r.type || "support"} message from "${r.name || r.email || "unknown"}".`,
                      label: "Delete",
                      successMsg: "Message deleted.",
                      action: () => apiRequest(`/admin/support-messages/${r.id}`, "DELETE"),
                      afterAction: () => setSupportMessages((prev) => (prev || []).filter((x) => x.id !== r.id)),
                    })} />
                  )},
                ]}
                rows={filteredSupport}
                emptyText="No support or feedback messages yet"
              />
            )}
          </div>
        )}

        {/* ── Demo Requests ── */}
        {tab === "demo-requests" && isAdmin && (
          <div className="space-y-4">
            <div className="flex items-center justify-between gap-3 flex-wrap">
              <div>
                <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
                  Demo Requests <span className="ml-1 text-slate-400 font-normal">({filteredDemoRequests.length})</span>
                </h2>
                <p className="text-xs text-slate-500 mt-0.5">People who submitted a demo booking request from the website.</p>
              </div>
              <div className="flex items-center gap-2 flex-wrap">
                {demoRequestsLoaded && (
                  <button
                    type="button"
                    onClick={() => downloadCSV(demoRequests || [], [
                      { key: "name", label: "Name" },
                      { key: "email", label: "Email" },
                      { key: "company", label: "Company" },
                      { key: "phone", label: "Phone" },
                      { key: "role", label: "Role" },
                      { key: "message", label: "Message" },
                      { key: "created_at", label: "Submitted At" },
                    ], "demo-requests.csv")}
                    className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-[12px] font-semibold text-slate-600 transition hover:bg-slate-50"
                  >
                    <DownloadIcon /> Export CSV
                  </button>
                )}
                <SearchBar value={search} onChange={setSearch} placeholder="Search by name, email or company…" />
              </div>
            </div>
            {!demoRequestsLoaded ? (
              <div className="flex items-center justify-center py-12">
                <div className="h-5 w-5 animate-spin rounded-full border-2 border-brand-200 border-t-brand-600" />
              </div>
            ) : (
              <DataTable
                columns={[
                  { key: "name", label: "Name", render: (r) => <span className="font-medium text-slate-800 dark:text-slate-200">{r.name || "—"}</span> },
                  { key: "email", label: "Email", render: (r) => <span className="text-xs text-slate-600 dark:text-slate-400">{r.email || "—"}</span> },
                  { key: "company", label: "Company", render: (r) => <span className="text-xs text-slate-700 dark:text-slate-300">{r.company || "—"}</span> },
                  { key: "phone", label: "Phone", render: (r) => <span className="text-xs text-slate-500">{r.phone || "—"}</span> },
                  { key: "role", label: "Role", render: (r) => r.role ? (
                    <span className="inline-flex items-center rounded-full bg-brand-50 dark:bg-brand-900/20 px-2 py-0.5 text-[10px] font-semibold text-brand-700 dark:text-brand-400">{r.role}</span>
                  ) : <span className="text-xs text-slate-400">—</span> },
                  { key: "message", label: "Message", render: (r) => (
                    <span className="block max-w-xs truncate text-xs text-slate-600 dark:text-slate-400" title={r.message}>{r.message || "—"}</span>
                  )},
                  { key: "created_at", label: "Submitted", render: (r) => <span className="text-xs">{formatDateTime(r.created_at)}</span> },
                ]}
                rows={filteredDemoRequests}
                emptyText="No demo requests yet"
              />
            )}
          </div>
        )}

        {/* ── Referrals ── */}
        {tab === "referrals" && isAdmin && (
          <div className="space-y-5">

            {/* Stats */}
            {refStats && (
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                {[
                  { label: "Active participants", value: refStats.participants?.active ?? 0 },
                  { label: "Pending rewards", value: `£${((refStats.rewards?.pending_minor ?? 0) / 100).toFixed(2)}` },
                  { label: "Approved (unpaid)", value: `£${((refStats.rewards?.outstanding_liability_minor ?? 0) / 100).toFixed(2)}` },
                  { label: "Total paid out", value: `£${((refStats.payouts?.paid_minor ?? 0) / 100).toFixed(2)}` },
                ].map((s) => (
                  <div key={s.label} className="rounded-2xl border border-slate-200 bg-white p-4">
                    <p className="text-xs text-slate-500">{s.label}</p>
                    <p className="mt-1 text-xl font-bold text-slate-900">{s.value}</p>
                  </div>
                ))}
              </div>
            )}

            {/* Payout queue */}
            <div className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
              <h3 className="mb-3 text-sm font-semibold text-slate-800">Payout requests</h3>
              {!refPayouts ? (
                <p className="py-6 text-center text-sm text-slate-400">Loading…</p>
              ) : refPayouts.length === 0 ? (
                <p className="py-6 text-center text-sm text-slate-400">No payout requests yet.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead>
                      <tr className="border-b border-slate-100">
                        {["Participant", "Amount", "Status", "Requested", "Actions"].map((h) => (
                          <th key={h} className="pb-2 pr-4 text-xs font-semibold text-slate-500">{h}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {refPayouts.map((p) => (
                        <tr key={p.id} className="border-b border-slate-50">
                          <td className="py-2 pr-4 text-xs text-slate-600">{p.participant_user_id}</td>
                          <td className="py-2 pr-4 text-sm font-semibold text-slate-800">£{(p.amount_minor / 100).toFixed(2)}</td>
                          <td className="py-2 pr-4">
                            <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                              p.status === "paid" ? "bg-emerald-100 text-emerald-700" :
                              p.status === "approved" || p.status === "processing" ? "bg-blue-100 text-blue-700" :
                              p.status === "rejected" || p.status === "failed" ? "bg-rose-100 text-rose-700" :
                              p.status === "action_required" ? "bg-amber-100 text-amber-700" :
                              "bg-slate-100 text-slate-600"
                            }`}>{p.status}</span>
                          </td>
                          <td className="py-2 pr-4 text-xs text-slate-400">{fmtAdminDate(p.requested_at)}</td>
                          <td className="py-2">
                            {["requested", "under_review", "action_required"].includes(p.status) && (
                              <div className="flex gap-1.5">
                                <button onClick={() => { setRefPayoutAction({ payout: p, action: "approve" }); setRefActionReason(""); setRefActionRef(""); }}
                                  className="rounded-lg bg-blue-50 px-2.5 py-1 text-[11px] font-semibold text-blue-700 hover:bg-blue-100">Approve</button>
                                <button onClick={() => { setRefPayoutAction({ payout: p, action: "reject" }); setRefActionReason(""); setRefActionRef(""); }}
                                  className="rounded-lg bg-rose-50 px-2.5 py-1 text-[11px] font-semibold text-rose-700 hover:bg-rose-100">Reject</button>
                              </div>
                            )}
                            {p.status === "approved" && (
                              <button onClick={() => { setRefPayoutAction({ payout: p, action: "mark_paid" }); setRefActionReason(""); setRefActionRef(""); }}
                                className="rounded-lg bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-700 hover:bg-emerald-100">Mark paid</button>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            {/* Participants */}
            <div className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
              <h3 className="mb-3 text-sm font-semibold text-slate-800">Participants</h3>
              {!refParticipants ? (
                <p className="py-6 text-center text-sm text-slate-400">Loading…</p>
              ) : refParticipants.length === 0 ? (
                <p className="py-6 text-center text-sm text-slate-400">No participants yet.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead>
                      <tr className="border-b border-slate-100">
                        {["User", "Code", "Status", "Commission Rate", "Joined"].map((h) => (
                          <th key={h} className="pb-2 pr-4 text-xs font-semibold text-slate-500">{h}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {refParticipants.map((p) => {
                        const rateBps = p.custom_rate_bps ?? 500;
                        const ratePct = (rateBps / 100).toFixed(2).replace(/\.?0+$/, "");
                        const isCustom = p.custom_rate_bps != null;
                        return (
                          <tr key={p.id} className="border-b border-slate-50">
                            <td className="py-2 pr-4 text-xs text-slate-600">{p.user_id}</td>
                            <td className="py-2 pr-4 font-mono text-xs text-slate-700">{p.referral_code}</td>
                            <td className="py-2 pr-4">
                              <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                                p.status === "active" ? "bg-emerald-100 text-emerald-700" :
                                p.status === "suspended" ? "bg-rose-100 text-rose-700" :
                                "bg-slate-100 text-slate-600"
                              }`}>{p.status}</span>
                            </td>
                            <td className="py-2 pr-4">
                              <div className="flex items-center gap-2">
                                <span className={`text-xs font-semibold ${isCustom ? "text-brand-700" : "text-slate-500"}`}>
                                  {ratePct}%
                                  {isCustom && <span className="ml-1 text-[9px] font-bold uppercase tracking-wide text-brand-500">custom</span>}
                                </span>
                                <button
                                  type="button"
                                  onClick={() => { setRefRateEdit({ userId: p.user_id, current_rate_bps: rateBps }); setRefRateInput(ratePct); }}
                                  className="rounded-lg border border-slate-200 px-2 py-0.5 text-[10px] font-medium text-slate-600 hover:bg-slate-50"
                                >
                                  Edit
                                </button>
                                {isCustom && (
                                  <button
                                    type="button"
                                    onClick={() => clearRefRate(p.user_id)}
                                    className="text-[10px] text-slate-400 hover:text-rose-500"
                                    title="Reset to default (5%)"
                                  >
                                    Reset
                                  </button>
                                )}
                              </div>
                            </td>
                            <td className="py-2 text-xs text-slate-400">{fmtAdminDate(p.joined_at)}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

          </div>
        )}

        {/* Set commission rate modal */}
        {refRateEdit && (
          <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
            <div className="absolute inset-0 bg-slate-900/60" onClick={() => setRefRateEdit(null)} />
            <div className="relative z-10 w-full max-w-sm rounded-2xl bg-white p-6 shadow-xl">
              <h3 className="mb-1 text-base font-semibold text-slate-900">Set commission rate</h3>
              <p className="mb-4 text-xs text-slate-500 break-all">{refRateEdit.userId}</p>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                Rate (%) <span className="text-slate-400">— default is 5%</span>
              </label>
              <div className="flex items-center gap-2">
                <input
                  type="number"
                  min="0"
                  max="100"
                  step="0.1"
                  value={refRateInput}
                  onChange={(e) => setRefRateInput(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none"
                  placeholder="e.g. 7.5"
                />
                <span className="text-sm font-semibold text-slate-500">%</span>
              </div>
              <div className="mt-5 flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setRefRateEdit(null)}
                  className="rounded-xl border border-slate-200 px-4 py-2 text-sm font-medium text-slate-600 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={submitRefRate}
                  disabled={refRateBusy || refRateInput === ""}
                  className="rounded-xl bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-50"
                >
                  {refRateBusy ? "Saving…" : "Save rate"}
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Payout action modal */}
        {refPayoutAction && (
          <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
            <div className="absolute inset-0 bg-slate-900/60" onClick={() => setRefPayoutAction(null)} />
            <div className="relative z-10 w-full max-w-md rounded-2xl bg-white p-6 shadow-xl">
              <h3 className="mb-1 text-base font-semibold text-slate-900 capitalize">
                {refPayoutAction.action.replace("_", " ")} payout
              </h3>
              <p className="mb-4 text-sm text-slate-500">
                £{(refPayoutAction.payout.amount_minor / 100).toFixed(2)} — {refPayoutAction.payout.participant_user_id}
              </p>
              <div className="space-y-3">
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">Reason <span className="text-rose-500">*</span></label>
                  <input
                    type="text"
                    value={refActionReason}
                    onChange={(e) => setRefActionReason(e.target.value)}
                    placeholder="e.g. Verified bank details, payment sent"
                    className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none"
                  />
                </div>
                {refPayoutAction.action === "mark_paid" && (
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-700">Payment reference</label>
                    <input
                      type="text"
                      value={refActionRef}
                      onChange={(e) => setRefActionRef(e.target.value)}
                      placeholder="Bank transfer ref or PayPal transaction ID"
                      className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none"
                    />
                  </div>
                )}
              </div>
              <div className="mt-5 flex justify-end gap-2">
                <button onClick={() => setRefPayoutAction(null)}
                  className="rounded-xl border border-slate-200 px-4 py-2 text-sm text-slate-600 hover:bg-slate-50">Cancel</button>
                <button
                  onClick={submitRefPayoutAction}
                  disabled={!refActionReason.trim() || refActionBusy}
                  className={`rounded-xl px-4 py-2 text-sm font-semibold text-white disabled:opacity-50 ${
                    refPayoutAction.action === "reject" ? "bg-rose-600 hover:bg-rose-700" :
                    refPayoutAction.action === "mark_paid" ? "bg-emerald-600 hover:bg-emerald-700" :
                    "bg-brand-600 hover:bg-brand-700"
                  }`}
                >
                  {refActionBusy ? "Saving…" : "Confirm"}
                </button>
              </div>
            </div>
          </div>
        )}

        {/* ── Blog ── */}
        {tab === "blog" && isAdmin && (
          <div className="space-y-5">
            {/* Sub-tab nav */}
            <div className="flex gap-2 rounded-xl border border-slate-200 bg-white p-1 w-fit">
              {[["articles", "Articles"], ["categories", "Categories"], ["tags", "Tags"]].map(([k, l]) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => setBlogTab(k)}
                  className={`rounded-lg px-4 py-1.5 text-xs font-semibold transition ${blogTab === k ? "bg-brand-600 text-white" : "text-slate-500 hover:bg-slate-50"}`}
                >
                  {l}
                </button>
              ))}
            </div>

            {blogLoading && <div className="py-8 text-center text-sm text-slate-400">Loading…</div>}

            {/* ── Articles sub-tab ── */}
            {!blogLoading && blogTab === "articles" && (
              <section className="rounded-2xl border border-slate-200 bg-white p-5">
                <div className="mb-4 flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-slate-800">Articles ({blogArticles.length})</h2>
                  <button
                    type="button"
                    onClick={() => setBlogForm({ title: "", excerpt: "", content: "", status: "draft", author_name: "EnterprateAI Team", category_id: "", tag_ids: [] })}
                    className="rounded-xl bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-brand-700 transition"
                  >
                    + New Article
                  </button>
                </div>
                {blogArticles.length === 0 ? (
                  <p className="py-6 text-center text-sm text-slate-400">No articles yet. Create your first one.</p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-max text-sm">
                      <thead>
                        <tr className="border-b border-slate-100 text-left text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                          <th className="pb-2 pr-4">Title</th>
                          <th className="pb-2 pr-4">Category</th>
                          <th className="pb-2 pr-4">Status</th>
                          <th className="pb-2 pr-4">Published</th>
                          <th className="pb-2" />
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-50">
                        {blogArticles.map((a) => (
                          <tr key={a.id} className="group hover:bg-slate-50/50">
                            <td className="py-2.5 pr-4 font-medium text-slate-800 max-w-xs truncate">{a.title}</td>
                            <td className="py-2.5 pr-4 text-slate-500 text-xs">{a.category_name || "—"}</td>
                            <td className="py-2.5 pr-4">
                              <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${a.status === "published" ? "bg-emerald-100 text-emerald-700" : "bg-amber-100 text-amber-700"}`}>
                                {a.status}
                              </span>
                            </td>
                            <td className="py-2.5 pr-4 text-xs text-slate-400">{a.published_at ? new Date(a.published_at).toLocaleDateString() : "—"}</td>
                            <td className="py-2.5">
                              <div className="flex gap-2 opacity-0 group-hover:opacity-100 transition">
                                <button
                                  type="button"
                                  onClick={() => setBlogForm({ ...a, tag_ids: [] })}
                                  className="text-xs text-brand-600 hover:underline"
                                >Edit</button>
                                <button
                                  type="button"
                                  onClick={() => deleteBlogArticle(a.id, a.title)}
                                  className="text-xs text-rose-500 hover:underline"
                                >Delete</button>
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            )}

            {/* ── Categories sub-tab ── */}
            {!blogLoading && blogTab === "categories" && (
              <section className="rounded-2xl border border-slate-200 bg-white p-5">
                <div className="mb-4 flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-slate-800">Categories ({blogCategories.length})</h2>
                  <button
                    type="button"
                    onClick={() => setCatForm({ name: "", slug: "", description: "" })}
                    className="rounded-xl bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-brand-700 transition"
                  >
                    + New Category
                  </button>
                </div>
                {blogCategories.length === 0 ? (
                  <p className="py-6 text-center text-sm text-slate-400">No categories yet.</p>
                ) : (
                  <div className="space-y-2">
                    {blogCategories.map((c) => (
                      <div key={c.id} className="group flex items-center justify-between rounded-xl border border-slate-100 px-4 py-3 hover:bg-slate-50">
                        <div>
                          <p className="text-sm font-medium text-slate-800">{c.name}</p>
                          <p className="text-xs text-slate-400">{c.description || c.slug}</p>
                        </div>
                        <div className="flex gap-3 opacity-0 group-hover:opacity-100 transition">
                          <button type="button" onClick={() => setCatForm({ ...c })} className="text-xs text-brand-600 hover:underline">Edit</button>
                          <button type="button" onClick={() => deleteBlogCategory(c.id, c.name)} className="text-xs text-rose-500 hover:underline">Delete</button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            )}

            {/* ── Tags sub-tab ── */}
            {!blogLoading && blogTab === "tags" && (
              <section className="rounded-2xl border border-slate-200 bg-white p-5">
                <div className="mb-4 flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-slate-800">Tags ({blogTags.length})</h2>
                  <button
                    type="button"
                    onClick={() => setTagForm({ name: "", slug: "" })}
                    className="rounded-xl bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-brand-700 transition"
                  >
                    + New Tag
                  </button>
                </div>
                {blogTags.length === 0 ? (
                  <p className="py-6 text-center text-sm text-slate-400">No tags yet.</p>
                ) : (
                  <div className="flex flex-wrap gap-2">
                    {blogTags.map((t) => (
                      <div key={t.id} className="group flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5">
                        <span className="text-xs font-medium text-slate-700">#{t.name}</span>
                        <button type="button" onClick={() => setTagForm({ ...t })} className="text-[10px] text-brand-600 hover:underline opacity-0 group-hover:opacity-100 transition">edit</button>
                        <button type="button" onClick={() => deleteBlogTag(t.id, t.name)} className="text-[10px] text-rose-500 hover:underline opacity-0 group-hover:opacity-100 transition">×</button>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            )}

            {/* Article form modal */}
            {blogForm !== null && (
              <BlogArticleModal
                form={blogForm}
                categories={blogCategories}
                tags={blogTags}
                busy={blogFormBusy}
                onSave={saveBlogArticle}
                onClose={() => setBlogForm(null)}
              />
            )}

            {/* Category form modal */}
            {catForm !== null && (
              <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
                <div className="absolute inset-0 bg-slate-900/60" onClick={() => setCatForm(null)} />
                <div className="relative z-10 w-full max-w-sm rounded-2xl bg-white p-6 shadow-xl">
                  <h3 className="mb-4 text-base font-semibold">{catForm.id ? "Edit" : "New"} Category</h3>
                  <div className="space-y-3">
                    <div>
                      <label className="block text-xs font-medium text-slate-700 mb-1">Name</label>
                      <input value={catForm.name} onChange={(e) => setCatForm((f) => ({ ...f, name: e.target.value }))}
                        className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none" />
                    </div>
                    <div>
                      <label className="block text-xs font-medium text-slate-700 mb-1">Slug</label>
                      <input value={catForm.slug} onChange={(e) => setCatForm((f) => ({ ...f, slug: e.target.value }))}
                        placeholder="auto-generated if empty"
                        className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none" />
                    </div>
                    <div>
                      <label className="block text-xs font-medium text-slate-700 mb-1">Description</label>
                      <input value={catForm.description || ""} onChange={(e) => setCatForm((f) => ({ ...f, description: e.target.value }))}
                        className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none" />
                    </div>
                  </div>
                  <div className="mt-5 flex justify-end gap-2">
                    <button onClick={() => setCatForm(null)} className="rounded-xl border border-slate-200 px-4 py-2 text-sm text-slate-600 hover:bg-slate-50">Cancel</button>
                    <button onClick={() => saveBlogCategory(catForm)} disabled={!catForm.name.trim() || catFormBusy}
                      className="rounded-xl bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-50">
                      {catFormBusy ? "Saving…" : "Save"}
                    </button>
                  </div>
                </div>
              </div>
            )}

            {/* Tag form modal */}
            {tagForm !== null && (
              <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
                <div className="absolute inset-0 bg-slate-900/60" onClick={() => setTagForm(null)} />
                <div className="relative z-10 w-full max-w-sm rounded-2xl bg-white p-6 shadow-xl">
                  <h3 className="mb-4 text-base font-semibold">{tagForm.id ? "Edit" : "New"} Tag</h3>
                  <div className="space-y-3">
                    <div>
                      <label className="block text-xs font-medium text-slate-700 mb-1">Name</label>
                      <input value={tagForm.name} onChange={(e) => setTagForm((f) => ({ ...f, name: e.target.value }))}
                        className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none" />
                    </div>
                    <div>
                      <label className="block text-xs font-medium text-slate-700 mb-1">Slug</label>
                      <input value={tagForm.slug} onChange={(e) => setTagForm((f) => ({ ...f, slug: e.target.value }))}
                        placeholder="auto-generated if empty"
                        className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none" />
                    </div>
                  </div>
                  <div className="mt-5 flex justify-end gap-2">
                    <button onClick={() => setTagForm(null)} className="rounded-xl border border-slate-200 px-4 py-2 text-sm text-slate-600 hover:bg-slate-50">Cancel</button>
                    <button onClick={() => saveBlogTag(tagForm)} disabled={!tagForm.name.trim() || tagFormBusy}
                      className="rounded-xl bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-50">
                      {tagFormBusy ? "Saving…" : "Save"}
                    </button>
                  </div>
                </div>
              </div>
            )}
          </div>
        )}

        {tab === "research-diagnostics" && isAdmin && <ResearchDiagnostics />}

        {/* ── Research & Development ── */}
        {tab === "research" && isAdmin && (
          <div className="space-y-5">
            <section className="rounded-2xl border border-slate-200 bg-white p-5">
              <div className="mb-4 flex items-center justify-between">
                <h2 className="text-sm font-semibold text-slate-800">Research &amp; Development ({rdItems.length})</h2>
                <button
                  type="button"
                  onClick={() => setRdForm({ title: "", description: "", type: "Research", content: "", status: "draft" })}
                  className="rounded-xl bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-brand-700 transition"
                >
                  + New Item
                </button>
              </div>
              {rdLoading && <div className="py-8 text-center text-sm text-slate-400">Loading…</div>}
              {!rdLoading && rdItems.length === 0 && (
                <p className="py-6 text-center text-sm text-slate-400">No R&amp;D items yet. Add white papers, research notes, or technical updates.</p>
              )}
              {!rdLoading && rdItems.length > 0 && (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-max text-sm">
                    <thead>
                      <tr className="border-b border-slate-100 text-left text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                        <th className="pb-2 pr-4">Title</th>
                        <th className="pb-2 pr-4">Type</th>
                        <th className="pb-2 pr-4">Status</th>
                        <th className="pb-2" />
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-50">
                      {rdItems.map((item) => (
                        <tr key={item.id} className="group hover:bg-slate-50/50">
                          <td className="py-2.5 pr-4">
                            <p className="font-medium text-slate-800 line-clamp-1">{item.title}</p>
                            {item.description && <p className="text-[11px] text-slate-400 line-clamp-1">{item.description}</p>}
                          </td>
                          <td className="py-2.5 pr-4 text-xs text-slate-500">{item.type}</td>
                          <td className="py-2.5 pr-4">
                            <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-semibold ${item.status === "published" ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-500"}`}>
                              {item.status}
                            </span>
                          </td>
                          <td className="py-2.5 text-right">
                            <div className="flex justify-end gap-2 opacity-0 group-hover:opacity-100 transition">
                              <button type="button" onClick={() => setRdForm({ ...item })} className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-100 transition">Edit</button>
                              <button type="button" onClick={() => deleteRdItem(item.id, item.title)} className="rounded-lg border border-rose-100 bg-rose-50 px-2.5 py-1 text-[11px] font-medium text-rose-600 hover:bg-rose-100 transition">Delete</button>
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            {/* R&D form modal */}
            {rdForm !== null && (
              <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto p-4 pt-10">
                <div className="absolute inset-0 bg-slate-900/60" onClick={() => setRdForm(null)} />
                <div className="relative z-10 w-full max-w-3xl rounded-2xl bg-white p-6 shadow-2xl ring-1 ring-slate-900/10">
                  <div className="mb-4 flex items-center justify-between">
                    <h3 className="text-base font-semibold text-slate-900">{rdForm.id ? "Edit R&D Item" : "New R&D Item"}</h3>
                    <button onClick={() => setRdForm(null)} className="text-slate-400 hover:text-slate-700 text-lg leading-none">✕</button>
                  </div>
                  <div className="space-y-4">
                    <div className="grid grid-cols-2 gap-4">
                      <div className="col-span-2">
                        <label className="block text-xs font-medium text-slate-700 mb-1">Title <span className="text-rose-500">*</span></label>
                        <input value={rdForm.title || ""} onChange={(e) => setRdForm((p) => ({ ...p, title: e.target.value }))}
                          className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none" />
                      </div>
                      <div>
                        <label className="block text-xs font-medium text-slate-700 mb-1">Type</label>
                        <select value={rdForm.type || "Research"} onChange={(e) => setRdForm((p) => ({ ...p, type: e.target.value }))}
                          className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none">
                          {["Research", "White Paper", "Case Study", "Technical Deep-Dive", "Product Update"].map((t) => (
                            <option key={t} value={t}>{t}</option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="block text-xs font-medium text-slate-700 mb-1">Status</label>
                        <select value={rdForm.status || "draft"} onChange={(e) => setRdForm((p) => ({ ...p, status: e.target.value }))}
                          className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none">
                          <option value="draft">Draft</option>
                          <option value="published">Published</option>
                        </select>
                      </div>
                      <div className="col-span-2">
                        <label className="block text-xs font-medium text-slate-700 mb-1">Description / Excerpt</label>
                        <textarea value={rdForm.description || ""} onChange={(e) => setRdForm((p) => ({ ...p, description: e.target.value }))}
                          rows={2} className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none resize-none" />
                      </div>
                      <div className="col-span-2">
                        <label className="block text-xs font-medium text-slate-700 mb-1">Content</label>
                        <RichEditor value={rdForm.content || ""} onChange={(html) => setRdForm((p) => ({ ...p, content: html }))} />
                      </div>
                    </div>
                  </div>
                  <div className="mt-5 flex justify-end gap-2">
                    <button type="button" onClick={() => setRdForm(null)} className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-600 hover:bg-slate-50 transition">Cancel</button>
                    <button
                      type="button"
                      disabled={rdFormBusy || !rdForm.title?.trim()}
                      onClick={() => saveRdItem(rdForm)}
                      className="rounded-xl bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700 transition disabled:opacity-50"
                    >
                      {rdFormBusy ? "Saving…" : "Save"}
                    </button>
                  </div>
                </div>
              </div>
            )}
          </div>
        )}

        </main>
        </div>
      </div>
    </div>
  );
}

// ── Rich text editor ─────────────────────────────────────────────────────────

function RichEditor({ value, onChange }) {
  const editorRef = useRef(null);
  const [fullscreen, setFullscreen] = useState(false);
  const [popover, setPopover] = useState(null); // { type: "link"|"image", url: "" }
  const savedRangeRef = useRef(null);

  useEffect(() => {
    const el = editorRef.current;
    if (!el) return;
    if (el.innerHTML !== (value || "")) el.innerHTML = value || "";
  }, [value]);

  useEffect(() => {
    function onKey(e) { if (e.key === "Escape") { if (popover) { setPopover(null); } else if (fullscreen) { setFullscreen(false); } } }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [fullscreen, popover]);

  function exec(cmd, val = null) {
    editorRef.current?.focus();
    document.execCommand(cmd, false, val);
    onChange(editorRef.current?.innerHTML || "");
  }

  function saveSelection() {
    const sel = window.getSelection();
    if (sel && sel.rangeCount > 0) savedRangeRef.current = sel.getRangeAt(0).cloneRange();
  }

  function restoreSelection() {
    const sel = window.getSelection();
    if (savedRangeRef.current && sel) {
      sel.removeAllRanges();
      sel.addRange(savedRangeRef.current);
    }
  }

  function openPopover(type) {
    saveSelection();
    setPopover({ type, url: "" });
  }

  function applyPopover() {
    restoreSelection();
    editorRef.current?.focus();
    if (popover.type === "link" && popover.url) {
      document.execCommand("createLink", false, popover.url);
      editorRef.current?.querySelectorAll("a").forEach((a) => { a.target = "_blank"; a.rel = "noopener noreferrer"; });
    } else if (popover.type === "image" && popover.url) {
      document.execCommand("insertImage", false, popover.url);
    }
    onChange(editorRef.current?.innerHTML || "");
    setPopover(null);
  }

  function handleInput() { onChange(editorRef.current?.innerHTML || ""); }

  function handleKeyDown(e) {
    if (e.key === "Tab") { e.preventDefault(); exec("insertHTML", "&nbsp;&nbsp;&nbsp;&nbsp;"); }
  }

  const BTN = "flex h-7 w-7 items-center justify-center rounded text-slate-600 hover:bg-slate-100 text-sm font-medium";
  const SEP = "w-px h-5 bg-slate-200 mx-1";

  const editorClass = "overflow-y-auto px-4 py-3 text-sm text-slate-800 leading-relaxed focus:outline-none [&_h2]:text-xl [&_h2]:font-bold [&_h2]:mt-4 [&_h2]:mb-2 [&_h3]:text-base [&_h3]:font-semibold [&_h3]:mt-3 [&_h3]:mb-1 [&_p]:mb-3 [&_ul]:list-disc [&_ul]:pl-5 [&_ul]:mb-3 [&_ol]:list-decimal [&_ol]:pl-5 [&_ol]:mb-3 [&_li]:mb-1 [&_blockquote]:border-l-4 [&_blockquote]:border-brand-200 [&_blockquote]:pl-3 [&_blockquote]:italic [&_blockquote]:text-slate-500 [&_strong]:font-semibold [&_em]:italic [&_u]:underline [&_a]:text-brand-600 [&_a]:underline [&_img]:max-w-full [&_img]:rounded-lg [&_img]:my-2";

  const toolbar = (
    <div className="relative flex flex-wrap items-center gap-0.5 border-b border-slate-200 bg-slate-50 px-2 py-1.5 shrink-0">
      <button type="button" className={BTN} title="Bold" onMouseDown={(e) => { e.preventDefault(); exec("bold"); }}><strong>B</strong></button>
      <button type="button" className={BTN} title="Italic" onMouseDown={(e) => { e.preventDefault(); exec("italic"); }}><em>I</em></button>
      <button type="button" className={BTN} title="Underline" onMouseDown={(e) => { e.preventDefault(); exec("underline"); }}><u>U</u></button>
      <div className={SEP} />
      <button type="button" className={`${BTN} w-auto px-2 text-xs`} title="Heading 2" onMouseDown={(e) => { e.preventDefault(); exec("formatBlock", "h2"); }}>H2</button>
      <button type="button" className={`${BTN} w-auto px-2 text-xs`} title="Heading 3" onMouseDown={(e) => { e.preventDefault(); exec("formatBlock", "h3"); }}>H3</button>
      <button type="button" className={`${BTN} w-auto px-2 text-xs`} title="Paragraph" onMouseDown={(e) => { e.preventDefault(); exec("formatBlock", "p"); }}>P</button>
      <div className={SEP} />
      <button type="button" className={BTN} title="Bullet list" onMouseDown={(e) => { e.preventDefault(); exec("insertUnorderedList"); }}>
        <svg viewBox="0 0 16 16" className="h-4 w-4" fill="currentColor"><circle cx="2" cy="4" r="1.5"/><rect x="5" y="3" width="10" height="2" rx="1"/><circle cx="2" cy="8" r="1.5"/><rect x="5" y="7" width="10" height="2" rx="1"/><circle cx="2" cy="12" r="1.5"/><rect x="5" y="11" width="10" height="2" rx="1"/></svg>
      </button>
      <button type="button" className={BTN} title="Numbered list" onMouseDown={(e) => { e.preventDefault(); exec("insertOrderedList"); }}>
        <svg viewBox="0 0 16 16" className="h-4 w-4" fill="currentColor"><text x="0" y="5" fontSize="5" fontFamily="monospace">1.</text><rect x="5" y="3" width="10" height="2" rx="1"/><text x="0" y="9" fontSize="5" fontFamily="monospace">2.</text><rect x="5" y="7" width="10" height="2" rx="1"/><text x="0" y="13" fontSize="5" fontFamily="monospace">3.</text><rect x="5" y="11" width="10" height="2" rx="1"/></svg>
      </button>
      <div className={SEP} />
      <button type="button" className={BTN} title="Blockquote" onMouseDown={(e) => { e.preventDefault(); exec("formatBlock", "blockquote"); }}>
        <svg viewBox="0 0 16 16" className="h-4 w-4" fill="currentColor"><rect x="1" y="2" width="2" height="12" rx="1"/><rect x="5" y="4" width="9" height="2" rx="1"/><rect x="5" y="7" width="7" height="2" rx="1"/><rect x="5" y="10" width="8" height="2" rx="1"/></svg>
      </button>
      <button type="button" className={BTN} title="Remove formatting" onMouseDown={(e) => { e.preventDefault(); exec("removeFormat"); }}>
        <svg viewBox="0 0 16 16" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.5"><path d="M3 3l10 10M6 3h7M4 13h8"/></svg>
      </button>
      <div className={SEP} />
      <button type="button" className={`${BTN} ${popover?.type === "link" ? "bg-brand-50 text-brand-600" : ""}`} title="Insert link" onMouseDown={(e) => { e.preventDefault(); openPopover(popover?.type === "link" ? null : "link"); }}>
        <svg viewBox="0 0 16 16" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.5"><path d="M6.5 9.5a3.5 3.5 0 005 0l2-2a3.5 3.5 0 00-5-5L7.5 3.5"/><path d="M9.5 6.5a3.5 3.5 0 00-5 0l-2 2a3.5 3.5 0 005 5l1-1"/></svg>
      </button>
      <button type="button" className={`${BTN} ${popover?.type === "image" ? "bg-brand-50 text-brand-600" : ""}`} title="Insert image" onMouseDown={(e) => { e.preventDefault(); openPopover(popover?.type === "image" ? null : "image"); }}>
        <svg viewBox="0 0 16 16" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.5"><rect x="1" y="3" width="14" height="10" rx="2"/><circle cx="5.5" cy="6.5" r="1"/><path d="M1 11l4-3 3 2.5 2-1.5 5 4"/></svg>
      </button>
      <div className="flex-1" />
      <button type="button" className={BTN} title={fullscreen ? "Exit fullscreen (Esc)" : "Fullscreen"} onMouseDown={(e) => { e.preventDefault(); setFullscreen(v => !v); }}>
        {fullscreen
          ? <svg viewBox="0 0 16 16" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.5"><path d="M5 1v4H1M11 1v4h4M5 15v-4H1M11 15v-4h4"/></svg>
          : <svg viewBox="0 0 16 16" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.5"><path d="M1 5V1h4M15 5V1h-4M1 11v4h4M15 11v4h-4"/></svg>
        }
      </button>

      {/* Inline popover for link / image */}
      {popover && (
        <div className="absolute left-0 top-full z-50 mt-1 w-full rounded-xl border border-slate-200 bg-white p-3 shadow-lg">
          <p className="mb-2 text-xs font-semibold text-slate-700">
            {popover.type === "link" ? "Insert Link" : "Insert Image URL"}
          </p>
          <div className="flex gap-2">
            <input
              autoFocus
              type="url"
              placeholder={popover.type === "link" ? "https://example.com" : "https://example.com/image.png"}
              value={popover.url}
              onChange={(e) => setPopover((p) => ({ ...p, url: e.target.value }))}
              onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); applyPopover(); } }}
              className="flex-1 rounded-lg border border-slate-200 px-3 py-1.5 text-sm focus:border-brand-400 focus:outline-none"
            />
            <button type="button" onClick={applyPopover}
              className="rounded-lg bg-brand-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-brand-700 transition">
              Insert
            </button>
            <button type="button" onClick={() => setPopover(null)}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-sm text-slate-500 hover:bg-slate-50 transition">
              Cancel
            </button>
          </div>
        </div>
      )}
    </div>
  );

  if (fullscreen) {
    return (
      <div className="fixed inset-0 z-[200] flex flex-col bg-white">
        {toolbar}
        <div
          ref={editorRef}
          contentEditable
          suppressContentEditableWarning
          onInput={handleInput}
          onKeyDown={handleKeyDown}
          className={`flex-1 ${editorClass}`}
        />
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-slate-200 focus-within:border-brand-400 overflow-hidden flex flex-col">
      {toolbar}
      <div
        ref={editorRef}
        contentEditable
        suppressContentEditableWarning
        onInput={handleInput}
        onKeyDown={handleKeyDown}
        className={`${editorClass} min-h-[260px] max-h-[400px]`}
      />
    </div>
  );
}

// ── Blog article editor modal ─────────────────────────────────────────────────

function BlogArticleModal({ form, categories, tags, busy, onSave, onClose }) {
  const [f, setF] = useState({ ...form });
  const [preview, setPreview] = useState(false);

  function toggle(tagId) {
    setF((prev) => ({
      ...prev,
      tag_ids: prev.tag_ids.includes(tagId)
        ? prev.tag_ids.filter((id) => id !== tagId)
        : [...prev.tag_ids, tagId],
    }));
  }

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto p-4 pt-10">
      <div className="relative z-10 w-full max-w-2xl rounded-2xl bg-white p-6 shadow-2xl ring-1 ring-slate-900/10">
        <div className="mb-4 flex items-center justify-between gap-3">
          <h3 className="text-base font-semibold text-slate-900">{f.id ? "Edit Article" : "New Article"}</h3>
          <div className="flex items-center gap-2 ml-auto">
            <button
              type="button"
              onClick={() => setPreview(v => !v)}
              className={`flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${preview ? "border-brand-300 bg-brand-50 text-brand-700" : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"}`}
            >
              <svg viewBox="0 0 16 16" className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth="1.5"><circle cx="8" cy="8" r="3"/><path d="M1 8s2.5-5 7-5 7 5 7 5-2.5 5-7 5-7-5-7-5z"/></svg>
              {preview ? "Edit" : "Preview"}
            </button>
            <button onClick={onClose} className="text-slate-400 hover:text-slate-700 text-lg leading-none">✕</button>
          </div>
        </div>

        {/* ── Preview pane ── */}
        {preview && (
          <div className="rounded-xl border border-slate-200 bg-white overflow-y-auto max-h-[70vh] p-6">
            {f.title && <h1 className="text-2xl font-extrabold text-slate-900 leading-tight">{f.title}</h1>}
            {f.excerpt && <p className="mt-3 text-base text-slate-500 leading-relaxed">{f.excerpt}</p>}
            <div
              className="mt-6 text-sm text-slate-700 leading-relaxed [&_h2]:text-xl [&_h2]:font-bold [&_h2]:text-slate-900 [&_h2]:mt-6 [&_h2]:mb-3 [&_h3]:text-base [&_h3]:font-semibold [&_h3]:mt-4 [&_h3]:mb-2 [&_p]:mb-4 [&_ul]:list-disc [&_ul]:pl-5 [&_ul]:mb-4 [&_ol]:list-decimal [&_ol]:pl-5 [&_ol]:mb-4 [&_li]:mb-1.5 [&_a]:text-brand-600 [&_a]:underline [&_blockquote]:border-l-4 [&_blockquote]:border-brand-200 [&_blockquote]:pl-4 [&_blockquote]:italic [&_blockquote]:text-slate-500 [&_img]:rounded-xl [&_img]:max-w-full [&_strong]:font-semibold"
              dangerouslySetInnerHTML={{ __html: safeHtml(f.content || "<p class='text-slate-400'>No content yet.</p>") }}
            />
          </div>
        )}

        <div className={`space-y-4 ${preview ? "hidden" : ""}`}>
          <div className="grid grid-cols-2 gap-4">

            {/* Title */}
            <div className="col-span-2">
              <label className="block text-xs font-medium text-slate-700 mb-1">Title <span className="text-rose-500">*</span></label>
              <input value={f.title} onChange={(e) => setF((p) => ({ ...p, title: e.target.value }))}
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none" />
            </div>

            {/* Slug */}
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Slug</label>
              <input value={f.slug || ""} onChange={(e) => setF((p) => ({ ...p, slug: e.target.value }))}
                placeholder="auto-generated"
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none" />
            </div>

            {/* Author */}
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Author</label>
              <input value={f.author_name} onChange={(e) => setF((p) => ({ ...p, author_name: e.target.value }))}
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none" />
            </div>

            {/* Category */}
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Category</label>
              <select value={f.category_id || ""} onChange={(e) => setF((p) => ({ ...p, category_id: e.target.value || null }))}
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none">
                <option value="">No category</option>
                {categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </select>
            </div>

            {/* Status */}
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Status</label>
              <select value={f.status} onChange={(e) => setF((p) => ({ ...p, status: e.target.value }))}
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none">
                <option value="draft">Draft</option>
                <option value="published">Published</option>
              </select>
            </div>

            {/* Excerpt */}
            <div className="col-span-2">
              <label className="block text-xs font-medium text-slate-700 mb-1">Excerpt</label>
              <textarea value={f.excerpt || ""} onChange={(e) => setF((p) => ({ ...p, excerpt: e.target.value }))}
                rows={2}
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none resize-none" />
            </div>

            {/* Content */}
            <div className="col-span-2">
              <label className="block text-xs font-medium text-slate-700 mb-1">Content</label>
              <RichEditor value={f.content || ""} onChange={(html) => setF((p) => ({ ...p, content: html }))} />
            </div>

            {/* Tags */}
            {tags.length > 0 && (
              <div className="col-span-2">
                <label className="block text-xs font-medium text-slate-700 mb-2">Tags</label>
                <div className="flex flex-wrap gap-2">
                  {tags.map((t) => {
                    const sel = (f.tag_ids || []).includes(t.id);
                    return (
                      <button
                        key={t.id}
                        type="button"
                        onClick={() => toggle(t.id)}
                        className={`rounded-full px-3 py-1 text-xs font-medium transition ${sel ? "bg-brand-600 text-white" : "bg-slate-100 text-slate-600 hover:bg-slate-200"}`}
                      >
                        #{t.name}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

          </div>
        </div>
        <div className="mt-6 flex justify-end gap-2">
          <button onClick={onClose} className="rounded-xl border border-slate-200 px-4 py-2 text-sm text-slate-600 hover:bg-slate-50">Cancel</button>
          <button
            onClick={() => onSave(f)}
            disabled={!f.title.trim() || busy || imgUploading}
            className="rounded-xl bg-brand-600 px-5 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-50"
          >
            {busy ? "Saving…" : f.id ? "Save Changes" : "Create Article"}
          </button>
        </div>
      </div>
    </div>
  );
}
