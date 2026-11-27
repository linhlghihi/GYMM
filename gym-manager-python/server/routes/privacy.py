"""Staff session + existing Origin/CSRF middleware, never the landing API token."""
import json
from fastapi import APIRouter, Depends, Query, HTTPException, Response
from sqlalchemy.orm import Session
from ..database import get_db
from ..dependencies import require_roles
from ..models import PrivacyRequest, PrivacyPolicy, PrivacyAudit, PrivacyHold
from ..services import privacy_service as service
from ..timeutils import utc_iso, utc_now

router=APIRouter(prefix="/api/privacy",tags=["privacy"])
staff=require_roles("admin","manager","receptionist")
manager=require_roles("admin","manager")


def no_store(response:Response):
    response.headers["Cache-Control"]="no-store, private"
    response.headers["Pragma"]="no-cache"


@router.post("/contacts/{contact_id}/requests")
def create(contact_id:int,payload:dict,response:Response,user=Depends(staff),db:Session=Depends(get_db)):
    no_store(response)
    return service.create_request(db,contact_id,payload,user)


@router.get("/requests")
def listing(response:Response,status:str="",overdue:bool=False,page:int=Query(1,ge=1),
            pageSize:int=Query(20,ge=1,le=100),user=Depends(staff),db:Session=Depends(get_db)):
    no_store(response)
    q=db.query(PrivacyRequest)
    if user.role not in service.MANAGERS:
        q=q.filter(PrivacyRequest.assigned_to==user.id)
    if status:
        q=q.filter(PrivacyRequest.status==status)
    if overdue:
        q=q.filter(PrivacyRequest.due_at<utc_now(),PrivacyRequest.status.notin_(("completed","rejected")))
    total=q.count()
    return {"total":total,"items":[service.request_item(r) for r in q.order_by(PrivacyRequest.due_at,PrivacyRequest.id)
                                    .offset((page-1)*pageSize).limit(pageSize)]}


@router.patch("/requests/{request_id}")
def transition(request_id:int,payload:dict,response:Response,user=Depends(staff),db:Session=Depends(get_db)):
    no_store(response)
    return service.transition(db,request_id,payload,user)


@router.post("/requests/{request_id}/fulfill")
def fulfill(request_id:int,payload:dict,response:Response,user=Depends(staff),db:Session=Depends(get_db)):
    no_store(response)
    return service.fulfill(db,request_id,payload,user)


@router.get("/policies/{version}")
def policy(version:str,user=Depends(staff),db:Session=Depends(get_db)):
    row=db.get(PrivacyPolicy,version)
    if not row:
        raise HTTPException(404,"Không tìm thấy phiên bản chính sách.")
    return {"version":row.version,"hash":row.content_hash,"content":json.loads(row.content_json)}


@router.post("/contacts/{contact_id}/holds")
def hold(contact_id:int,payload:dict,user=Depends(manager),db:Session=Depends(get_db)):
    return service.add_hold(db,contact_id,payload,user)


@router.post("/holds/{hold_id}/release")
def release(hold_id:int,user=Depends(manager),db:Session=Depends(get_db)):
    return service.release_hold(db,hold_id,user)


@router.get("/contacts/{contact_id}/audit")
def audit(contact_id:int,response:Response,user=Depends(manager),db:Session=Depends(get_db)):
    no_store(response)
    service.lead_for_request(db,contact_id)
    return {"events":[{"id":r.id,"action":r.action,"actorId":r.actor_id,"requestId":r.request_id,"at":utc_iso(r.created_at)}
                     for r in db.query(PrivacyAudit).filter_by(contact_id=contact_id).order_by(PrivacyAudit.id)],
            "holds":[{"id":r.id,"reasonCode":r.reason_code,"reference":r.reference,"createdBy":r.created_by,
                      "expiresAt":utc_iso(r.expires_at),"releasedAt":utc_iso(r.released_at)}
                     for r in db.query(PrivacyHold).filter_by(contact_id=contact_id)]}
