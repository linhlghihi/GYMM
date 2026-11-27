"""Scheduled runner: always calculate/log a dry-run before any configured purge."""
import json
import os
from .database import SessionLocal
from .services import privacy_service as privacy, privacy_retention as retention


def main():
    with SessionLocal() as db:
        # Serializes review and apply against submissions, requests and hold changes.
        privacy.gate(db)
        reviewed=retention.plan(db)
        print(json.dumps({"dryRun":{k:len(v) for k,v in reviewed.items() if isinstance(v,list)},
                          "digest":reviewed["digest"]}),flush=True)
        if os.getenv("GYM_PRIVACY_RETENTION_APPLY","false").lower()=="true":
            retention.apply_plan(db,reviewed["digest"])
            print(json.dumps({"appliedDigest":reviewed["digest"]}),flush=True)
        else:
            db.rollback()


if __name__=="__main__":
    main()
