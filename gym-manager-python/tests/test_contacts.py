import json, os, tempfile
from pathlib import Path
from uuid import uuid4
import pytest
from fastapi import HTTPException, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
os.environ.setdefault("GYM_ENV","test")
os.environ.setdefault("GYM_DATABASE_PATH",str(Path(tempfile.mkdtemp())/"bootstrap.sqlite3"))
from server.database import Base,get_db
from server.models import ContactLead,ContactSubmission,Customer,User
from server.services import contacts_service as s

@pytest.fixture
def db(tmp_path):
    engine=create_engine("sqlite:///"+str(tmp_path/"db.sqlite"),connect_args={"check_same_thread":False})
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as session: yield session
    engine.dispose()

def data(**kw):
    return {**dict(requestId=str(uuid4()),name="Khách thử",phone="0901234567",email="",message="Tư vấn",source="contact_form",service="gym"),**kw}

def user(db,role="admin"):
    u=User(username=str(uuid4()),display_name="Test",password_hash="unused",role=role)
    db.add(u);db.commit()
    return u

def test_ingest(db):
    p=data()
    assert not s.receive(db,p)["duplicate"]
    assert s.receive(db,p)["duplicate"]
    with pytest.raises(HTTPException): s.receive(db,{**p,"name":"Different"})
    s.receive(db,data(phone="+84 901 234 567"))
    assert db.query(ContactLead).count()==1
    assert db.query(ContactSubmission).count()==2
    r=db.query(ContactLead).one()
    r.name="Edited";r.status="done";db.commit()
    s.receive(db,data())
    assert r.name=="Edited" and r.status=="new"
    u=user(db)
    s.update(db,r.id,{"version":r.version},u,"delete")
    s.receive(db,data())
    assert r.deleted_at is not None
    s.update(db,r.id,{"version":r.version},u,"restore")
    r.status="spam";db.commit()
    s.receive(db,data())
    assert r.status=="spam"

def test_permissions_versions_and_alerts(db):
    s.receive(db,data())
    r=db.query(ContactLead).one()
    u=user(db,"receptionist")
    with pytest.raises(HTTPException) as e: s.update(db,r.id,{"version":r.version},u,"delete")
    assert e.value.status_code==403
    with pytest.raises(HTTPException) as e: s.update(db,r.id,{"version":99},u)
    assert e.value.status_code==409
    assert len(s.notification_items(db,u.id))==1
    assert s.notification_items(db,user(db,"coach").id)==[]

def test_conversion_and_rollback(db):
    from server.services.members_service import create_member
    s.receive(db,data())
    r=db.query(ContactLead).one();sub=db.query(ContactSubmission).one();u=user(db)
    p=dict(sourceContactId=r.id,sourceSubmissionId=sub.id,contactVersion=r.version,name=r.name,phone="0909999999")
    with pytest.raises(HTTPException): create_member(db,p,u)
    with pytest.raises(HTTPException): create_member(db,{**p,"confirmedPhone":p["phone"],"membership":{"planId":999999}},u)
    db.rollback()
    assert db.query(Customer).count()==0 and r.customer_id is None
    p["confirmedPhone"]=p["phone"]
    result=create_member(db,p,u)
    assert r.customer_id==result["id"] and r.status=="converted"
    assert json.loads(sub.payload_json)["phone"]=="0901234567"
    with pytest.raises(HTTPException): create_member(db,p,u)
    assert db.query(Customer).count()==1
    s.receive(db,data(phone="0908888888"))
    other=db.query(ContactLead).filter_by(phone="0908888888").one()
    p.update(sourceContactId=other.id,sourceSubmissionId=db.query(ContactSubmission).filter_by(contact_id=other.id).one().id,contactVersion=other.version)
    with pytest.raises(HTTPException): create_member(db,p,u)
    create_member(db,{**p,"confirmedDuplicatePhone":p["phone"],"duplicatePhoneReason":"Shared family"},u)
    assert db.query(Customer).count()==2

def test_http_contract(db,monkeypatch):
    from server.routes.contacts import router
    from server.middleware.request_security import RequestSecurityMiddleware
    app=FastAPI();app.add_middleware(RequestSecurityMiddleware);app.include_router(router)
    app.dependency_overrides[get_db]=lambda:db
    client=TestClient(app);path="/api/integrations/landing/contacts"
    monkeypatch.setenv("GYM_LANDING_API_TOKEN","t"*40)
    assert client.post(path,json=data()).status_code==401
    headers={"Authorization":"Bearer "+"t"*40};p=data()
    assert client.post(path,json=p,headers=headers).status_code==201
    assert client.post(path,json=p,headers=headers).status_code==200
    assert client.post(path,json={**p,"name":"Different"},headers=headers).status_code==409
    assert client.post(path,content="x"*17000,headers=headers).status_code==413
    assert client.post(path,json=data(source="manual"),headers=headers).status_code==422


def test_conversion_retry_same_key_is_idempotent(db):
    from server.services.members_service import create_member
    s.receive(db,data())
    r=db.query(ContactLead).one()
    p=dict(sourceContactId=r.id,sourceSubmissionId=db.query(ContactSubmission).one().id,
           contactVersion=r.version,contactConversionKey=str(uuid4()),name=r.name,phone=r.phone)
    u=user(db)
    first=create_member(db,p,u)
    assert create_member(db,p,u)["id"]==first["id"]
    assert db.query(Customer).count()==1
    with pytest.raises(HTTPException):
        create_member(db,{**p,"name":"changed"},u)

def test_additive_migration_is_repeatable_and_rejects_drift(db):
    from server.migrate_contacts import migrate
    assert len(migrate(db.get_bind()))==3
    assert len(migrate(db.get_bind()))==3
    from sqlalchemy import text
    db.execute(text("ALTER TABLE contact_leads ADD COLUMN unexpected TEXT"))
    db.commit()
    with pytest.raises(RuntimeError):
        migrate(db.get_bind())

def test_staff_routes_reject_coach_and_require_session(db):
    from server.routes.contacts import router
    from server.dependencies import current_user
    app=FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db]=lambda:db
    client=TestClient(app)
    assert client.get("/api/contacts").status_code==401
    coach=user(db,"coach")
    app.dependency_overrides[current_user]=lambda:coach
    for url in ("/api/contacts","/api/contacts/summary","/api/contacts/member-candidates?phone=0901234567"):
        assert client.get(url).status_code==403
    receptionist=user(db,"receptionist")
    app.dependency_overrides[current_user]=lambda:receptionist
    assert client.get("/api/contacts").status_code==200
    receipt=client.post("/api/contacts",json=data(source="manual"))
    assert receipt.status_code==200
    row=db.query(ContactLead).one()
    assert client.request("DELETE",f"/api/contacts/{row.id}",json={"version":row.version}).status_code==403
