"""Keep readiness work actions and the real outstanding items in the conversation."""
import re


async def pack_status(svc, business_id, subject, topic):
    """Report persisted exports separately from saved answers and proposed drafts."""
    from app.modules.readiness import materials, rules
    kind = rules.FUNDING if topic == "funding" else rules.LAUNCH
    expected = materials.KINDS[kind]
    case_id = str(subject.get("id") or "")
    info = {"title": "Funding pack" if topic == "funding" else "Launch pack", "to": f"/{topic}/{case_id}?tab=documents", "total": len(expected)}
    try:
        artifacts = await svc.store.list("artifacts", business_id, subject_id=case_id)
    except Exception:
        return {**info, "status": "unavailable", "message": "I couldn't check the saved pack documents. Open Documents to check or retry."}
    current = {a["kind"]: a for a in artifacts if a.get("kind") in expected and a.get("status") != "superseded"}
    assessment_id = (subject.get("assessment") or {}).get("id") or (subject.get("summary") or {}).get("assessment_id")
    stale = any(assessment_id and (a.get("data") or {}).get("assessment_id") != assessment_id for a in current.values())
    count = len(current)
    state = "needs_review" if stale else "prepared" if count == len(expected) else "partial" if count else "not_prepared"
    message = ("The pack documents have not been generated yet. Your saved answers and suggestions are available to prepare them."
               if not count else f"{count} of {len(expected)} pack documents are prepared. " + ("A newer assessment exists; review or regenerate the affected documents." if stale else "Review the drafts and any named gaps before using them."))
    try:
        from app.modules.agent.readiness_packs import active, key
        workspace = await svc.business.load(business_id) or {}
        job = (workspace.get("readiness_pack_jobs") or {}).get(key(topic,case_id)) or {}
        if active(job):
            state = "preparing"
            message = f"Preparing your pack: {count} of {len(expected)} documents saved. You can open each draft as it becomes available."
        elif job.get("status") in ("failed","interrupted") or job.get("status") == "preparing":
            state = "interrupted"
            message = job.get("message") or "Pack preparation was interrupted. Saved documents are kept; retry to finish the rest."
    except AttributeError:
        pass
    return {**info, "status": state, "prepared": count, "message": message,
            "documents": [{"title": expected[k], "status": a.get("status") or "draft"} for k, a in current.items()],
            "missing": [title for key, title in expected.items() if key not in current]}


async def work_on_item(orch, user, business_id, request, selected, history=None, *, in_place=False):
    """Work on one current action, without entering the all-case research flow."""
    import asyncio
    import json
    from datetime import datetime, timezone
    from app.modules.agent import converse, research
    from app.modules.readiness.service import service_for
    from app.modules.readiness import rules

    topic = selected.get("topic")
    if topic not in ("funding", "launch"):
        raise ValueError("This item is not a funding or launch task.")
    svc = service_for(orch)
    kind = rules.FUNDING if topic == "funding" else rules.LAUNCH
    case_id = str(selected.get("case_id") or "")
    subject = await svc.get_subject(user["id"], business_id, kind, case_id, user.get("email"))
    if selected.get("revision") is not None and selected["revision"] != subject.get("revision"):
        return {"message": "This item changed. Review the refreshed values before continuing.", "card": await remaining_card(orch, user, business_id, topic, [], [{"case_id": case_id}])}
    # Resolve against server actions. The browser label does not authorize another
    # case or let a stale card invent a field to write.
    action = next((a for a in subject.get("actions") or [] if (a.get("code") == selected.get("code") if selected.get("code") else a.get("title") == selected.get("title")) and a.get("status") == "open"), None)
    selected_path = selected.get("path")
    if not action and selected_path and selected_path in svc.drafts_now(subject.get("data") or {}, await orch.rt.business.load(business_id) or {}):
        field_section = next((section for section in subject.get("profile_definition", {}).get("sections", []) if any(field.get("key") == selected_path for field in section.get("fields") or [])), None)
        if field_section:
            action = {"title": selected.get("title"), "section": field_section["key"], "detail": selected.get("detail")}
    if not action:
        return {"kind": "answer", "message": "That item has changed. I've refreshed what remains for this case.",
                "cards": [await remaining_card(orch, user, business_id, topic, [], [{"case_id": case_id}])]}
    definition = subject.get("profile_definition") or {}
    evidence_codes = {code for section in definition.get("sections") or [] for code in section.get("evidence") or []}
    attestation_codes = {code for section in definition.get("sections") or [] for code in section.get("attest") or []}
    if action.get("code") in evidence_codes | attestation_codes:
        message = ("This needs dated supporting evidence, such as a customer enquiry, interview, pilot result or a relevant research source. Add the source and its date; a drafted description alone cannot satisfy it."
                   if action.get("code") in evidence_codes else "A reviewer must check the supporting evidence or figures and record their confirmation. The Agent cannot complete that confirmation for you.")
        return {"kind": "answer", "message": message, "actions": [], "cards": [await remaining_card(orch, user, business_id, topic, [], [{"case_id": case_id}], subject=subject)]}
    section = action.get("section") or (action.get("tool") or {}).get("section")
    fields = {f["key"]: f.get("label") for s in subject.get("profile_definition", {}).get("sections", []) if s.get("key") == section
              for f in s.get("fields", []) if f.get("key") in research.CASE_DRAFT_FIELDS.get("need_funding" if topic == "funding" else "launch", {}) and (not selected_path or f["key"] == selected_path)}
    workspace = await orch.rt.business.load(business_id) or {}
    from app.modules.agent import readiness_policy
    policy = await readiness_policy.load()
    if not policy["suggestions_enabled"]:
        return {"kind":"answer", "message":"AI suggestions are switched off by the platform administrator. You can fill this item yourself; your saved suggestions remain available to review.", "cards":[await remaining_card(orch,user,business_id,topic,[],[{"case_id":case_id}])]}
    facts = {"item": action, "case": subject.get("data") or {}, "fields_you_may_draft": fields,
             "records": converse.records_of(workspace), "history": history or [], "request": request,
             "existing_drafts": (subject.get("data") or {}).get("agent_drafts") or {},
             "forecast": subject.get("forecast"), "assessment": subject.get("assessment")}
    if re.search(r"currenc|exchange|convert",str(action)+str(request),re.I):
        from app.modules.agent.currency_conversion import quote
        from app.modules.agent import business as bz
        target = str((subject.get("data") or {}).get("currency") or bz.currency_of(workspace)).upper()
        codes = {bz.currency_of(workspace)}
        for docs in (workspace.get("financials") or {}).values():
            if isinstance(docs,list):
                codes.update(bz.doc_currency(doc,bz.currency_of(workspace)) for doc in docs if isinstance(doc,dict))
        facts["currency_quotes"] = [await quote(1,code,target) for code in sorted(codes-{target})[:5]]
    # The assessment has already computed this gap. Propose its disclosure
    # directly instead of asking the model to rediscover it or omit its type.
    gap = (((subject.get("assessment") or {}).get("result") or {}).get("metrics") or {}).get("funding_timing_gap") or {}
    direct = None
    if topic == "funding" and action.get("code") == "C8.B" and "risks" in fields and gap.get("exists") and gap.get("text"):
        import copy
        import uuid
        pending = ((subject.get("data") or {}).get("agent_drafts") or {}).get("risks") or {}
        existing = pending.get("value") if isinstance(pending, dict) else None
        risks = copy.deepcopy(existing if isinstance(existing, list) else (subject.get("data") or {}).get("risks") or [])
        if not any(risk.get("kind") == "funding_timing" and risk.get("action") for risk in risks if isinstance(risk, dict)):
            risks.append({"id": str(uuid.uuid4()), "risk": gap["text"], "kind": "funding_timing",
                "action": "Proposed action: confirm a cash-cover plan before committing spending ahead of the funding receipt. Defer optional spending until funds arrive and record any confirmed bridging finance with supporting evidence."})
        direct = {"message": "Review the proposed funding-timing risk and action.", "drafts": {"risks": risks}}
    llm = research._default_llm(user["id"])
    if not llm and direct is None:
        raise RuntimeError("The agent isn't available to work on this item right now. Please try again.")
    policy_instruction = " Use only the supplied business records; do not add estimates or outside claims." if policy["drafting_mode"] == "records_only" else " Use records and the sourced research already supplied. Do not invent estimates." if policy["drafting_mode"] == "sourced_research" else " Where a useful default is needed, clearly label it as a proposed estimate for the user to edit or adopt."
    system = policy_instruction + (
        "Work only on the selected readiness action. Return JSON with message and drafts (a mapping of permitted field paths to proposed values). "
        "Use the actual item detail and case facts. Draft the selected fields where the evidence supports a useful proposal. "
        "Do not approve or change live answers. Do not claim an issue is fixed: drafts need review. "
        "Populate every selected field supported or proposed under the drafting policy. Missing facts in one field must not prevent useful drafts for the others. "
        "For planning choices recommend a specific approach and action for review instead of asking the owner to write it. Label estimates explicitly when allowed. "
        "Ask one precise question only for irreducible facts such as actual ownership, named people, actual sales or dated evidence. Never fabricate those facts. "
        "For a currency mismatch, use the verified currency_quotes and their rate dates when available, show the conversion for review, and never ask the owner to calculate it. If the rate service is unavailable, offer to retry or use an explicit rate supplied by the owner; "
        "do not invent exchange rates or change the business currency. A document or forecast conflict cannot be fixed by drafting unrelated profile fields. "
        "Never restart general research or just list all remaining items. Existing research is not proof this action is complete. "
        "Never expose internal IDs. Use plain conversational language. No HTML or action markup."
    )
    from app.modules.agent.readiness_bundle import paid
    covered = paid(workspace, case_id, topic)
    async def generate():
        return await llm.generate_text(system=system, prompt=json.dumps(facts, ensure_ascii=False, default=str), feature="agent_conversation", max_tokens=1200)
    if direct is not None:
        output = direct
    else:
        result = await asyncio.wait_for(generate() if covered else converse.paid_reply(orch, user, generate), 60)
        output = converse._parse(result.text)
    message = str(output.get("message") or "").strip()
    if not message:
        raise RuntimeError("The agent couldn't prepare a response for this item. Please try again.")
    proposed = output.get("drafts") if isinstance(output.get("drafts"), dict) else {}
    proposed = {path: value for path, value in proposed.items() if path in fields and value not in (None, "", [], {})}
    if proposed:
        held = (subject.get("data") or {}).get("agent_drafts") or {}
        drafts = {**held, **{path: {"value": value, "source": "Suggested by the agent; awaiting your review", "requested_by_user": True} for path, value in proposed.items()}}
        await svc.update_subject(user["id"], business_id, kind, case_id, subject.get("revision"), {"agent_drafts": drafts}, user.get("email"))
        message = "I've prepared a draft for this item. Review it below before approving it."
    card = await remaining_card(orch, user, business_id, topic, [], [{"case_id": case_id}]) if proposed else None
    if in_place:
        return {"message": message, "card": card or await remaining_card(orch, user, business_id, topic, [], [{"case_id": case_id}]), "draft_paths": list(proposed)}
    return await converse._said(orch, user, business_id, request, message, [], datetime.now(timezone.utc), topic=topic,
                                cards=[card] if card else [])


def conversation_actions(actions):
    out = []
    for action in actions or []:
        action = dict(action)
        destination = str(action.get("to") or "")
        match = re.match(r"^/(funding|launch)/([^/?]+)", destination)
        if match and not str(action.get("label") or "").lower().startswith("view workspace"):
            topic = match[1]
            label = str(action.get("label") or "Continue")
            prompt = (f"List every remaining item on this {topic} case here, including drafts waiting for review. "
                      "Help me attend to them one at a time in this conversation.")
            if "manual" in label.lower():
                label = "Work through it here"
            elif label.lower().startswith("open"):
                label = "Review remaining items"
            action = {"label": label, "kind": "explain", "prompt": prompt}
        out.append(action)
    return out


_FUNDING_REVIEW_FIELDS = {
    "C1.A": ["target_amount", "receipt_date"], "G1": ["target_amount", "receipt_date"],
    "C1.B": ["purpose", "milestones", "purpose_milestone_id"],
    "C2.A": ["target_amount", "use_of_funds"], "G2": ["target_amount", "use_of_funds"], "C2.B": ["use_of_funds"],
    "C5.A": ["economics.price", "economics.direct_cost", "economics.fixed_costs_monthly"],
    "C6.A": ["market.target_segment", "market.differentiation"],
    "C6.B": ["market.acquisition_approach", "market.acquisition_owner", "market.acquisition_cost", "market.acquisition_milestone_id", "milestones"],
    "C7.A": ["team.responsibilities"], "C7.B": ["team.gaps", "team.no_gaps"],
}


_CONFIRMED_FIGURES = {("funding", "C5.B"), ("launch", "C2.B")}


def review_values(subject, item, topic, drafts, today=None):
    """Only content belonging to this check; a review-type check is not proof content exists.
    Nothing is offered for approval when approving it would change nothing (a forecast the owner already confirmed today),
    or when a reviewer would be confirming figures that are not all entered yet (the owner, 11 Dec: Approve all "was still
    returning fields", and accuracy comes first)."""
    from app.modules.readiness import engine
    section = item.get("section") or (item.get("tool") or {}).get("section")
    profile = subject.get("profile_definition") or {}
    definition = next((s for s in profile.get("sections") or [] if s.get("key") == section), {})
    fields = definition.get("fields") or []
    paths = _FUNDING_REVIEW_FIELDS.get(item.get("code")) if topic == "funding" else None
    paths = paths if paths is not None else [f["key"] for f in fields if f["key"] not in ("title", "name", "currency")]
    evidence_checks = set(definition.get("evidence") or [])
    evidence_only = item.get("code") in evidence_checks or (item.get("review") == "attestation" and bool(evidence_checks))
    if evidence_only:
        paths = []
    elif topic == "funding" and item.get("code") == "C5.B":
        paths = ["economics.price", "economics.direct_cost", "economics.fixed_costs_monthly"]
    elif topic == "launch" and item.get("code") == "C2.B":
        paths = ["economics.price_per_unit", "economics.variable_cost_per_unit", "economics.fixed_costs_monthly"]
    if item.get("review") == "attestation":
        drafts = {}  # A reviewer confirms saved inputs, never an unapproved proposal.
        if (topic, item.get("code")) in _CONFIRMED_FIGURES and any(engine.blank(engine.get(subject.get("data") or {}, path)) for path in paths):
            return []  # Confirming break-even needs every figure it is worked out from.
    labels = {f["key"]: f.get("label") or f["key"] for s in profile.get("sections") or [] for f in s.get("fields") or []}
    values = []
    if item.get("review") == "forecast":
        if "forecast" in ((subject.get("data") or {}).get("rejected_drafts") or []) and not subject.get("forecast"):
            return []
        saved = (subject.get("forecast") or {}).get("data") or {}
        review = saved.get("opening_cash_review") if isinstance(saved.get("opening_cash_review"), dict) else {}
        cash_reviewed = (saved.get("opening_cash") is None or not saved.get("opening_cash_as_of")
                         or (str(review.get("amount")) == str(saved.get("opening_cash")) and review.get("source_date") == saved.get("opening_cash_as_of")))
        if today and saved.get("confirmed_at") and str(saved["confirmed_at"])[:10] >= str(today)[:10] and cash_reviewed:
            return []  # Confirmed today, opening cash reviewed: approving again changes nothing. What remains is the detail the check names.
        forecast = saved or subject.get("forecast_draft") or {}
        currency = forecast.get("currency") or (subject.get("data") or {}).get("currency") or ""
        for month in forecast.get("months") or []:
            if not engine.blank(month.get("receipts")) or not engine.blank(month.get("payments")):
                values.append({"label": str(month.get("month") or "Month"), "value": f"Receipts: {currency} {month.get('receipts') if month.get('receipts') is not None else 'Not entered'}; Payments: {currency} {month.get('payments') if month.get('payments') is not None else 'Not entered'}", "draft": not saved.get("confirmed_at")})
        return values
    if item.get("review") != "documents":
        for path in paths:
            proposed = drafts.get(path)
            value = proposed.get("value") if isinstance(proposed, dict) else proposed if path in drafts else engine.get(subject.get("data") or {}, path)
            if value is not False and not engine.blank(value) and readable(value).strip():
                field = next((f for f in fields if f.get("key") == path), {})
                shown = f"{(subject.get('data') or {}).get('currency') or ''} {readable(value)}".strip() if field.get("type") == "money" else readable(value)
                if field.get("type") == "ref":
                    linked = next((row for row in (subject.get("data") or {}).get(field.get("of")) or [] if str(row.get("id")) == str(value)), {})
                    shown = str(linked.get(field.get("show")) or linked.get("name") or "Linked item")
                elif isinstance(value, bool):
                    shown = "Yes" if value else "No"
                elif isinstance(value, str):
                    shown = (field.get("labels") or {}).get(value) or shown
                values.append({"path": path, "label": labels.get(path) or path.replace("_", " "), "value": shown, "draft": path in drafts})
    if item.get("review") == "documents":
        for doc in profile.get("required_documents") or []:
            entry = ((subject.get("data") or {}).get("documents") or {}).get(doc["key"]) or {}
            if entry.get("evidence_id") or entry.get("artifact_id"):
                values.append({"path": "documents." + doc["key"], "label": doc.get("label") or doc["key"], "value": "Document attached", "document": True})
    checks = set(definition.get("evidence") or []) | {str(item.get("code") or "")}
    if evidence_only or item.get("review") == "attestation":
        for evidence in subject.get("evidence") or []:
            if any(link.get("check") in checks and str(link.get("subject_id")) == str(subject.get("id")) for link in evidence.get("links") or []):
                values.append({"label": evidence.get("title") or "Evidence", "value": evidence.get("claim") or "Evidence attached", "evidence": True})
    return values


async def remaining_card(orch, user, business_id, topic, actions, cards, *, subject=None):
    if topic not in {"funding", "launch"}:
        return None
    subject_id = next((str(card["case_id"]) for card in cards or [] if card.get("case_id")), None)
    if not subject_id:
        for action in actions or []:
            match = re.match(rf"^/{topic}/([^/?]+)", str(action.get("to") or ""))
            if match:
                subject_id = match[1]
                break
    if not subject_id:
        return None
    from app.modules.readiness.service import service_for
    from app.modules.readiness import rules
    from app.modules.agent import research
    if subject is None:
        kind = rules.FUNDING if topic == "funding" else rules.LAUNCH
        # The list and score are those of the case as it is now: a case changed since its last check (a new need, saved
        # answers, a newer checklist) is checked again first, never shown with the old need's score and items.
        keep_current = getattr(service_for(orch), "keep_current", None)
        if keep_current:
            await keep_current(user["id"], business_id, kind, subject_id, user.get("email"))
        subject = await service_for(orch).get_subject(user["id"], business_id, kind, subject_id, user.get("email"))
    attested = {code for section in (subject.get("profile_definition") or {}).get("sections") or [] for code in section.get("attest") or []}
    evidence_codes = {code for section in (subject.get("profile_definition") or {}).get("sections") or [] for code in section.get("evidence") or []}
    items = [{"title": str(item.get("title") or "")[:300], "detail": str(item.get("detail") or item.get("why") or item.get("description") or "")[:600],
              "code": item.get("code"),
              "review": "documents" if topic == "funding" and item.get("code") in ("C8.A", "G4") else "forecast" if item.get("code") in ("C3.A", "C3.B", "G3") else "attestation" if item.get("code") in attested else "evidence" if item.get("code") in evidence_codes else None,
              "section": item.get("section") or (item.get("tool") or {}).get("section") or ""}
             for item in subject.get("actions") or [] if isinstance(item, dict) and item.get("status") == "open" and item.get("title")]
    workspace = await orch.rt.business.load(business_id) or {} if orch else {}
    labels = {field["key"]: field.get("label") for section in (subject.get("profile_definition") or {}).get("sections") or [] for field in section.get("fields") or []}
    pending = service_for(orch).drafts_now(subject.get("data") or {}, workspace)
    from app.modules.agent import readiness_policy
    policy = await readiness_policy.load() if orch else readiness_policy.DEFAULT
    today = _today(orch, workspace)
    for item in items:
        item["values"] = review_values(subject, item, topic, pending, today)
        if item["review"] == "attestation" and (topic, item.get("code")) in _CONFIRMED_FIGURES and not item["values"]:
            missing = _missing_figures(subject, topic)
            if missing:
                item["detail"] = f"Enter {missing} first. A reviewer can then confirm the break-even figures."
        if item["review"] == "forecast":
            forecast = (subject.get("forecast") or {}).get("data") or subject.get("forecast_draft") or {}
            item["forecast_table"] = {"currency": forecast.get("currency") or (subject.get("data") or {}).get("currency") or "GBP",
                "opening_cash": forecast.get("opening_cash"), "opening_cash_as_of": forecast.get("opening_cash_as_of"),
                "months": [{key: month.get(key) for key in ("month", "receipts", "payments", "basis")} for month in forecast.get("months") or []]}

        provenance = (subject.get("data") or {}).get("provenance") or {}
        if not item["review"] and item["values"]:
            item["values"] = [value for value in item["values"] if value.get("draft") or not value.get("path") or not re.search(
                r"accepted by you|approved by you", str((provenance.get(value["path"]) or {}).get("source") or ""),re.I)]
            if not item["values"]:
                item["title"] = item["detail"] or "Complete the remaining details for this item."
        item["has_values"] = bool(item["values"])
        item["can_suggest"] = policy["suggestions_enabled"]
        if item["review"] == "attestation":
            item["can_suggest"] = False
            item["manual_reason"] = "A reviewer must confirm this after checking the supporting figures or evidence. The Agent cannot make that confirmation for you."
            item["manual_action"] = "Add information for review"
        elif item["review"] == "documents":
            item["can_suggest"] = False
            item["manual_reason"] = "This requires the actual preparation documents. Open the document panel to prepare or attach them, then review their contents."
            item["manual_action"] = "Prepare or attach documents"
        elif item["review"] == "evidence" and not item["has_values"]:
            item["can_suggest"] = False
            item["manual_action"] = "Add evidence"
            item["manual_reason"] = "Add a dated customer enquiry, interview, pilot result or relevant research source. The Agent cannot replace supporting evidence with a drafted description."
        elif not policy["suggestions_enabled"]:
            item["manual_reason"] = "AI suggestions are currently switched off by the platform administrator. You can enter this information yourself."
        if item["review"] == "forecast" and item["has_values"] and any(v.get("draft") for v in item["values"]):
            item["detail"] = "A proposed forecast is ready to review. It has not been approved or saved as your forecast yet."
    drafts = [{"label": labels.get(path) or path.split(".")[-1].replace("_", " ").capitalize(), "path": path,
               "value": readable(draft.get("value") if isinstance(draft, dict) else draft),
               "source": str(draft.get("source") or "Draft for your review") if isinstance(draft, dict) else "Draft for your review"}
              for path, draft in pending.items() if readable(draft.get("value") if isinstance(draft, dict) else draft).strip()]
    pack = await pack_status(service_for(orch), business_id, subject, topic) if orch and subject.get("id") else None
    draft_errors = {}
    if pending:
        import copy
        from app.modules.readiness.service import Invalid, _set, _clean
        candidate = copy.deepcopy(subject.get("data") or {})
        for path, draft in pending.items():
            _set(candidate,path,_clean(draft.get("value") if isinstance(draft,dict) else draft))
        try:
            from app.modules.readiness import rules
            service_for(orch)._validate(rules.FUNDING if topic == "funding" else rules.LAUNCH,candidate,subject.get("data") or {})
        except Invalid as error:
            draft_errors = error.errors
    from app.modules.agent.readiness_bundle import paid
    card = {**({"pack": pack} if pack else {}), **({"draft_errors":draft_errors} if draft_errors else {}), "type": "readiness_tasks", "case_id": subject_id, "topic": topic, "items": items, "drafts": drafts, "revision": subject.get("revision"), "currency": (subject.get("data") or {}).get("currency"),
            "score": (subject.get("summary") or {}).get("score"), "score_partial": bool((subject.get("summary") or {}).get("score_partial")),
            "filling_included": paid(workspace, subject_id, topic),
            "title": "Your remaining funding items" if topic == "funding" else "Your remaining launch items"}
    card["approval_token"] = approval_token(card)
    card["bulk_approved"] = (workspace.get("readiness_bulk_approvals") or {}).get(f"{topic}:{subject_id}") == card["approval_token"]
    return card


def _today(orch, workspace):
    """The business's own date, as the readiness service records confirmations."""
    if not orch:
        return None
    try:
        from app.modules.agent import business as bz
        return bz.local_now(workspace or {}, orch.rt.clock()).date().isoformat()
    except Exception:  # noqa: BLE001 - without a clock nothing is hidden
        return None


def _missing_figures(subject, topic):
    from app.modules.readiness import engine
    paths = (["economics.price", "economics.direct_cost", "economics.fixed_costs_monthly"] if topic == "funding"
             else ["economics.price_per_unit", "economics.variable_cost_per_unit", "economics.fixed_costs_monthly"])
    labels = {f["key"]: f.get("label") or f["key"] for s in (subject.get("profile_definition") or {}).get("sections") or [] for f in s.get("fields") or []}
    gone = [str(labels.get(p) or p.split(".")[-1].replace("_", " ")).lower() for p in paths if engine.blank(engine.get(subject.get("data") or {}, p))]
    return gone[0] if len(gone) == 1 else ", ".join(gone[:-1]) + " and " + gone[-1] if gone else ""


def approval_token(card):
    """Approval inputs only: scores, revisions and document-loading metadata are not edits."""
    from app.modules.readiness.engine import fingerprint
    drafts = sorted(({'path':d.get('path'), 'value':d.get('value')} for d in card.get('drafts') or []), key=lambda d:str(d['path']))
    items = []
    for item in card.get('items') or []:
        if not item.get('code') or not item.get('has_values'):
            continue
        values = [{key:v.get(key) for key in ('path','label','value','draft','document','evidence')} for v in item.get('values') or []]
        items.append({'code':item['code'],'values':values,'forecast_table':item.get('forecast_table')})
    return fingerprint([drafts,sorted(items,key=lambda i:i['code'])])


def readable(value):
    """Human review text, excluding record keys and links between internal records."""
    if isinstance(value, dict):
        return "\n".join(f"{str(key).replace('_', ' ').capitalize()}: {readable(part)}"
                         for key, part in value.items()
                         if key != "id" and not str(key).startswith("_") and not str(key).endswith("_id")
                         and part not in (None, "", [], {}))
    if isinstance(value, list):
        return "\n\n".join(filter(None, (readable(part) for part in value)))
    return str(value) if value is not None else ""


async def saved_funding_options_reply(orch, user, business_id, case_id=None):
    """Viewing saved sources is a read, not a paid research or writing task."""
    from app.modules.agent import converse, goal_router, assessment_summary
    from app.modules.agent.router import _subjects_with_summary
    subjects = await _subjects_with_summary(user, business_id, "funding")
    if case_id:
        selected = next((case for case in subjects if str(case.get("id")) == str(case_id)), None)
        if selected is None:
            from app.modules.readiness.service import NotFound
            raise NotFound("Funding case not found.")
    else:
        current = await assessment_summary.current(orch, user["id"], business_id, "funding", user.get("email")) or {}
        selected = next((case for case in subjects if str(case.get("id")) == str(current.get("case_id"))), None) or next(iter(subjects), None)
    if selected is None:
        return {"kind":"answer", "conversational":True, "message":"There isn't a saved funding case to look up yet. Tell me the amount and what the funding is for.", "actions":[]}
    data = await orch.rt.business.load(business_id) or {}
    case = selected.get("data") or {}
    cid = str(selected["id"])
    stored = [option for option in case.get("funding_options") or [] if isinstance(option, dict) and (option.get("source") or {}).get("url")]
    found = converse.options_found(data, case_id=cid, answers=goal_router._case_answers(case))
    options = converse.option_cards({"options":stored}) + converse.option_cards(found)
    seen = set()
    unique = []
    for option in options:
        if option.get("url") and option["url"] not in seen:
            seen.add(option["url"])
            unique.append(option)
    options = unique
    title = selected.get("title") or "your funding case"
    from app.modules.agent.readiness_bundle import paid
    if not options and paid(data,cid):
        from datetime import datetime, timezone
        return await converse._ask_do_all(orch,user,business_id,selected,data,
            f"Search for funding options for {title}",datetime.now(timezone.utc),only=converse.OPTIONS_ONLY)
    message = (f"Here are the saved funding options for {title}, with their source links. Check each provider's current eligibility and terms before applying."
               if options else f"There are no sourced funding options saved for {title} yet. I can search for options for this case and show the price before starting.")
    return {"kind":"answer", "conversational":True, "message":message, "actions":[{"label":"Search funding options", "kind":"explain", "prompt":f"Search for funding options for {title}"}],
            "cards":[{"type":"options", "case_id":cid, "case_title":title, "title":"Funding options and sources", "options":options, "message":"" if options else "No sourced options have been saved for this case yet."}]}


async def funding_options_card(orch, user, business_id, case_id):
    """Options-only searches complete with their sourced options, never readiness drafts."""
    from app.modules.readiness import rules
    from app.modules.readiness.service import service_for
    from app.modules.agent import converse, goal_router
    subject = await service_for(orch).get_subject(user["id"], business_id, rules.FUNDING, case_id, user.get("email"))
    answers = goal_router._case_answers(subject.get("data") or {})
    data = await orch.rt.business.load(business_id) or {}
    found = converse.options_found(data, case_id=case_id, answers=answers)
    route = str(answers.get("route") or "").lower()
    routes = [route] if route in ("loan", "grant", "equity") else ["loan", "grant", "equity"]
    return {"type": "options", "case_id": case_id, "case_title":subject.get("title") or "my current funding case", "options": converse.option_cards(found), "routes": routes,
            "title": "Funding options for your business", "message": "" if found else "No funding options with a checked source were found for this case. You can ask me to search again."}


async def reviewed_card(orch,user,business_id,topic,case_id,subject):
    """Keep an existing pack current after approved changes, without another charge."""
    from app.modules.agent import readiness_packs
    data = await orch.rt.business.load(business_id) or {}
    from app.modules.agent.readiness_bundle import included
    if readiness_packs.key(topic,case_id) in (data.get("readiness_pack_jobs") or {}) or included(data,case_id,topic):
        try:
            return await readiness_packs.start(orch,user,business_id,topic,case_id)
        except Exception:
            import logging
            logging.getLogger(__name__).warning("Approved values saved; pack refresh needs retry",exc_info=True)
    return await remaining_card(orch,user,business_id,topic,[],[{"case_id":case_id}],subject=subject)


async def decide_item(orch, user, business_id, topic, case_id, code, revision, approve, *, assess=True):
    from app.modules.readiness import rules, engine
    from app.modules.readiness.service import service_for, Invalid, Conflict, _set
    svc = service_for(orch)
    kind = rules.FUNDING if topic == "funding" else rules.LAUNCH
    subject = await svc.get_subject(user["id"], business_id, kind, case_id, user.get("email"))
    if subject.get("revision") != revision:
        raise Conflict("stale_revision", "These values changed. Review the latest values before deciding.", subject)
    action = next((a for a in subject.get("actions") or [] if a.get("code") == code and a.get("status") == "open"), None)
    if not action:
        raise Invalid({"item": "This item is no longer pending. Refresh the list."})
    profile = subject.get("profile_definition") or {}
    attested = {c for section in profile.get("sections") or [] for c in section.get("attest") or []}
    evidence_codes = {c for section in profile.get("sections") or [] for c in section.get("evidence") or []}
    target = {**action, "review": "documents" if topic == "funding" and code in ("C8.A", "G4") else "forecast" if code in ("C3.A", "C3.B", "G3") else "attestation" if code in attested else "evidence" if code in evidence_codes else None}
    workspace = await orch.rt.business.load(business_id) or {}
    pending = svc.drafts_now(subject.get("data") or {}, workspace)
    values = review_values(subject, target, topic, pending, _today(orch, workspace))
    if not values:
        raise Invalid({"item": "There is nothing to review yet. Fill this item first."})
    if target["review"] == "attestation":
        await svc.attest(user["id"], business_id, kind, case_id, code, approve,
                         "Reviewed the available values in Agent chat: " + ("approved." if approve else "rejected."), email=user.get("email"))
    elif target["review"] == "evidence":
        for evidence in subject.get("evidence") or []:
            links = evidence.get("links") or []
            matching = [link for link in links if link.get("check") == code and str(link.get("subject_id")) == str(case_id)]
            if not matching:
                continue
            if approve:
                await svc.review_evidence(user["id"], business_id, evidence["id"], verification="self_attested", rationale="Approved by the user after reviewing the attached evidence in Agent chat.", email=user.get("email"), feature=kind)
            else:
                await svc.update_evidence(user["id"], business_id, evidence["id"], {"links": [link for link in links if link not in matching]}, email=user.get("email"), feature=kind)
    elif target["review"] == "forecast":
        forecast = subject.get("forecast") or {}
        if approve:
            forecast_data = forecast.get("data") or subject.get("forecast_draft") or {}
            await svc.save_forecast(user["id"], business_id, kind, case_id, forecast_data, forecast.get("revision"), user.get("email"), confirm_opening_cash=True)
        else:
            await svc.update_subject(user["id"], business_id, kind, case_id, revision, {"forecast_id": None, "rejected_drafts": sorted(set((subject.get("data") or {}).get("rejected_drafts") or []) | {"forecast"})}, user.get("email"))
    elif target["review"] == "documents":
        for value in values:
            await svc.review_document(user["id"], business_id, case_id, value["path"].split(".", 1)[1], reviewed=approve, email=user.get("email"))
    else:
        data = subject.get("data") or {}
        paths = [value["path"] for value in values if value.get("path")]
        changes = {}
        for path in paths:
            if not approve and path in pending:
                continue  # Rejecting a replacement suggestion keeps the saved answer.
            raw = pending[path].get("value") if isinstance(pending.get(path), dict) else pending[path] if path in pending else engine.get(data, path)
            _set(changes, path, raw if approve else [] if isinstance(raw, list) else None)
        changes["agent_drafts"] = {path: value for path, value in (data.get("agent_drafts") or {}).items() if path not in paths}
        if not approve:
            changes["rejected_drafts"] = sorted(set(data.get("rejected_drafts") or []) | set(paths))
        elif changes.get("milestones"):
            first = next((m.get("id") for m in changes["milestones"] if m.get("id")), None)
            if first and not data.get("purpose_milestone_id"):
                changes["purpose_milestone_id"] = first
            if first and not (data.get("market") or {}).get("acquisition_milestone_id"):
                _set(changes, "market.acquisition_milestone_id", first)
        if approve:
            for section in profile.get("sections") or []:
                if section.get("key") == (action.get("section") or (action.get("tool") or {}).get("section")):
                    for field in section.get("fields") or []:
                        if field.get("type") == "boolean" and re.search(r"(?:\.confirmed|_confirmed)$",field["key"]):
                            _set(changes,field["key"],True)
        await svc.update_subject(user["id"], business_id, kind, case_id, revision, changes, user.get("email"),
                                 provenance={path: "Approved by you in Agent review" for path in paths} if approve else None)
    if not assess:
        return {"message": "Values approved." if approve else "Values rejected."}
    row = await svc.store.get("subjects", case_id)
    checked = await svc.request_assessment(user["id"], business_id, kind, case_id, idempotency_key=f"chat-review:{case_id}:{row['revision']}:{code}:{approve}", email=user.get("email"), with_detail=True)
    card = await reviewed_card(orch,user,business_id,topic,case_id,checked.get("subject"))
    return {"card": card, "message": "Values approved. Any missing details remain on the list." if approve else "Values rejected. You can enter replacements yourself or ask the Agent for help."}


async def adopt_and_approve_all(orch, user, business_id, topic, case_id, revision, paths, codes):
    from app.modules.readiness import rules, engine
    from app.modules.readiness.service import service_for, Conflict, Invalid, _set
    svc = service_for(orch)
    kind = rules.FUNDING if topic == "funding" else rules.LAUNCH
    subject = await svc.get_subject(user["id"], business_id, kind, case_id, user.get("email"))
    if subject.get("revision") != revision:
        raise Conflict("stale_revision", "These values changed. Refresh and review the latest values before approving all.", subject)
    card = await remaining_card(orch, user, business_id, topic, [], [{"case_id": case_id}], subject=subject)
    allowed_codes = {item["code"] for item in card["items"] if item.get("code") and item.get("has_values") and item.get("values")}
    allowed_paths = {draft["path"] for draft in card["drafts"]}
    paths, codes = list(dict.fromkeys(paths)), list(dict.fromkeys(codes))
    if not paths and not codes:
        raise Invalid({"items": "There are no populated suggestions or review items to approve."})
    from app.modules.agent import research
    known_codes = set(rules.checks_of(subject.get("profile_definition") or rules.get_profile(subject["data"]["profile"])))
    known_paths = set(research.CASE_DRAFT_FIELDS.get("need_funding" if topic == "funding" else "launch", {}))
    if set(paths) - (allowed_paths | known_paths) or set(codes) - (allowed_codes | known_codes):
        raise Invalid({"items": "Some requested items don't belong to this review."})
    if card.get("bulk_approved"):
        return {"card":card, "message":"These approval values are already saved. Nothing new needs approving until the information changes."}
    skipped = len(set(paths) - allowed_paths) + len(set(codes) - allowed_codes)
    paths = [path for path in paths if path in allowed_paths]
    codes = [code for code in codes if code in allowed_codes]
    if not paths and not codes:
        return {"card": card, "message": "The list has been refreshed. These items are already resolved or still need information; nothing new was approved."}
    data = subject.get("data") or {}
    held = data.get("agent_drafts") or {}
    # Normal fields are applied once in the same save as their draft adoption.
    normal = [item for item in card["items"] if item.get("code") in codes and not item.get("review")]
    normal_paths = {value["path"] for item in normal for value in item.get("values") or [] if value.get("path")}
    paths = list(dict.fromkeys([*paths,*normal_paths]))
    confirmations = set()
    for item in normal:
        for section in (subject.get("profile_definition") or {}).get("sections") or []:
            if section.get("key") == item.get("section"):
                confirmations.update(field["key"] for field in section.get("fields") or [] if field.get("type") == "boolean" and re.search(r"(?:\.confirmed|_confirmed)$",field["key"]))
    codes = [code for code in codes if code not in {item["code"] for item in normal}]
    approval_errors = {}
    excluded_paths = set()
    while paths:
        changes = {"agent_drafts": {path: value for path, value in held.items() if path not in paths}}
        for path in paths:
            raw = held.get(path)
            _set(changes,path,raw.get("value") if isinstance(raw,dict) else raw if path in held else engine.get(data,path))
        active_confirmations = set(confirmations)
        for item in normal:
            if any(value.get("path") in excluded_paths for value in item.get("values") or []):
                for section in (subject.get("profile_definition") or {}).get("sections") or []:
                    if section.get("key") == item.get("section"):
                        active_confirmations.difference_update(field["key"] for field in section.get("fields") or [])
        for path in active_confirmations:
            _set(changes,path,True)
        if "receipt_date" in paths:
            changes["timing_confirmed"] = True
        first = next((m.get("id") for m in changes.get("milestones") or [] if m.get("id")), None)
        if first and not data.get("purpose_milestone_id"):
            changes["purpose_milestone_id"] = first
        if first and not (data.get("market") or {}).get("acquisition_milestone_id"):
            _set(changes, "market.acquisition_milestone_id", first)
        try:
            await svc.update_subject(user["id"], business_id, kind, case_id, revision, changes, user.get("email"),
                                     provenance={path: "Approved by you in Agent review" for path in paths})
            break
        except Invalid as error:
            # One conflicting proposal must not roll back every independent approval.
            # Validation happens before the service writes anything; retain those drafts
            # exactly as proposed, and retry only the remaining valid fields.
            blocked = {path for path in paths for field in error.errors
                       if path == field or path.startswith(field + ".") or field.startswith(path + ".")}
            if not blocked:
                # A cross-field rule may report the other half of a proposed change.
                groups = {field.split(".")[0] for field in error.errors if "." in field}
                blocked = {path for path in paths if path.split(".")[0] in groups}
            if not blocked:
                raise
            approval_errors.update(error.errors)
            excluded_paths.update(blocked)
            paths = [path for path in paths if path not in blocked]
    # Qualitative confirmations use the same permission-checked review operations
    # as individual approval, and only for populated items explicitly displayed.
    review_order = {None: 0, "forecast": 1, "evidence": 2, "documents": 3, "attestation": 4}
    review_types = {item.get("code"): item.get("review") for item in card["items"]}
    # Adopting the displayed financial values can make their reviewer confirmation
    # available in this same operation. Only include confirmations whose values
    # were in this selected batch; never approve unrelated unseen information.
    latest_card = await remaining_card(orch,user,business_id,topic,[],[{"case_id":case_id}])
    for item in latest_card.get("items") or []:
        value_paths = {value.get("path") for value in item.get("values") or []}
        if item.get("review") == "attestation" and value_paths and None not in value_paths and value_paths <= set(paths):
            codes.append(item["code"])
            review_types[item["code"]] = "attestation"
    forecast_reviewed = False
    for code in sorted(set(codes), key=lambda value: review_order.get(review_types.get(value), 0)):
        if review_types.get(code) == "forecast" and forecast_reviewed:
            continue
        current = await svc.store.get("subjects", case_id)
        try:
            await decide_item(orch, user, business_id, topic, case_id, code, current["revision"], True, assess=False)
            if review_types.get(code) == "forecast":
                forecast_reviewed = True
        except Invalid as error:
            if error.errors.get("item", "").startswith("This item is no longer pending"):
                continue
            approval_errors.update(error.errors)
    current = await svc.store.get("subjects", case_id)
    checked = await svc.request_assessment(user["id"], business_id, kind, case_id,
        idempotency_key=f"chat-approve-all:{case_id}:{revision}:{current['revision']}", email=user.get("email"), with_detail=True)
    card = await reviewed_card(orch,user,business_id,topic,case_id,checked.get("subject"))
    if approval_errors:
        card["approval_errors"] = approval_errors
    token = approval_token(card)
    def remember(data):
        data.setdefault("readiness_bulk_approvals", {})[f"{topic}:{case_id}"] = token
    await orch.rt.business.mutate(business_id, remember)
    card.update(approval_token=token, bulk_approved=True)
    message = "Valid suggestions saved and populated review items approved. " if approval_errors else "Displayed suggestions adopted and populated items approved. "
    message += "Empty items and missing evidence remain pending."
    if approval_errors:
        message += " These values need correction: " + "; ".join(str(value) for value in approval_errors.values())
    return {"card": card, "message": message + (" Items that changed were refreshed and left for your review." if skipped else "")}
