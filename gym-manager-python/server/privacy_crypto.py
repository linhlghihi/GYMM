"""Authenticated encrypted artifacts; keys must be supplied outside backups/Git."""
import hashlib
import json
import os
from pathlib import Path
from cryptography.fernet import Fernet


def cipher():
    key = os.getenv("GYM_PRIVACY_BACKUP_KEY", "")
    if not key:
        raise RuntimeError("GYM_PRIVACY_BACKUP_KEY is required")
    return Fernet(key.encode("ascii"))


def private_write(path, data):
    path = Path(path)
    # Exclusive create avoids overwriting existing backups or journal entries.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    if os.name != "nt":
        parent_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(parent_fd)
        finally:
            os.close(parent_fd)


def journal_dir():
    value = os.getenv("GYM_PRIVACY_JOURNAL_DIR", "")
    if not value or not Path(value).is_absolute():
        raise RuntimeError("An absolute external GYM_PRIVACY_JOURNAL_DIR is required")
    root = Path(value)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink():
        raise RuntimeError("Journal directory must not be a symlink")
    if os.name != "nt" and root.stat().st_mode & 0o077:
        raise RuntimeError("Journal directory permissions must be 0700")
    return root


def write_event(event):
    encrypted = cipher().encrypt(json.dumps(event, sort_keys=True).encode())
    private_write(journal_dir() / (event["id"] + ".fernet"), encrypted)


def read_journal():
    events, hashes = [], []
    for path in sorted(journal_dir().glob("*.fernet")):
        raw = path.read_bytes()
        event = json.loads(cipher().decrypt(raw))
        if path.stem != event["id"]:
            raise RuntimeError("Journal filename/ID mismatch")
        events.append(event)
        hashes.append(path.name + ":" + hashlib.sha256(raw).hexdigest())
    digest = hashlib.sha256("\n".join(hashes).encode()).hexdigest()
    return sorted(events, key=lambda e:(e["at"],e["id"])), digest


def encrypt_backup(source, destination, *, owner_confirmed=False):
    """Wrap an offline consistent dump. Never delete the source/shared backups."""
    if not owner_confirmed:
        raise RuntimeError("Owner must confirm backup access and retention policy first")
    days = int(os.getenv("GYM_PRIVACY_BACKUP_RETENTION_DAYS", "0"))
    if days <= 0:
        raise RuntimeError("Owner-approved backup retention days must be configured")
    source = Path(source)
    # Fernet authenticates the whole artifact before exposing plaintext. Bound memory.
    if source.stat().st_size > 128 * 1024 * 1024:
        raise RuntimeError("Artifact over 128 MiB; use an approved streaming encrypted backup tool")
    raw = source.read_bytes()
    private_write(destination, cipher().encrypt(raw))
    return {"sha256":hashlib.sha256(Path(destination).read_bytes()).hexdigest(),
            "plaintextSha256":hashlib.sha256(raw).hexdigest(), "retentionDays":days}


def decrypt_backup(source, destination):
    # Only call into a private, offline restore workspace; destination must not exist.
    private_write(destination, cipher().decrypt(Path(source).read_bytes()))
