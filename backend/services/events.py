from datetime import datetime, time
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from backend.db import Connection, Row, fetchall, fetchone
from backend.errors import fail
from backend.schemas import EventData
from backend.security import Actor
from backend.services.audit import admin_change
from backend.validation import clean

EVENT_ZONE = ZoneInfo("Europe/Moscow")


def deadline_passed(item: Row) -> bool:
    deadline = item["submission_deadline"]
    return bool(deadline and datetime.now(EVENT_ZONE).date() >= deadline)


def require_accepting(item: Row) -> None:
    require_open(item)
    if deadline_passed(item):
        fail(409, "SUBMISSION_DEADLINE_PASSED")


def schedule_view(item: Row) -> Row:
    day = item["submission_deadline"]
    return item | {
        "submission_closes_at": datetime.combine(day, time.min, EVENT_ZONE) if day else None,
        "submission_closed": deadline_passed(item),
    }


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
        state = await fetchone(
            conn,
            """SELECT p.status,s.revoked_at,s.expires_at>now() AS valid
               FROM participants p JOIN participant_sessions s ON s.participant_id=p.id
               WHERE p.id=%s AND s.id=%s""",
            (actor["id"], actor["sid"]),
        )
        if not state or state["revoked_at"] or not state["valid"]:
            fail(401, "INVALID_TOKEN")
        if state["status"] != "active":
            fail(403, "PARTICIPANT_BLOCKED")
    return item


def require_open(item: Row):
    if item["status"] != "open":
        fail(409, "EVENT_NOT_OPEN")


async def update_event(conn: Connection, eid: UUID, data: EventData, previous: Row | None = None):
    fields = data.model_dump()
    fields["title"] = clean(data.title)
    if previous and not ({"submission_deadline", "event_date"} & data.model_fields_set):
        for key in ("submission_deadline", "event_date"):
            fields[key] = previous[key]
    deadline, event_day = fields["submission_deadline"], fields["event_date"]
    if (deadline is None) != (event_day is None) or (deadline is not None and event_day < deadline):
        fail(422, "INVALID_CALENDAR")
    if previous and previous["submission_deadline"]:
        if deadline is None:
            fail(422, "INVALID_CALENDAR")
        if deadline != previous["submission_deadline"] and deadline_passed(previous):
            fail(409, "SUBMISSION_DEADLINE_PASSED")
    if deadline:
        fields["starts_at"] = fields["ends_at"] = None
    for name in ("starts_at", "ends_at"):
        if fields[name] and fields[name].utcoffset() is None:
            fail(422, "TIMEZONE_REQUIRED")
    if data.ends_at and (not data.starts_at or data.ends_at <= data.starts_at):
        fail(422, "INVALID_DATES")
    return await fetchone(
        conn,
        """UPDATE events SET title=%(title)s,description=%(description)s,
           starts_at=%(starts_at)s,ends_at=%(ends_at)s,
           submission_deadline=%(submission_deadline)s,event_date=%(event_date)s,updated_at=now()
           WHERE id=%(id)s RETURNING *""",
        fields | {"id": eid},
    )


async def list_events(actor: Actor, conn: Connection):
    rows = await fetchall(
        conn,
        "SELECT * FROM events WHERE owner_id=%s AND status<>'archived' ORDER BY created_at DESC",
        (actor["id"],),
    )
    return [schedule_view(row) for row in rows]


async def create_event(data: EventData, actor: Actor, conn: Connection):
    eid = uuid4()
    await conn.execute(
        "INSERT INTO events(id,owner_id,title) VALUES (%s,%s,%s)",
        (eid, actor["id"], clean(data.title)),
    )
    item = await update_event(conn, eid, data)
    if item["submission_deadline"]:
        item = await fetchone(
            conn, "UPDATE events SET status='open' WHERE id=%s RETURNING *", (eid,)
        )
    return schedule_view(item)


async def read_event(eid: UUID, actor: Actor, conn: Connection):
    return schedule_view(await event(conn, eid, actor))


async def edit_event(eid: UUID, data: EventData, actor: Actor, conn: Connection):
    before = await event(conn, eid, actor)
    if before["status"] not in ("draft", "open"):
        fail(409, "EVENT_READ_ONLY")
    after = await update_event(conn, eid, data, before)
    fields = ("title", "description", "starts_at", "ends_at", "submission_deadline", "event_date")
    prior = {field: before[field] for field in fields}
    updated = {field: after[field] for field in fields}
    if prior != updated:
        await admin_change(conn, eid, actor, "event.edit", "event", eid, prior, updated)
    return schedule_view(after)


async def event_state(eid: UUID, target: str, actor: Actor, conn: Connection):
    current = await event(conn, eid, actor)
    old = current["status"]
    if old == target:
        return {"status": old}
    if {"draft": "open", "open": "closed", "closed": "archived"}.get(old) != target:
        fail(409, "INVALID_TRANSITION")
    if target == "closed":
        if current["submission_deadline"] and not deadline_passed(current):
            fail(409, "VOTING_MANAGED_BY_DEADLINE")
        await conn.execute(
            """UPDATE voting_rounds SET status='closed',closed_at=clock_timestamp()
               WHERE event_id=%s AND status='open'""",
            (eid,),
        )
    await conn.execute("UPDATE events SET status=%s,updated_at=now() WHERE id=%s", (target, eid))
    return {"status": target}
