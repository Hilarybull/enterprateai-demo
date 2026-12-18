// One rule for what a customer owes on an invoice, used by every screen that shows receivables or overdue
// invoices (Business Operations, Dashboard, Financials), and the same rule as the Agent
// (backend agent/business.py invoice_outstanding). QA 18 Dec 2026: the Overview counted only invoices whose
// status word was "delivered", so sent and overdue invoices showed as £0 owed.

const st = (v) => String(v || "").toLowerCase().trim();

// Never issued, or withdrawn: nothing is owed on these.
export const NOT_ISSUED = ["draft", "cancelled", "canceled", "void", "voided", "credited"];

export const invoiceTotal = (i) => Number(i?.total_amount || i?.amount || i?.subtotal_amount || 0);

// Received so far, in the invoice's currency: recorded payments, else a part-paid amount, else the whole
// total for an invoice marked paid. An invoice not marked paid with no payments has received nothing.
export function invoiceReceived(i) {
  if (Array.isArray(i?.payments) && i.payments.length) return i.payments.reduce((s, p) => s + Number(p?.amount || 0), 0);
  if (st(i?.status) !== "paid") return 0;
  return i?.payment_type === "partial" && i?.paid_amount != null ? Number(i.paid_amount) : invoiceTotal(i);
}

export const invoiceCredited = (i) =>
  Array.isArray(i?.credit_notes) ? i.credit_notes.reduce((s, n) => s + Number(n?.amount || 0), 0) : 0;

// Disputed (or voided, cancelled, credited): nothing is chased or counted as owed, as on the backend (invoice_hold).
export const isOnHold = (i) => ["disputed", "void", "voided", "cancelled", "canceled", "credited"].includes(st(i?.status))
  || Boolean(i?.disputed) || ["open", "disputed"].includes(st(i?.dispute_status));

export const isIssued = (i) => !i?.archived && !NOT_ISSUED.includes(st(i?.status)) && !isOnHold(i);

// Issued and not marked paid: sent, delivered, viewed, overdue and so on, whatever the status word.
export const isIssuedUnpaid = (i) => isIssued(i) && st(i?.status) !== "paid";

export function invoiceOutstanding(i) {
  if (!isIssued(i)) return 0;
  return Math.max(0, Math.round((invoiceTotal(i) - invoiceReceived(i) - invoiceCredited(i)) * 100) / 100);
}

// Past its due date (the calendar day as stored) with money still owed.
export function isInvoiceOverdue(i, today = new Date()) {
  if (!i?.due_date || invoiceOutstanding(i) <= 0) return false;
  const start = new Date(today); start.setHours(0, 0, 0, 0);
  const m = String(i.due_date).match(/^(\d{4})-(\d{2})-(\d{2})/);
  const due = m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : new Date(i.due_date);
  return Number.isFinite(due.getTime()) && due < start;
}
