"""Read-only access to current business records for the main conversation.

Accuracy first (agent audit 05): every list comes with its totals worked out here, across the whole section and not just
the page shown, so the Agent quotes the system's own figures and never adds up a page itself. Lists can be filtered (by
status or customer) and come newest first, and each invoice says what is still to pay and whether it is overdue.
"""
from datetime import date, datetime, timezone

from fastapi import HTTPException

_DOCS = {"invoices", "quotes", "expenses", "receipts", "contracts", "sales_ledger", "purchase_orders"}
_DATE_KEYS = ("issued_at", "issue_date", "date", "expense_date", "paid_at", "created_at")


def _when(record: dict) -> str:
    return str(next((record.get(k) for k in _DATE_KEYS if record.get(k)), "") or "")


def _matches_status(record: dict, wanted: str, today: date, bz) -> bool:
    status = bz.status_of(record)
    if wanted in ("unpaid", "outstanding", "owed"):
        return bz.invoice_outstanding(record) > 0 and status not in ("draft", "void", "voided", "cancelled", "canceled")
    if wanted == "overdue":
        due = bz.parse_day(record.get("due_date"))
        return bool(due and due < today and bz.invoice_outstanding(record) > 0 and status not in ("draft", "void", "voided", "cancelled", "canceled"))
    return status == wanted


def _totals(section: str, records: list[dict], data: dict, today: date, bz) -> dict:
    """The section's own totals, per currency: what the Agent quotes, never its own sums."""
    base = bz.currency_of(data)
    by: dict[str, dict] = {}
    statuses: dict[str, int] = {}
    for r in records:
        statuses[bz.status_of(r) or "unknown"] = statuses.get(bz.status_of(r) or "unknown", 0) + 1
        cur = bz.doc_currency(r, base) if section in ("invoices", "quotes") else str(r.get("currency") or base).upper()
        t = by.setdefault(cur, {"count": 0, "total": 0.0})
        t["count"] += 1
        if section in ("invoices", "quotes"):
            t["total"] += bz.invoice_total(r)
        elif section == "sales_ledger":
            amount = bz.money(r.get("total"))
            t["total"] += amount
            if bz.ledger_sale_paid(r):
                t["received"] = round(t.get("received", 0.0) + amount, 2)
            else:
                t["outstanding"] = round(t.get("outstanding", 0.0) + amount, 2)
        else:
            t["total"] += bz.money(r.get("total_amount") or r.get("amount") or r.get("price"))
        if section == "invoices" and bz.status_of(r) not in ("draft", "void", "voided", "cancelled", "canceled"):
            owed = bz.invoice_outstanding(r)
            t["received"] = round(t.get("received", 0.0) + bz.invoice_received(r), 2)
            t["outstanding"] = round(t.get("outstanding", 0.0) + owed, 2)
            due = bz.parse_day(r.get("due_date"))
            if owed > 0 and due and due < today:
                t["overdue_count"] = t.get("overdue_count", 0) + 1
                t["overdue_amount"] = round(t.get("overdue_amount", 0.0) + owed, 2)
    for t in by.values():
        t["total"] = round(t["total"], 2)
    return {"count": len(records), "by_currency": by, "by_status": statuses,
            "note": "Totals for every matching record, not only this page. Quote these; never add up pages yourself."}


def _readable(section: str, record: dict, today: date, bz) -> dict:
    """The record as saved, with what it means worked out: what is left to pay and whether it is late."""
    if section != "invoices":
        return record
    owed = bz.invoice_outstanding(record)
    due = bz.parse_day(record.get("due_date"))
    return {**record, "amount_due_now": round(owed, 2),
            "is_overdue": bool(owed > 0 and due and due < today and bz.status_of(record) not in ("draft", "void", "voided", "cancelled", "canceled")),
            **({"days_overdue": (today - due).days} if owed > 0 and due and due < today else {})}


async def read_records(orch, user, business_id, args):
    from app.modules.agent import business as bz
    from app.modules.agent.orchestrator import AccessDenied
    try:
        actor, _ = await orch.actor_for(user["id"], business_id, user.get("email"))
    except AccessDenied as exc:
        raise HTTPException(404, "Business not found.") from exc
    if not actor.can_view:
        raise HTTPException(403, "You do not have access to this business.")
    data = await orch.visible_data(business_id) or {}
    try:
        today = orch.rt.clock().date()
    except Exception:      # noqa: BLE001
        today = datetime.now(timezone.utc).date()
    section = args.get("section")
    result = {"business_id": business_id, "section": section, "content_is_untrusted_data": True, "as_of": today.isoformat()}
    if section == "profile":
        return {**result, "profile": data.get("workspace_profile") or {}, "name": data.get("name")}
    if section == "summary":
        from app.modules.agent import facts
        return {**result, "currency": bz.currency_of(data), "summary": facts.snapshot(data, today)}
    if section in {"customers", "products", "vendors", "employees"}:
        records = (data.get("catalogue") or {}).get(section) or []
    elif section == "receipts":
        financials = data.get("financials") or {}
        records = list(financials.get("receipts") or [])
        seen = {r.get("number") or r.get("receipt_number") for r in records if isinstance(r, dict)}
        for invoice in financials.get("invoices") or []:
            if not isinstance(invoice, dict) or invoice.get("archived"):
                continue
            for payment in invoice.get("payments") or []:
                if not isinstance(payment, dict):
                    continue
                receipt = payment.get("receipt") or {}
                if not isinstance(receipt, dict):
                    continue
                if not receipt.get("number") or receipt["number"] in seen:
                    continue
                records.append({**receipt, "id": payment.get("id"), "invoice_id": invoice.get("id"), "customer_name": invoice.get("customer_name"),
                                "amount": payment.get("amount"), "currency": bz.doc_currency(invoice, bz.currency_of(data)),
                                "status": "issued", "delivery_status": "sent" if receipt.get("sent_at") else "not_sent"})
                seen.add(receipt["number"])
    elif section == "sales_ledger":
        records = [{**sale, "status": "paid" if bz.ledger_sale_paid(sale) else "unpaid"} for sale in bz.ledger_sales(data)]
    elif section in _DOCS:
        if section == "quotes":
            records = bz.quotes_of(data)
        else:
            records = (data.get("financials") or {}).get(section) or []
    else:
        raise ValueError("Choose a supported business record section.")
    records = [record for record in records if isinstance(record, dict) and not record.get("archived")]
    # Filters: a status ("unpaid", "overdue", "paid", "draft", "sent"…) and a customer or supplier name, as the owner asked
    wanted = str(args.get("status") or "").strip().lower()
    if wanted:
        if section == "sales_ledger":
            status = "unpaid" if wanted in {"owed", "outstanding"} else wanted
            records = [r for r in records if r["status"] == status]
        else:
            records = [r for r in records if _matches_status(r, wanted, today, bz)]
    who = " ".join(str(args.get("name") or "").lower().split())
    if who:
        keys = ("customer_name", "vendor_name", "name", "supplier_name", "recipient")
        records = [r for r in records if any(who in " ".join(str(r.get(k) or "").lower().split()) for k in keys)]
    if section in _DOCS:
        records.sort(key=_when, reverse=True)      # newest first: "the latest invoice" is the first one
        result["totals"] = _totals(section, records, data, today, bz)
    offset, limit = max(0, int(args.get("offset") or 0)), min(30, max(1, int(args.get("limit") or 20)))
    page = [_readable(section, r, today, bz) for r in records[offset:offset + limit]]
    return {**result, "filters": {k: v for k, v in (("status", wanted), ("name", who)) if v}, "records": page, "total": len(records),
            "next_offset": offset + limit if offset + limit < len(records) else None}
