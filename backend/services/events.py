from uuid import UUID, uuid4

from backend.db import Connection, Row, fetchall, fetchone
from backend.errors import fail
from backend.schemas import EventData
from backend.security import Actor
from backend.validation import clean


async def event(conn: Connection, eid: UUID, actor: Actor | None = None):
    item = await fetchone(conn, "SELECT * FROM events WHERE id=%s FOR UPDATE", (eid,))
    if not item:
        fail(404, "EVENT_NOT_FOUND")
    if actor and (
        actor["role"] == "admin"
        and actor["id"] != item["owner_id"]
        or (actor["role"] == "participant" and actor["event_id"] != eid)
    ):
        fail(404, "EVENT_NOT_FOUND")
    if actor and actor["role"] == "participant":
        state = await fetchone(conn, "SELECT status FROM participants WHERE id=%s", (actor["id"],))
        if not state or state["status"] != "active":
            fail(403, "PARTICIPANT_BLOCKED")
    return item


def require_open(item: Row):
    if item["status"] != "open":
        fail(409, "EVENT_NOT_OPEN")


async def update_event(conn: Connection, eid: UUID, data):
    fields = data.model_dump()
    fields["title"] = clean(data.title)
    for name in ("starts_at", "ends_at"):
        if fields[name] and fields[name].utcoffset() is None:
            fail(422, "TIMEZONE_REQUIRED")
    if data.ends_at and (not data.starts_at or data.ends_at <= data.starts_at):
        fail(422, "INVALID_DATES")
    return await fetchone(
        conn,
        """UPDATE events SET title=%(title)s,description=%(description)s,
           starts_at=%(starts_at)s,ends_at=%(ends_at)s,updated_at=now()
           WHERE id=%(id)s RETURNING *""",
        fields | {"id": eid},
    )


async def list_events(actor: Actor, conn: Connection):
    return await fetchall(
        conn,
        "SELECT * FROM events WHERE owner_id=%s AND status<>'archived' ORDER BY created_at DESC",
        (actor["id"],),
    )


async def create_event(data: EventData, actor: Actor, conn: Connection):
    eid = uuid4()
    await conn.execute(
        "INSERT INTO events(id,owner_id,title) VALUES (%s,%s,%s)",
        (eid, actor["id"], clean(data.title)),
    )
    return await update_event(conn, eid, data)


async def read_event(eid: UUID, actor: Actor, conn: Connection):
    return await event(conn, eid, actor)


async def edit_event(eid: UUID, data: EventData, actor: Actor, conn: Connection):
    if (await event(conn, eid, actor))["status"] not in ("draft", "open"):
        fail(409, "EVENT_READ_ONLY")
    return await update_event(conn, eid, data)


async def event_state(eid: UUID, target: str, actor: Actor, conn: Connection):
    old = (await event(conn, eid, actor))["status"]
    if old == target:
        return {"status": old}
    if {"draft": "open", "open": "closed", "closed": "archived"}.get(old) != target:
        fail(409, "INVALID_TRANSITION")
    if target == "closed":
        await conn.execute(
            """UPDATE voting_rounds SET status='closed',closed_at=clock_timestamp()
               WHERE event_id=%s AND status='open'""",
            (eid,),
        )
    await conn.execute("UPDATE events SET status=%s,updated_at=now() WHERE id=%s", (target, eid))
    return {"status": target}
