"""Contact privacy only. No member, payment or biometric deletion lives here."""
import hashlib
import hmac
import json
import os
import re
from datetime import timedelta, datetime, timezone
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import or_, func, select
from ..models import (ContactLead, ContactSubmission, ContactConsent, ContactPrivacy,
                      PrivacyControl, PrivacyPolicy, PrivacyIdentity, PrivacySuppression,
                      PrivacyRequest, PrivacyHold, PrivacyAudit, User)
from ..timeutils import utc_now, utc_iso

CURRENT_VERSION = "2026-11-27.1"
RETENTION = timedelta(days=90)
STAFF = {"admin", "manager", "receptionist"}
MANAGERS = {"admin", "manager"}


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def require_role(actor, roles=STAFF):
    if not actor or not actor.is_active or actor.role not in roles:
        raise HTTPException(403, "Không có quyền xử lý yêu cầu dữ liệu.")


def gate(db):
    """One transaction lock shared by intake, withdrawal, edits and retention.

    MariaDB SELECT FOR UPDATE is the production lock. SQLite is test-only.
    Always acquire this before a contact row lock, and commit/rollback in caller.
    """
    control = db.query(PrivacyControl).filter_by(id=1).populate_existing().with_for_update().first()
    if not control:
        control = PrivacyControl(id=1, enforced=False)
        db.add(control)
        db.flush()
    key = os.getenv("GYM_PRIVACY_HMAC_KEY", "")
    if key:
        if len(key) < 32:
            raise HTTPException(503, "Cấu hình khóa privacy chưa hợp lệ.")
        fingerprint = hashlib.sha256(key.encode()).hexdigest()
        if control.key_fingerprint and not hmac.compare_digest(control.key_fingerprint, fingerprint):
            raise HTTPException(503, "Khóa privacy không khớp; không được tự thay khóa.")
        control.key_fingerprint = fingerprint
    elif control.key_fingerprint:
        raise HTTPException(503, "Thiếu khóa privacy đã được cấu hình.")
    if os.getenv("GYM_PRIVACY_ENFORCE_CONSENT", "false").lower() == "true":
        # Latch: reverting the environment cannot silently disable a released contract.
        if not control.enforced:
            control.enforced = True
            db.flush()
            from .privacy_retention import journal_event
            journal_event(db, "enforce", 0)
    return control


def phone_hash(value):
    key = os.getenv("GYM_PRIVACY_HMAC_KEY", "")
    if len(key) < 32:
        raise HTTPException(503, "Chưa cấu hình khóa bảo vệ privacy.")
    from .contacts_service import phone
    return hmac.new(key.encode(), ("contact-phone:" + phone(value)).encode(), hashlib.sha256).hexdigest()


def locked_get(db, model, identity):
    # Authentication may have opened an older REPEATABLE READ snapshot. Read
    # current rows after the gate, preserving writes already made in this transaction.
    db.flush()
    return db.get(model,identity,with_for_update=True,populate_existing=True)


def validate_consent(value):
    if not isinstance(value, dict) or set(value) != {"noticeVersion", "consultation", "adultOrGuardian", "marketingZalo"}:
        raise HTTPException(422, "consent phải chứa đúng bốn trường theo hợp đồng.")
    if (value["noticeVersion"] != CURRENT_VERSION or value["consultation"] is not True
            or value["adultOrGuardian"] is not True or type(value["marketingZalo"]) is not bool):
        raise HTTPException(422, "Cần đồng ý tư vấn, xác nhận người đăng ký và phiên bản chính sách hiện hành.")
    return dict(value)


def policy(db):
    path = Path(__file__).resolve().parents[1] / "privacy_policies" / (CURRENT_VERSION + ".json")
    content = canonical(json.loads(path.read_text(encoding="utf-8")))
    digest = hashlib.sha256(content.encode()).hexdigest()
    row = db.get(PrivacyPolicy, CURRENT_VERSION)
    if row and (row.content_hash != digest or row.content_json != content):
        raise HTTPException(503, "Nội dung chính sách đã đổi nhưng chưa tăng version.")
    if not row:
        row = PrivacyPolicy(version=CURRENT_VERSION, content_json=content, content_hash=digest)
        db.add(row)
        db.flush()
    return row


def state(db, lead):
    row = locked_get(db,ContactPrivacy,lead.id)
    if not row:
        # Use historical form timestamps only for retention, never as consent evidence.
        row = ContactPrivacy(contact_id=lead.id, basis="legacy_unverified",
                             expires_at=initial_expiry(db,lead))
        db.add(row)
        db.flush()
    return row


def initial_expiry(db,lead):
    last=db.query(ContactSubmission.created_at).filter(
        ContactSubmission.contact_id==lead.id,ContactSubmission.source.in_(("trial_popup","contact_form")))\
        .order_by(ContactSubmission.created_at.desc()).with_for_update().first()
    last=last[0] if last else None
    return (last or lead.created_at)+RETENTION


def remember_phone(db, lead, value):
    digest = phone_hash(value)
    if not locked_get(db,PrivacyIdentity,(lead.id,digest)):
        db.add(PrivacyIdentity(contact_id=lead.id, phone_hmac=digest))
        db.flush()
    return digest


def is_suppressed(db, lead, value):
    row = state(db, lead)
    if os.getenv("GYM_PRIVACY_HMAC_KEY"):
        digest = remember_phone(db, lead, value)
        suppression = locked_get(db,PrivacySuppression,digest)
        if suppression:
            row.consultation_withdrawn |= suppression.consultation
            row.marketing_withdrawn |= suppression.marketing
    return row


def record_submission(db, lead, submission, data):
    row = is_suppressed(db, lead, data["phone"])
    consent = data.get("consent")
    row.basis="consented" if consent else "legacy_unverified"
    # An accepted external form is an active request even in transition mode;
    # that timestamp is NOT evidence of affirmative consent. Manual edits and
    # replays never enter this renewal path.
    if data["source"]!="manual" and not row.consultation_withdrawn and not row.purged_at:
        row.expires_at=submission.created_at+RETENTION
    if consent:
        p = policy(db)
        db.add(ContactConsent(submission_id=submission.id, policy_version=p.version,
                              policy_hash=p.content_hash, consultation=True, adult_or_guardian=True,
                              marketing_zalo=consent["marketingZalo"],
                              marketing_state="withdrawn" if row.marketing_withdrawn else (
                                  "pending_verification" if consent["marketingZalo"] else "not_requested"),
                              recorded_at=submission.created_at, expires_at=submission.created_at + RETENTION))
    return row


def summary(db, lead):
    row = db.get(ContactPrivacy, lead.id)
    expires = row.expires_at if row else initial_expiry(db,lead)
    return {"basis": row.basis if row else "legacy_unverified", "expiresAt": utc_iso(expires),
            "consultationWithdrawn": bool(row and row.consultation_withdrawn),
            "marketingWithdrawn": bool(row and row.marketing_withdrawn),
            "purgedAt": utc_iso(row.purged_at) if row else None,
            "consultationAllowed": expires > utc_now() and not (row and (row.consultation_withdrawn or row.purged_at)),
            "marketingSendAllowed": False}


def live_query(query):
    """Hide expired/purged/held records from operational staff views, including old rows."""
    last=select(func.max(ContactSubmission.created_at)).where(
        ContactSubmission.contact_id==ContactLead.id,ContactSubmission.source.in_(("trial_popup","contact_form"))).correlate(ContactLead).scalar_subquery()
    return query.outerjoin(ContactPrivacy, ContactPrivacy.contact_id == ContactLead.id).filter(
        or_((ContactPrivacy.contact_id.is_(None)) & (func.coalesce(last,ContactLead.created_at) > utc_now() - RETENTION),
            (ContactPrivacy.purged_at.is_(None)) & (ContactPrivacy.expires_at > utc_now())))


def assert_access(db, lead, processing=False):
    info = summary(db, lead)
    row = db.get(ContactPrivacy, lead.id)
    if info["purgedAt"] or (row.expires_at if row else initial_expiry(db,lead)) <= utc_now():
        raise HTTPException(410, "Dữ liệu liên hệ đã hết hạn hoặc bị xóa; dùng workflow privacy nếu có căn cứ lưu riêng.")
    if processing and info["consultationWithdrawn"]:
        raise HTTPException(409, "Đã rút đồng ý tư vấn; gửi lại form không tự cấp lại quyền.")


def evidence(db, submission):
    row = db.get(ContactConsent, submission.id)
    if not row:
        return {"state": "expired" if not submission.payload_hash else "legacy_unverified", "marketingSendAllowed": False}
    return {"state": "recorded" if row.expires_at > utc_now() else "expired",
            "noticeVersion": row.policy_version, "policyHash": row.policy_hash,
            "consultation": row.consultation, "adultOrGuardian": row.adult_or_guardian,
            "marketingZalo": row.marketing_zalo, "marketingState": row.marketing_state if (
                row.expires_at > utc_now() or row.marketing_state == "withdrawn") else "expired",
            "recordedAt": utc_iso(row.recorded_at), "expiresAt": utc_iso(row.expires_at), "marketingSendAllowed": False}


def audit(db, contact_id, actor, action, request_id=None):
    db.add(PrivacyAudit(contact_id=contact_id, actor_id=actor.id if actor else None,
                        request_id=request_id, action=action))


def lead_for_request(db, contact_id):
    row = locked_get(db,ContactLead,contact_id)
    if not row:
        raise HTTPException(404, "Không tìm thấy liên hệ.")
    return row


def business_days(now, count):
    # Operational target only; local weekends, not a statutory holiday calendar.
    local = now + timedelta(hours=7)
    while count:
        local += timedelta(days=1)
        if local.weekday() < 5:
            count -= 1
    return local - timedelta(hours=7)


def request_item(row):
    return {"id":row.id, "contactId":row.contact_id, "kind":row.kind, "purpose":row.purpose,
            "channel":row.channel, "status":row.status, "assignedTo":row.assigned_to,
            "createdBy":row.created_by, "verifiedBy":row.verified_by, "verificationMethod":row.verification_method,
            "verifiedAt":utc_iso(row.verified_at), "createdAt":utc_iso(row.created_at),
            "acknowledgedAt":utc_iso(row.acknowledged_at), "responseDueAt":utc_iso(row.response_due_at),
            "dueAt":utc_iso(row.due_at), "completedAt":utc_iso(row.completed_at), "version":row.version}


def create_request(db, contact_id, data, actor):
    require_role(actor)
    gate(db)
    lead_for_request(db, contact_id)
    if set(data) - {"requestId", "kind", "purpose", "channel"}:
        raise HTTPException(422, "Không gửi giấy tờ hoặc dữ liệu nhạy cảm trong yêu cầu.")
    try:
        key = str(UUID(str(data.get("requestId"))))
    except ValueError:
        raise HTTPException(422, "requestId phải là UUID.")
    kind, purpose, channel = data.get("kind"), data.get("purpose", "all"), data.get("channel")
    if not all(isinstance(v,str) for v in (kind,purpose,channel)):
        raise HTTPException(422, "Loại, mục đích và kênh phải là chuỗi.")
    if kind not in {"access", "export", "correct", "erase", "withdraw"} or channel not in {"email", "phone"}:
        raise HTTPException(422, "Loại hoặc kênh yêu cầu không hợp lệ.")
    if purpose not in {"consultation", "marketing", "all"} or (kind != "withdraw" and purpose != "all"):
        raise HTTPException(422, "Mục đích rút đồng ý không hợp lệ.")
    digest = hashlib.sha256(canonical([contact_id, kind, purpose, channel]).encode()).hexdigest()
    old = db.query(PrivacyRequest).filter_by(request_key=key).populate_existing().with_for_update().first()
    if old:
        if old.payload_hash != digest:
            raise HTTPException(409, "requestId đã có nội dung khác.")
        return request_item(old)
    now = utc_now()
    row = PrivacyRequest(contact_id=contact_id, request_key=key, payload_hash=digest, kind=kind,
                         purpose=purpose, channel=channel, created_by=actor.id, assigned_to=actor.id,
                         created_at=now, response_due_at=business_days(now,2), due_at=now+timedelta(days=15))
    db.add(row); db.flush()
    audit(db, contact_id, actor, "request_received", row.id)
    db.commit()
    return request_item(row)


def locked_request(db, request_id, data, actor):
    require_role(actor)
    gate(db)
    row = db.query(PrivacyRequest).filter_by(id=request_id).populate_existing().with_for_update().first()
    if not row:
        raise HTTPException(404, "Không tìm thấy yêu cầu.")
    if row.assigned_to != actor.id and actor.role not in MANAGERS:
        raise HTTPException(403, "Chỉ người được phân công hoặc quản lý được xử lý.")
    if data.get("version") != row.version:
        raise HTTPException(409, "Yêu cầu đã thay đổi; tải lại trước khi xử lý.")
    return row


def transition(db, request_id, data, actor):
    row = locked_request(db, request_id, data, actor)
    action = data.get("action")
    if row.status in {"completed", "rejected"}:
        raise HTTPException(409, "Yêu cầu đã kết thúc.")
    if action == "assign":
        require_role(actor, MANAGERS)
        assignee = db.get(User, data.get("assignedTo"))
        require_role(assignee)
        row.assigned_to = assignee.id
    elif action == "acknowledge":
        row.acknowledged_at = row.acknowledged_at or utc_now()
    elif action == "verify":
        if row.status != "received" or not isinstance(data.get("method"),str) or data.get("method") not in {"callback_registered_phone", "reply_registered_email", "in_person"}:
            raise HTTPException(422, "Chọn phương thức xác minh phù hợp; không lưu ảnh giấy tờ.")
        if data.get("identityConfirmed") is not True:
            raise HTTPException(422, "Nhân viên cần xác nhận đã kiểm tra đúng người yêu cầu.")
        row.verification_method, row.verified_by, row.verified_at = data["method"], actor.id, utc_now()
        row.status = "verified"
        row.acknowledged_at = row.acknowledged_at or utc_now()
    elif action == "reject":
        require_role(actor, MANAGERS)
        if not isinstance(data.get("reasonCode"),str) or data.get("reasonCode") not in {"identity_not_verified", "out_of_scope", "duplicate_request"}:
            raise HTTPException(422, "Cần mã lý do từ chối.")
        row.status = "rejected"
        row.details_json = canonical({"reasonCode":data["reasonCode"]})
        row.completed_at = utc_now()
    elif action == "deadline":
        require_role(actor, MANAGERS)
        try:
            due = datetime.fromisoformat(data["dueAt"].replace("Z", "+00:00"))
            if due.tzinfo is None or data.get("reasonCode") not in {"applicable_deadline", "holiday_adjustment"}:
                raise ValueError()
            due = due.astimezone(timezone.utc).replace(tzinfo=None)
            if due <= row.created_at:
                raise ValueError()
        except (KeyError, TypeError, ValueError, AttributeError):
            raise HTTPException(422, "Cần deadline có múi giờ và mã lý do điều chỉnh.")
        history=json.loads(row.details_json).get("deadlineHistory",[])
        history.append({"before":utc_iso(row.due_at),"after":utc_iso(due),"reasonCode":data["reasonCode"],"actorId":actor.id})
        row.details_json=canonical({"deadlineHistory":history})
        row.due_at=due
    else:
        raise HTTPException(422, "Thao tác không hợp lệ.")
    row.version += 1
    audit(db, row.contact_id, actor, "request_" + action, row.id)
    db.commit()
    return request_item(row)


def active_hold(db, contact_id, now=None):
    return db.query(PrivacyHold).filter(PrivacyHold.contact_id==contact_id,
        PrivacyHold.released_at.is_(None), PrivacyHold.expires_at > (now or utc_now())).populate_existing().with_for_update().first()


def add_hold(db, contact_id, data, actor):
    require_role(actor, MANAGERS); gate(db)
    lead = lead_for_request(db, contact_id)
    if state(db, lead).purged_at:
        raise HTTPException(410, "Không thể giữ dữ liệu đã xóa.")
    try:
        expires = datetime.fromisoformat(data["expiresAt"].replace("Z", "+00:00"))
        if expires.tzinfo is None:
            raise ValueError()
        expires = expires.astimezone(timezone.utc).replace(tzinfo=None)
    except (KeyError, ValueError, TypeError, AttributeError):
        raise HTTPException(422, "Hạn giữ phải là ISO8601 có múi giờ.")
    if expires <= utc_now() or not isinstance(data.get("reasonCode"),str) or data.get("reasonCode") not in {"legal_obligation", "dispute", "verified_request"}:
        raise HTTPException(422, "Cần căn cứ và ngày hết hạn giữ hợp lệ.")
    reference = data.get("reference", "")
    if not isinstance(reference, str) or not re.fullmatch(r"[A-Za-z0-9_./-]{1,120}", reference):
        raise HTTPException(422, "Chỉ dùng mã hồ sơ nội bộ, không ghi dữ liệu khách.")
    hold = PrivacyHold(contact_id=contact_id, reason_code=data["reasonCode"], reference=reference,
                       created_by=actor.id, expires_at=expires)
    db.add(hold); db.flush()
    audit(db, contact_id, actor, "hold_created")
    db.commit()
    return {"id":hold.id, "expiresAt":utc_iso(hold.expires_at)}


def release_hold(db, hold_id, actor):
    require_role(actor, MANAGERS); gate(db)
    hold = locked_get(db,PrivacyHold,hold_id)
    if not hold:
        raise HTTPException(404, "Không tìm thấy căn cứ lưu.")
    hold.released_at = utc_now()
    audit(db, hold.contact_id, actor, "hold_released")
    db.commit()
    return {"ok":True}


def withdraw(db, lead, purpose, actor, request_id):
    row = state(db, lead)
    remember_phone(db, lead, lead.phone)
    identities = db.query(PrivacyIdentity).filter_by(contact_id=lead.id).populate_existing().with_for_update().all()
    for identity in identities:
        suppression = locked_get(db,PrivacySuppression,identity.phone_hmac)
        if not suppression:
            suppression = PrivacySuppression(phone_hmac=identity.phone_hmac, consultation=False, marketing=False)
            db.add(suppression)
        suppression.consultation |= purpose in {"consultation", "all"}
        suppression.marketing |= purpose in {"marketing", "all"}
        suppression.updated_at = utc_now()
    row.consultation_withdrawn |= purpose in {"consultation", "all"}
    row.marketing_withdrawn |= purpose in {"marketing", "all"}
    if row.consultation_withdrawn:
        lead.follow_up_at = None
        lead.status = "done"
    if row.marketing_withdrawn:
        ids = db.query(ContactSubmission.id).filter_by(contact_id=lead.id)
        db.query(ContactConsent).filter(ContactConsent.submission_id.in_(ids)).update(
            {ContactConsent.marketing_state:"withdrawn"}, synchronize_session=False)
    lead.version += 1
    db.flush()
    from .privacy_retention import journal_event
    journal_event(db, "withdraw", lead.id, actor, request_id=request_id)


def fulfill(db, request_id, data, actor):
    row = locked_request(db, request_id, data, actor)
    if row.status not in {"verified", "blocked_hold"} or not row.verified_at:
        raise HTTPException(409, "Phải xác minh người yêu cầu trước khi thực hiện.")
    lead = lead_for_request(db, row.contact_id)
    if state(db, lead).purged_at:
        if row.kind != "erase":
            raise HTTPException(410, "PII của liên hệ đã được xóa.")
    result = None
    if row.kind in {"access", "export"}:
        # A copy of data can leave the system in either path: managers only.
        require_role(actor, MANAGERS)
        if not active_hold(db,lead.id):
            assert_access(db,lead)
        result = export_data(db, lead)
    elif row.kind == "withdraw":
        withdraw(db, lead, row.purpose, actor, row.id)
    elif row.kind == "erase":
        require_role(actor, MANAGERS)
        if active_hold(db, lead.id):
            row.status = "blocked_hold"; row.version += 1
            audit(db, lead.id, actor, "erasure_blocked_hold", row.id)
            db.commit()
            return {"request":request_item(row), "blockedByHold":True}
        from .privacy_retention import purge_lead
        purge_lead(db, lead, actor, row.id)
    elif row.kind == "correct":
        from .contacts_service import phone
        changes = data.get("changes")
        if not isinstance(changes,dict) or not changes or set(changes) - {"name","phone","email"}:
            raise HTTPException(422, "Chỉ sửa tên, điện thoại, email qua workflow này.")
        clean = {}
        for key,value in changes.items():
            if not isinstance(value,str):
                raise HTTPException(422, "Giá trị sửa phải là chuỗi.")
            value=value.strip()
            if key=="phone":
                value=phone(value)
                if db.query(ContactLead).filter(ContactLead.phone==value,ContactLead.id!=lead.id).first():
                    raise HTTPException(409, "Số điện thoại đã thuộc liên hệ khác.")
            if key=="name" and not 1<=len(value)<=100 or key=="email" and (len(value)>254 or value and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",value)):
                raise HTTPException(422, "Tên/email không hợp lệ.")
            clean[key]=value
        remember_phone(db, lead, lead.phone)
        for key,value in clean.items():
            setattr(lead,key,value)
        privacy_state=is_suppressed(db,lead,lead.phone)
        if privacy_state.consultation_withdrawn:
            lead.status="done";lead.follow_up_at=None
        # Corrections do not rewrite historical evidence or extend expiry.
        lead.version+=1
    row.status="completed"; row.completed_at=utc_now(); row.version+=1
    audit(db,lead.id,actor,"fulfilled_"+row.kind,row.id)
    db.commit()
    response={"request":request_item(row)}
    if result is not None:
        response["data"]=result
    return response


def export_data(db, lead):
    from .contacts_service import item
    from ..models import ContactActivity
    # Generated in memory only: no export files, static URLs, job logs or cache.
    submissions=db.query(ContactSubmission).filter_by(contact_id=lead.id).filter(ContactSubmission.payload_hash!="").populate_existing().with_for_update()
    activities=db.query(ContactActivity).filter_by(contact_id=lead.id).populate_existing().with_for_update()
    if not active_hold(db,lead.id):
        submissions=submissions.filter(ContactSubmission.created_at>utc_now()-RETENTION)
        activities=activities.filter(ContactActivity.created_at>utc_now()-RETENTION)
    return {"contact":item(lead), "privacy":summary(db,lead),
            "submissions":[{"id":s.id,"payload":json.loads(s.payload_json),"evidence":evidence(db,s)}
                           for s in submissions],
            "activities":[{"at":utc_iso(a.created_at),"action":a.action,"details":json.loads(a.details_json)}
                          for a in activities]}
