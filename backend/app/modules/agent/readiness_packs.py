"""Prepare included readiness documents and expose persisted progress to the chat."""
import asyncio
import logging
import uuid
from datetime import datetime, timezone

from app.modules.readiness import engine, materials, rules
from app.modules.readiness.service import service_for

logger = logging.getLogger(__name__)
_TASKS = set()


def key(topic, case_id):
    return f"{topic}:{case_id}"


def active(job):
    try:
        stamp = datetime.fromisoformat(job.get("started_at") or "")
        return job.get("status") == "preparing" and (datetime.now(timezone.utc)-stamp).total_seconds() < 300
    except (TypeError, ValueError):
        return False


def source_fingerprint(subject):
    data = dict(subject.get("data") or {})
    documents = data.pop("documents",{}) or {}
    for name in ("editors","last_person_revision","provenance","filled_from_records"):
        data.pop(name,None)
    data["documents"] = {name:{key:doc.get(key) for key in ("evidence_id","reviewed")}
        for name,doc in documents.items() if isinstance(doc,dict) and (doc.get("evidence_id") or doc.get("reviewed"))}
    evidence = [{key:item.get(key) for key in ("id","version","claim","source","effective_date")} for item in subject.get("evidence") or []]
    assessment_id = (subject.get("assessment") or {}).get("id") or (subject.get("summary") or {}).get("assessment_id")
    return engine.fingerprint([data,(subject.get("forecast") or {}).get("data"),evidence,assessment_id])


async def start(orch, user, business_id, topic, case_id):
    svc = service_for(orch)
    kind = rules.FUNDING if topic == "funding" else rules.LAUNCH
    # Same permission as preparing these documents on the case page. This
    # assembles saved information; it never calls paid research or an AI model.
    ctx = await svc._ctx(user["id"], business_id, user.get("email"))
    svc._need(ctx, kind, "export")
    subject = await svc.get_subject(user["id"], business_id, kind, case_id, user.get("email"))
    job_key = key(topic, case_id)
    existing_docs = await svc.store.list("artifacts",business_id,subject_id=case_id)
    complete = set(materials.KINDS[kind]) <= {doc.get("kind") for doc in existing_docs if doc.get("status") not in ("superseded","deleted")}
    claim_id = str(uuid.uuid4())
    fingerprint = source_fingerprint(subject)
    def claim(data):
        jobs = data.setdefault("readiness_pack_jobs", {})
        previous = jobs.get(job_key) or {}
        if active(previous) or previous.get("status") == "prepared" and previous.get("source_fingerprint") == fingerprint and complete:
            return False
        jobs[job_key] = {"id":claim_id,"status":"preparing","started_at":datetime.now(timezone.utc).isoformat(),"completed":0,"total":len(materials.KINDS[kind]),"source_fingerprint":fingerprint,"assessment_id":previous.get("assessment_id") if previous.get("source_fingerprint") == fingerprint else None}
        return True
    claimed = await orch.rt.business.mutate(business_id, claim)
    if claimed:
        async def update(**changes):
            def save(data):
                job = (data.get("readiness_pack_jobs") or {}).get(job_key) or {}
                if job.get("id") == claim_id:
                    job.update(changes)
            await orch.rt.business.mutate(business_id, save)
        async def prepare():
            from app.core.supabase import read_cache
            try:
                with read_cache():
                    current = await svc.get_subject(user["id"], business_id, kind, case_id, user.get("email"))
                    assessment = current.get("assessment") or {}
                    workspace = await orch.rt.business.load(business_id) or {}
                    resume_id = ((workspace.get("readiness_pack_jobs") or {}).get(job_key) or {}).get("assessment_id")
                    if not resume_id and (not assessment.get("id") or (assessment.get("freshness") or {}).get("status") == "stale"):
                        checked = await svc.request_assessment(user["id"], business_id, kind, case_id,
                            idempotency_key=f"pack:{claim_id}",email=user.get("email"),with_detail=True)
                        current = checked.get("subject") or current
                        assessment = current.get("assessment") or {}
                    aid = resume_id or assessment.get("id") or (current.get("summary") or {}).get("assessment_id")
                    await update(assessment_id=aid,source_fingerprint=source_fingerprint(current))
                    existing = await svc.store.list("artifacts", business_id, subject_id=case_id)
                    for n, (doc_kind, title) in enumerate(materials.KINDS[kind].items(),1):
                        live=await orch.rt.business.load(business_id) or {}
                        if ((live.get("readiness_pack_jobs") or {}).get(job_key) or {}).get("id") != claim_id:
                            return
                        saved = next((doc for doc in existing if doc.get("kind") == doc_kind and doc.get("status") != "superseded"
                                      and ((doc.get("data") or {}).get("assessment_id") == aid or (doc.get("data") or {}).get("edited"))),None)
                        if saved is None:
                            await svc.generate_material(user["id"],business_id,kind,case_id,doc_kind,assessment_id=aid,
                                idempotency_key=f"pack:{case_id}:{aid}:{doc_kind}",email=user.get("email"))
                        await update(completed=n,current_document=title)
                    latest = await svc.get_subject(user["id"],business_id,kind,case_id,user.get("email"))
                    prepared_fingerprint = source_fingerprint(current)
                    await update(status="prepared",source_fingerprint=prepared_fingerprint,finished_at=datetime.now(timezone.utc).isoformat())
                    if source_fingerprint(latest) != prepared_fingerprint:
                        await start(orch,user,business_id,topic,case_id)
            except asyncio.CancelledError:
                await update(status="interrupted",message="Preparation stopped. Saved documents are kept; retry to finish the rest.")
                raise
            except Exception:
                logger.exception("Readiness pack preparation failed for %s",case_id)
                await update(status="failed",message="Some documents couldn't be prepared. Saved drafts are kept. Retry to finish the pack.")
        task = asyncio.create_task(prepare())
        _TASKS.add(task)
        task.add_done_callback(_TASKS.discard)
    from app.modules.agent.readiness_chat import remaining_card
    return await remaining_card(orch,user,business_id,topic,[],[{"case_id":case_id}],subject=subject)


async def drain():
    tasks = list(_TASKS)
    if tasks:
        done,pending = await asyncio.wait(tasks,timeout=20)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending,return_exceptions=True)


async def document_rows(orch,user,business_id):
    """Readiness drafts appear in the shared document list with the same access rules."""
    from app.modules.readiness.service import Forbidden
    svc=service_for(orch)
    ctx=await svc._ctx(user["id"],business_id,user.get("email"))
    allowed=[]
    for kind in (rules.FUNDING,rules.LAUNCH):
        try:
            svc._need(ctx,kind,"read")
            allowed.append(kind)
        except Forbidden:
            pass
    subjects={}
    for kind in allowed:
        subjects.update({row["id"]:row for row in await svc.store.list("subjects",business_id,kind=kind) if row.get("status") != "archived"})
    if not subjects:
        return []
    docs=await svc.store.list("artifacts",business_id)
    rows=[]
    for doc in docs:
        subject=subjects.get(doc.get("subject_id"))
        if not subject or doc.get("status") in ("superseded","deleted"):
            continue
        topic="funding" if subject["kind"] == rules.FUNDING else "launch"
        data=doc.get("data") or {}
        stamp=doc.get("updated_at") or doc.get("created_at") or ""
        rows.append({"id":f"readiness:{doc['id']}","kind":"funding_pack_draft" if topic=="funding" else "launch_pack_document","kind_label":f"{topic.capitalize()} pack document",
            "reference":data.get("title") or materials.KINDS[subject["kind"]].get(doc.get("kind"),"Pack document"),
            "party":(subject.get("data") or {}).get("title") or (subject.get("data") or {}).get("name") or "",
            "total":None,"currency":None,"status":"prepared" if doc.get("status") == "draft" else "saved",
            "status_label":"Ready for your review" if doc.get("status") == "draft" else "Reviewed", "date":str(stamp)[:10],"updated_at":stamp,
            "run_id":None,"approval_id":None,"can_edit":False,"from_agent":True,"subject_id":subject["id"],
            "to":f"/{topic}/{subject['id']}?tab=documents"})
    return rows
