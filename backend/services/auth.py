from datetime import timedelta
from uuid import UUID, uuid4

import jwt
from argon2.exceptions import VerificationError
from starlette.concurrency import run_in_threadpool

from backend.db import Connection, fetchone
from backend.errors import fail
from backend.schemas import Credentials
from backend.security import HASHER, Actor, digest, key, now


async def issue(conn: Connection, role: str, subject: UUID):
    table, column = (
        ("admin_sessions", "admin_id")
        if role == "admin"
        else ("participant_sessions", "participant_id")
    )
    sid, issued = (uuid4(), now())
    expiry = issued + timedelta(hours=2)
    token = jwt.encode(
        dict(
            sub=str(subject),
            jti=str(sid),
            role=role,
            iat=issued,
            exp=expiry,
            iss="track-vote",
            aud="track-vote-api",
        ),
        key(),
        algorithm="HS256",
    )
    await conn.execute(
        f"INSERT INTO {table}(id,{column},token_hash,expires_at) VALUES (%s,%s,%s,%s)",
        (sid, subject, digest(token), expiry),
    )
    return {"access_token": token, "token_type": "bearer"}


async def login(data: Credentials, conn: Connection):
    row = await fetchone(
        conn, "SELECT * FROM admins WHERE login=%s AND is_active", (data.login.strip().lower(),)
    )
    try:
        if not row or not await run_in_threadpool(
            HASHER.verify, row["password_hash"], data.password
        ):
            fail(401, "INVALID_CREDENTIALS")
    except VerificationError:
        fail(401, "INVALID_CREDENTIALS")
    return await issue(conn, "admin", row["id"])


async def logout(actor: Actor, conn: Connection):
    table = "admin_sessions" if actor["role"] == "admin" else "participant_sessions"
    await conn.execute(f"UPDATE {table} SET revoked_at=now() WHERE id=%s", (actor["sid"],))
