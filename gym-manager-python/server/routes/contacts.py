import hmac
import os
from fastapi import APIRouter, Depends, HTTPException, Request, Response, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session
from ..database import get_db
from ..dependencies import require_roles
from ..models import ContactLead, ContactSubmission, Customer
from ..timeutils import utc_now
from ..services import contacts_service as service
from ..services import privacy_service as privacy

router = APIRouter()
staff = require_roles("admin", "manager", "receptionist")

@router.post("/api/integrations/landing/contacts")
async def receive(request: Request, response: Response, db: Session = Depends(get_db)):
    expected = os.getenv("GYM_LANDING_API_TOKEN", "").strip()
    if len(expected) < 32:
        raise HTTPException(503, "API tiếp nhận chưa được cấu hình.")
    if not hmac.compare_digest(request.headers.get("authorization", ""), "Bearer " + expected):
        raise HTTPException(401, "Token không hợp lệ.")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 16384:
            raise HTTPException(413, "Biểu mẫu vượt giới hạn.")
    import json
    try:
        data = json.loads(body)
        if not isinstance(data, dict):
            raise ValueError()
    except (ValueError, UnicodeError):
        raise HTTPException(422, "JSON không hợp lệ.")
    result = service.receive(db, data)
    response.status_code = 200 if result["duplicate"] else 201
    return result

@router.get("/api/contacts")
def listing(q: str = "", status: str = "", source: str = "", serviceCode: str = "",
            salesEmployeeId: int | None = None, trash: bool = False, overdue: bool = False,
            dateFrom: str = "", dateTo: str = "", page: int = Query(1, ge=1),
            pageSize: int = Query(20, ge=1, le=100),
            user=Depends(staff), db: Session = Depends(get_db)):
    query = privacy.live_query(db.query(ContactLead))
    query = query.filter(ContactLead.deleted_at.is_not(None) if trash else ContactLead.deleted_at.is_(None))
    if q:
        query = query.filter(or_(ContactLead.name.contains(q), ContactLead.phone.contains(q), ContactLead.email.contains(q)))
    if status:
        query = query.filter(ContactLead.status == status)
    if salesEmployeeId is not None:
        query = query.filter(ContactLead.sales_employee_id == salesEmployeeId)
    if source or serviceCode:
        sub = db.query(ContactSubmission.id).filter(ContactSubmission.contact_id == ContactLead.id)
        if source:
            sub = sub.filter(ContactSubmission.source == source)
        if serviceCode:
            sub = sub.filter(ContactSubmission.service == serviceCode)
        query = query.filter(sub.exists())
    if overdue:
        query = query.filter(ContactLead.follow_up_at <= utc_now(), ContactLead.status.in_(("new", "contacting", "appointment")))
    if dateFrom or dateTo:
        from datetime import date, timedelta
        from ..timeutils import vietnam_day_utc_bounds
        try:
            if dateFrom:
                query = query.filter(ContactLead.received_at >= vietnam_day_utc_bounds(date.fromisoformat(dateFrom))[0])
            if dateTo:
                query = query.filter(ContactLead.received_at < vietnam_day_utc_bounds(date.fromisoformat(dateTo))[1])
        except ValueError:
            raise HTTPException(422, "Ngày không hợp lệ.")
    total = query.count()
    rows = query.order_by(ContactLead.received_at.desc(), ContactLead.id.desc()).offset((page-1)*pageSize).limit(pageSize).all()
    items = []
    for row in rows:
        data = service.item(row)
        data["privacy"] = privacy.summary(db,row)
        submissions = db.query(ContactSubmission).filter_by(contact_id=row.id).filter(
            ContactSubmission.created_at > utc_now()-privacy.RETENTION, ContactSubmission.payload_hash != "")
        latest = submissions.order_by(ContactSubmission.id.desc()).first()
        data.update(submissionCount=submissions.count(), source=latest.source if latest else "manual",
                    service=latest.service if latest else "unspecified")
        items.append(data)
    return {"items": items, "total": total, "page": page, "pageSize": pageSize}

@router.get("/api/contacts/summary")
def summary(user=Depends(staff), db: Session = Depends(get_db)):
    query = privacy.live_query(db.query(ContactLead)).filter(ContactLead.deleted_at.is_(None))
    return {"newCount": query.filter(ContactLead.status == "new").count(),
            "dueCount": query.filter(ContactLead.follow_up_at <= utc_now(), ContactLead.status.in_(("new","contacting","appointment"))).count()}

@router.get("/api/contacts/member-candidates")
def candidates(phone: str, user=Depends(staff), db: Session = Depends(get_db)):
    return {"items": service.matches(db, phone)}

@router.post("/api/contacts")
def create(payload: dict, user=Depends(staff), db: Session = Depends(get_db)):
    return service.receive(db, {**payload, "source": "manual"}, user)

@router.get("/api/contacts/{contact_id}")
def detail(contact_id: int, user=Depends(staff), db: Session = Depends(get_db)):
    return service.detail(db, contact_id)

@router.patch("/api/contacts/{contact_id}")
def update(contact_id: int, payload: dict, user=Depends(staff), db: Session = Depends(get_db)):
    return service.update(db, contact_id, payload, user)

@router.delete("/api/contacts/{contact_id}")
def delete(contact_id: int, payload: dict, user=Depends(staff), db: Session = Depends(get_db)):
    return service.update(db, contact_id, payload, user, "delete")

@router.post("/api/contacts/{contact_id}/restore")
def restore(contact_id: int, payload: dict, user=Depends(staff), db: Session = Depends(get_db)):
    return service.update(db, contact_id, payload, user, "restore")

@router.post("/api/contacts/{contact_id}/notes")
def note(contact_id: int, payload: dict, user=Depends(staff), db: Session = Depends(get_db)):
    return service.update(db, contact_id, payload, user, "note")

@router.post("/api/contacts/{contact_id}/link-member")
def link(contact_id: int, payload: dict, user=Depends(staff), db: Session = Depends(get_db)):
    privacy.gate(db)
    row = service.get(db, contact_id, True)
    privacy.assert_access(db,row,processing=True)
    service.version(row, payload)
    if row.deleted_at or row.status == "spam" or row.customer_id:
        raise HTTPException(409, "Liên hệ không thể liên kết ở trạng thái hiện tại.")
    member = db.get(Customer, payload.get("customerId"))
    if not member:
        raise HTTPException(404, "Không tìm thấy hội viên.")
    if member.id not in {r["id"] for r in service.matches(db, payload.get("phone", row.phone))}:
        raise HTTPException(409, "Hội viên không khớp số điện thoại đã chọn.")
    service.finish_conversion(db, row, member, payload, user)
    db.commit()
    return service.detail(db, row.id)
