import hashlib
import json
import os
import re
from datetime import datetime, timezone
from uuid import UUID
from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError, OperationalError
from ..models import ContactLead, ContactSubmission, ContactActivity, Customer, Person, User
from ..timeutils import utc_now, utc_iso
from . import privacy_service as privacy

ROLES = {"admin", "manager", "receptionist"}
STATUSES = {"new", "contacting", "appointment", "done", "uninterested", "spam", "converted"}
SERVICES = {"gym", "pt", "yoga", "steptok", "dancekid", "unspecified"}

def phone(value):
    value = re.sub(r"[ .-]", "", str(value or "").strip())
    if value.startswith("+84"):
        value = "0" + value[3:]
    if not re.fullmatch(r"0[0-9]{9}", value):
        raise HTTPException(422, "Số điện thoại Việt Nam chưa hợp lệ.")
    return value

def clean(data, manual=False):
    allowed = {"requestId", "name", "phone", "email", "message", "source", "service"}
    if not isinstance(data, dict) or set(data) - (allowed | {"consent"}):
        raise HTTPException(422, "Có trường không được hỗ trợ.")
    if any(value is not None and not isinstance(value, str) for key,value in data.items() if key != "consent"):
        raise HTTPException(422, "Các trường biểu mẫu phải là chuỗi.")
    result = {k: str(data.get(k) or "").strip() for k in allowed}
    try:
        result["requestId"] = str(UUID(result["requestId"]))
    except ValueError:
        raise HTTPException(422, "requestId phải là UUID.")
    result["phone"] = phone(result["phone"])
    if not 1 <= len(result["name"]) <= 100 or len(result["email"]) > 254 or len(result["message"]) > 1000:
        raise HTTPException(422, "Tên, email hoặc lời nhắn vượt giới hạn.")
    if result["email"] and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", result["email"]):
        raise HTTPException(422, "Email chưa hợp lệ.")
    result["service"] = result["service"] or "unspecified"
    sources = {"trial_popup", "contact_form"} | ({"manual"} if manual else set())
    if result["source"] not in sources or result["service"] not in SERVICES:
        raise HTTPException(422, "Nguồn hoặc dịch vụ không hợp lệ.")
    if "consent" in data:
        if manual:
            raise HTTPException(422, "Không được ghi nhận checkbox landing thay cho khách qua form nội bộ.")
        result["consent"] = privacy.validate_consent(data["consent"])
    return result

def activity(db, lead, actor, action, details):
    db.add(ContactActivity(contact_id=lead.id, actor_id=actor.id if actor else None,
                           action=action, details_json=json.dumps(details, ensure_ascii=False, default=str)))

def receive(db, data, actor=None):
    data = clean(data, manual=actor is not None)
    key = ("manual:" if actor else "landing:") + data["requestId"]
    digest = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    for attempt in range(5):
        try:
            control = privacy.gate(db)
            if not actor and control.enforced and "consent" not in data:
                raise HTTPException(422, "Cần tải lại form và xác nhận chính sách hiện hành.")
            if "consent" in data:
                privacy.phone_hash(data["phone"])
            previous = db.query(ContactSubmission).filter_by(request_key=key).populate_existing().with_for_update().first()
            if previous:
                if not previous.payload_hash:
                    raise HTTPException(410, "Yêu cầu này đã hết hạn hoặc bị xóa; không phát lại dữ liệu.")
                if previous.payload_hash != digest:
                    raise HTTPException(409, "requestId đã được dùng với nội dung khác.")
                return {"ok": True, "receiptId": previous.id, "duplicate": True}
            lead = db.query(ContactLead).filter_by(phone=data["phone"]).populate_existing().with_for_update().first()
            if lead is None:
                lead = ContactLead(name=data["name"], phone=data["phone"], email=data["email"] or None)
                db.add(lead)
                db.flush()
            else:
                privacy_state = privacy.is_suppressed(db, lead, data["phone"])
                if lead.status in {"done", "uninterested", "converted"} and not lead.deleted_at and not privacy_state.consultation_withdrawn:
                    lead.status = "new"
                lead.version += 1
                lead.received_at = utc_now()
            submission = ContactSubmission(contact_id=lead.id, request_key=key, payload_hash=digest,
                source=data["source"], service=data["service"], payload_json=json.dumps(data, ensure_ascii=False))
            db.add(submission)
            db.flush()
            privacy_state = privacy.record_submission(db, lead, submission, data)
            if privacy_state.consultation_withdrawn:
                lead.status = "done"
                lead.follow_up_at = None
            activity(db, lead, actor, "submission", {"submissionId": submission.id, "source": data["source"]})
            db.commit()
            return {"ok": True, "receiptId": submission.id, "duplicate": False}
        except (IntegrityError, OperationalError) as exc:
            db.rollback()
            if isinstance(exc, OperationalError) and getattr(exc.orig, "args", [None])[0] not in (1205, 1213):
                raise
            if attempt == 4:
                raise HTTPException(503, "Server busy; retry with the same requestId.", headers={"Retry-After":"1"})
            import time, random
            time.sleep(0.02 * (attempt + 1) + random.random() * 0.03)

def item(row):
    return {"id": row.id, "name": row.name, "phone": row.phone, "email": row.email or "",
            "status": row.status, "salesEmployeeId": row.sales_employee_id,
            "followUpAt": utc_iso(row.follow_up_at), "customerId": row.customer_id,
            "version": row.version, "deletedAt": utc_iso(row.deleted_at),
            "createdAt": utc_iso(row.created_at), "receivedAt": utc_iso(row.received_at)}

def get(db, contact_id, lock=False):
    q = db.query(ContactLead).filter_by(id=contact_id)
    row = (q.populate_existing().with_for_update() if lock else q).first()
    if not row:
        raise HTTPException(404, "Không tìm thấy liên hệ.")
    if lock:
        privacy.state(db,row)
    privacy.assert_access(db, row)
    return row

def detail(db, contact_id):
    row = get(db, contact_id)
    result = item(row)
    result["privacy"] = privacy.summary(db, row)
    result["conversionKey"] = row.conversion_key
    result["submissions"] = [{"id": s.id, **json.loads(s.payload_json), "createdAt": utc_iso(s.created_at),
                              "consentEvidence":privacy.evidence(db,s)}
        for s in db.query(ContactSubmission).filter_by(contact_id=row.id).filter(
            ContactSubmission.created_at > utc_now()-privacy.RETENTION,
            ContactSubmission.payload_hash != "").order_by(ContactSubmission.id.desc())]
    result["activities"] = [{"id": a.id, "action": a.action, "details": json.loads(a.details_json),
        "actor": user.display_name if user else "Landing", "createdAt": utc_iso(a.created_at)}
        for a, user in db.query(ContactActivity, User).outerjoin(User, User.id == ContactActivity.actor_id)
        .filter(ContactActivity.contact_id == row.id, ContactActivity.created_at > utc_now()-privacy.RETENTION).order_by(ContactActivity.id.desc())]
    return result

def version(row, payload):
    if payload.get("version") != row.version:
        raise HTTPException(409, "Liên hệ đã thay đổi. Tải lại trước khi lưu.")

def update(db, contact_id, payload, actor, action="update"):
    privacy.gate(db)
    row = get(db, contact_id, True)
    version(row, payload)
    before = item(row)
    if action in {"delete", "restore"}:
        if actor.role not in {"admin", "manager"}:
            raise HTTPException(403, "Chỉ quản lý được xóa hoặc khôi phục.")
        row.deleted_at = utc_now() if action == "delete" else None
    elif action == "note":
        note = str(payload.get("note") or "").strip()
        if not note or len(note) > 4000:
            raise HTTPException(422, "Ghi chú cần có nội dung, tối đa 4000 ký tự.")
        activity(db, row, actor, "note", {"note": note})
    else:
        privacy.assert_access(db, row, processing=True)
        if row.deleted_at:
            raise HTTPException(409, "Hãy khôi phục liên hệ trước khi sửa.")
        for key in ("name", "phone", "email"):
            if key in payload:
                value = str(payload[key] or "").strip()
                if key == "phone":
                    value = phone(value)
                    if os.getenv("GYM_PRIVACY_HMAC_KEY"):
                        privacy.remember_phone(db, row, row.phone)
                        privacy.is_suppressed(db, row, value)
                    if db.query(ContactLead.id).filter(ContactLead.phone == value, ContactLead.id != row.id).first():
                        raise HTTPException(409, "Số này đã thuộc liên hệ khác.")
                if key == "name" and not 1 <= len(value) <= 100:
                    raise HTTPException(422, "Tên không hợp lệ.")
                if key == "email" and (len(value) > 254 or (value and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value))):
                    raise HTTPException(422, "Email không hợp lệ.")
                setattr(row, key, value)
        if "status" in payload:
            if payload["status"] not in STATUSES or payload["status"] == "converted" and row.status != "converted":
                raise HTTPException(422, "Trạng thái không hợp lệ.")
            row.status = payload["status"]
        if "salesEmployeeId" in payload:
            from .members_service import _sales_employee_id
            row.sales_employee_id = _sales_employee_id(db, payload["salesEmployeeId"])
        if "followUpAt" in payload:
            try:
                dt = datetime.fromisoformat(payload["followUpAt"].replace("Z", "+00:00")) if payload["followUpAt"] else None
                if dt and dt.tzinfo is None:
                    raise ValueError()
                row.follow_up_at = dt.astimezone(timezone.utc).replace(tzinfo=None) if dt else None
            except (ValueError, TypeError):
                raise HTTPException(422, "Lịch hẹn phải có múi giờ.")
    row.version += 1
    if privacy.summary(db,row)["consultationWithdrawn"]:
        row.status="done"
        row.follow_up_at=None
    if action != "note":
        activity(db, row, actor, action, {"before": before, "after": item(row)})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Số này đã thuộc liên hệ khác.")
    return detail(db, row.id)

def matches(db, value):
    value = phone(value)
    # Do not normalize or rewrite existing member data.
    rows = db.query(Customer, Person).join(Person, Customer.person_id == Person.id).all()
    result = []
    for customer, person in rows:
        try:
            equal = phone(person.phone) == value
        except HTTPException:
            equal = False
        if equal:
            result.append({"id": customer.id, "code": customer.customer_code, "name": person.display_name, "phone": person.phone})
    return result

def prepare_conversion(db, payload):
    privacy.gate(db)
    if payload.get("contactConversionKey"):
        try:
            UUID(str(payload["contactConversionKey"]))
        except ValueError:
            raise HTTPException(422, "Khóa chuyển đổi phải là UUID.")
    if len(str(payload.get("duplicatePhoneReason") or "")) > 1000:
        raise HTTPException(422, "Lý do tối đa 1000 ký tự.")
    row = get(db, int(payload["sourceContactId"]), True)
    privacy.assert_access(db, row, processing=True)
    if row.customer_id and payload.get("contactConversionKey") and row.conversion_key == payload["contactConversionKey"] and row.conversion_hash == hashlib.sha256(json.dumps(payload,sort_keys=True,default=str).encode()).hexdigest():
        return row
    if row.customer_id:
        raise HTTPException(409, f"Liên hệ đã gắn hội viên #{row.customer_id}.")
    version(row, {"version": payload.get("contactVersion")})
    if row.deleted_at or row.status == "spam":
        raise HTTPException(409, "Hãy khôi phục liên hệ trước khi chuyển đổi.")
    submission = db.query(ContactSubmission).filter_by(id=payload.get("sourceSubmissionId"), contact_id=row.id).first()
    if not submission:
        raise HTTPException(422, "Bản đăng ký gốc không hợp lệ.")
    if not submission.payload_hash or submission.created_at <= utc_now()-privacy.RETENTION:
        raise HTTPException(410, "Bản đăng ký gốc đã hết hạn.")
    original_phone = phone(json.loads(submission.payload_json)["phone"])
    final_phone = phone(payload.get("phone"))
    if original_phone != final_phone and payload.get("confirmedPhone") != final_phone:
        raise HTTPException(409, "Cần xác nhận số điện thoại khác bản đăng ký.")
    if matches(db, final_phone) and not (payload.get("confirmedDuplicatePhone") == final_phone and str(payload.get("duplicatePhoneReason") or "").strip()):
        raise HTTPException(409, "Số điện thoại đã có hội viên. Chọn liên kết hoặc xác nhận tạo riêng và nhập lý do.")
    return row

def finish_conversion(db, row, member, payload, actor):
    row.conversion_key = payload.get("contactConversionKey")
    row.conversion_hash = hashlib.sha256(json.dumps(payload,sort_keys=True,default=str).encode()).hexdigest()
    row.customer_id = member.id
    row.status = "converted"
    row.follow_up_at = None
    row.version += 1
    activity(db, row, actor, "convert", {"customerId": member.id, "phone": member.person.phone,
        "sourceSubmissionId": payload.get("sourceSubmissionId"), "confirmedPhone": payload.get("confirmedPhone"),
        "duplicatePhoneReason": payload.get("duplicatePhoneReason")})
def notification_items(db, user_id):
    user = db.get(User, user_id) if user_id else None
    if not user or user.role not in ROLES:
        return []
    rows = privacy.live_query(db.query(ContactSubmission, ContactLead).join(ContactLead, ContactLead.id == ContactSubmission.contact_id)).filter(
        ContactLead.deleted_at.is_(None), ContactLead.status != "spam", ContactSubmission.payload_hash != "",
        ContactSubmission.created_at > utc_now()-privacy.RETENTION).order_by(ContactSubmission.id.desc()).all()
    rows = [(s,r) for s,r in rows if privacy.summary(db,r)["consultationAllowed"]]
    result = [{"id": f"contact-submission-{s.id}", "type":"contact_submission", "severity":"info",
        "contactId": r.id, "memberName": r.name, "title":"Đăng ký tư vấn mới", "description":s.service,
        "sortDate":utc_iso(s.created_at), "sortRank":-s.id} for s,r in rows]
    for r in privacy.live_query(db.query(ContactLead)).filter(ContactLead.deleted_at.is_(None), ContactLead.follow_up_at <= utc_now(),
                                         ContactLead.status.in_(("new","contacting","appointment"))):
        if not privacy.summary(db,r)["consultationAllowed"]:
            continue
        result.insert(0, {"id":f"contact-followup-{r.id}-{r.follow_up_at.isoformat()}", "type":"contact_followup",
            "severity":"warning","contactId":r.id,"memberName":r.name,"title":"Đến hạn liên hệ",
            "description":utc_iso(r.follow_up_at),"sortDate":utc_iso(r.follow_up_at),"sortRank":0})
    return result
