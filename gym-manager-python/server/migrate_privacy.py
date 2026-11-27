"""Explicit additive migration. Never imports main or runs existing startup migrations."""
from sqlalchemy import inspect
from sqlalchemy import Boolean, Integer
from sqlalchemy.orm import Session
from .database import engine
from .models import (PrivacyControl, PrivacyPolicy, ContactPrivacy, ContactConsent, PrivacyIdentity,
                     PrivacySuppression, PrivacyRequest, PrivacyHold, PrivacyAudit, PrivacyErasure)
from .services.privacy_service import policy

MODELS=(PrivacyControl,PrivacyPolicy,ContactPrivacy,ContactConsent,PrivacyIdentity,
        PrivacySuppression,PrivacyRequest,PrivacyHold,PrivacyAudit,PrivacyErasure)


def migrate(bind=engine):
    inspector=inspect(bind)
    for name in ("contact_leads","contact_submissions","contact_activities","users"):
        if not inspector.has_table(name):
            raise RuntimeError("Run the existing contacts migration first: "+name)
    # Inspect every existing target before creating anything. MySQL DDL auto-commits;
    # repeat this migration to complete a partially interrupted additive run.
    for model in MODELS:
        table=model.__table__
        if inspector.has_table(table.name):
            actual={c["name"]:c for c in inspector.get_columns(table.name)}
            if set(actual)!=set(table.columns.keys()):
                raise RuntimeError("Privacy schema drift: "+table.name)
            for col in table.columns:
                found=actual[col.name]
                compatible_type = (found["type"]._type_affinity is col.type._type_affinity or
                    isinstance(col.type,Boolean) and isinstance(found["type"],Integer) and bind.dialect.name=="mysql")
                if (found["nullable"]!=col.nullable or
                    getattr(found["type"],"length",None)!=getattr(col.type,"length",None) or
                    not compatible_type):
                    raise RuntimeError("Privacy column drift: "+table.name+"."+col.name)
            if set(inspector.get_pk_constraint(table.name)["constrained_columns"]) != {c.name for c in table.primary_key}:
                raise RuntimeError("Privacy primary key drift: "+table.name)
            uniques={tuple(u["column_names"]) for u in inspector.get_unique_constraints(table.name)}
            uniques.update(tuple(i["column_names"]) for i in inspector.get_indexes(table.name) if i.get("unique"))
            for column in table.columns:
                if column.unique and (column.name,) not in uniques:
                    raise RuntimeError("Privacy unique constraint drift: "+table.name)
            expected_fks={(fk.parent.name,fk.column.table.name,fk.column.name) for fk in table.foreign_keys}
            actual_fks={(col,fk["referred_table"],target) for fk in inspector.get_foreign_keys(table.name)
                        for col,target in zip(fk["constrained_columns"],fk["referred_columns"])}
            if expected_fks!=actual_fks:
                raise RuntimeError("Privacy foreign key drift: "+table.name)
            indices={tuple(i["column_names"]) for i in inspector.get_indexes(table.name)}
            if any(tuple(c.name for c in index.columns) not in indices for index in table.indexes):
                raise RuntimeError("Privacy index drift: "+table.name)
    for model in MODELS:
        model.__table__.create(bind,checkfirst=True)
    with Session(bind) as db:
        if not db.get(PrivacyControl,1):
            db.add(PrivacyControl(id=1,enforced=False))
        policy(db)
        db.commit()
    return [m.__tablename__ for m in MODELS]


if __name__=="__main__":
    print({"created_or_verified":migrate()})
