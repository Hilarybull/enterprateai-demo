from copy import deepcopy
from datetime import date

from app.modules.readiness import engine, rules


def snapshot():
    return {"subject":{"id":"case", "market":{"target_segment":"Local shops"}},
            "evidence":[{"id":"sale", "version":1, "claim":"A paid order", "effective_date":"2026-11-20", "links":[{"subject_id":"case","check":"C4.A"}]}]}


def test_bulk_receipt_tracks_approval_values_not_render_or_assessment_metadata():
    from app.modules.agent.readiness_chat import approval_token
    card={'revision':1,'score':50,'drafts':[{'path':'purpose','value':'Equipment','source':'Agent'}],
          'items':[{'code':'C8.A','has_values':True,'title':'Review documents','values':[{'label':'Document','value':'Attached'}]}]}
    saved=approval_token(card)
    changed=deepcopy(card)
    changed.update(revision=20,score=60,pack={'status':'preparing'})
    changed['items'][0]['title']='Review the updated document list'
    assert approval_token(changed)==saved
    changed['drafts'][0]['value']='Stock'
    assert approval_token(changed)!=saved


def test_approval_survives_unrelated_case_and_evidence_metadata_changes():
    snap = snapshot()
    stamp = engine.fingerprint(engine.attestation_inputs(rules.FUNDING,"C4.B",snap,semantic=True))
    snap["subject"]["attestations"] = {"C4.B":{"fingerprint":stamp,"fingerprint_version":2,"passed":True,"at":"2026-11-29"}}
    snap["subject"]["risks"] = [{"risk":"Funding timing", "action":"Review cash cover"}]
    snap["evidence"][0].update(version=8, reviewed_at="2026-11-29", verification="reviewed")
    assert engine.attested(rules.FUNDING,"C4.B",snap,date(2026,11,29),90)["state"] == "passed"
    for location, key, value in [("evidence","claim","A different claim"),("evidence","effective_date","2026-11-21"),("market","target_segment","National retailers")]:
        changed = deepcopy(snap)
        target = changed["evidence"][0] if location == "evidence" else changed["subject"]["market"]
        target[key] = value
        assert engine.attested(rules.FUNDING,"C4.B",changed,date(2026,11,29),90)["state"] == "unknown"


def test_legacy_approval_is_recovered_only_from_its_unchanged_recorded_evidence():
    before = snapshot()
    before["subject"]["attestations"] = {"C4.B":{"fingerprint":engine.fingerprint(engine.attestation_inputs(rules.FUNDING,"C4.B",before)),"passed":True,"at":"2026-11-29","actor_id":"owner","rationale":"Reviewed the sale"}}
    current = deepcopy(before)
    current["evidence"][0]["version"] = 9
    engine.recover_legacy_approvals(rules.FUNDING,current,[before])
    assert engine.attested(rules.FUNDING,"C4.B",current,date(2026,11,29),90)["state"] == "passed"
    changed = deepcopy(before)
    changed["evidence"][0].update(version=9, claim="A changed sale")
    engine.recover_legacy_approvals(rules.FUNDING,changed,[before])
    assert engine.attested(rules.FUNDING,"C4.B",changed,date(2026,11,29),90)["state"] == "unknown"
