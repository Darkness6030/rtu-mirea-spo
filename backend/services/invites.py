import hashlib
import hmac
import secrets
from datetime import UTC, timedelta
from uuid import UUID, uuid4

from backend.db import Connection, Row, fetchall, fetchone
from backend.errors import fail
from backend.schemas import InviteData, JoinData
from backend.security import Actor, digest, key, now
from backend.services.audit import admin_change
from backend.services.auth import issue
from backend.services.events import event, require_open
from backend.validation import clean


def live_invite(row: Row | None):
    if not row or row["revoked_at"] or (row["expires_at"] and row["expires_at"] <= now()):
        fail(404, "INVITE_NOT_AVAILABLE")


async def create_invite(eid: UUID, data: InviteData, actor: Actor, conn: Connection):
    if (await event(conn, eid, actor))["status"] not in ("draft", "open"):
        fail(409, "EVENT_READ_ONLY")
    if data.expires_at and (data.expires_at.utcoffset() is None or data.expires_at <= now()):
        fail(422, "INVALID_EXPIRY")
    secret = secrets.token_urlsafe(32)
    iid = uuid4()
    await conn.execute(
        """INSERT INTO invite_links(id,event_id,token_hash,max_visits,expires_at,label)
           VALUES (%s,%s,%s,%s,%s,%s)""",
        (
            iid,
            eid,
            digest(secret),
            data.limit,
            data.expires_at,
            clean(data.label) if data.label else "",
        ),
    )
    return {"id": iid, "invite_token": secret, "max_visits": data.limit}


async def revoke_invite(eid: UUID, iid: UUID, actor: Actor, conn: Connection):
    await event(conn, eid, actor)
    current = await fetchone(
        conn, "SELECT revoked_at FROM invite_links WHERE event_id=%s AND id=%s", (eid, iid)
    )
    if not current:
        fail(404, "INVITE_NOT_FOUND")
    if current["revoked_at"] is None:
        await conn.execute("UPDATE invite_links SET revoked_at=now() WHERE id=%s", (iid,))
        await admin_change(conn, eid, actor, "invite.revoke", "invite", iid)


async def open_invite(secret: str, nonce: str, conn: Connection):
    if not 32 <= len(nonce) <= 150:
        fail(422, "OPEN_KEY_REQUIRED")
    item = await fetchone(
        conn, "SELECT id,event_id FROM invite_links WHERE token_hash=%s", (digest(secret),)
    )
    if not item:
        fail(404, "INVITE_NOT_AVAILABLE")
    e = await event(conn, item["event_id"])
    require_open(e)
    iid = item["id"]
    invite = await fetchone(conn, "SELECT * FROM invite_links WHERE id=%s FOR UPDATE", (iid,))
    live_invite(invite)
    pass_token = hmac.new(
        key().encode(), f"invite-opening:{iid}:{nonce}".encode(), hashlib.sha256
    ).hexdigest()
    previous = await fetchone(
        conn,
        "SELECT expires_at FROM invite_visits WHERE invite_link_id=%s AND request_key_hash=%s",
        (iid, digest(nonce)),
    )
    if previous:
        if previous["expires_at"] <= now():
            fail(409, "OPEN_KEY_EXPIRED")
        expiry = previous["expires_at"].astimezone(UTC)
    else:
        if not await fetchone(
            conn,
            """UPDATE invite_links SET used_visits=used_visits+1
               WHERE id=%s AND used_visits<max_visits RETURNING id""",
            (iid,),
        ):
            fail(409, "INVITE_LIMIT_REACHED")
        expiry = now() + timedelta(minutes=30)
        await conn.execute(
            """INSERT INTO invite_visits
               (id,event_id,invite_link_id,request_key_hash,pass_token_hash,expires_at)
               VALUES (%s,%s,%s,%s,%s,%s)""",
            (uuid4(), e["id"], iid, digest(nonce), digest(pass_token), expiry),
        )
    return {
        "event_id": e["id"],
        "title": e["title"],
        "pass_token": pass_token,
        "expires_at": expiry,
    }


async def join(data: JoinData, conn: Connection):
    visit = await fetchone(
        conn, "SELECT * FROM invite_visits WHERE pass_token_hash=%s", (digest(data.pass_token),)
    )
    if not visit or visit["expires_at"] <= now():
        fail(404, "PASS_NOT_AVAILABLE")
    eid = visit["event_id"]
    require_open(await event(conn, eid))
    if visit["expires_at"] <= now():
        fail(404, "PASS_NOT_AVAILABLE")
    live_invite(
        await fetchone(
            conn, "SELECT * FROM invite_links WHERE id=%s FOR UPDATE", (visit["invite_link_id"],)
        )
    )
    row = await fetchone(
        conn, "SELECT id,status FROM participants WHERE invite_visit_id=%s", (visit["id"],)
    )
    if row and row["status"] == "blocked":
        fail(403, "PARTICIPANT_BLOCKED")
    pid = row["id"] if row else uuid4()
    if row and await fetchone(
        conn,
        """SELECT 1 FROM audit_log WHERE event_id=%s AND entity_id=%s
                 AND action='participant.recover' LIMIT 1""",
        (eid, pid),
    ):
        fail(409, "USE_RECOVERY_LINK")
    if not row:
        await conn.execute(
            "INSERT INTO participants(id,event_id,invite_visit_id,display_name) VALUES (%s,%s,%s,%s)",
            (pid, eid, visit["id"], clean(data.name)),
        )
    return await issue(conn, "participant", pid) | {"participant_id": pid, "event_id": eid}


async def list_invites(eid: UUID, actor: Actor, conn: Connection):
    await event(conn, eid, actor)
    return await fetchall(
        conn,
        """SELECT id,label,max_visits,used_visits,expires_at,revoked_at FROM invite_links
           WHERE event_id=%s ORDER BY created_at""",
        (eid,),
    )


async def edit_invite(eid: UUID, iid: UUID, data: InviteData, actor: Actor, conn: Connection):
    if (await event(conn, eid, actor))["status"] not in ("open", "draft"):
        fail(409, "EVENT_READ_ONLY")
    row = await fetchone(
        conn, "SELECT * FROM invite_links WHERE event_id=%s AND id=%s FOR UPDATE", (eid, iid)
    )
    if not row:
        fail(404, "INVITE_NOT_FOUND")
    if row["revoked_at"] or data.limit < row["used_visits"]:
        fail(409, "INVITE_NOT_EDITABLE")
    if data.expires_at and (data.expires_at.utcoffset() is None or data.expires_at <= now()):
        fail(422, "INVALID_EXPIRY")
    label = row["label"] if data.label is None else clean(data.label) if data.label else ""
    updated = await fetchone(
        conn,
        """UPDATE invite_links SET max_visits=%s,expires_at=%s,label=%s WHERE id=%s
           RETURNING id,label,max_visits,used_visits,expires_at,revoked_at""",
        (data.limit, data.expires_at, label, iid),
    )
    fields = ("max_visits", "expires_at", "label")
    before = {field: row[field] for field in fields}
    after = {field: updated[field] for field in fields}
    if before != after:
        await admin_change(conn, eid, actor, "invite.edit", "invite", iid, before, after)
    return updated
