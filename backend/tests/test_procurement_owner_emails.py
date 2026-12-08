import asyncio
from unittest.mock import AsyncMock

import pytest

from app.modules.proposals import service
from app.shared.email import catalog, resend, workspace


@pytest.mark.parametrize("delivered", [True, False])
def test_proposal_email_only_after_delivery_to_recipient(delivered, monkeypatch):
    recipient = {"id": "buyer", "user_id": "owner@example.test", "data": {
        "workspace_profile": {"company_name": "Buyer", "email": "public@example.test"},
        "proposal_preferences": {"enabled": True},
        "proposal_requests": [{"id": "rfp", "title": "Design services", "status": "PUBLISHED"}],
    }}
    proposer = {"id": "vendor", "data": {"workspace_profile": {"company_name": "Vendor"}}}
    monkeypatch.setattr(service, "_load_ws", AsyncMock(return_value=proposer))
    monkeypatch.setattr(service, "_save_data", AsyncMock())
    monkeypatch.setattr(service, "sb_select", AsyncMock(return_value=recipient))
    save_inbox = AsyncMock(return_value=delivered)
    monkeypatch.setattr(service, "_save_data_any_user", save_inbox)
    send = AsyncMock()
    monkeypatch.setattr(resend, "send_email_via_resend", send)

    result = asyncio.run(service.submit_proposal("vendor-user", "vendor", {
        "recipient_workspace_id": "buyer", "request_id": "rfp", "title": "Design proposal",
    }))
    assert save_inbox.call_args.args[1]["proposal_inbox"][0]["id"] == result["id"]
    if not delivered:
        send.assert_not_awaited()
        return

    send.assert_awaited_once()
    email = send.call_args.kwargs
    assert email["to_email"] == "owner@example.test"
    assert email["kind"] == "proposal_received"
    assert "Design services" in email["text_content"]
    assert "/operations?tab=Procurement&amp;sub=Inbox" in email["html_content"]
    assert email["idempotency_key"] == f"proposal:{result['id']}:owner-notice"


def test_procurement_email_kinds_are_configurable_in_superadmin():
    for key in ("proposal_invite", "rfq_received", "proposal_received", "quote_sent", "rfq_response_received"):
        assert key in catalog.KINDS and key in catalog.TEMPLATES


def test_resolves_legacy_workspace_owner_id(monkeypatch):
    lookup = AsyncMock(return_value={"email": "Owner@Example.test"})
    monkeypatch.setattr(workspace, "sb_select", lookup)
    assert asyncio.run(workspace.workspace_owner_email({"user_id": "owner-uuid"})) == "owner@example.test"


@pytest.mark.parametrize("requester", ["Owner@example.test", "teammate@example.test"])
def test_rfq_response_only_sends_an_extra_alert_for_a_different_owner(requester, monkeypatch):
    send = AsyncMock()
    monkeypatch.setattr(resend, "send_catalog_notice", send)
    asyncio.run(workspace.notify_rfq_response_owner(
        owner_id="owner@example.test", requester_email=requester, supplier_name="Vendor",
        reference="Q-24", rfq_id="rfq-24",
    ))
    if requester.lower() == "owner@example.test":
        send.assert_not_awaited()
    else:
        send.assert_awaited_once()
        kind, recipient, values, key = send.call_args.args
        assert (kind, recipient, key) == ("rfq_response_received", "owner@example.test", "rfq:rfq-24:buyer-owner-response")
        assert values["reference"] == "Q-24"
