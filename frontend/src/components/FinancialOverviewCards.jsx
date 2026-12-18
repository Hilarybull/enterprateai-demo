import { pinnedRate } from "../lib/fx";
import { unbilledCostOfSales } from "../lib/supplierCosts";
import { useMemo, useState } from "react";
import { invoiceOutstanding as outstandingOf, isInvoiceOverdue as overdueOf, isIssuedUnpaid } from "../lib/invoiceMoney";

// Financial overview tiles with a click-to-expand breakdown of the records
// behind each figure. All totals are in the workspace currency.

const st = (v) => String(v || "").toLowerCase().trim();
const rawAmt = (r) => Number(r?.total_amount || r?.amount || r?.subtotal_amount || 0);
const expAmt = (e) => Number(e?.price || e?.total_amount || e?.amount || 0);
const paidExpense = e => Math.min(expAmt(e), Math.max(0,e.payments?.length ? e.payments.reduce((sum,p)=>sum+Number(p.amount||0),0) : e.paid_amount != null ? Number(e.paid_amount) : st(e.status)==="paid" ? expAmt(e) : 0));

// Amount actually received on an invoice, in the invoice's own currency. Recorded payments win,
// then a partial paid_amount; a paid invoice with neither is fully received, an unpaid one has had nothing.
function receivedOf(i) {
  if (Array.isArray(i?.payments) && i.payments.length > 0) {
    return i.payments.reduce((sum, p) => sum + Number(p.amount || 0), 0);
  }
  if (st(i?.status) !== "paid") return 0;
  return i?.payment_type === "partial" && i?.paid_amount != null ? Number(i.paid_amount) : rawAmt(i);
}

function costOfSales(i) {
  if (i?.cost_of_sales != null) return Number(i.cost_of_sales) || 0;
  return Array.isArray(i?.line_items)
    ? i.line_items.reduce((s, li) => s + (Number(li.qty) || 1) * Number(li.cost_of_sales || 0), 0)
    : 0;
}

function isoOf(cur) {
  const c = String(cur || "");
  return ((c.match(/\(([A-Z]{3})\)\s*$/) || c.match(/^([A-Z]{3})$/i) || [])[1] || c).toUpperCase();
}

const paidDate = (i) => (i.payments?.length > 0 ? i.payments[i.payments.length - 1].paid_at : null)
  || i.paid_at || i.delivered_at || i.issue_date || i.issued_at || i.created_at || null;
const expDate = (e) => e.date || e.expense_date || e.issue_date || e.issued_at || e.created_at || null;
const byRecent = (dateOf) => (a, b) => new Date(dateOf(b) || 0) - new Date(dateOf(a) || 0);
const fmtDate = (d) => (d && Number.isFinite(new Date(d).getTime()) ? new Date(d).toLocaleDateString() : "");

const TONE = { emerald: "text-emerald-600", rose: "text-rose-600", amber: "text-amber-600", slate: "text-slate-900 dark:text-slate-100" };

function statusPill(status, partial) {
  if (partial) return "bg-violet-50 text-violet-700";
  if (["paid", "signed", "received", "cash in"].includes(status)) return "bg-emerald-50 text-emerald-700";
  if (status === "cash out") return "bg-rose-50 text-rose-700";
  if (status === "delivered") return "bg-blue-50 text-blue-700";
  if (status === "pending") return "bg-amber-50 text-amber-700";
  return "bg-slate-100 text-slate-500";
}

export default function FinancialOverviewCards({ invoices = [], expenses = [], salesLedger = [], fxRates = {}, wsCurrency = "GBP", formatMoney }) {
  const [openType, setOpenType] = useState(null);

  const k = useMemo(() => {
    const wsIso = isoOf(wsCurrency || "GBP");
    const toWs = (amount, cur, doc = null) => {
      const num = Number(amount || 0);
      const from = cur ? isoOf(cur) : "";
      if (!from || from === wsIso) return num;
      const rate = pinnedRate(doc, wsIso) ?? fxRates[from];
      return rate != null ? Math.round(num * rate * 100) / 100 : 0;      // no rate yet: left out, never added as if it were the workspace currency
    };

    const active = invoices.filter((i) => !i.archived);
    const activeSales = salesLedger.filter((s) => !s.archived && !["void", "voided", "cancelled", "canceled"].includes(st(s.status)));
    const activeExp = expenses.filter((e) => !e.archived && !["draft","void","voided","cancelled","canceled"].includes(st(e.status)));
    const paid = active.filter((i) => st(i.status) === "paid");
    // Issued and not marked paid (sent, delivered, viewed, overdue ...), whatever the exact status word.
    const delivered = active.filter(isIssuedUnpaid);
    const paidExps = activeExp.filter((e) => paidExpense(e) > 0);
    const unpaidExps = activeExp.filter((e) => expAmt(e) > paidExpense(e));
    const partial = paid.filter((i) => receivedOf(i) < rawAmt(i));
    const cosShare = (i) => {
      const total = rawAmt(i);
      return costOfSales(i) * (total > 0 ? receivedOf(i) / total : 1);
    };
    const unbilledShare = i => unbilledCostOfSales(i, activeExp) * (rawAmt(i)>0 ? receivedOf(i)/rawAmt(i) : 1);

    const paidRevenue = paid.reduce((s, i) => s + toWs(receivedOf(i), i.currency, i), 0);
    const ledgerCash = activeSales.filter((s) => s.paid || st(s.status) === "paid").reduce((sum, s) => sum + toWs(s.total, s.currency, s), 0);
    const ledgerRevenue = activeSales.reduce((sum, s) => sum + toWs(s.total, s.currency, s), 0);
    const ledgerReceivables = activeSales.filter((s) => !s.paid && st(s.status) !== "paid").reduce((sum, s) => sum + toWs(s.total, s.currency, s), 0);
    const ledgerCoS = activeSales.filter((s) => s.paid || st(s.status) === "paid").reduce((sum, s) => sum + toWs(s.cost_of_sales || 0, s.currency, s), 0);
    const paidExpTotal = paidExps.reduce((s, e) => s + toWs(paidExpense(e), e.currency, e), 0);
    const paidCoS = paid.reduce((s, i) => s + toWs(cosShare(i), i.currency, i), 0);
    const unbilledCoS = paid.reduce((s,i)=>s+toWs(unbilledShare(i),i.currency,i),0);
    const revenuePaidTotal = paid.reduce((s, i) => s + toWs(rawAmt(i), i.currency, i), 0);
    const recDeliveredTotal = delivered.reduce((s, i) => s + toWs(outstandingOf(i), i.currency, i), 0);
    const issuedUnpaidTotal = delivered.reduce((s, i) => s + toWs(rawAmt(i), i.currency, i), 0);
    const recPartialTotal = partial.reduce((s, i) => s + toWs(outstandingOf(i), i.currency, i), 0);

    const now = new Date();
    const thisMonth = (d) => {
      const dt = new Date(d || "");
      return Number.isFinite(dt.getTime()) && dt.getFullYear() === now.getFullYear() && dt.getMonth() === now.getMonth();
    };
    const monthPaid = paid.filter((i) => thisMonth(paidDate(i))).sort(byRecent(paidDate));
    const ledgerMonthPaid = activeSales.filter((s) => (s.paid || st(s.status) === "paid") && thisMonth(s.paid_at || s.date || s.recorded_at));
    const monthlyRev = monthPaid.reduce((s, i) => s + toWs(receivedOf(i), i.currency, i), 0)
      + ledgerMonthPaid.reduce((s, row) => s + toWs(row.total, row.currency, row), 0);
    const overdue = [...delivered, ...partial].filter((i) => overdueOf(i, now));

    // Rows for each breakdown: { id, name, detail, date, amount (workspace currency), status, partial }
    const invRow = (i, amount, extra) => {
      const isPartial = st(i.status) === "paid" && receivedOf(i) < rawAmt(i);
      return {
        id: i.id,
        name: i.customer_name || i.recipient || i.counterparty_name || "Invoice",
        detail: (Array.isArray(i.product_names) ? i.product_names.join(", ") : i.product_names) || i.product_name || i.description || "",
        date: i.due_date && st(i.status) !== "paid" ? `Due ${fmtDate(i.due_date)}` : fmtDate(paidDate(i)),
        amount: toWs(amount, i.currency, i),
        note: extra || null,
        status: isPartial ? "partial" : st(i.status) || "—",
        partial: isPartial,
      };
    };
    const saleRow = (s, amount = s.total, extra = null) => ({
      id: `sale-${s.id}`, name: s.customer_name || "Walk-in customer",
      detail: `${s.quantity || 1} × ${s.product_name || "Sale"}`, date: fmtDate(s.paid_at || s.date || s.recorded_at),
      amount: toWs(amount, s.currency, s), note: extra, status: (s.paid || st(s.status) === "paid") ? "cash in" : "pending", partial: false,
    });
    const money = (v, cur) => formatMoney(v, cur);
    const receivedNote = (i) => (receivedOf(i) < rawAmt(i) ? `${money(receivedOf(i), i.currency)} received of ${money(rawAmt(i), i.currency)}` : null);

    const cashRows = [
      ...paid.map((i) => ({ ...invRow(i, receivedOf(i)), id: `in-${i.id}`, date: fmtDate(paidDate(i)), status: "cash in", partial: false, _d: paidDate(i) })),
      ...activeSales.filter((s) => s.paid || st(s.status) === "paid").map((s) => ({ ...saleRow(s), _d: s.paid_at || s.date || s.recorded_at })),
      ...paidExps.map((e) => ({
        id: `out-exp-${e.id}`,
        name: e.vendor_name || e.counterparty_name || e.description || "Expense",
        detail: e.description || e.expense_type || e.item || "Expense",
        date: fmtDate(expDate(e)),
        amount: -toWs(paidExpense(e), e.currency, e),
        status: "cash out",
        _d: expDate(e),
      })),
      ...paid.filter((i) => unbilledShare(i) > 0).map((i) => ({
        ...invRow(i, 0), id: `out-cos-${i.id}`, detail: "Unlinked cost of sales", date: fmtDate(paidDate(i)),
        amount: -toWs(unbilledShare(i), i.currency, i), status: "cash out", partial: false, _d: paidDate(i),
      })),
    ].sort((a, b) => new Date(b._d || 0) - new Date(a._d || 0));

    const rows = {
      "kpi-arr": [...monthPaid.map((i) => invRow(i, receivedOf(i), receivedNote(i))), ...ledgerMonthPaid.map((s) => saleRow(s))],
      "kpi-mrr": [...monthPaid.map((i) => invRow(i, receivedOf(i), receivedNote(i))), ...ledgerMonthPaid.map((s) => saleRow(s))],
      "kpi-revenue": [...paid, ...delivered].sort(byRecent(paidDate)).map((i) => invRow(i, rawAmt(i))).concat(activeSales.map((s) => saleRow(s))),
      "cash-balance": cashRows,
      "kpi-cos": [...paid.filter((i) => costOfSales(i) > 0).sort(byRecent(paidDate))
        .map((i) => invRow(i, cosShare(i), `on a ${money(rawAmt(i), i.currency)} invoice`)),
        ...activeSales.filter((s) => (s.paid || st(s.status) === "paid") && Number(s.cost_of_sales) > 0).map((s) => saleRow(s, s.cost_of_sales, "cost recorded with sale"))],
      "invoices-unpaid": [...delivered, ...partial].filter((i) => outstandingOf(i) > 0).sort(byRecent(paidDate)).map((i) => invRow(i, outstandingOf(i),
        receivedOf(i) > 0 ? `${money(receivedOf(i), i.currency)} paid of ${money(rawAmt(i), i.currency)}` : null)), ...activeSales.filter((s) => !s.paid && st(s.status) !== "paid").map((s) => saleRow(s, s.total, "sale not marked paid")),
      "expenses-unpaid": unpaidExps.sort(byRecent(expDate)).map((e) => ({
        id: e.id,
        name: e.vendor_name || e.counterparty_name || e.description || "Expense",
        detail: e.description || e.expense_type || "",
        date: e.due_date ? `Due ${fmtDate(e.due_date)}` : fmtDate(expDate(e)),
        amount: toWs(Math.max(0,expAmt(e)-paidExpense(e)), e.currency, e),
        status: st(e.status) || "pending",
      })),
      "invoices-overdue": overdue.sort(byRecent((i) => i.due_date)).map((i) => invRow(i, outstandingOf(i))),
    };

    const arr = Number((monthlyRev * 12).toFixed(2));
    const totalRevenue = revenuePaidTotal + issuedUnpaidTotal + ledgerRevenue;
    const cashBalance = paidRevenue + ledgerCash - paidExpTotal - unbilledCoS - ledgerCoS;
    const pendingRec = recDeliveredTotal + recPartialTotal + ledgerReceivables;
    const pendingPay = unpaidExps.reduce((s, e) => s + toWs(Math.max(0,expAmt(e)-paidExpense(e)), e.currency, e), 0);

    const tiles = [
      { type: "kpi-arr", label: "Annual Recurring Revenue", value: money(arr), sub: "annualised from this month's run rate", tone: "slate",
        calc: `Monthly run rate ${money(monthlyRev)} × 12 months = ${money(arr)}` },
      { type: "kpi-revenue", label: "Revenue", value: money(totalRevenue), sub: "paid + issued (accrual)", tone: "emerald",
        calc: `Paid invoices ${money(revenuePaidTotal)} + issued, not yet paid ${money(issuedUnpaidTotal)} + recorded sales ${money(ledgerRevenue)} = ${money(totalRevenue)}` },
      { type: "kpi-mrr", label: "Monthly run rate", value: money(monthlyRev), sub: "from paid invoices this month", tone: "emerald",
        calc: `Cash received this month from paid invoices and paid ledger sales = ${money(monthlyRev)}` },
      { type: "cash-balance", label: "Cash", value: money(cashBalance), sub: "paid in − paid out − cost of sales", tone: cashBalance >= 0 ? "emerald" : "rose",
        calc: `Cash in ${money(paidRevenue + ledgerCash)} − expenses and supplier bills paid ${money(paidExpTotal)} − recorded cost of sales ${money(unbilledCoS + ledgerCoS)} = ${money(cashBalance)}. Linked supplier costs are deducted only through their bill payments.` },
      { type: "kpi-cos", label: "Cost of Sales", value: money(paidCoS + ledgerCoS), sub: "from paid invoices and ledger sales", tone: paidCoS + ledgerCoS > 0 ? "amber" : "slate",
        calc: `Cost of sales on paid invoices and paid ledger sales = ${money(paidCoS + ledgerCoS)}` },
      { type: "invoices-unpaid", label: "Receivables", value: money(pendingRec), sub: `${delivered.filter((i) => outstandingOf(i) > 0).length} unpaid · ${partial.length} partial · ${activeSales.filter((s) => !s.paid && st(s.status) !== "paid").length} ledger sales unpaid`, tone: pendingRec > 0 ? "amber" : "slate",
        calc: `Issued invoices still owed ${money(recDeliveredTotal)} + balances on part-paid invoices ${money(recPartialTotal)} + unpaid ledger sales ${money(ledgerReceivables)} = ${money(pendingRec)}` },
      { type: "expenses-unpaid", label: "Pending payables", value: money(pendingPay), sub: `${unpaidExps.length} unpaid expense${unpaidExps.length !== 1 ? "s" : ""}`, tone: pendingPay > 0 ? "rose" : "slate",
        calc: `Total of unpaid expenses = ${money(pendingPay)}` },
      { type: "invoices-overdue", label: "Overdue invoices", value: overdue.length, sub: overdue.length > 0 ? "require immediate action" : "all within terms", tone: overdue.length > 0 ? "rose" : "emerald",
        calc: `Issued invoices past their due date with money still owed = ${overdue.length}` },
    ];
    return { tiles, rows };
  }, [invoices, expenses, salesLedger, fxRates, wsCurrency, formatMoney]);

  const open = k.tiles.find((t) => t.type === openType) || null;
  const openRows = open ? k.rows[open.type] || [] : [];

  return (
    <div className="space-y-3">
      <div className="text-sm font-bold text-slate-900 dark:text-slate-100">Financial overview</div>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {k.tiles.map((t) => {
          const isOpen = openType === t.type;
          return (
            <button key={t.type} type="button" aria-expanded={isOpen}
              onClick={() => setOpenType(isOpen ? null : t.type)}
              className={`min-w-0 rounded-xl border bg-white p-4 text-left transition hover:shadow-md dark:bg-slate-900 ${isOpen ? "border-indigo-400 ring-1 ring-indigo-200" : "border-slate-200 hover:border-slate-300 dark:border-slate-800"}`}>
              <div className="flex items-start justify-between gap-2">
                <div className="text-[10px] font-semibold uppercase leading-tight tracking-wide text-slate-500">{t.label}</div>
                <svg className={`mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400 transition-transform ${isOpen ? "rotate-180" : ""}`} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" aria-hidden="true"><path d="M6 9l6 6 6-6" /></svg>
              </div>
              <div className={`mt-1.5 break-words text-lg font-bold leading-tight tabular-nums ${TONE[t.tone]}`}>{t.value}</div>
              <div className="mt-1 text-[11px] leading-snug text-slate-500">{t.sub}</div>
            </button>
          );
        })}
      </div>

      {open && (
        <div className="rounded-xl border border-indigo-200 bg-white p-4 shadow-sm dark:border-indigo-900/60 dark:bg-slate-900">
          <div className="mb-3 flex items-center justify-between">
            <span className="text-sm font-semibold text-slate-800 dark:text-slate-100">
              {open.label}
              <span className="ml-1.5 font-normal text-slate-400">({openRows.length})</span>
            </span>
            <button type="button" onClick={() => setOpenType(null)} aria-label="Close details" className="text-slate-400 hover:text-slate-600">
              <svg className="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M6 6l12 12M18 6L6 18" /></svg>
            </button>
          </div>
          <div className="mb-3 rounded-lg bg-slate-50 px-3 py-2 text-[12px] tabular-nums text-slate-600 dark:bg-slate-800 dark:text-slate-300">{open.calc}</div>
          {openRows.length === 0 ? (
            <p className="text-[13px] italic text-slate-400">No records found.</p>
          ) : (
            <div className="max-h-64 divide-y divide-slate-100 overflow-auto dark:divide-slate-800">
              {openRows.map((r) => (
                <div key={r.id} className="flex items-center justify-between gap-4 py-2.5">
                  <div className="min-w-0">
                    <div className="truncate text-sm font-medium text-slate-800 dark:text-slate-100">{r.name}</div>
                    <div className="text-[11px] text-slate-400">{[r.detail, r.date, r.note].filter(Boolean).join(" · ")}</div>
                  </div>
                  <div className="flex shrink-0 flex-col items-end gap-0.5">
                    <span className="text-sm font-semibold tabular-nums text-slate-800 dark:text-slate-100">{formatMoney(r.amount)}</span>
                    <span className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${statusPill(r.status, r.partial)}`}>{r.status}</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
