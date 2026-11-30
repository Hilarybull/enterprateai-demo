"""Generate, edit, review and download the complete PRD packs without live accounts or charges."""
import io
import os
from pathlib import Path

from pypdf import PdfReader

from app.modules.readiness import materials
from test_agent import OWNER, Env, run
from test_readiness import F, L, assess, funding_case, launch, http


FUNDING_KINDS = {"readiness_report", "executive_summary", "pitch_outline", "use_of_funds_schedule", "monthly_forecast", "team_summary"}


def export_and_check(client, base, doc, output):
    pdf = client.get(f"{base}/materials/{doc['id']}/download")
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    reader = PdfReader(io.BytesIO(pdf.content))
    extracted = "\n".join(page.extract_text() for page in reader.pages)
    assert doc["title"] in extracted
    assert "Prepared from the check of" in extracted
    text = client.get(f"{base}/materials/{doc['id']}/download?format=txt")
    # The API's editable plain-text format must really return text, not a second PDF.
    assert text.status_code == 200 and "text/plain" in text.headers["content-type"]
    assert doc["title"] in text.text
    output.mkdir(parents=True, exist_ok=True)
    (output / f"{doc['kind']}.pdf").write_bytes(pdf.content)
    (output / f"{doc['kind']}.txt").write_text(text.text, encoding="utf-8")
    return " ".join(extracted.split())


def test_agent_funding_pack_generates_every_required_document_once():
    env = Env(plan="decision_engine")
    svc, cid = funding_case(env, documents=False)
    assess(svc, cid)
    result = env.submit(capability="funding_pack_draft", channel="ui_action")["run"]
    assert result["status"] == "succeeded", result
    docs = run(svc.list_materials(OWNER, "A", F, cid))["items"]
    assert {doc["kind"] for doc in docs} == FUNDING_KINDS
    assert len(docs) == 6
    assert all(doc["status"] == "draft" for doc in docs)
    assert len({doc["assessment_id"] for doc in docs}) == 1


def test_full_funding_and_launch_pack_api_downloads_and_review(http, tmp_path):
    env, client, _who = http
    env.meter.plans[OWNER] = "decision_engine"
    svc, cid = funding_case(env, documents=False)
    _, lid = launch(env)
    root = Path(os.environ.get("READINESS_PACK_QA_DIR") or tmp_path)
    for topic, kind, subject_id, expected in [("funding-cases", F, cid, FUNDING_KINDS), ("launch-initiatives", L, lid, {"readiness_report", "launch_checklist"})]:
        assessment = assess(svc, subject_id, kind)
        base = f"/businesses/A/{topic}/{subject_id}"
        listing = client.get(f"{base}/materials")
        assert listing.status_code == 200
        assert {entry["kind"] for entry in listing.json()["kinds"]} == expected
        texts = {}
        for doc_kind in sorted(expected):
            body = {"kind": doc_kind, "assessment_id": assessment["id"], "idempotency_key": f"pack-qa:{doc_kind}"}
            made = client.post(f"{base}/materials", json=body)
            assert made.status_code == 201, made.text
            doc = made.json()
            assert client.post(f"{base}/materials", json=body).json()["id"] == doc["id"]
            texts[doc_kind] = export_and_check(client, base, doc, root / topic)
            edit = client.patch(f"{base}/materials/{doc['id']}", json={"revision": doc["revision"], "body": doc["body"] + "\nReviewed working draft."})
            assert edit.status_code == 200, edit.text
            reviewed = client.patch(f"{base}/materials/{doc['id']}", json={"revision": edit.json()["revision"], "reviewed": True})
            assert reviewed.status_code == 200 and reviewed.json()["status"] == "reviewed"
            updated = client.get(f"{base}/materials/{doc['id']}/download?format=txt")
            assert "Reviewed working draft." in updated.text
        assert len(client.get(f"{base}/materials").json()["items"]) == len(expected)
        report = texts["readiness_report"]
        for heading in ["Result", "Checklist results", "Next actions", "Evidence and sources", "References", "Method and limitations", "Monthly cash forecast"]:
            assert heading in report
        if kind == F:
            # One column heading with month rows, rather than repeated bullet labels.
            assert "Opening cash" in texts["monthly_forecast"]
            assert "Jan 2027" in texts["monthly_forecast"]
            for text in ["Trading receipts", "Financing receipts", "Payments", "Closing cash", "Forecast assumptions and sources"]:
                assert text in texts["monthly_forecast"]
            assert "People" in texts["use_of_funds_schedule"] and "Reserve" in texts["use_of_funds_schedule"]
            assert "Ada" in texts["team_summary"] and "Ben" in texts["team_summary"]
            assert "ownership information has not been supplied" in texts["team_summary"]
        else:
            for text in ["Capacity and dependencies", "Ran one client end to end", "Partner referrals", "Ada handles delivery failures", "Success measures", "Review date"]:
                assert text in texts["launch_checklist"], text


def test_incomplete_pack_names_missing_information_without_inventing_it():
    env = Env()
    svc, cid = funding_case(env, documents=False, demand=False, forecast=False, team={})
    assess(svc, cid)
    for kind in FUNDING_KINDS:
        doc = run(svc.generate_material(OWNER, "A", F, cid, kind))
        assert doc["status"] == "draft"
        assert doc["assessment_id"]
        assert run(svc.download_material(OWNER, "A", F, cid, doc["id"], "pdf"))["content"].startswith(b"%PDF")
    docs = {doc["kind"]: run(svc.get_material(OWNER, "A", F, cid, doc["id"])) for doc in run(svc.list_materials(OWNER, "A", F, cid))["items"]}
    assert "Gap: no monthly cash forecast" in docs["monthly_forecast"]["body"]
    assert "Gap: no team responsibilities" in docs["team_summary"]["body"]


def test_pdf_long_notes_split_across_pages_without_losing_content():
    content = {"title": "Long launch evidence", "subtitle": "Rendering check", "footer": "Snapshot retained",
               "sections": [materials._section("Supporting notes", items=[materials._item("Evidence", "A long recorded observation. " * 800 + "END OF EVIDENCE")])]}
    reader = PdfReader(io.BytesIO(materials.to_pdf(content)))
    assert len(reader.pages) > 1
    text = " ".join(" ".join(page.extract_text() for page in reader.pages).split())
    assert "END OF EVIDENCE" in text and "Snapshot retained" in text



def test_funding_bundle_charges_sixty_once_and_includes_pack_retries():
    from app.modules.agent.readiness_bundle import paid
    env = Env(plan="decision_engine", credits=200)
    svc, cid = funding_case(env, documents=False)
    assess(svc, cid)
    quote = env.submit(capability="funding_pack_draft", channel="ui_action", confirmed=False)
    assert quote["kind"] == "needs_confirmation" and quote["price"] == 60
    first = env.submit(capability="funding_pack_draft", channel="ui_action")["run"]
    assert first["status"] == "succeeded", first
    assert env.meter.balances[OWNER] == 140
    assert paid(env.businesses["A"]["data"], cid)
    second = env.submit(capability="funding_pack_draft", channel="ui_action", confirmed=False)
    assert second["kind"] != "needs_confirmation", second
    assert second["run"]["status"] == "succeeded"
    assert env.meter.balances[OWNER] == 140


def test_research_payment_covers_the_pack_only_for_its_own_case():
    env = Env(plan="decision_engine", credits=200)
    svc, cid = funding_case(env, documents=False)
    assess(svc, cid)
    env.businesses["A"]["data"]["research_runs"] = {"paid": {"goal":"need_funding","case_id":cid,"status":"review","charged":60}}
    result = env.submit(capability="funding_pack_draft",channel="ui_action",confirmed=False)
    assert result["run"]["status"] == "succeeded", result
    assert env.meter.balances[OWNER] == 200
    from app.modules.agent.readiness_bundle import paid
    assert not paid(env.businesses["A"]["data"], "other-case")


def test_pack_status_comes_from_generated_documents():
    from app.modules.agent.readiness_chat import pack_status
    env = Env()
    svc, cid = funding_case(env, documents=False)
    assess(svc,cid)
    subject = run(svc.get_subject(OWNER,"A",F,cid))
    status = run(pack_status(svc,"A",subject,"funding"))
    assert status["status"] == "not_prepared" and status["prepared"] == 0
    run(svc.generate_material(OWNER,"A",F,cid,"monthly_forecast"))
    status = run(pack_status(svc,"A",subject,"funding"))
    assert status["status"] == "partial" and status["prepared"] == 1



def test_failed_bundle_generation_releases_the_charge_and_can_be_retried(monkeypatch):
    env = Env(plan="decision_engine", credits=200)
    svc,cid = funding_case(env, documents=False)
    assess(svc,cid)
    original = materials.build
    def broken(kind,*args):
        if kind == "monthly_forecast":
            raise RuntimeError("Simulated export interruption")
        return original(kind,*args)
    monkeypatch.setattr(materials,"build",broken)
    failed=env.submit(capability="funding_pack_draft",channel="ui_action")["run"]
    assert failed["status"] == "failed"
    assert env.meter.balances[OWNER] == 200
    assert not env.businesses["A"]["data"].get("funding_preparation_bundles")
    monkeypatch.setattr(materials,"build",original)
    retry=env.submit(capability="funding_pack_draft",channel="ui_action")["run"]
    assert retry["status"] == "succeeded",retry
    assert env.meter.balances[OWNER] == 140



def test_paid_funding_bundle_covers_later_research_only_for_that_case(monkeypatch):
    from app.modules.agent import research
    monkeypatch.setattr(research,"plan_run",lambda *_: ([{"topic":"route_grant","criterion":"funding_options"}],[],[]))
    data={"funding_preparation_bundles":{"case-a":{"charged":60}}}
    included=research.priced_plan("need_funding",{}, {}, {},60,data,{},case_id="case-a")
    other=research.priced_plan("need_funding",{}, {}, {},60,data,{},case_id="case-b")
    assert included["price"] == 0
    assert other["price"] == 60
