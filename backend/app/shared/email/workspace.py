import logging

from app.core.config import get_settings
from app.core.supabase import sb_select


async def workspace_owner_email(workspace: dict) -> str | None:
    owner_id = str(workspace.get("user_id") or "").strip()
    if "@" in owner_id:
        return owner_id.lower()
    if not owner_id:
        return None
    owner = await sb_select("users", filters=[("id", "eq", owner_id)], columns="email", single=True)
    email = str((owner or {}).get("email") or "").strip().lower()
    return email if "@" in email else None


def workspace_inbox_url(path: str) -> str:
    base = str(get_settings().frontend_url or "").split(",")[0].strip().rstrip("/")
    return f"{base}{path}"


async def notify_rfq_response_owner(
    *, owner_id: str, requester_email: str, supplier_name: str, reference: str, rfq_id: str,
) -> None:
    from app.shared.email.resend import send_catalog_notice

    try:
        owner = await workspace_owner_email({"user_id": owner_id})
        if owner and owner != (requester_email or "").strip().lower():
            await send_catalog_notice(
                "rfq_response_received", owner,
                {"supplier_name": supplier_name, "reference": reference,
                 "link": workspace_inbox_url("/operations?tab=Procurement&sub=Sent%20RFQs")},
                f"rfq:{rfq_id}:buyer-owner-response",
            )
    except Exception:
        logging.getLogger(__name__).warning("could not notify the buyer's owner about RFQ %s", rfq_id, exc_info=True)
