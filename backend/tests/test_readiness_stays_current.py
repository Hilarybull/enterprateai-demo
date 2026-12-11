"""The owner's team, 11 Dec: "the scoring was not updating for the new readiness if there's an existing score", "the updating,
replacing of funding readiness", and "the adopt and approve all was still returning fields". The score and the list are always
those of the case as it is now; Approve all never hands back what is already approved; a reviewer never confirms break-even on
figures that are not all entered."""
import asyncio

from test_goal_onboarding import world, _funding, OWNER  # noqa: F401
from app.modules.agent import goal_router
from app.modules.agent.readiness_chat import remaining_card, adopt_and_approve_all
from app.modules.readiness import rules
from app.modules.readiness.service import service_for

USER = {"id": OWNER, "email": None}
go = asyncio.run


def _case(world):
    env, _store, client, who = world
    who["user"] = OWNER
    _sid, made = _funding(client, amount=400, use="opening stock")
    orch = goal_router.get_orchestrator()
    return env, client, orch, service_for(orch), made["handoff"]["subject_id"]


def _card(orch, cid):
    return go(remaining_card(orch, USER, "A", "funding", [], [{"case_id": cid}]))


def _approve_all(orch, card, cid):
    return go(adopt_and_approve_all(orch, USER, "A", "funding", cid, card["revision"], [d["path"] for d in card["drafts"]],
                                    [i["code"] for i in card["items"] if i.get("has_values") and i.get("values")]))


def test_a_new_need_is_scored_at_once_not_shown_with_the_old_score(world):  # noqa: F811
    env, client, orch, svc, cid = _case(world)
    row = go(svc.store.get("subjects", cid))
    go(svc.update_subject(OWNER, "A", rules.FUNDING, cid, row["revision"], {"use_of_funds": [
        {"purpose": "Stock", "amount": "400", "category": "Operations", "period": "2026-11"}]}, None))
    go(svc.request_assessment(OWNER, "A", rules.FUNDING, cid, idempotency_key="before", email=None))
    old = go(svc.get_subject(OWNER, "A", rules.FUNDING, cid, None))["summary"]
    out = client.post(f"/businesses/A/funding-cases/{cid}/new-need", json={"title": "A new site", "purpose": "a new site", "target_amount": 2000}).json()
    assert out["summary"]["freshness"] == "current" and out["summary"]["assessment_id"] != old["assessment_id"]
    card = _card(orch, cid)
    assert any(item["code"] in ("C2.A", "G2") for item in card["items"])      # the new amount has no allocations yet: on the list
    assert card["score"] == out["summary"]["score"]


def test_every_surface_shows_the_score_of_the_case_as_it_is_now(world):  # noqa: F811
    env, client, orch, svc, cid = _case(world)
    before = go(svc.get_subject(OWNER, "A", rules.FUNDING, cid, None))["summary"]
    go(svc.replace_need(OWNER, "A", cid, {"target_amount": 2000, "purpose": "a new site"}, None))      # as the funding chat does
    from app.modules.agent import assessment_summary
    now = go(assessment_summary.current(orch, OWNER, "A", "funding"))
    stored = go(svc.get_subject(OWNER, "A", rules.FUNDING, cid, None))["summary"]
    assert stored["freshness"] == "current" and stored["assessment_id"] != before["assessment_id"]
    assert now["score"] == stored["score"]
    # Read again with nothing changed: no further check is made
    count = len(go(svc.store.list("assessments", "A", subject_id=cid, limit=50)))
    go(assessment_summary.current(orch, OWNER, "A", "funding"))
    _card(orch, cid)
    assert len(go(svc.store.list("assessments", "A", subject_id=cid, limit=50))) == count


def test_a_newer_checklist_version_is_used_without_waiting_for_a_manual_check(world):  # noqa: F811
    env, client, orch, svc, cid = _case(world)
    older = "funding.equity.uk_service_software@0.2"
    # A result made under the earlier version, as existing owners have
    run = go(svc.request_assessment(OWNER, "A", rules.FUNDING, cid, idempotency_key="old-list", email=None))
    saved = go(svc.store.get("assessments", run["id"]))
    go(svc.store.update("assessments", run["id"], {"data": {**saved["data"], "profile": older}}, bump=False))
    row = go(svc.store.get("subjects", cid))
    go(svc.store.update("subjects", cid, {"data": {**row["data"], "profile": older}}, bump=False))
    assert go(svc.get_subject(OWNER, "A", rules.FUNDING, cid, None))["summary"]["freshness"] == "stale"
    card = _card(orch, cid)
    subject = go(svc.get_subject(OWNER, "A", rules.FUNDING, cid, None))
    assert subject["summary"]["profile_version"] == rules.CURRENT[rules.FUNDING] and subject["summary"]["freshness"] == "current"
    assert card["score"] == subject["summary"]["score"]


def test_approve_all_never_hands_back_a_forecast_already_confirmed(world):  # noqa: F811
    env, client, orch, svc, cid = _case(world)
    months = [{"month": f"2026-{m:02d}" if m >= 10 else f"2027-{m:02d}", "receipts": "500", "payments": "300"} for m in (10, 11, 12, 1, 2, 3, 4, 5, 6, 7, 8, 9)]
    go(svc.save_forecast(OWNER, "A", rules.FUNDING, cid, {"currency": "GBP", "opening_cash": "1000", "opening_cash_as_of": "2026-09-20", "months": months}, None, None, agent=True))
    go(svc.request_assessment(OWNER, "A", rules.FUNDING, cid, idempotency_key="k1", email=None))
    card = _card(orch, cid)
    assert {"C3.A", "C3.B"} <= {i["code"] for i in card["items"] if i["has_values"]}      # a proposed forecast: offered for approval
    out = _approve_all(orch, card, cid)
    after = _card(orch, cid)
    forecast_items = [i for i in after["items"] if i["review"] == "forecast"]
    assert forecast_items and not any(i["has_values"] for i in forecast_items)      # the assumptions are what is left, not the months again
    assert all(i["detail"] for i in forecast_items)
    assert not any(i["has_values"] for i in out["card"]["items"])


def test_break_even_is_never_confirmed_on_figures_not_all_entered(world):  # noqa: F811
    env, client, orch, svc, cid = _case(world)
    row = go(svc.store.get("subjects", cid))
    go(svc.update_subject(OWNER, "A", rules.FUNDING, cid, row["revision"], {"economics": {"price": "12", "direct_cost": "4"}}, None))
    go(svc.request_assessment(OWNER, "A", rules.FUNDING, cid, idempotency_key="k1", email=None))
    card = _card(orch, cid)
    c5b = next(i for i in card["items"] if i["code"] == "C5.B")
    assert not c5b["has_values"] and "fixed costs" in c5b["detail"].lower()
    _approve_all(orch, card, cid)
    after = _card(orch, cid)
    assert any(i["code"] == "C5.B" for i in after["items"])      # still open: nobody confirmed it
    row = go(svc.store.get("subjects", cid))
    go(svc.update_subject(OWNER, "A", rules.FUNDING, cid, row["revision"], {"economics": {**row["data"]["economics"], "fixed_costs_monthly": "200"}}, None))
    card = _card(orch, cid)
    assert next(i for i in card["items"] if i["code"] == "C5.B")["has_values"]      # all three entered: a reviewer can confirm
