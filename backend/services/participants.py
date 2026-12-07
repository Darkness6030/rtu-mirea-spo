import secrets
from datetime import timedelta
from uuid import UUID, uuid4

from backend.db import Connection, fetchall, fetchone
from backend.errors import fail
from backend.schemas import ParticipantEdit
from backend.security import Actor, digest, now
from backend.services.audit import admin_change
from backend.services.auth import issue
from backend.services.events import event, require_open
from backend.validation import clean


async def participants(eid: UUID, actor: Actor, conn: Connection):
    await event(conn, eid, actor)
    return await fetchall(
        conn,
        """SELECT p.id,p.display_name,p.status,p.joined_at,i.id AS invite_id,i.label AS invite_label
           FROM participants p JOIN invite_visits v ON v.id=p.invite_visit_id
           JOIN invite_links i ON i.id=v.invite_link_id
           WHERE p.event_id=%s ORDER BY p.joined_at,p.id""",
        (eid,),
    )


async def own_profile(eid: UUID, actor: Actor, conn: Connection, name: str | None = None):
    if actor["role"] != "participant":
        fail(403, "PARTICIPANT_REQUIRED")
    current_event = await event(conn, eid, actor)
    if name is None:
        return await fetchone(
            conn, "SELECT id,display_name FROM participants WHERE id=%s", (actor["id"],)
        )
    require_open(current_event)
    return await fetchone(
        conn,
        """UPDATE participants SET display_name=%s,updated_at=now()
           WHERE id=%s RETURNING id,display_name""",
        (clean(name), actor["id"]),
    )


async def edit_participant(
    eid: UUID, pid: UUID, data: ParticipantEdit, actor: Actor, conn: Connection
):
    require_open(await event(conn, eid, actor))
    row = await fetchone(
        conn,
        """UPDATE participants SET display_name=%s,status=%s,updated_at=now()
           WHERE event_id=%s AND id=%s RETURNING id,display_name,status""",
        (clean(data.name), data.status, eid, pid),
    )
    if not row:
        fail(404, "PARTICIPANT_NOT_FOUND")
    return row


async def start_recovery(eid: UUID, pid: UUID, reason: str, actor: Actor, conn: Connection):
    require_open(await event(conn, eid, actor))
    person = await fetchone(
        conn, "SELECT status FROM participants WHERE event_id=%s AND id=%s", (eid, pid)
    )
    if not person:
        fail(404, "PARTICIPANT_NOT_FOUND")
    if person["status"] != "active":
        fail(409, "PARTICIPANT_NOT_ACTIVE")
    reason = clean(reason, "REASON_REQUIRED")
    await conn.execute(
        """UPDATE participant_sessions SET revoked_at=now()
           WHERE participant_id=%s AND revoked_at IS NULL""",
        (pid,),
    )
    token = secrets.token_urlsafe(32)
    expiry = now() + timedelta(minutes=15)
    await conn.execute(
        """INSERT INTO participant_sessions(id,participant_id,token_hash,expires_at)
           VALUES (%s,%s,%s,%s)""",
        (uuid4(), pid, digest(token), expiry),
    )
    await admin_change(conn, eid, actor, "participant.recover", "participant", pid, reason=reason)
    return {"recovery_token": token, "expires_at": expiry}


async def claim_recovery(token: str, conn: Connection):
    token_hash = digest(token)
    person = await fetchone(
        conn,
        """SELECT p.id,p.event_id FROM participant_sessions s
           JOIN participants p ON p.id=s.participant_id WHERE s.token_hash=%s""",
        (token_hash,),
    )
    if not person:
        fail(404, "RECOVERY_NOT_AVAILABLE")
    require_open(await event(conn, person["event_id"]))
    claimed = await fetchone(
        conn,
        """UPDATE participant_sessions s SET revoked_at=now() FROM participants p
           WHERE s.token_hash=%s AND s.revoked_at IS NULL AND s.expires_at>now()
             AND p.id=s.participant_id AND p.status='active' RETURNING p.id""",
        (token_hash,),
    )
    if not claimed:
        fail(404, "RECOVERY_NOT_AVAILABLE")
    return await issue(conn, "participant", person["id"]) | {
        "participant_id": person["id"],
        "event_id": person["event_id"],
    }
