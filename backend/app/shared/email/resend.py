from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from html import escape

import httpx

from app.core.config import get_settings
from app.shared.utils.doc_labels import doc_label as _doc_label

logger = logging.getLogger(__name__)

RESEND_MAIL_SEND_URL = "https://api.resend.com/emails"


@dataclass
class EmailDeliveryResult:
    sent: bool
    error: str | None = None
    message_id: str | None = None
    # True when the request may have reached the provider (e.g. timeout): the
    # caller must reconcile, and may only retry with the same idempotency key.
    uncertain: bool = False
    # The provider refused the address itself: retrying the same address can't succeed.
    recipient_rejected: bool = False
    # `error` is safe to show customers; the provider's own wording is only logged.


# What a customer may see when an email can't be sent. Never the provider's name or raw text.
MSG_NOT_CONFIGURED = "Email sending isn't set up for this workspace yet, so nothing was sent."
MSG_UNREACHABLE = "We couldn't reach our email service just now, so nothing was sent. Please try again in a few minutes."
MSG_UNCERTAIN = "We couldn't confirm whether the email was delivered."
MSG_BAD_RECIPIENT = "This email address can't receive messages, so nothing was sent. Check the address and try again."
MSG_REJECTED = "The email couldn't be sent just now, so nothing was sent. Please try again later."


def _refused_recipient(status_code: int, message: str) -> bool:
    text = (message or "").lower()
    return status_code in (400, 403, 422) and any(w in text for w in ("`to`", " to ", "to field", "recipient", "testing email", "domain", "invalid email", "email address"))


def _email_ready() -> tuple[bool, str | None]:
    settings = get_settings(refresh=True)
    if not settings.resend_api_key:
        return False, "RESEND_API_KEY is not configured."
    if not settings.resend_from_email:
        return False, "RESEND_FROM_EMAIL is not configured."
    return True, None


_FOOTER_HTML = (
    "<div style=\"margin-top:32px;padding-top:16px;border-top:1px solid #e2e8f0;"
    "font-size:11px;color:#94a3b8;line-height:1.5;\">"
    "You received this email because an action was requested for your EnterprateAI account.<br/>"
    "If you did not request this, you can safely ignore this email."
    "</div>"
)

# Emails the superadmin writes (Send an email, Bulk email): their own footer, not the account one above (the owner, 12 Nov)
WRITTEN_BY_US = ("manual", "bulk")
_WRITTEN_FOOTER_LINES = ("This email was sent by EnterprateAI Marketplace",
                         "If you would prefer not to receive further communications from us, you can unsubscribe at any time.")
WRITTEN_FOOTER_HTML = ("<div style=\"margin-top:32px;padding-top:16px;border-top:1px solid #e2e8f0;font-size:11px;color:#94a3b8;line-height:1.5;\">"
                       + "<br/><br/>".join(_WRITTEN_FOOTER_LINES) + "</div>")
WRITTEN_FOOTER_TEXT = "\n\n" + "\n\n".join(_WRITTEN_FOOTER_LINES)

_FOOTER_TEXT = (
    "\n\n"
    "You received this email because an action was requested for your EnterprateAI account.\n"
    "If you did not request this, you can safely ignore this email."
)


def email_button(url: str, label: str) -> str:
    """The one call to action in an email, aligned with the message text. The url and label are escaped here."""
    return (f"<p style=\"margin:20px 0;\"><a href=\"{escape(url, quote=True)}\" "
            "style=\"background:#4f46e5;color:#ffffff;text-decoration:none;padding:12px 24px;border-radius:10px;font-weight:600;display:inline-block;\">"
            f"{escape(label)}</a></p>")


MSG_SWITCHED_OFF = "This email is switched off, so nothing was sent."
MSG_OPTED_OUT = "This person asked not to get these emails, so nothing was sent."


async def send_email_via_resend(
    *,
    to_email: str | list[str],
    subject: str,
    text_content: str,
    html_content: str,
    sender_name: str | None = None,
    reply_to_email: str | None = None,
    attachments: list[dict] | None = None,
    idempotency_key: str | None = None,
    headers: dict | None = None,
    marketing: bool = False,
    kind: str = "other",
    values: dict | None = None,
    sent_by: str | None = None,
) -> EmailDeliveryResult:
    """Every email goes through here. The superadmin's Emails area can switch a kind off (not an essential one) and
    edit the wording of some; each email is logged with what happened to it."""
    from app.shared.email import catalog
    chosen = await catalog.setting(kind)
    if chosen and chosen.get("enabled") is False and not (catalog.KINDS.get(kind) or catalog.KINDS["other"])["essential"]:
        await catalog.log(kind=kind, to=to_email, subject=subject, status="switched_off", sent_by=sent_by)
        return EmailDeliveryResult(sent=False, error=MSG_SWITCHED_OFF)
    one = to_email if isinstance(to_email, str) else (to_email[0] if len(to_email) == 1 else None)
    if one and await catalog.opted_out(one, kind):
        await catalog.log(kind=kind, to=to_email, subject=subject, status="opted_out", sent_by=sent_by)
        return EmailDeliveryResult(sent=False, error=MSG_OPTED_OUT)
    if chosen and values is not None and kind in catalog.TEMPLATES and (chosen.get("subject") or chosen.get("body")):
        try:
            subject, text_content, html_content = catalog.render(kind, chosen, values, footer_html=_FOOTER_HTML, footer_text=_FOOTER_TEXT)
        except Exception:      # noqa: BLE001 - an edit that can't be filled never stops the email: it goes as written in the product
            logger.warning("Edited wording for %s could not be used", kind, exc_info=True)
    if one and kind in catalog.OPT_OUT_LINKED:
        # Every optional email says how to stop it, and gives mail apps their own unsubscribe button.
        page, one_click = catalog.optout_links(one, kind)
        if kind in WRITTEN_BY_US:      # their footer already says they can unsubscribe: the link alone, under it
            text_content = f"{text_content}\nUnsubscribe: {page}"
            line = (f"<p style=\"margin:8px 0 0;font-size:11px;line-height:1.5;\"><a href=\"{escape(page, quote=True)}\" "
                    "style=\"color:#64748b;\">Unsubscribe</a></p>")
        else:
            text_content = f"{text_content}\n\nDon't want these emails? Unsubscribe: {page}"
            line = ("<p style=\"margin:16px 0 0;font-size:11px;color:#94a3b8;\">Don't want these emails? "
                    f"<a href=\"{escape(page, quote=True)}\" style=\"color:#64748b;\">Unsubscribe</a></p>")
        html_content = html_content[:html_content.rfind("</div>")] + line + "</div>" if html_content.rstrip().endswith("</div>") else html_content + line
        headers = {**(headers or {}), "List-Unsubscribe": f"<{one_click or page}>", **({"List-Unsubscribe-Post": "List-Unsubscribe=One-Click"} if one_click else {})}
    result = await _deliver(to_email=to_email, subject=subject, text_content=text_content, html_content=html_content, sender_name=sender_name,
                            reply_to_email=reply_to_email, attachments=attachments, idempotency_key=idempotency_key, headers=headers, marketing=marketing)
    status = "sent" if result.sent else "uncertain" if result.uncertain else "not_configured" if result.error == MSG_NOT_CONFIGURED else "failed"
    await catalog.log(kind=kind, to=to_email, subject=subject, status=status, error=None if result.sent else result.error,
                      message_id=result.message_id, sent_by=sent_by)
    return result


async def _deliver(
    *,
    to_email: str | list[str],
    subject: str,
    text_content: str,
    html_content: str,
    sender_name: str | None = None,
    reply_to_email: str | None = None,
    attachments: list[dict] | None = None,
    idempotency_key: str | None = None,
    headers: dict | None = None,
    marketing: bool = False,
) -> EmailDeliveryResult:
    ready, reason = _email_ready()
    if not ready:
        logger.error("Email not sent: %s", reason)
        return EmailDeliveryResult(sent=False, error=MSG_NOT_CONFIGURED)

    settings = get_settings(refresh=True)
    from_email = settings.resend_from_email
    display_name = sender_name or settings.app_name
    to_list = [to_email] if isinstance(to_email, str) else to_email

    payload = {
        "from": f"{display_name} <{from_email}>",
        "reply_to": reply_to_email or from_email,
        "to": to_list,
        "subject": subject,
        "text": text_content,
        "html": html_content,
        # Promotional mail (product tips) is never labelled transactional, and brings its own unsubscribe headers.
        "headers": {
            **({} if marketing else {"Precedence": "transactional"}),
            "X-Entity-Ref-ID": str(uuid.uuid4()),
            **(headers or {}),
        },
    }
    if attachments:
        payload["attachments"] = attachments

    logger.info("Sending email via Resend to=%s subject=%r from=%s", to_email, subject, from_email)
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(
                RESEND_MAIL_SEND_URL,
                headers={
                    "Authorization": f"Bearer {settings.resend_api_key}",
                    "Content-Type": "application/json",
                    # Resend de-duplicates requests that reuse a key, so a retry
                    # after a timeout can never deliver the same email twice.
                    **({"Idempotency-Key": idempotency_key[:256]} if idempotency_key else {}),
                },
                json=payload,
            )
    except httpx.ConnectError as exc:
        # Never reached the provider: safe to report as a plain failure.
        logger.error("Resend request failed: %s", exc)
        return EmailDeliveryResult(sent=False, error=MSG_UNREACHABLE)
    except httpx.HTTPError as exc:
        logger.error("Resend request outcome unknown: %s", exc)
        return EmailDeliveryResult(sent=False, error=MSG_UNCERTAIN, uncertain=True)

    if response.status_code in (200, 201):
        logger.info("Resend accepted email to=%s", to_email)
        message_id = None
        try:
            message_id = (response.json() or {}).get("id")
        except Exception:
            pass
        return EmailDeliveryResult(sent=True, message_id=message_id)

    error_message = response.text
    try:
        data = response.json()
        error_message = data.get("message") or data.get("name") or error_message
    except Exception:
        pass

    logger.error("Resend rejected email (%s) to=%s: %s", response.status_code, to_email, error_message)
    refused = _refused_recipient(response.status_code, str(error_message))
    return EmailDeliveryResult(sent=False, error=MSG_BAD_RECIPIENT if refused else MSG_REJECTED, recipient_rejected=refused)


async def send_workspace_invitation_email_with_link(
    *,
    to_email: str,
    inviter_email: str,
    invite_url: str,
    expires_in_days: int,
    permission_type: str,
    workspace_name: str | None = None,
) -> EmailDeliveryResult:
    app_name = get_settings().app_name
    sender_name = workspace_name or app_name
    access_label = "module access" if permission_type == "module" else "feature-based access"
    subject = f"You've been invited to join a workspace on {app_name}"
    text_content = (
        f"{inviter_email} has invited you to join their workspace on {app_name}.\n\n"
        f"Access level: {access_label}\n"
        f"This invitation expires in {expires_in_days} day{'s' if expires_in_days != 1 else ''}.\n\n"
        f"Accept invitation:\n{invite_url}"
        + _FOOTER_TEXT
    )
    html_content = (
        "<div style=\"font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;"
        "line-height:1.6;color:#0f172a;max-width:520px;margin:0 auto;padding:24px 16px;\">"
        f"<h2 style=\"margin:0 0 16px;font-size:18px;font-weight:700;color:#0f172a;\">Workspace invitation</h2>"
        f"<p style=\"margin:0 0 12px;\"><strong>{escape(inviter_email)}</strong> has invited you to join their "
        f"workspace on <strong>{escape(app_name)}</strong>.</p>"
        f"<p style=\"margin:0 0 20px;color:#475569;\">Access level: {escape(access_label)}<br/>"
        f"This invitation expires in {expires_in_days} day{'s' if expires_in_days != 1 else ''}.</p>"
        f"<p style=\"margin:20px 0;\"><a href=\"{escape(invite_url)}\" "
        "style=\"display:inline-block;padding:12px 28px;border-radius:8px;background:#2563eb;"
        "color:#ffffff;text-decoration:none;font-weight:600;font-size:14px;\">"
        "Accept invitation</a></p>"
        + _FOOTER_HTML
        + "</div>"
    )
    return await send_email_via_resend(
        to_email=to_email,
        subject=subject,
        text_content=text_content,
        html_content=html_content,
        sender_name=sender_name,
        kind="workspace_invitation",
        values={"inviter_email": inviter_email, "app_name": app_name, "access_level": access_label,
                "expires": f"{expires_in_days} day{'s' if expires_in_days != 1 else ''}", "link": invite_url},
    )


async def send_password_reset_email(
    *,
    to_email: str,
    reset_url: str,
    expires_in_minutes: int = 60,
) -> EmailDeliveryResult:
    app_name = get_settings().app_name
    subject = f"Your {app_name} password link"
    text_content = (
        f"Hi,\n\n"
        f"We received a request to set a new password for your {app_name} account.\n\n"
        f"Use the link below to continue. It expires in {expires_in_minutes} minutes.\n\n"
        f"{reset_url}"
        + _FOOTER_TEXT
    )
    html_content = (
        "<div style=\"font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;"
        "line-height:1.6;color:#0f172a;max-width:520px;margin:0 auto;padding:24px 16px;\">"
        f"<h2 style=\"margin:0 0 16px;font-size:18px;font-weight:700;color:#0f172a;\">Set a new password</h2>"
        f"<p style=\"margin:0 0 12px;\">We received a request to set a new password for your "
        f"<strong>{escape(app_name)}</strong> account ({escape(to_email)}).</p>"
        f"<p style=\"margin:0 0 20px;color:#475569;\">This link expires in <strong>{expires_in_minutes} minutes</strong>.</p>"
        f"<p style=\"margin:20px 0;\"><a href=\"{escape(reset_url)}\" "
        "style=\"display:inline-block;padding:12px 28px;border-radius:8px;background:#2563eb;"
        "color:#ffffff;text-decoration:none;font-weight:600;font-size:14px;\">"
        "Set new password</a></p>"
        + _FOOTER_HTML
        + "</div>"
    )
    return await send_email_via_resend(
        to_email=to_email,
        subject=subject,
        text_content=text_content,
        html_content=html_content,
        kind="password_reset",
        values={"app_name": app_name, "email": to_email, "minutes": expires_in_minutes, "link": reset_url},
    )


async def send_task_code_email(*, to_email: str, code: str, saving: str = "") -> EmailDeliveryResult:
    """The 6-digit code that saves a task begun on the homepage (and signs its owner in)."""
    app_name = get_settings().app_name
    what = f" and carry on with: {saving}" if saving else ""
    subject = f"{code} is your {app_name} code"
    text_content = (
        f"Your code is: {code}\n\n"
        f"Enter it on the page where you started, to save your work{what}.\n"
        f"This code expires in 10 minutes. If you didn't ask for it, you can ignore this email."
        + _FOOTER_TEXT
    )
    html_content = (
        "<div style=\"font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;"
        "line-height:1.6;color:#0f172a;max-width:520px;margin:0 auto;padding:24px 16px;\">"
        f"<h2 style=\"margin:0 0 16px;font-size:18px;font-weight:700;color:#0f172a;\">Your code</h2>"
        f"<p style=\"margin:0 0 20px;\">Enter this on the page where you started, to save your work{escape(what)}.</p>"
        f"<div style=\"text-align:center;margin:28px 0;\">"
        f"<span style=\"display:inline-block;padding:16px 32px;border-radius:12px;background:#f1f5f9;"
        f"font-size:32px;font-weight:800;letter-spacing:8px;color:#0f172a;\">{escape(code)}</span>"
        f"</div>"
        f"<p style=\"color:#475569;font-size:13px;\">This code expires in <strong>10 minutes</strong>. "
        f"If you didn't ask for it, you can ignore this email.</p>"
        + _FOOTER_HTML
        + "</div>"
    )
    return await send_email_via_resend(to_email=to_email, subject=subject, html_content=html_content, text_content=text_content,
                                       kind="task_code", values={"app_name": app_name, "code": code, "saving": what})


async def send_password_otp_email(
    *,
    to_email: str,
    otp_code: str,
) -> EmailDeliveryResult:
    app_name = get_settings().app_name
    subject = f"Your {app_name} password verification code"
    text_content = (
        f"Your verification code is: {otp_code}\n\n"
        f"Enter this code to confirm your identity and update your password.\n"
        f"This code expires in 10 minutes."
        + _FOOTER_TEXT
    )
    html_content = (
        "<div style=\"font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;"
        "line-height:1.6;color:#0f172a;max-width:520px;margin:0 auto;padding:24px 16px;\">"
        f"<h2 style=\"margin:0 0 16px;font-size:18px;font-weight:700;color:#0f172a;\">Password verification code</h2>"
        f"<p style=\"margin:0 0 20px;\">Use the code below to verify your identity and update your password.</p>"
        f"<div style=\"text-align:center;margin:28px 0;\">"
        f"<span style=\"display:inline-block;padding:16px 32px;border-radius:12px;background:#f1f5f9;"
        f"font-size:32px;font-weight:800;letter-spacing:8px;color:#0f172a;\">{escape(otp_code)}</span>"
        f"</div>"
        f"<p style=\"color:#475569;font-size:13px;\">This code expires in <strong>10 minutes</strong>. "
        f"If you did not request this, ignore this email. Your password will not change.</p>"
        + _FOOTER_HTML
        + "</div>"
    )
    return await send_email_via_resend(
        to_email=to_email,
        subject=subject,
        text_content=text_content,
        html_content=html_content,
        kind="password_otp",
        values={"app_name": app_name, "code": otp_code},
    )


async def send_email_verification_email(
    *,
    to_email: str,
    verify_url: str,
    name: str | None = None,
) -> EmailDeliveryResult:
    app_name = get_settings().app_name
    greeting = f"Hi {escape(name)}," if name else "Hi,"
    subject = f"Verify your {app_name} email"
    text_content = (
        f"{greeting}\n\nThank you for signing up to {app_name}!\n\n"
        f"Please verify your email address by clicking the link below:\n{verify_url}\n\n"
        "This link expires in 24 hours."
        + _FOOTER_TEXT
    )
    html_content = (
        "<div style=\"font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;"
        "line-height:1.6;color:#0f172a;max-width:520px;margin:0 auto;padding:24px 16px;\">"
        f"<h2 style=\"margin:0 0 16px;font-size:18px;font-weight:700;color:#0f172a;\">Verify your email</h2>"
        f"<p style=\"margin:0 0 12px;\">{greeting}</p>"
        f"<p style=\"margin:0 0 20px;\">Thank you for signing up to <strong>{escape(app_name)}</strong>! "
        "Please verify your email address to activate your account.</p>"
        f"<p style=\"margin:20px 0;\"><a href=\"{escape(verify_url)}\" "
        "style=\"display:inline-block;padding:12px 28px;border-radius:8px;background:#2563eb;"
        "color:#ffffff;text-decoration:none;font-weight:600;font-size:14px;\">"
        "Verify my email</a></p>"
        "<p style=\"color:#475569;font-size:13px;\">This link expires in <strong>24 hours</strong>. "
        "If you did not create an account, you can safely ignore this email.</p>"
        + _FOOTER_HTML
        + "</div>"
    )
    return await send_email_via_resend(
        to_email=to_email,
        subject=subject,
        text_content=text_content,
        html_content=html_content,
        kind="email_verification",
        values={"greeting": f"Hi {name}," if name else "Hi,", "app_name": app_name, "link": verify_url},
    )


async def send_proposal_request_invite_email(
    *,
    to_email: str,
    sender_name: str,
    sender_email: str,
    request_title: str,
    invite_url: str,
    requirements: list | None = None,
    request_description: str | None = None,
) -> EmailDeliveryResult:
    app_name = get_settings().app_name
    subject = f"{sender_name} invited you to submit a proposal — {request_title}"

    # Build requirements text block
    req_list = requirements or []
    req_text = ""
    if req_list:
        req_text = "\n\nRequirements:\n" + "\n".join(
            f"  {'[Required]' if (isinstance(r, dict) and r.get('mandatory')) else '[Optional]'} "
            f"{r.get('text', r) if isinstance(r, dict) else r}"
            for r in req_list
        )

    text_content = (
        f"{sender_name} has invited you to submit a proposal for:\n\n"
        f"  {request_title}\n"
        + (f"\n{request_description}\n" if request_description else "")
        + req_text
        + f"\n\nClick the link below to view the request and apply:\n{invite_url}"
        + _FOOTER_TEXT
    )

    # Build requirements HTML block
    req_html = ""
    if req_list:
        items_html = "".join(
            f"<li style=\"margin:0 0 6px;display:flex;align-items:flex-start;gap:8px;\">"
            f"<span style=\"margin-top:1px;color:{'#4f46e5' if (isinstance(r, dict) and r.get('mandatory')) else '#94a3b8'};font-weight:700;font-size:11px;min-width:56px;\">"
            f"{'REQUIRED' if (isinstance(r, dict) and r.get('mandatory')) else 'Optional'}</span>"
            f"<span>{escape(r.get('text', str(r)) if isinstance(r, dict) else str(r))}</span>"
            f"</li>"
            for r in req_list
        )
        req_html = (
            f"<p style=\"margin:16px 0 6px;font-size:13px;font-weight:600;color:#475569;\">What you'll need to provide:</p>"
            f"<ul style=\"margin:0 0 16px;padding:12px 16px;background:#f8fafc;border-radius:8px;"
            f"border:1px solid #e2e8f0;list-style:none;\">{items_html}</ul>"
        )

    desc_html = (
        f"<p style=\"margin:0 0 12px;font-size:13px;color:#475569;\">{escape(request_description)}</p>"
        if request_description else ""
    )

    html_content = (
        "<div style=\"font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;"
        "line-height:1.6;color:#0f172a;max-width:520px;margin:0 auto;padding:24px 16px;\">"
        f"<h2 style=\"margin:0 0 16px;font-size:18px;font-weight:700;color:#0f172a;\">Proposal invitation</h2>"
        f"<p style=\"margin:0 0 12px;\"><strong>{escape(sender_name)}</strong> has invited you to submit "
        f"a proposal for the following request:</p>"
        f"<div style=\"margin:16px 0;padding:16px;border-left:3px solid #6366f1;background:#f8f7ff;"
        f"border-radius:0 8px 8px 0;\">"
        f"<p style=\"margin:0 0 6px;font-weight:600;color:#0f172a;font-size:15px;\">{escape(request_title)}</p>"
        + desc_html
        + f"</div>"
        + req_html
        + f"<p style=\"margin:20px 0;\"><a href=\"{escape(invite_url)}\" "
        "style=\"display:inline-block;padding:12px 28px;border-radius:8px;background:#4f46e5;"
        "color:#ffffff;text-decoration:none;font-weight:600;font-size:14px;\">"
        "View request &amp; apply</a></p>"
        + _FOOTER_HTML
        + "</div>"
    )
    return await send_email_via_resend(
        to_email=to_email,
        subject=subject,
        text_content=text_content,
        html_content=html_content,
        sender_name=sender_name,
        reply_to_email=sender_email,
        kind="proposal_invite",
        values={"sender_name": sender_name, "request_title": request_title, "request_description": request_description or "",
                "requirements": ("What you'll need to provide:\n" + "\n".join(
                    f"{'Required' if (isinstance(r, dict) and r.get('mandatory')) else 'Optional'}: {r.get('text', r) if isinstance(r, dict) else r}"
                    for r in req_list)) if req_list else "",
                "link": invite_url},
    )


async def send_rfq_received_email(
    *, to_email: str, sender_name: str, sender_email: str, supplier_name: str,
    request_title: str, request_message: str, inbox_url: str, idempotency_key: str,
) -> EmailDeliveryResult:
    """Notify a listed supplier by email after the buyer explicitly sends an RFQ."""
    subject = f"New request for quotation from {sender_name} — {request_title}"
    text_content = (f"{sender_name} sent {supplier_name} a request for quotation.\n\n"
                    f"{request_title}\n\n{request_message}\n\n"
                    f"Open your EnterprateAI inbox to review and respond: {inbox_url}" + _FOOTER_TEXT)
    html_content = (
        "<div style=\"font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;line-height:1.6;color:#0f172a;max-width:560px;margin:0 auto;padding:24px 16px;\">"
        f"<h2 style=\"font-size:19px;\">New request for quotation</h2><p><strong>{escape(sender_name)}</strong> sent a request to <strong>{escape(supplier_name)}</strong>.</p>"
        f"<h3>{escape(request_title)}</h3><p style=\"white-space:pre-wrap;\">{escape(request_message)}</p>"
        f"{email_button(inbox_url, 'Review request')}" + _FOOTER_HTML + "</div>")
    return await send_email_via_resend(to_email=to_email, subject=subject, text_content=text_content,
        html_content=html_content, sender_name=sender_name, reply_to_email=sender_email,
        idempotency_key=idempotency_key, kind="rfq_received",
        values={"sender_name": sender_name, "supplier_name": supplier_name, "request_title": request_title,
                "request_message": request_message, "link": inbox_url})


async def send_proposal_received_email(
    *, to_email: str, sender_name: str, business_name: str, proposal_title: str,
    request_title: str | None, inbox_url: str, proposal_id: str,
) -> EmailDeliveryResult:
    values = {"sender_name": sender_name, "business_name": business_name, "proposal_title": proposal_title,
              "request_context": f"In response to: {request_title}" if request_title else "", "link": inbox_url}
    return await send_catalog_notice("proposal_received", to_email, values, f"proposal:{proposal_id}:owner-notice")


async def send_catalog_notice(kind: str, to_email: str, values: dict, idempotency_key: str) -> EmailDeliveryResult:
    from app.shared.email import catalog

    subject, text, html = catalog.render(kind, {}, values, footer_html=_FOOTER_HTML, footer_text=_FOOTER_TEXT)
    return await send_email_via_resend(
        to_email=to_email, subject=subject, text_content=text, html_content=html,
        kind=kind, values=values, idempotency_key=idempotency_key,
    )


async def send_document_share_email(
    *,
    to_email: str,
    sender_email: str,
    share_url: str,
    document_title: str,
    company_name: str,
    expires_in_days: int,
    document_type: str = "document",
) -> EmailDeliveryResult:
    app_name = get_settings().app_name
    sender_label = company_name or app_name
    doc_label = _doc_label(document_type)
    article = "an" if doc_label[0].lower() in "aeiou" else "a"
    subject = f"{sender_label} shared {article} {doc_label} with you"
    text_content = (
        f"{sender_label} shared {article} {doc_label} with you via {app_name}.\n\n"
        f"This secure link expires in {expires_in_days} day{'s' if expires_in_days != 1 else ''}.\n\n"
        f"Open {doc_label}:\n{share_url}"
        + _FOOTER_TEXT
    )
    html_content = (
        "<div style=\"font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;"
        "line-height:1.6;color:#0f172a;max-width:520px;margin:0 auto;padding:24px 16px;\">"
        f"<h2 style=\"margin:0 0 16px;font-size:18px;font-weight:700;color:#0f172a;\">{escape(doc_label)} shared with you</h2>"
        f"<p style=\"margin:0 0 12px;\"><strong>{escape(sender_label)}</strong> shared "
        f"{article} {escape(doc_label)} with you via {escape(app_name)}.</p>"
        f"<p style=\"margin:0 0 20px;color:#475569;\">This link expires in "
        f"{expires_in_days} day{'s' if expires_in_days != 1 else ''}.</p>"
        f"<p style=\"margin:20px 0;\"><a href=\"{escape(share_url)}\" "
        "style=\"display:inline-block;padding:12px 28px;border-radius:8px;background:#2563eb;"
        "color:#ffffff;text-decoration:none;font-weight:600;font-size:14px;\">"
        f"Open {escape(doc_label)}</a></p>"
        + _FOOTER_HTML
        + "</div>"
    )
    return await send_email_via_resend(
        to_email=to_email,
        subject=subject,
        text_content=text_content,
        html_content=html_content,
        sender_name=sender_label,
        reply_to_email=sender_email,
        kind="document_share",
        values={"sender_label": sender_label, "article": article, "doc_label": doc_label, "app_name": app_name,
                "expires": f"{expires_in_days} day{'s' if expires_in_days != 1 else ''}", "link": share_url},
    )
