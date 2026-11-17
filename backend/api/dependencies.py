from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.db import Connection, db, fetchone
from backend.errors import fail
from backend.security import Actor, digest, key

Db = Annotated[Connection, Depends(db, scope="function")]
BEARER = HTTPBearer(auto_error=False)


async def identity(
    conn: Db,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(BEARER)],
) -> Actor:
    if not credentials:
        fail(401, "INVALID_TOKEN")
    token = credentials.credentials
    try:
        claims = jwt.decode(
            token,
            key(),
            algorithms=["HS256"],
            issuer="track-vote",
            audience="track-vote-api",
            options={"require": ["exp", "iat", "sub", "jti", "role"]},
        )
        sid, subject = (UUID(claims["jti"]), UUID(claims["sub"]))
    except (jwt.PyJWTError, ValueError, TypeError):
        fail(401, "INVALID_TOKEN")
    role = claims["role"]
    if role == "admin":
        query = "SELECT a.id FROM admin_sessions s JOIN admins a ON a.id=s.admin_id\n                   WHERE a.is_active"
    elif role == "participant":
        query = "SELECT a.id,a.event_id,a.status FROM participant_sessions s\n                   JOIN participants a ON a.id=s.participant_id WHERE true"
    else:
        fail(401, "INVALID_TOKEN")
    actor = await fetchone(
        conn,
        query
        + " AND a.id=%s AND s.id=%s AND s.token_hash=%s\n                     AND s.revoked_at IS NULL AND s.expires_at>now()",
        (subject, sid, digest(token)),
    )
    if not actor:
        fail(401, "INVALID_TOKEN")
    if actor.get("status") == "blocked":
        fail(403, "PARTICIPANT_BLOCKED")
    return actor | {"role": role, "sid": sid}


async def admin(actor: Annotated[Actor, Depends(identity)]) -> Actor:
    if actor["role"] != "admin":
        fail(403, "ADMIN_REQUIRED")
    return actor


CurrentActor = Annotated[Actor, Depends(identity)]
CurrentAdmin = Annotated[Actor, Depends(admin)]
