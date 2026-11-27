import hashlib
from datetime import datetime
from uuid import uuid4
from fastapi import HTTPException
from ..models import (ContactLead, ContactSubmission, ContactActivity, ContactConsent, ContactPrivacy,
                      PrivacyRequest, PrivacyHold, PrivacyErasure, PrivacySuppression, PrivacyIdentity, AlertRead, PrivacyControl)
from ..timeutils import utc_now
from . import privacy_service as p


def suppression_snapshot(db, contact_id):
    db.flush()
    identities = [r.phone_hmac for r in db.query(PrivacyIdentity).filter_by(contact_id=contact_id).populate_existing().with_for_update()]
    return [{"phoneHmac":s.phone_hmac,"consultation":s.consultation,"marketing":s.marketing}
            for s in db.query(PrivacySuppression).filter(PrivacySuppression.phone_hmac.in_(identities)).populate_existing().with_for_update()]


def journal_event(db, kind, contact_id, actor=None, request_id=None, target_id=None):
    from ..privacy_crypto import write_event
    row = db.get(ContactPrivacy,contact_id)
    control = db.get(PrivacyControl,1)
    lead=p.locked_get(db,ContactLead,contact_id) if contact_id else None
    receipts=[]
    if kind in {"purge_lead","purge_submission"}:
        query=db.query(ContactSubmission).filter_by(contact_id=contact_id)
        if kind=="purge_submission":
            query=query.filter(ContactSubmission.id==target_id)
        receipts=[{"id":s.id,"requestKey":s.request_key,"createdAt":s.created_at.isoformat()}
                  for s in query.populate_existing().with_for_update()]
    target_models={"purge_activity":ContactActivity,"purge_request":PrivacyRequest,"purge_hold":PrivacyHold}
    target=p.locked_get(db,target_models[kind],target_id) if kind in target_models else None
    event = {"id":str(uuid4()),"kind":kind,"contactId":contact_id,"targetId":target_id,
             "requestId":request_id,"at":utc_now().isoformat(),
             "enforced":bool(control and control.enforced),
             "keyFingerprint":control.key_fingerprint if control else None,
             "leadCreatedAt":lead.created_at.isoformat() if lead else None,
             "targetCreatedAt":target.created_at.isoformat() if target else None,
             "targetRequestKey":target.request_key if isinstance(target,PrivacyRequest) else None,
             "erasedReceipts":receipts,
             "consultationWithdrawn":bool(row and row.consultation_withdrawn),
             "marketingWithdrawn":bool(row and row.marketing_withdrawn),
             "suppressions":suppression_snapshot(db,contact_id)}
    # Durable, encrypted intent BEFORE DB commit. A failed/ambiguous transaction is
    # conservatively reapplied on restore; no committed deletion can lack a journal.
    write_event(event)
    db.add(PrivacyErasure(id=event["id"],event_json=p.canonical(event)))
    p.audit(db,contact_id,actor,kind,request_id)
    return event


def scrub_submission(db, row):
    evidence = p.locked_get(db,ContactConsent,row.id)
    if evidence:
        db.delete(evidence)
    row.payload_json="{}"
    row.payload_hash=""  # Prevent recovery/replay of an erased request from its digest.
    row.service="unspecified"
    db.query(AlertRead).filter(AlertRead.alert_key==f"contact-submission-{row.id}").delete(synchronize_session=False)


def scrub_lead(db, lead, at):
    row=p.state(db,lead)
    for submission in db.query(ContactSubmission).filter_by(contact_id=lead.id).populate_existing().with_for_update():
        scrub_submission(db,submission)
    for activity in db.query(ContactActivity).filter_by(contact_id=lead.id).populate_existing().with_for_update():
        activity.details_json="{}"
    for request in db.query(PrivacyRequest).filter_by(contact_id=lead.id).populate_existing().with_for_update():
        request.details_json="{}"
    for hold in db.query(PrivacyHold).filter_by(contact_id=lead.id).populate_existing().with_for_update():
        hold.reference="erased"
    db.query(AlertRead).filter(AlertRead.alert_key.like(f"contact-followup-{lead.id}-%")).delete(synchronize_session=False)
    lead.name="[Đã xóa dữ liệu]"
    lead.phone=f"~erased:{lead.id}"
    lead.email=None
    lead.customer_id=None  # Member and accounting records are deliberately untouched.
    lead.sales_employee_id=None
    lead.follow_up_at=None
    lead.conversion_key=None
    lead.conversion_hash=None
    lead.status="done"
    lead.deleted_at=at
    lead.version+=1
    row.purged_at=at
    row.expires_at=min(row.expires_at,at)
    # Keep hashes only where suppression must survive later submissions/restores.
    for identity in db.query(PrivacyIdentity).filter_by(contact_id=lead.id).populate_existing().with_for_update():
        if not p.locked_get(db,PrivacySuppression,identity.phone_hmac):
            db.delete(identity)


def purge_lead(db, lead, actor=None, request_id=None):
    if p.active_hold(db,lead.id):
        raise HTTPException(409,"Có căn cứ lưu riêng còn hiệu lực.")
    if p.state(db,lead).purged_at:
        return
    event=journal_event(db,"purge_lead",lead.id,actor,request_id)
    scrub_lead(db,lead,datetime.fromisoformat(event["at"]))


def plan(db, now=None):
    p.gate(db)
    db.flush()
    now=now or utc_now()
    leads,submissions,activities,requests,holds,held=[],[],[],[],[],[]
    for lead in db.query(ContactLead).order_by(ContactLead.id).populate_existing().with_for_update():
        state=p.locked_get(db,ContactPrivacy,lead.id)
        if state and state.purged_at:
            continue
        expires=state.expires_at if state else p.initial_expiry(db,lead)
        if p.active_hold(db,lead.id,now):
            held.append(lead.id)
            continue
        if expires<=now:
            leads.append(lead.id)
            continue
        submissions.extend(s.id for s in db.query(ContactSubmission).filter(
            ContactSubmission.contact_id==lead.id,ContactSubmission.created_at<=now-p.RETENTION,
            ContactSubmission.payload_hash!="").order_by(ContactSubmission.id).with_for_update())
        activities.extend(a.id for a in db.query(ContactActivity).filter(
            ContactActivity.contact_id==lead.id,ContactActivity.created_at<=now-p.RETENTION,
            ContactActivity.details_json!="{}").order_by(ContactActivity.id).with_for_update())
        requests.extend(r.id for r in db.query(PrivacyRequest).filter(
            PrivacyRequest.contact_id==lead.id,PrivacyRequest.created_at<=now-p.RETENTION,
            PrivacyRequest.details_json!="{}").order_by(PrivacyRequest.id).with_for_update())
        holds.extend(h.id for h in db.query(PrivacyHold).filter(
            PrivacyHold.contact_id==lead.id,PrivacyHold.created_at<=now-p.RETENTION,
            PrivacyHold.reference!="erased").order_by(PrivacyHold.id).with_for_update())
    result={"leads":leads,"submissions":submissions,"activities":activities,"requests":requests,"holds":holds,"held":held}
    result["digest"]=hashlib.sha256(p.canonical(result).encode()).hexdigest()
    return result


def apply_plan(db, reviewed_digest, now=None):
    p.gate(db)
    current=plan(db,now)
    if current["digest"]!=reviewed_digest:
        raise HTTPException(409,"Dữ liệu/hold đã thay đổi; chạy lại dry-run.")
    for contact_id in current["leads"]:
        purge_lead(db,db.get(ContactLead,contact_id))
    for sid in current["submissions"]:
        sub=db.get(ContactSubmission,sid)
        journal_event(db,"purge_submission",sub.contact_id,target_id=sid)
        scrub_submission(db,sub)
    for kind,model in (("activity",ContactActivity),("request",PrivacyRequest)):
        for record_id in current[kind+"s" if kind=="request" else "activities"]:
            row=db.get(model,record_id)
            journal_event(db,"purge_"+kind,row.contact_id,target_id=record_id)
            row.details_json="{}"
    for hold_id in current["holds"]:
        row=db.get(PrivacyHold,hold_id)
        journal_event(db,"purge_hold",row.contact_id,target_id=hold_id)
        row.reference="erased"
    db.commit()
    return current


def replay(db, expected_digest):
    """Run OFFLINE against a restored DB using the latest independently held journal."""
    from ..privacy_crypto import read_journal
    events,digest=read_journal()
    if not expected_digest or digest!=expected_digest:
        raise RuntimeError("Journal digest mismatch; keep restored application offline")
    control=p.gate(db)
    for event in events:
        if event.get("keyFingerprint") and event["keyFingerprint"]!=control.key_fingerprint:
            raise RuntimeError("Suppression key mismatch; keep restored application offline")
        control.enforced |= event.get("enforced",False)
    for event in events:
        for item in event["suppressions"]:
            suppression=db.get(PrivacySuppression,item["phoneHmac"])
            if not suppression:
                suppression=PrivacySuppression(phone_hmac=item["phoneHmac"],consultation=False,marketing=False)
                db.add(suppression)
            suppression.consultation |= item["consultation"]
            suppression.marketing |= item["marketing"]
        lead=db.get(ContactLead,event["contactId"])
        if event["contactId"] and not lead:
            # A backup can predate this lead entirely. Reserve its original ID so
            # it cannot be reused for another person after restoration.
            at=datetime.fromisoformat(event["at"])
            lead=ContactLead(id=event["contactId"],name="[Đã xóa dữ liệu]",phone=f'~erased:{event["contactId"]}',
                             status="done",deleted_at=at,created_at=datetime.fromisoformat(event["leadCreatedAt"]),received_at=at)
            db.add(lead);db.flush()
            state=p.state(db,lead);state.purged_at=at;state.expires_at=at
        if lead:
            if lead.created_at!=datetime.fromisoformat(event["leadCreatedAt"]):
                raise RuntimeError("Contact ID belongs to a different restore lineage; keep offline")
            for receipt in event.get("erasedReceipts",[]):
                sub=db.get(ContactSubmission,receipt["id"])
                if sub and (sub.contact_id!=lead.id or sub.request_key!=receipt["requestKey"]):
                    raise RuntimeError("Receipt ID collision; keep restored application offline")
                if not sub:
                    # Preserve the original idempotency key even when the backup
                    # never contained the erased submission. An old UUID stays 410.
                    sub=ContactSubmission(id=receipt["id"],contact_id=lead.id,request_key=receipt["requestKey"],
                        payload_hash="",payload_json="{}",source="manual",service="unspecified",
                        created_at=datetime.fromisoformat(receipt["createdAt"]))
                    db.add(sub);db.flush()
                scrub_submission(db,sub)
            state=p.state(db,lead)
            state.consultation_withdrawn |= event["consultationWithdrawn"]
            state.marketing_withdrawn |= event["marketingWithdrawn"]
            if event["kind"]=="purge_lead":
                # Latest deletion takes precedence over an old backup's hold.
                scrub_lead(db,lead,datetime.fromisoformat(event["at"]))
            elif event["kind"]=="purge_submission":
                sub=db.get(ContactSubmission,event["targetId"])
                if sub and sub.contact_id==lead.id:
                    scrub_submission(db,sub)
            elif event["kind"] in {"purge_activity","purge_request"}:
                model=ContactActivity if event["kind"]=="purge_activity" else PrivacyRequest
                record=db.get(model,event["targetId"])
                if record and record.contact_id==lead.id and record.created_at==datetime.fromisoformat(event["targetCreatedAt"]) and (
                        not isinstance(record,PrivacyRequest) or record.request_key==event["targetRequestKey"]):
                    record.details_json="{}"
            elif event["kind"]=="purge_hold":
                hold=db.get(PrivacyHold,event["targetId"])
                if hold and hold.contact_id==lead.id and hold.created_at==datetime.fromisoformat(event["targetCreatedAt"]):
                    hold.reference="erased"
            elif event["kind"]=="withdraw":
                if state.consultation_withdrawn:
                    lead.follow_up_at=None;lead.status="done"
                if state.marketing_withdrawn:
                    ids=db.query(ContactSubmission.id).filter_by(contact_id=lead.id)
                    db.query(ContactConsent).filter(ContactConsent.submission_id.in_(ids)).update(
                        {ContactConsent.marketing_state:"withdrawn"},synchronize_session=False)
            else:
                raise RuntimeError("Unknown journal event")
        if not db.get(PrivacyErasure,event["id"]):
            db.add(PrivacyErasure(id=event["id"],event_json=p.canonical(event)))
        db.flush()
    db.commit()
    return {"eventsReapplied":len(events),"journalDigest":digest}
