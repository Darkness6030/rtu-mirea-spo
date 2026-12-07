from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from backend.db import Connection, fetchall, fetchone
from backend.errors import fail
from backend.schemas import VoteData
from backend.security import Actor
from backend.services.events import event, require_accepting
from backend.services.rounds import get_round
from backend.validation import clean


async def record_vote(
    conn: Connection, eid: UUID, rid: UUID, cid: UUID, pid: UUID, data, actor: Actor
):
    require_accepting(await event(conn, eid, actor))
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
                Jsonb(
                    {
                        "value": old["value"],
                        "version": old["version"],
                        "participant_id": str(pid),
                        "card_id": str(cid),
                    }
                ),
                Jsonb(
                    {
                        "value": row["value"],
                        "version": row["version"],
                        "participant_id": str(pid),
                        "card_id": str(cid),
                    }
                ),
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


async def list_votes(eid: UUID, rid: UUID, actor: Actor, conn: Connection):
    await event(conn, eid, actor)
    if (await get_round(conn, eid, rid))["status"] != "open":
        fail(409, "ROUND_NOT_OPEN")
    return await fetchall(
        conn,
        """SELECT v.id,v.round_track_id AS card_id,v.participant_id,v.value,v.version,
                  p.display_name,p.status,rt.title_snapshot AS title
           FROM votes v JOIN participants p ON p.id=v.participant_id
           JOIN round_tracks rt ON rt.id=v.round_track_id
           WHERE rt.round_id=%s AND NOT rt.is_excluded
           ORDER BY p.display_name,p.id,rt.position""",
        (rid,),
    )


async def bulk_void(eid: UUID, rid: UUID, pid: UUID, reason: str, actor: Actor, conn: Connection):
    require_accepting(await event(conn, eid, actor))
    if (await get_round(conn, eid, rid))["status"] != "open":
        fail(409, "ROUND_NOT_OPEN")
    person = await fetchone(
        conn, "SELECT status FROM participants WHERE event_id=%s AND id=%s", (eid, pid)
    )
    if not person:
        fail(404, "PARTICIPANT_NOT_FOUND")
    if person["status"] != "blocked":
        fail(409, "PARTICIPANT_NOT_BLOCKED")
    reason = clean(reason, "REASON_REQUIRED")
    row = await fetchone(
        conn,
        """WITH previous AS MATERIALIZED (
               SELECT v.id,v.value,v.version,v.participant_id,v.round_track_id
               FROM votes v JOIN round_tracks rt ON rt.id=v.round_track_id
               WHERE v.participant_id=%s AND rt.round_id=%s AND v.value<>'void'
           ), changed AS (
               UPDATE votes v SET value='void',version=v.version+1,updated_at=now()
               FROM previous p WHERE p.id=v.id
               RETURNING v.id,p.value,p.version,p.participant_id,p.round_track_id,
                         v.version AS new_version
           ), logged AS (
               INSERT INTO audit_log(id,event_id,actor_admin_id,action,entity_type,entity_id,
                                     before_data,after_data,reason)
               SELECT gen_random_uuid(),%s,%s,'vote.bulk_void','vote',id,
                      jsonb_build_object('value',value,'version',version,
                          'participant_id',participant_id,'card_id',round_track_id),
                      jsonb_build_object('value','void','version',new_version,
                          'participant_id',participant_id,'card_id',round_track_id),%s
               FROM changed RETURNING id
           ) SELECT count(*) AS updated FROM logged""",
        (pid, rid, eid, actor["id"], reason),
    )
    return row
