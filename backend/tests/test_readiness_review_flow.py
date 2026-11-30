import pytest
from test_goal_onboarding import world, _funding, OWNER, run
from test_round14_converse_funding import no_background_connections
from app.modules.agent.readiness_chat import remaining_card, review_values, decide_item
from app.modules.readiness.service import service_for, Conflict, Invalid
from app.modules.readiness import rules

@pytest.mark.parametrize("review",["documents","attestation"])
def test_review_type_without_content_is_empty(review):
    subject={"id":"case","data":{},"profile_definition":{"sections":[{"key":"documents","fields":[]}],"required_documents":[{"key":"plan","label":"Plan"}]},"evidence":[]}
    assert review_values(subject,{"section":"documents","code":"C8.A","review":review},"funding",{})==[]

@pytest.mark.parametrize("topic",["funding","launch"])
def test_zero_and_false_are_real_values(topic):
    subject={"data":{"count":0},"profile_definition":{"sections":[{"key":"team","fields":[{"key":"count","label":"Count"}]}]}}
    assert review_values(subject,{"section":"team"},topic,{})[0]["value"]=="0"

@pytest.mark.parametrize("topic,section,code,review", [("funding","traction","C4.A","evidence"),("funding","traction","C4.B","attestation"),("launch","customers","C1.A","evidence"),("launch","customers","C1.B","attestation")])
def test_section_answers_and_drafts_are_not_attached_evidence(topic,section,code,review):
    evidence_code = "C4.A" if topic == "funding" else "C1.A"
    subject={"id":"case","data":{"summary":"No traction yet"},"profile_definition":{"sections":[{"key":section,"fields":[{"key":"summary","label":"Summary"}],"evidence":[evidence_code]}]},"evidence":[]}
    item={"section":section,"code":code,"review":review}
    assert review_values(subject,item,topic,{"summary":{"value":"Research narrative"}})==[]
    subject["evidence"]=[{"id":"e1","title":"Customer interviews","claim":"Five interviews","links":[{"subject_id":"other","check":evidence_code}]}]
    assert review_values(subject,item,topic,{})==[]
    subject["evidence"][0]["links"][0]["subject_id"]="case"
    assert review_values(subject,item,topic,{})[0]["value"]=="Five interviews"

def setup(world):
    env,store,client,who=world;who["user"]=OWNER
    _,made=_funding(client);cid=made["handoff"]["subject_id"]
    # The Agent may have entered a proposal without the owner's final amount/date confirmation.
    svc=service_for(env.orch);row=run(svc.store.get("subjects",cid))
    run(svc.store.update("subjects",cid,{"data":{**row["data"],"timing_confirmed":False}},expect_revision=row["revision"]))
    run(svc.request_assessment(OWNER,"A",rules.FUNDING,cid,idempotency_key="review-fixture",email=OWNER))
    card=run(remaining_card(env.orch,{"id":OWNER},"A","funding",[],[{"case_id":cid}]))
    return env,cid,card

def test_approval_confirms_entered_amount_and_date_without_completing_missing_items(world):
    env,cid,card=setup(world)
    target=next(item for item in card["items"] if item["code"] in ("C1.A","G1"))
    assert target["has_values"] and target["values"]
    out=run(decide_item(env.orch,{"id":OWNER},"A","funding",cid,target["code"],card["revision"],True))
    subject=run(service_for(env.orch).get_subject(OWNER,"A",rules.FUNDING,cid))
    assert subject["data"]["timing_confirmed"] is True
    assert not any(item["code"] in ("C1.A","G1") for item in out["card"]["items"])
    assert out["card"]["items"] and not env.meter.charges

def test_reject_removes_only_the_reviewed_values_and_preserves_currency_and_purpose(world):
    env,cid,card=setup(world)
    target=next(item for item in card["items"] if item["code"] in ("C1.A","G1"))
    out=run(decide_item(env.orch,{"id":OWNER},"A","funding",cid,target["code"],card["revision"],False))
    row=run(service_for(env.orch).store.get("subjects",cid))
    assert row["data"].get("target_amount") in (None,"")
    assert row["data"]["currency"]=="GBP" and row["data"]["purpose"]=="hiring"
    assert next(item for item in out["card"]["items"] if item["code"] in ("C1.A","G1"))["has_values"] is False

def test_stale_and_empty_reviews_are_refused(world):
    env,cid,card=setup(world)
    with pytest.raises(Conflict):
        run(decide_item(env.orch,{"id":OWNER},"A","funding",cid,"C1.A",card["revision"]-1,True))
    empty=next(item for item in card["items"] if not item["has_values"])
    with pytest.raises(Invalid):
        run(decide_item(env.orch,{"id":OWNER},"A","funding",cid,empty["code"],card["revision"],True))
    assert not env.meter.charges


def test_bulk_approval_keeps_one_conflicting_capacity_draft_without_losing_valid_launch_answers():
    from test_agent import Env
    from test_readiness import launch, assess, L
    from app.modules.agent.readiness_chat import adopt_and_approve_all
    env=Env(); svc,cid=launch(env,attest=False,delivery={"capacity_available":"10","capacity_committed":"0","capacity_unit":"hours"})
    before=run(svc.get_subject(OWNER,"A",L,cid))
    proposals={path:{"value":value,"source":"Edited by you; awaiting approval"} for path,value in {
        "delivery.capacity_committed":"20", "offer.price":"8", "economics.price_per_unit":"8",
        "economics.variable_cost_per_unit":"2", "economics.fixed_costs_monthly":"100",
        "market.message":"Shoe polishing while you wait"}.items()}
    run(svc.update_subject(OWNER,"A",L,cid,before["revision"],{"agent_drafts":proposals}))
    assess(svc,cid,L)
    card=run(remaining_card(env.orch,{"id":OWNER},"A","launch",[],[{"case_id":cid}]))
    result=run(adopt_and_approve_all(env.orch,{"id":OWNER},"A","launch",cid,card["revision"],
        [draft["path"] for draft in card["drafts"]], [item["code"] for item in card["items"] if item.get("has_values") and item.get("values")]))
    saved=run(svc.get_subject(OWNER,"A",L,cid))
    assert str(saved["data"]["offer"]["price"]) == "8"
    assert saved["data"]["market"]["message"] == "Shoe polishing while you wait"
    assert list(saved["data"]["agent_drafts"]) == ["delivery.capacity_committed"]
    assert "delivery.capacity_committed" in result["card"]["approval_errors"]
    assert "This item is no longer pending" not in result["message"]
    reopened=run(remaining_card(env.orch,{"id":OWNER},"A","launch",[],[{"case_id":cid}]))
    assert [draft["path"] for draft in reopened["drafts"]] == ["delivery.capacity_committed"]
    assert "delivery.capacity_committed" in reopened["draft_errors"]
    assert not env.meter.charges


def test_bulk_funding_approval_isolates_an_invalid_amount_and_saves_independent_answers():
    from test_agent import Env
    from test_readiness import funding_case, assess, F
    from app.modules.agent.readiness_chat import adopt_and_approve_all
    env=Env();svc,cid=funding_case(env)
    before=run(svc.get_subject(OWNER,"A",F,cid))
    drafts={"target_amount":{"value":"-1","source":"Edited by you; awaiting approval"},
            "market.target_segment":{"value":"Local retailers","source":"Edited by you; awaiting approval"}}
    run(svc.update_subject(OWNER,"A",F,cid,before["revision"],{"agent_drafts":drafts}))
    assess(svc,cid,F)
    card=run(remaining_card(env.orch,{"id":OWNER},"A","funding",[],[{"case_id":cid}]))
    result=run(adopt_and_approve_all(env.orch,{"id":OWNER},"A","funding",cid,card["revision"],list(drafts),[]))
    saved=run(svc.get_subject(OWNER,"A",F,cid))["data"]
    assert saved["market"]["target_segment"] == "Local retailers"
    assert list(saved["agent_drafts"]) == ["target_amount"]
    assert "target_amount" in result["card"]["approval_errors"]
    assert not env.meter.charges


def test_empty_forecast_scaffold_is_not_content_to_review():
    subject={"data":{"currency":"GBP"},"forecast_draft":{"months":[{"month":"2026-12","receipts":None,"payments":None}]}}
    assert review_values(subject,{"review":"forecast"},"funding",{})==[]
    subject["forecast_draft"]["months"][0]["receipts"]=0
    assert "GBP 0" in review_values(subject,{"review":"forecast"},"funding",{})[0]["value"]

def test_economics_review_requires_saved_inputs_not_unapproved_benchmarks():
    subject={"data":{},"profile_definition":{"sections":[{"key":"finances","fields":[{"key":"use_of_funds"}]}]}}
    assert review_values(subject,{"section":"finances","code":"C5.B","review":"attestation"},"funding",{"economics.price":{"value":50}})==[]
    subject["data"]={"economics":{"price":0,"direct_cost":0,"fixed_costs_monthly":0}}
    assert len(review_values(subject,{"section":"finances","code":"C5.B","review":"attestation"},"funding",{}))==3

def test_launch_approval_keeps_missing_details_pending(world):
    from test_goal_onboarding import _launch
    env,store,client,who=world;who["user"]=OWNER
    _,made=_launch(client);cid=made["handoff"]["subject_id"]
    card=run(remaining_card(env.orch,{"id":OWNER},"A","launch",[],[{"case_id":cid}]))
    target=next(item for item in card["items"] if item["has_values"] and not item.get("review"))
    out=run(decide_item(env.orch,{"id":OWNER},"A","launch",cid,target["code"],card["revision"],True))
    assert out["card"]["topic"]=="launch" and out["card"]["items"]
    assert not env.meter.charges

def test_adopted_partial_suggestion_is_replaced_by_only_its_remaining_requirement(world):
    env,cid,card=setup(world)
    svc=service_for(env.orch)
    subject=run(svc.store.get("subjects",cid))
    run(svc.update_subject(OWNER,"A",rules.FUNDING,cid,subject["revision"],{"agent_drafts":{
        "market.acquisition_approach":{"value":"Interview customers","source":"Edited by you; awaiting approval"},
        "market.acquisition_owner":{"value":"Founder","source":"Edited by you; awaiting approval"},
        "market.acquisition_cost":{"value":"GBP 10 per month","source":"Edited by you; awaiting approval"}}}))
    card=run(remaining_card(env.orch,{"id":OWNER},"A","funding",[],[{"case_id":cid}]))
    original=next(item for item in card["items"] if item["code"]=="C6.B")
    out=run(decide_item(env.orch,{"id":OWNER},"A","funding",cid,"C6.B",card["revision"],True))
    remaining=next(item for item in out["card"]["items"] if item["code"]=="C6.B")
    assert remaining["title"]!=original["title"]
    assert not remaining["has_values"] and not remaining["values"]
    row=run(svc.store.get("subjects",cid))
    assert row["data"]["market"]["acquisition_approach"]=="Interview customers"
    assert "market.acquisition_approach" not in row["data"]["agent_drafts"]

def test_adopting_suggested_risks_saves_them_and_removes_the_pending_card(world):
    env,cid,card=setup(world);svc=service_for(env.orch)
    subject=run(svc.store.get("subjects",cid))
    risks=[{"id":"risk-1","risk":"Demand is unproven","action":"Interview five customers"}]
    run(svc.update_subject(OWNER,"A",rules.FUNDING,cid,subject["revision"],{"agent_drafts":{"risks":{"value":risks,"source":"Edited by you; awaiting approval"}}}))
    card=run(remaining_card(env.orch,{"id":OWNER},"A","funding",[],[{"case_id":cid}]))
    assert next(item for item in card["items"] if item["code"]=="C8.B")["has_values"]
    out=run(decide_item(env.orch,{"id":OWNER},"A","funding",cid,"C8.B",card["revision"],True))
    assert not any(item["code"]=="C8.B" for item in out["card"]["items"])
    assert not any(draft["path"]=="risks" for draft in out["card"]["drafts"])
    assert run(svc.store.get("subjects",cid))["data"]["risks"]==risks
    assert not env.meter.charges

def test_rejecting_replacement_suggestion_preserves_the_saved_answer(world):
    env,cid,card=setup(world);svc=service_for(env.orch)
    row=run(svc.store.get("subjects",cid))
    original=row["data"]["purpose"]
    run(svc.update_subject(OWNER,"A",rules.FUNDING,cid,row["revision"],{"agent_drafts":{"purpose":{"value":"Buy equipment","source":"Edited by you; awaiting approval"}}}))
    card=run(remaining_card(env.orch,{"id":OWNER},"A","funding",[],[{"case_id":cid}]))
    run(decide_item(env.orch,{"id":OWNER},"A","funding",cid,"C1.B",card["revision"],False))
    row=run(svc.store.get("subjects",cid))
    assert row["data"]["purpose"]==original
    assert "purpose" not in row["data"]["agent_drafts"]


def test_bulk_adoption_also_records_explicit_reviews_and_leaves_empty_checks_pending():
    from app.modules.agent.readiness_chat import adopt_and_approve_all
    from test_readiness import funding_case, assess, check, F
    from test_agent import Env
    env = Env()
    svc,cid = funding_case(env,attest=False,documents=False)
    subject=run(svc.get_subject(OWNER,"A",F,cid))
    run(svc.update_subject(OWNER,"A",F,cid,subject["revision"],{"agent_drafts":{"market.target_segment":{"value":"UK practices"}}}))
    assess(svc,cid)
    card=run(remaining_card(env.orch,{"id":OWNER},"A","funding",[],[{"case_id":cid}]))
    result=run(adopt_and_approve_all(env.orch,{"id":OWNER},"A","funding",cid,card["revision"],["market.target_segment"],["C4.B","C5.B"]))
    current=run(svc.get_subject(OWNER,"A",F,cid))
    assert current["data"]["market"]["target_segment"] == "UK practices"
    assert "accepted by you" in current["data"]["provenance"]["market.target_segment"]["source"].lower()
    assert not current["data"].get("agent_drafts")
    assert check(current["assessment"]["result"],"C4.B")["state"] == "passed"
    assert check(current["assessment"]["result"],"C5.B")["state"] == "passed"
    assert any(item["review"] == "documents" for item in result["card"]["items"])


def test_bulk_approval_skips_empty_evidence_without_writing():
    from app.modules.agent.readiness_chat import adopt_and_approve_all
    from app.modules.readiness.service import Invalid
    from test_readiness import funding_case, assess, F
    from test_agent import Env
    env=Env()
    svc,cid=funding_case(env,demand=False,attest=False,documents=False)
    assess(svc,cid)
    before=run(svc.get_subject(OWNER,"A",F,cid))
    result = run(adopt_and_approve_all(env.orch,{"id":OWNER},"A","funding",cid,before["revision"],[],["C4.B"]))
    assert "nothing new was approved" in result["message"]
    assert run(svc.get_subject(OWNER,"A",F,cid))["revision"] == before["revision"]


@pytest.mark.parametrize("bulk",[False,True])
def test_approving_an_old_opening_cash_records_review_without_rewriting_its_source_date(bulk):
    from app.modules.agent.readiness_chat import adopt_and_approve_all
    from test_readiness import funding_case, assess, day, check, F
    from test_agent import Env
    env=Env()
    original_date=day(env,-45)
    svc,cid=funding_case(env,forecast={"opening_cash_as_of":original_date})
    assess(svc,cid)
    card=run(remaining_card(env.orch,{"id":OWNER},"A","funding",[],[{"case_id":cid}]))
    target=next(item for item in card["items"] if item["code"] == "C3.A")
    assert target["forecast_table"]["opening_cash_as_of"] == original_date
    assert len(target["forecast_table"]["months"]) == 12
    if bulk:
        result=run(adopt_and_approve_all(env.orch,{"id":OWNER},"A","funding",cid,card["revision"],[],["C3.A"]))
    else:
        result=run(decide_item(env.orch,{"id":OWNER},"A","funding",cid,"C3.A",card["revision"],True))
    current=run(svc.get_subject(OWNER,"A",F,cid))
    assert current["forecast"]["data"]["opening_cash_as_of"] == original_date
    assert current["forecast"]["data"]["opening_cash_review"]["reviewed_at"] == day(env)
    assert check(current["assessment"]["result"],"C3.A")["state"] == "passed"
    assert not any(item["code"] in ("C3.A","G3") for item in result["card"]["items"])


def test_opening_cash_review_survives_resaving_unchanged_forecast_but_not_a_changed_amount():
    from app.modules.agent.readiness_chat import decide_item
    from test_readiness import funding_case, assess, day, F
    from test_agent import Env
    env=Env()
    svc,cid=funding_case(env,forecast={"opening_cash_as_of":day(env,-45)})
    assess(svc,cid)
    card=run(remaining_card(env.orch,{"id":OWNER},"A","funding",[],[{"case_id":cid}]))
    run(decide_item(env.orch,{"id":OWNER},"A","funding",cid,"C3.A",card["revision"],True))
    current=run(svc.get_subject(OWNER,"A",F,cid))
    forecast=current["forecast"]
    review=forecast["data"]["opening_cash_review"]
    saved=run(svc.save_forecast(OWNER,"A",F,cid,forecast["data"],forecast["revision"]))
    assert saved["forecast"]["data"]["opening_cash_review"] == review
    edited={**saved["forecast"]["data"],"opening_cash":str(float(saved["forecast"]["data"]["opening_cash"])+1)}
    changed=run(svc.save_forecast(OWNER,"A",F,cid,edited,saved["forecast"]["revision"]))
    assert "opening_cash_review" not in changed["forecast"]["data"]


def test_bulk_approval_applies_valid_draft_while_skipping_empty_review():
    from app.modules.agent.readiness_chat import adopt_and_approve_all
    from test_readiness import funding_case, assess, F
    from test_agent import Env
    env=Env()
    svc,cid=funding_case(env,demand=False,attest=False,documents=False)
    before=run(svc.get_subject(OWNER,"A",F,cid))
    run(svc.update_subject(OWNER,"A",F,cid,before["revision"],{"agent_drafts":{"market.target_segment":{"value":"Local practices"}}}))
    assess(svc,cid)
    card=run(remaining_card(env.orch,{"id":OWNER},"A","funding",[],[{"case_id":cid}]))
    result=run(adopt_and_approve_all(env.orch,{"id":OWNER},"A","funding",cid,card["revision"],["market.target_segment"],["C4.B"]))
    subject=run(svc.get_subject(OWNER,"A",F,cid))
    assert subject["data"]["market"]["target_segment"] == "Local practices"
    assert not (subject["data"].get("attestations") or {}).get("C4.B")
    assert "left for your review" in result["message"]


def test_bulk_approval_rejects_unknown_fields_and_checks_before_writes():
    from app.modules.agent.readiness_chat import adopt_and_approve_all
    from app.modules.readiness.service import Invalid
    from test_readiness import funding_case, F
    from test_agent import Env
    env=Env()
    svc,cid=funding_case(env)
    before=run(svc.get_subject(OWNER,"A",F,cid))
    with pytest.raises(Invalid):
        run(adopt_and_approve_all(env.orch,{"id":OWNER},"A","funding",cid,before["revision"],["currency"],["FAKE"]))
    assert run(svc.get_subject(OWNER,"A",F,cid))["revision"] == before["revision"]


@pytest.mark.parametrize("topic",["funding","launch"])
def test_bulk_approval_applies_normal_items_once_and_they_do_not_reappear(topic):
    from app.modules.agent.readiness_chat import adopt_and_approve_all
    from test_readiness import funding_case, launch, assess, F, L
    from test_agent import Env
    env=Env()
    kind=F if topic=="funding" else L
    svc,cid = funding_case(env) if topic=="funding" else launch(env,offer={"launch_scope":"","price":None,"delivery_terms":"","customer_promise":"","confirmed":False})
    before=run(svc.get_subject(OWNER,"A",kind,cid))
    proposed={"market.target_segment":{"value":"Local practices","source":"Edited by you; awaiting approval"}} if topic=="funding" else {
        path:{"value":value,"source":"Edited by you; awaiting approval"} for path,value in {
            "offer.launch_scope":"Shoe polishing while the customer waits", "offer.price":"8", "offer.delivery_terms":"Ready in 15 minutes", "offer.customer_promise":"Clean and polished shoes"}.items()}
    run(svc.update_subject(OWNER,"A",kind,cid,before["revision"],{"agent_drafts":proposed}))
    assess(svc,cid,kind)
    card=run(remaining_card(env.orch,{"id":OWNER},"A",topic,[],[{"case_id":cid}]))
    codes=[item["code"] for item in card["items"] if item.get("has_values") and item.get("code")]
    paths=[draft["path"] for draft in card["drafts"]]
    result=run(adopt_and_approve_all(env.orch,{"id":OWNER},"A",topic,cid,card["revision"],paths,codes))
    current=run(svc.get_subject(OWNER,"A",kind,cid))
    current=run(svc.get_subject(OWNER,"A",kind,cid))
    assert not set(proposed) & set(current["data"].get("agent_drafts") or {})
    refreshed=run(remaining_card(env.orch,{"id":OWNER},"A",topic,[],[{"case_id":cid}]))
    assert not any(value.get("path") in proposed for item in refreshed["items"] for value in item.get("values") or [])
    assert refreshed["bulk_approved"] is True
    assert refreshed["approval_token"] == result["card"]["approval_token"]
    from app.modules.agent.router import _card_kept
    assert _card_kept(refreshed)["bulk_approved"] is True
    if topic=="launch":
        assert current["data"]["offer"]["confirmed"] is True
        assert str(current["data"]["offer"]["price"]) == "8"
    assert not env.meter.charges
