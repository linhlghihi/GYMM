"""Local-only preview with a separate SQLite DB and private persistent credentials."""
import argparse
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / ".local" / "privacy-preview"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8100)
    parser.add_argument("--prepare", action="store_true")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Use a local port between 1024 and 65535")
    DATA.mkdir(parents=True, exist_ok=True)
    config_path = DATA / "runtime.json"
    if not config_path.exists():
        from cryptography.fernet import Fernet
        config = {
            "GYM_ADMIN_USERNAME": "admin.local",
            "GYM_ADMIN_PASSWORD": secrets.token_urlsafe(24),
            "GYM_LANDING_API_TOKEN": secrets.token_urlsafe(48),
            "GYM_PRIVACY_HMAC_KEY": secrets.token_urlsafe(48),
            "GYM_PRIVACY_BACKUP_KEY": Fernet.generate_key().decode(),
        }
        with config_path.open("x", encoding="utf-8") as stream:
            json.dump(config, stream, indent=2)
        config_path.chmod(0o600)
    config = json.loads(config_path.read_text(encoding="utf-8"))
    # Never inherit a remote database, production credentials or telemetry endpoint.
    for key in list(os.environ):
        if key.startswith(("GYM_", "OTEL_")):
            del os.environ[key]
    os.environ.update({key: str(value) for key, value in config.items() if key in {
        "GYM_ADMIN_USERNAME", "GYM_ADMIN_PASSWORD", "GYM_LANDING_API_TOKEN",
        "GYM_PRIVACY_HMAC_KEY", "GYM_PRIVACY_BACKUP_KEY"}})
    os.environ.update({
        "GYM_ENV": "development",
        "GYM_DATABASE_PATH": str(DATA / "preview.sqlite3"),
        "GYM_ALLOWED_HOSTS": "127.0.0.1,localhost",
        "GYM_ALLOWED_ORIGINS": f"http://127.0.0.1:{args.port},http://localhost:{args.port}",
        "GYM_SECURE_COOKIES": "false",
        "GYM_PRIVACY_ENFORCE_CONSENT": "false",
        "GYM_PRIVACY_RETENTION_APPLY": "false",
        "GYM_PRIVACY_MAINTENANCE": "false",
        "GYM_PRIVACY_JOURNAL_DIR": str(DATA / "journal"),
        "GYM_ENABLE_API_DOCS": "true",
    })
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    if args.prepare:
        db_path = DATA / "preview.sqlite3"
        if db_path.exists():
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            # Consistent local preview backup only, never a production/shared DB.
            with sqlite3.connect(db_path) as source, sqlite3.connect(DATA / f"before-prepare-{stamp}.sqlite3") as target:
                source.backup(target)
        from server.database import Base, engine
        from server import models
        from server.migrate_privacy import migrate
        Base.metadata.create_all(engine)
        migrate(engine)
        print("Local preview database prepared; secrets were not printed.")
    else:
        import uvicorn
        uvicorn.run("server.main:app", host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
