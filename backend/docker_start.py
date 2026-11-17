"""Initialize persistent local credentials, then replace the process with Uvicorn."""

import os
import secrets
import sys
from pathlib import Path
from uuid import uuid4

import psycopg

from backend.security import HASHER

STATE = Path("/app/state")


def jwt_secret() -> str:
    path = STATE / "jwt_secret"
    if not path.exists():
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
            stream.write(secrets.token_urlsafe(48))
    value = path.read_text()
    if len(value.encode()) < 32:
        raise RuntimeError("Persistent JWT secret is missing or invalid")
    return value


def seed_admin() -> None:
    supplied = os.environ.get("TRACK_VOTE_ADMIN_PASSWORD")
    if supplied and not 12 <= len(supplied) <= 256:
        raise RuntimeError("TRACK_VOTE_ADMIN_PASSWORD must contain 12 to 256 characters")
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (10820865,))
        if conn.execute("SELECT 1 FROM admins LIMIT 1").fetchone():
            return
        password = supplied or secrets.token_urlsafe(24)
        conn.execute(
            "INSERT INTO admins(id,login,password_hash,display_name) VALUES (%s,%s,%s,%s)",
            (uuid4(), "admin", HASHER.hash(password), "Local administrator"),
        )
    if not supplied:
        print(f"Local administrator credentials (first start only): admin / {password}", flush=True)


def main() -> None:
    os.environ["JWT_SECRET"] = jwt_secret()
    seed_admin()
    os.execv(
        sys.executable,
        [
            sys.executable,
            "-m",
            "uvicorn",
            "backend.main:app",
            "--host",
            "0.0.0.0",
            "--port",
            "8000",
        ],
    )


if __name__ == "__main__":
    main()
