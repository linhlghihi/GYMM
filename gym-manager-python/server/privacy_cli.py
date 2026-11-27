"""Offline operations; no network, container, startup migration or shared-backup deletion."""
import argparse
import json
from .database import SessionLocal
from .services import privacy_service as privacy, privacy_retention as retention
from .privacy_crypto import read_journal, encrypt_backup, decrypt_backup, cipher, journal_dir


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest="command",required=True)
    job=commands.add_parser("retention")
    job.add_argument("--apply-reviewed-digest",default="")
    commands.add_parser("journal-digest")
    restore=commands.add_parser("replay")
    restore.add_argument("--expected-journal-digest",required=True)
    restore.add_argument("--offline",action="store_true",required=True)
    enable=commands.add_parser("enforce")
    enable.add_argument("--landing-release-confirmed",action="store_true",required=True)
    enc=commands.add_parser("encrypt-backup")
    enc.add_argument("source");enc.add_argument("destination")
    enc.add_argument("--owner-policy-confirmed",action="store_true",required=True)
    dec=commands.add_parser("decrypt-backup")
    dec.add_argument("source");dec.add_argument("destination")
    dec.add_argument("--offline",action="store_true",required=True)
    args=parser.parse_args()
    if args.command=="journal-digest":
        events,digest=read_journal()
        print(json.dumps({"events":len(events),"digest":digest}));return
    if args.command=="encrypt-backup":
        print(json.dumps(encrypt_backup(args.source,args.destination,owner_confirmed=args.owner_policy_confirmed)));return
    if args.command=="decrypt-backup":
        decrypt_backup(args.source,args.destination)
        print(json.dumps({"decrypted":True,"keepOfflineUntilReplay":True}));return
    with SessionLocal() as db:
        if args.command=="retention":
            if args.apply_reviewed_digest:
                result=retention.apply_plan(db,args.apply_reviewed_digest)
                print(json.dumps({"applied":result}))
            else:
                print(json.dumps({"dryRun":retention.plan(db)}))
        elif args.command=="replay":
            print(json.dumps(retention.replay(db,args.expected_journal_digest)))
        elif args.command=="enforce":
            cipher();journal_dir();privacy.phone_hash("0900000000")
            control=privacy.gate(db)
            privacy.policy(db)
            control.enforced=True
            db.flush()
            retention.journal_event(db,"enforce",0)
            db.commit()
            print(json.dumps({"enforcementLatched":True}))


if __name__=="__main__":
    main()
