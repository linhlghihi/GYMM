"""Synthetic-only privacy tests. Optional MySQL URL must point to localhost.

Each MySQL test creates/drops its own privacy_test_<uuid> database, never a fixture
copied from production. SQLite always uses pytest's temporary directory.
"""
import hashlib
import json
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet, InvalidToken
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

os.environ.setdefault("GYM_ENV","test")
os.environ.setdefault("GYM_DATABASE_PATH",str(Path(tempfile.mkdtemp(prefix="pulsefit-privacy-bootstrap-"))/"bootstrap.sqlite3"))
from server.database import Base, get_db
from server.models import (User, ContactLead, ContactSubmission, ContactActivity, ContactConsent, ContactPrivacy,
                           PrivacyControl, PrivacyRequest, PrivacyAudit, PrivacyPolicy, PrivacyIdentity,
                           PrivacySuppression, Customer, Person, AlertRead)
from server.services import contacts_service as contacts, privacy_service as p, privacy_retention as retention
from server.privacy_crypto import encrypt_backup, decrypt_backup, read_journal
from server.timeutils import utc_now


@pytest.fixture
def db(tmp_path,monkeypatch):
    monkeypatch.setenv("GYM_PRIVACY_HMAC_KEY","synthetic-test-key-only-"+"x"*40)
    monkeypatch.setenv("GYM_PRIVACY_BACKUP_KEY",Fernet.generate_key().decode())
    monkeypatch.setenv("GYM_PRIVACY_JOURNAL_DIR",str(tmp_path/"journal"))
    monkeypatch.setenv("GYM_PRIVACY_BACKUP_RETENTION_DAYS","7")
    monkeypatch.setenv("GYM_PRIVACY_ENFORCE_CONSENT","false")
    mysql=os.getenv("PRIVACY_TEST_MYSQL_URL")
    admin=None
    if mysql:
        url=make_url(mysql)
        assert url.host in {"127.0.0.1","localhost"}, "Only local disposable databases are allowed"
        name="privacy_test_"+uuid4().hex
        admin=create_engine(url.set(database=None))
        with admin.begin() as c:
            c.execute(text(f"CREATE DATABASE `{name}` CHARACTER SET utf8mb4"))
        engine=create_engine(url.set(database=name))
    else:
        engine=create_engine("sqlite:///"+str(tmp_path/"test.sqlite"),connect_args={"check_same_thread":False})
        @event.listens_for(engine,"connect")
        def fk(conn,record):conn.execute("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(engine)
    factory=sessionmaker(bind=engine)
    with factory() as session:
        session.add(PrivacyControl(id=1,enforced=False));session.commit()
        yield session
    engine.dispose()
    if admin:
        with admin.begin() as c:c.execute(text(f"DROP DATABASE `{name}`"))
        admin.dispose()


def user(db,role="admin"):
    row=User(username=uuid4().hex,display_name="Synthetic Staff",password_hash="unused",role=role,is_active=True)
    db.add(row);db.commit();return row


def payload(**kwargs):
    return {"requestId":str(uuid4()),"name":"Synthetic Contact","phone":"0901234567","email":"fake@example.test",
            "message":"synthetic-private-note","source":"contact_form","service":"gym",
            "consent":{"noticeVersion":p.CURRENT_VERSION,"consultation":True,"adultOrGuardian":True,"marketingZalo":True},
            **kwargs}


def intake(db,**kwargs):
    data=payload(**kwargs);result=contacts.receive(db,data)
    sub=db.get(ContactSubmission,result["receiptId"])
    return db.get(ContactLead,sub.contact_id),sub,data


def verified(db,lead,actor,kind="withdraw",purpose="all"):
    req=p.create_request(db,lead.id,{"requestId":str(uuid4()),"kind":kind,"purpose":purpose,"channel":"phone"},actor)
    return p.transition(db,req["id"],{"version":req["version"],"action":"verify","method":"callback_registered_phone",
                                       "identityConfirmed":True},actor)


def fulfill(db,req,actor,**kwargs):
    return p.fulfill(db,req["id"],{"version":req["version"],**kwargs},actor)


def test_consent_snapshot_retry_and_legacy(db):
    lead,sub,data=intake(db)
    consent=db.get(ContactConsent,sub.id); policy=db.get(PrivacyPolicy,p.CURRENT_VERSION)
    assert consent.marketing_state=="pending_verification"
    assert consent.policy_hash==hashlib.sha256(policy.content_json.encode()).hexdigest()
    assert "rendered" in json.loads(policy.content_json)
    assert consent.recorded_at==sub.created_at
    expiry=db.get(ContactPrivacy,lead.id).expires_at
    assert contacts.receive(db,data)["duplicate"] is True
    assert db.get(ContactPrivacy,lead.id).expires_at==expiry
    changed={**data,"consent":{**data["consent"],"marketingZalo":False}}
    with pytest.raises(HTTPException) as e:contacts.receive(db,changed)
    assert e.value.status_code==409
    db.rollback()
    old=payload(phone="0902222222");old.pop("consent")
    result=contacts.receive(db,old)
    legacy=db.get(ContactSubmission,result["receiptId"])
    assert p.evidence(db,legacy)["state"]=="legacy_unverified"
    assert db.get(ContactConsent,legacy.id) is None
    assert p.summary(db,lead)["marketingSendAllowed"] is False


@pytest.mark.parametrize("consent",[None,[],{},True,
    {"noticeVersion":p.CURRENT_VERSION,"consultation":1,"adultOrGuardian":True,"marketingZalo":False},
    {"noticeVersion":p.CURRENT_VERSION,"consultation":True,"adultOrGuardian":True,"marketingZalo":"false"},
    {"noticeVersion":"old","consultation":True,"adultOrGuardian":True,"marketingZalo":False},
    {"noticeVersion":p.CURRENT_VERSION,"consultation":True,"adultOrGuardian":True,"marketingZalo":False,"extra":True},
    {"noticeVersion":p.CURRENT_VERSION,"consultation":False,"adultOrGuardian":True,"marketingZalo":False},
    {"noticeVersion":p.CURRENT_VERSION,"consultation":True,"adultOrGuardian":False,"marketingZalo":False}])
def test_strict_consent_types(db,consent):
    with pytest.raises(HTTPException) as e:contacts.receive(db,payload(consent=consent))
    assert e.value.status_code==422 and db.query(ContactLead).count()==0


def test_enforcement_is_opt_in_and_latched(db,monkeypatch):
    old=payload();old.pop("consent")
    contacts.receive(db,old)
    monkeypatch.setenv("GYM_PRIVACY_ENFORCE_CONSENT","true")
    with pytest.raises(HTTPException) as e:contacts.receive(db,old)
    assert e.value.status_code==422
    db.rollback()
    intake(db,phone="0902222222")
    monkeypatch.setenv("GYM_PRIVACY_ENFORCE_CONSENT","false")
    with pytest.raises(HTTPException):contacts.receive(db,old)
    db.rollback()
    assert db.get(PrivacyControl,1).enforced
    # Staff cannot fabricate the browser checkbox evidence.
    with pytest.raises(HTTPException):contacts.receive(db,payload(source="manual"),user(db))


def test_workflow_permissions_verification_assignment_and_idempotency(db):
    lead,_,_=intake(db);admin=user(db);reception=user(db,"receptionist");other=user(db,"receptionist")
    data={"requestId":str(uuid4()),"kind":"export","channel":"email"}
    req=p.create_request(db,lead.id,data,reception)
    assert p.create_request(db,lead.id,data,reception)["id"]==req["id"]
    with pytest.raises(HTTPException):p.create_request(db,lead.id,{**data,"kind":"erase"},reception)
    db.rollback()
    with pytest.raises(HTTPException):fulfill(db,req,admin)
    db.rollback()
    with pytest.raises(HTTPException):p.transition(db,req["id"],{"version":req["version"],"action":"acknowledge"},other)
    db.rollback()
    req=p.transition(db,req["id"],{"version":req["version"],"action":"verify","method":"reply_registered_email","identityConfirmed":True},reception)
    with pytest.raises(HTTPException) as e:fulfill(db,req,reception)
    assert e.value.status_code==403
    db.rollback()
    result=fulfill(db,req,admin)
    assert result["data"]["contact"]["name"]==lead.name
    assert result["request"]["status"]=="completed"
    assert db.query(PrivacyAudit).filter_by(action="fulfilled_export").count()==1
    assert req["responseDueAt"]<req["dueAt"]


@pytest.mark.parametrize("purpose",["consultation","marketing","all"])
def test_withdraw_and_resubmit_never_reenable(db,purpose):
    lead,sub,data=intake(db);admin=user(db)
    deadline=db.get(ContactPrivacy,lead.id).expires_at
    req=verified(db,lead,admin,purpose=purpose);fulfill(db,req,admin)
    intake(db)
    state=db.get(ContactPrivacy,lead.id)
    if purpose in {"consultation","all"}:
        assert state.consultation_withdrawn and lead.status=="done" and state.expires_at==deadline
        assert contacts.notification_items(db,admin.id)==[]
        with pytest.raises(HTTPException):contacts.update(db,lead.id,{"version":lead.version,"status":"new"},admin)
        db.rollback()
    if purpose in {"marketing","all"}:
        assert state.marketing_withdrawn
        assert all(r.marketing_state=="withdrawn" for r in db.query(ContactConsent))
    assert p.summary(db,lead)["marketingSendAllowed"] is False
    assert read_journal()[0]


def test_withdrawal_fails_closed_if_journal_unavailable(db,monkeypatch):
    lead,_,_=intake(db);admin=user(db);req=verified(db,lead,admin)
    monkeypatch.delenv("GYM_PRIVACY_JOURNAL_DIR")
    with pytest.raises(RuntimeError):fulfill(db,req,admin)
    db.rollback()
    assert not db.get(ContactPrivacy,lead.id).consultation_withdrawn
    assert db.get(PrivacyRequest,req["id"]).status=="verified"


def test_internal_correction_does_not_renew_or_rewrite_evidence(db):
    lead,sub,data=intake(db);admin=user(db)
    expiry=db.get(ContactPrivacy,lead.id).expires_at
    req=verified(db,lead,admin,kind="correct")
    fulfill(db,req,admin,changes={"phone":"0909999999","name":"Corrected Synthetic"})
    assert lead.phone=="0909999999" and json.loads(sub.payload_json)["phone"]==data["phone"]
    assert db.get(ContactPrivacy,lead.id).expires_at==expiry
    req=verified(db,lead,admin);fulfill(db,req,admin)
    other,_,_=intake(db,phone=data["phone"])
    assert other.id!=lead.id and db.get(ContactPrivacy,other.id).consultation_withdrawn


def test_retention_independent_deadlines_dryrun_and_hold(db):
    lead,old,_=intake(db);admin=user(db)
    old.created_at=utc_now()-timedelta(days=91)
    evidence=db.get(ContactConsent,old.id);evidence.expires_at=utc_now()-timedelta(days=1)
    activity=db.query(ContactActivity).filter_by(contact_id=lead.id).one()
    activity.created_at=old.created_at;activity.details_json=json.dumps({"note":"old-sensitive"})
    db.commit()
    intake(db)
    plan=retention.plan(db)
    assert plan["leads"]==[] and plan["submissions"]==[old.id] and plan["activities"]==[activity.id]
    assert "old-sensitive" in activity.details_json
    hold=p.add_hold(db,lead.id,{"reasonCode":"dispute","reference":"CASE-001","expiresAt":(utc_now()+timedelta(days=3)).isoformat()+"Z"},admin)
    from server.models import PrivacyHold
    db.get(PrivacyHold,hold["id"]).created_at=old.created_at;db.commit()
    with pytest.raises(HTTPException):retention.apply_plan(db,plan["digest"])
    db.rollback()
    assert retention.plan(db)["held"]==[lead.id]
    p.release_hold(db,hold["id"],admin)
    retention.apply_plan(db,retention.plan(db)["digest"])
    db.expire_all()
    assert old.payload_json=="{}" and old.payload_hash=="" and activity.details_json=="{}"
    assert db.get(ContactConsent,old.id) is None
    assert db.get(PrivacyHold,hold["id"]).reference=="erased"
    assert lead.phone=="0901234567" and len(contacts.detail(db,lead.id)["submissions"])==1


def test_erase_scope_hold_and_all_pii_surfaces(db):
    from server.services.members_service import create_member
    lead,sub,_=intake(db);admin=user(db)
    # Real member record remains even if the source lead is erased.
    member=create_member(db,{"name":"Synthetic Member","phone":lead.phone},admin)
    lead.customer_id=member["id"]
    db.add(ContactActivity(contact_id=lead.id,actor_id=admin.id,action="note",details_json='{"note":"sensitive"}'))
    db.add(AlertRead(user_id=admin.id,alert_key=f"contact-submission-{sub.id}",read_at=utc_now()));db.commit()
    req=verified(db,lead,admin,kind="erase")
    reception=user(db,"receptionist")
    with pytest.raises(HTTPException):fulfill(db,req,reception)
    db.rollback()
    hold=p.add_hold(db,lead.id,{"reasonCode":"legal_obligation","reference":"CASE-002","expiresAt":(utc_now()+timedelta(days=1)).isoformat()+"Z"},admin)
    result=fulfill(db,req,admin);assert result["blockedByHold"]
    p.release_hold(db,hold["id"],admin)
    fulfill(db,result["request"],admin)
    db.expire_all()
    assert lead.phone.startswith("~erased:") and lead.email is None and lead.customer_id is None
    assert sub.payload_json=="{}" and db.query(ContactConsent).count()==0
    assert all(a.details_json=="{}" for a in db.query(ContactActivity))
    assert db.query(AlertRead).count()==0
    assert db.get(Customer,member["id"]).person.display_name=="Synthetic Member"
    with pytest.raises(HTTPException) as e:contacts.detail(db,lead.id)
    assert e.value.status_code==410


def test_legacy_expiry_no_backfill(db):
    lead=ContactLead(name="Old Synthetic",phone="0901111111",created_at=utc_now()-timedelta(days=91))
    db.add(lead);db.commit()
    assert p.summary(db,lead)["basis"]=="legacy_unverified"
    plan=retention.plan(db);assert plan["leads"]==[lead.id]
    retention.apply_plan(db,plan["digest"])
    assert db.query(ContactConsent).count()==0 and lead.phone.startswith("~erased:")


def test_legacy_transition_renewal_is_not_consent_and_manual_does_not_renew(db):
    lead=ContactLead(name="Legacy Synthetic",phone="0901234567",created_at=utc_now()-timedelta(days=150))
    db.add(lead);db.commit()
    data=payload();data.pop("consent")
    contacts.receive(db,data)
    state=db.get(ContactPrivacy,lead.id)
    assert state.basis=="legacy_unverified" and state.expires_at>utc_now()+timedelta(days=89)
    assert db.query(ContactConsent).count()==0
    expires=state.expires_at
    contacts.receive(db,data)
    assert state.expires_at==expires
    manual={**data,"requestId":str(uuid4()),"source":"manual"}
    contacts.receive(db,manual,user(db))
    assert state.expires_at==expires and not p.summary(db,lead)["marketingSendAllowed"]


def test_journal_preserves_enforcement_and_rejects_wrong_suppression_key(db,monkeypatch):
    intake(db)
    monkeypatch.setenv("GYM_PRIVACY_ENFORCE_CONSENT","true")
    p.gate(db);db.commit()
    monkeypatch.setenv("GYM_PRIVACY_ENFORCE_CONSENT","false")
    control=db.get(PrivacyControl,1);control.enforced=False;db.commit()
    digest=read_journal()[1]
    retention.replay(db,digest)
    assert db.get(PrivacyControl,1).enforced
    control.key_fingerprint=None;db.commit()
    monkeypatch.setenv("GYM_PRIVACY_HMAC_KEY","different-key-"*5)
    with pytest.raises(RuntimeError):retention.replay(db,digest)
    db.rollback()


def test_expired_hold_is_purged_and_blocked_ordinary_read(db):
    lead,_,_=intake(db);admin=user(db)
    state=db.get(ContactPrivacy,lead.id);state.expires_at=utc_now()-timedelta(seconds=1);db.commit()
    hold=p.add_hold(db,lead.id,{"reasonCode":"verified_request","reference":"CASE-003","expiresAt":(utc_now()+timedelta(days=1)).isoformat()+"Z"},admin)
    with pytest.raises(HTTPException):contacts.detail(db,lead.id)
    db.rollback()
    assert p.live_query(db.query(ContactLead)).count()==0
    req=verified(db,lead,admin,kind="access")
    assert fulfill(db,req,admin)["data"]["contact"]["phone"]==lead.phone
    plan=retention.plan(db,utc_now()+timedelta(days=2));assert plan["leads"]==[lead.id]
    # Move hold expiry for real apply: synthetic clock advancement only.
    from server.models import PrivacyHold
    db.get(PrivacyHold,hold["id"]).expires_at=utc_now()-timedelta(seconds=1);db.commit()
    retention.apply_plan(db,retention.plan(db)["digest"])
    assert db.get(ContactPrivacy,lead.id).purged_at


def test_http_roles_token_and_csrf(db,monkeypatch):
    from server.routes.privacy import router
    from server.routes.contacts import router as contacts_router
    from server.dependencies import current_user
    from server.middleware.request_security import RequestSecurityMiddleware
    lead,_,_=intake(db)
    app=FastAPI();app.add_middleware(RequestSecurityMiddleware);app.include_router(router);app.include_router(contacts_router)
    app.dependency_overrides[get_db]=lambda:db
    client=TestClient(app)
    assert client.get("/api/privacy/requests",headers={"Authorization":"Bearer landing-token"}).status_code==401
    coach=user(db,"coach");app.dependency_overrides[current_user]=lambda:coach
    assert client.get("/api/privacy/requests").status_code==403
    receptionist=user(db,"receptionist");app.dependency_overrides[current_user]=lambda:receptionist
    client.cookies.set("gym_session","synthetic-session")
    data={"requestId":str(uuid4()),"kind":"withdraw","channel":"phone"}
    from server.config import settings
    origin=settings.allowed_origins[0]
    route=f"/api/privacy/contacts/{lead.id}/requests"
    assert client.post(route,json=data,headers={"Origin":origin}).status_code==403
    client.cookies.set("gym_csrf","synthetic-csrf")
    response=client.post(route,json=data,headers={"Origin":origin,"X-CSRF-Token":"synthetic-csrf"})
    assert response.status_code==200 and "no-store" in response.headers["Cache-Control"]
    assert client.post(f"/api/privacy/contacts/{lead.id}/holds",json={},headers={"Origin":origin,"X-CSRF-Token":"synthetic-csrf"}).status_code==403


def test_key_removal_rotation_and_policy_mutation_fail_closed(db,monkeypatch):
    lead,_,_=intake(db)
    monkeypatch.delenv("GYM_PRIVACY_HMAC_KEY")
    old=payload();old.pop("consent")
    with pytest.raises(HTTPException):contacts.receive(db,old)
    db.rollback()
    monkeypatch.setenv("GYM_PRIVACY_HMAC_KEY","different"*8)
    with pytest.raises(HTTPException):contacts.receive(db,payload())
    db.rollback()


def test_additive_migration_preserves_data_and_repeats(db):
    from server.migrate_privacy import migrate,MODELS
    lead,_,_=intake(db)
    db.commit()
    names={m.__tablename__ for m in MODELS}
    # Simulate the actual pre-privacy schema, preserving every existing base row.
    for table in reversed(Base.metadata.sorted_tables):
        if table.name in names:table.drop(db.get_bind())
    def snapshot():
        return {table.name:sorted([repr(tuple(row)) for row in db.execute(table.select())])
                for table in Base.metadata.sorted_tables if table.name not in names}
    before=snapshot();db.commit()
    assert len(migrate(db.get_bind()))==len(MODELS)
    migrate(db.get_bind())
    assert before==snapshot()
    assert db.query(ContactConsent).count()==0
    db.expire_all()
    policy=db.get(PrivacyPolicy,p.CURRENT_VERSION);policy.content_hash="0"*64;db.commit()
    with pytest.raises(HTTPException):migrate(db.get_bind())


def test_encrypted_backup_restore_reapplies_erasure_and_withdrawal(db,tmp_path):
    if db.get_bind().dialect.name!="sqlite":pytest.skip("SQLite physical copy; MySQL dump/restore tested separately")
    first,_,data=intake(db);second,_,_=intake(db,phone="0902222222");admin=user(db)
    first_id,second_id=first.id,second.id
    source=Path(db.get_bind().url.database);snapshot=tmp_path/"snapshot.sqlite"
    db.commit()
    import sqlite3
    with sqlite3.connect(source) as origin,sqlite3.connect(snapshot) as target:origin.backup(target)
    encrypted=tmp_path/"snapshot.fernet"
    encrypt_backup(snapshot,encrypted,owner_confirmed=True)
    assert b"Synthetic" not in encrypted.read_bytes()
    with pytest.raises(RuntimeError):encrypt_backup(snapshot,tmp_path/"unapproved",owner_confirmed=False)
    fulfill(db,verified(db,first,admin,kind="erase"),admin)
    fulfill(db,verified(db,second,admin),admin)
    events,digest=read_journal();assert len(events)==2
    restored=tmp_path/"restored.sqlite";decrypt_backup(encrypted,restored)
    engine=create_engine("sqlite:///"+str(restored))
    with sessionmaker(bind=engine)() as clone:
        assert clone.get(ContactLead,first_id).phone==data["phone"]
        with pytest.raises(RuntimeError):retention.replay(clone,"wrong-digest")
        retention.replay(clone,digest);retention.replay(clone,digest)
        assert clone.get(ContactLead,first_id).phone.startswith("~erased:")
        assert clone.get(ContactPrivacy,second_id).consultation_withdrawn
        contacts.receive(clone,payload(phone="0902222222"))
        assert clone.get(ContactPrivacy,second_id).consultation_withdrawn
        with pytest.raises(HTTPException) as e:contacts.receive(clone,data)
        assert e.value.status_code==410
    engine.dispose()
    tampered=tmp_path/"tampered.fernet";raw=bytearray(encrypted.read_bytes());raw[-20]^=1;tampered.write_bytes(raw)
    with pytest.raises(InvalidToken):decrypt_backup(tampered,tmp_path/"should-not-exist")
    assert not (tmp_path/"should-not-exist").exists()


def test_mysql_concurrent_withdraw_resubmit_and_retry(db):
    if db.get_bind().dialect.name!="mysql":pytest.skip("Requires local MariaDB row locks")
    lead,_,_=intake(db);admin=user(db);req=verified(db,lead,admin)
    engine=db.get_bind();factory=sessionmaker(bind=engine);uid=admin.id;cid=lead.id
    db.commit()
    def submit(_):
        with factory() as session:return contacts.receive(session,payload())
    def withdrawal():
        with factory() as session:return fulfill(session,req,session.get(User,uid))
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures=[pool.submit(submit,i) for i in range(5)]+[pool.submit(withdrawal)]
        for future in futures:future.result(timeout=30)
    db.expire_all()
    assert db.get(ContactPrivacy,cid).consultation_withdrawn and db.get(ContactLead,cid).status=="done"
    same=payload()
    def retry(_):
        with factory() as session:return contacts.receive(session,same)
    with ThreadPoolExecutor(max_workers=6) as pool:results=list(pool.map(retry,range(6)))
    assert len({r["receiptId"] for r in results})==1
    db.expire_all();assert db.get(ContactPrivacy,cid).consultation_withdrawn


def test_mysql_dump_encrypt_restore_replay(db,tmp_path):
    import subprocess
    if db.get_bind().dialect.name!="mysql":pytest.skip("Requires disposable local MariaDB")
    container=os.getenv("PRIVACY_TEST_CONTAINER")
    if not container:pytest.skip("Set local disposable container for dump/restore integration")
    assert container=="pulsefit-privacy-test-20261127"
    url=db.get_bind().url
    assert url.host=="127.0.0.1" and url.port==33326 and url.database.startswith("privacy_test_")
    first,_,data=intake(db);second,_,_=intake(db,phone="0902222222");admin=user(db)
    first_id,second_id=first.id,second.id
    db.commit()
    command=["docker","--context","desktop-linux","exec","-i",container]
    dump=subprocess.check_output(command+["mariadb-dump","-uroot","--password="+url.password,
        "--single-transaction","--quick","--routines","--events","--triggers",url.database],stderr=subprocess.PIPE)
    plain=tmp_path/"synthetic.sql";plain.write_bytes(dump)
    encrypted=tmp_path/"synthetic.fernet";encrypt_backup(plain,encrypted,owner_confirmed=True)
    fulfill(db,verified(db,first,admin,kind="erase"),admin)
    fulfill(db,verified(db,second,admin),admin)
    digest=read_journal()[1]
    restored=tmp_path/"restored.sql";decrypt_backup(encrypted,restored)
    assert restored.read_bytes()==dump
    name="privacy_test_"+uuid4().hex
    root=create_engine(url.set(database=None))
    with root.begin() as c:c.execute(text(f"CREATE DATABASE `{name}` CHARACTER SET utf8mb4"))
    clone_engine=create_engine(url.set(database=name))
    try:
        subprocess.run(command+["mariadb","-uroot","--password="+url.password,name],
                       input=restored.read_bytes(),check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        with sessionmaker(bind=clone_engine)() as clone:
            assert clone.get(ContactLead,first_id).phone==data["phone"]
            retention.replay(clone,digest)
            assert clone.get(ContactLead,first_id).phone.startswith("~erased:")
            assert clone.get(ContactPrivacy,second_id).consultation_withdrawn
            contacts.receive(clone,payload(phone="0902222222"))
            assert clone.get(ContactLead,second_id).status=="done"
    finally:
        clone_engine.dispose()
        with root.begin() as c:c.execute(text(f"DROP DATABASE `{name}`"))
        root.dispose()


def test_mysql_existing_auth_snapshot_cannot_bypass_withdrawal_or_hold(db):
    if db.get_bind().dialect.name!="mysql":pytest.skip("Requires MariaDB REPEATABLE READ")
    lead,_,_=intake(db);admin=user(db);uid=admin.id;cid=lead.id
    req=verified(db,lead,admin)
    factory=sessionmaker(bind=db.get_bind(),autoflush=False)
    db.commit()
    with factory() as stale:
        actor=stale.get(User,uid)
        assert not stale.get(ContactPrivacy,cid).consultation_withdrawn
        with factory() as fresh:fulfill(fresh,req,fresh.get(User,uid))
        manual=payload(source="manual");manual.pop("consent")
        contacts.receive(stale,manual,actor)
        assert stale.get(ContactPrivacy,cid).consultation_withdrawn
        assert stale.get(ContactLead,cid).status=="done"
    other,_,_=intake(db,phone="0903333333")
    req=verified(db,other,admin,kind="erase");other_id=other.id;db.commit()
    with factory() as stale:
        actor=stale.get(User,uid)
        assert p.active_hold(stale,other_id) is None
        # Release the gap lock from the explicit current read, then create an
        # ordinary authentication snapshot before the concurrent hold is inserted.
        stale.rollback();actor=stale.get(User,uid)
        assert stale.query(PrivacyRequest).filter_by(id=req["id"]).one().status=="verified"
        with factory() as fresh:
            p.add_hold(fresh,other_id,{"reasonCode":"dispute","reference":"CASE-RACE",
                "expiresAt":(utc_now()+timedelta(days=1)).isoformat()+"Z"},fresh.get(User,uid))
        assert fulfill(stale,req,actor)["blockedByHold"]
        assert stale.get(ContactLead,other_id).phone=="0903333333"


def test_restore_backup_predating_erased_submission_keeps_uuid_tombstone(db,tmp_path):
    if db.get_bind().dialect.name!="sqlite":pytest.skip("Physical SQLite backup edge case")
    import sqlite3
    admin=user(db)
    db.commit()
    snapshot=tmp_path/"before-contact.sqlite"
    with sqlite3.connect(db.get_bind().url.database) as origin,sqlite3.connect(snapshot) as target:origin.backup(target)
    lead,sub,data=intake(db);cid,sid=lead.id,sub.id
    fulfill(db,verified(db,lead,admin),admin)
    fulfill(db,verified(db,lead,admin,kind="erase"),admin)
    digest=read_journal()[1]
    engine=create_engine("sqlite:///"+str(snapshot))
    with sessionmaker(bind=engine,autoflush=False)() as clone:
        assert clone.get(ContactLead,cid) is None
        retention.replay(clone,digest)
        assert clone.get(ContactLead,cid).phone.startswith("~erased:")
        assert clone.get(ContactSubmission,sid).payload_hash==""
        with pytest.raises(HTTPException) as exc:contacts.receive(clone,data)
        assert exc.value.status_code==410
        clone.rollback()
        result=contacts.receive(clone,payload())
        fresh=clone.get(ContactLead,clone.get(ContactSubmission,result["receiptId"]).contact_id)
        fresh_id=fresh.id
        assert fresh_id>cid and clone.get(ContactPrivacy,fresh_id).consultation_withdrawn
        retention.replay(clone,digest)
        assert clone.get(ContactLead,fresh_id).phone==data["phone"]
    engine.dispose()
