from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from backend.db import Connection, fetchone
from backend.errors import fail
from backend.schemas import VoteData
from backend.security import Actor
from backend.services.events import event, require_open
from backend.services.rounds import get_round
from backend.validation import clean


async def record_vote(
    conn: Connection, eid: UUID, rid: UUID, cid: UUID, pid: UUID, data, actor: Actor
):
    require_open(await event(conn, eid, actor))
    if (await get_round(conn, eid, rid))["status"] != "open":
        fail(409, "ROUND_NOT_OPEN")
    if not await fetchone(
        conn,
        "SELECT id FROM round_tracks WHERE id=%s AND round_id=%s AND NOT is_excluded",
        (cid, rid),
    ):
        fail(404, "CARD_NOT_FOUND")
    old = await fetchone(
        conn,
        "SELECT id,value,version FROM votes WHERE round_track_id=%s AND participant_id=%s",
        (cid, pid),
    )
    is_admin = actor["role"] == "admin"
    reason = clean(data.reason or "", "REASON_REQUIRED") if is_admin else None
    if not old and (is_admin or data.value == "void"):
        fail(404, "VOTE_NOT_FOUND")
    if old and old["value"] == data.value:
        return old
    if (old["version"] if old else 0) != data.version:
        fail(409, "VOTE_VERSION_CONFLICT")
    if old:
        row = await fetchone(
            conn,
            """UPDATE votes SET value=%s,version=version+1,updated_at=now() WHERE id=%s
               RETURNING id,value,version""",
            (data.value, old["id"]),
        )
    else:
        row = await fetchone(
            conn,
            """INSERT INTO votes(id,event_id,round_track_id,participant_id,value)
               VALUES (%s,%s,%s,%s,%s) RETURNING id,value,version""",
            (uuid4(), eid, cid, pid, data.value),
        )
    if old:
        await conn.execute(
            """INSERT INTO audit_log(id,event_id,actor_admin_id,actor_participant_id,action,
               entity_type,entity_id,before_data,after_data,reason)
               VALUES (%s,%s,%s,%s,'vote.update','vote',%s,%s,%s,%s)""",
            (
                uuid4(),
                eid,
                actor["id"] if is_admin else None,
                None if is_admin else actor["id"],
                row["id"],
                Jsonb({"value": old["value"], "version": old["version"]}),
                Jsonb({"value": row["value"], "version": row["version"]}),
                reason,
            ),
        )
    return row


async def vote(eid: UUID, rid: UUID, cid: UUID, data: VoteData, actor: Actor, conn: Connection):
    if actor["role"] != "participant":
        fail(403, "PARTICIPANT_REQUIRED")
    return await record_vote(conn, eid, rid, cid, actor["id"], data, actor)


async def edit_vote(
    eid: UUID, rid: UUID, cid: UUID, pid: UUID, data: VoteData, actor: Actor, conn: Connection
):
    return await record_vote(conn, eid, rid, cid, pid, data, actor)
