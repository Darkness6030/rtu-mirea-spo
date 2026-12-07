from uuid import UUID, uuid4

from backend.db import Connection, Row, fetchall, fetchone, rowcount
from backend.errors import fail
from backend.schemas import Exclusion, RoundData
from backend.security import Actor
from backend.services.events import (
    deadline_passed,
    event,
    require_accepting,
    require_open,
    schedule_view,
)
from backend.validation import clean

EMBED_URL = """CASE t.provider
           WHEN 'youtube' THEN 'https://www.youtube-nocookie.com/embed/' || t.external_id
           WHEN 'soundcloud' THEN 'https://w.soundcloud.com/player/?url='
           || 'https%%3A//api.soundcloud.com/tracks/' || t.external_id || '&auto_play=false&visual=true&show_comments=false&show_reposts=false'
           || '&hide_related=true' END AS embed_url"""


async def create_round(eid: UUID, data: RoundData, actor: Actor, conn: Connection):
    require_manual_round(await event(conn, eid, actor))
    rid = uuid4()
    row = await fetchone(
        conn,
        """INSERT INTO voting_rounds(id,event_id,round_number,title)
           SELECT %s,%s,coalesce(max(round_number),0)+1,%s FROM voting_rounds WHERE event_id=%s
           RETURNING *""",
        (rid, eid, clean(data.title), eid),
    )
    await replace_draft_cards(conn, eid, rid, data.track_ids)
    return row


async def replace_draft_cards(conn: Connection, eid: UUID, rid: UUID, track_ids: list[UUID]):
    if len(set(track_ids)) != len(track_ids):
        fail(422, "DUPLICATE_TRACK")
    await conn.execute("DELETE FROM round_tracks WHERE round_id=%s", (rid,))
    inserted = await rowcount(
        conn,
        """INSERT INTO round_tracks(id,event_id,round_id,event_track_id,position)
           SELECT gen_random_uuid(),et.event_id,%s,et.id,selected.position
           FROM unnest(%s::uuid[]) WITH ORDINALITY AS selected(id,position)
           JOIN event_tracks et ON et.id=selected.id
           WHERE et.event_id=%s AND et.status='active'""",
        (rid, track_ids, eid),
    )
    if inserted != len(track_ids):
        fail(404, "TRACK_NOT_FOUND")


async def edit_round(eid: UUID, rid: UUID, data: RoundData, actor: Actor, conn: Connection):
    require_manual_round(await event(conn, eid, actor))
    if (await get_round(conn, eid, rid))["status"] != "draft":
        fail(409, "ROUND_READ_ONLY")
    title = clean(data.title)
    await replace_draft_cards(conn, eid, rid, data.track_ids)
    return await fetchone(
        conn, "UPDATE voting_rounds SET title=%s WHERE id=%s RETURNING *", (title, rid)
    )


async def get_round(conn: Connection, eid: UUID, rid: UUID):
    row = await fetchone(
        conn, "SELECT * FROM voting_rounds WHERE event_id=%s AND id=%s FOR UPDATE", (eid, rid)
    )
    if not row:
        fail(404, "ROUND_NOT_FOUND")
    return row


async def round_state(eid: UUID, rid: UUID, target: str, actor: Actor, conn: Connection):
    require_manual_round(await event(conn, eid, actor))
    old = (await get_round(conn, eid, rid))["status"]
    if target == old:
        return {"status": old}
    if {"draft": "open", "open": "closed"}.get(old) != target:
        fail(409, "INVALID_TRANSITION")
    if target == "open":
        cards = await rowcount(
            conn,
            """UPDATE round_tracks rt SET title_snapshot=coalesce(et.display_title,t.title),
               artist_snapshot=coalesce(t.artist_name,t.uploader_name)
               FROM event_tracks et JOIN tracks t ON t.id=et.track_id
               WHERE rt.round_id=%s AND et.id=rt.event_track_id AND et.status='active'""",
            (rid,),
        )
        total = (
            await fetchone(conn, "SELECT count(*) AS n FROM round_tracks WHERE round_id=%s", (rid,))
        )["n"]
        if not cards or cards != total:
            fail(409, "ROUND_TRACKS_UNAVAILABLE")
        await conn.execute(
            "UPDATE voting_rounds SET status='open',opened_at=clock_timestamp() WHERE id=%s", (rid,)
        )
    else:
        await conn.execute(
            "UPDATE voting_rounds SET status='closed',closed_at=clock_timestamp() WHERE id=%s",
            (rid,),
        )
    return {"status": target}


def require_manual_round(item: Row) -> None:
    require_open(item)
    if item["submission_deadline"]:
        fail(409, "VOTING_MANAGED_BY_DEADLINE")


async def sync_automatic_round(conn: Connection, item: Row):
    if not item["submission_deadline"] or item["status"] != "open" or deadline_passed(item):
        return
    eid = item["id"]
    current = await fetchone(
        conn,
        """SELECT id,automatic FROM voting_rounds WHERE event_id=%s AND status='open'""",
        (eid,),
    )
    if current and not current["automatic"]:
        await conn.execute("UPDATE voting_rounds SET automatic=true WHERE id=%s", (current["id"],))
    if not current:
        current = await fetchone(
            conn,
            """INSERT INTO voting_rounds(id,event_id,round_number,title,status,opened_at,automatic)
               SELECT gen_random_uuid(),%s,coalesce(max(round_number),0)+1,
                      'Голосование','open',clock_timestamp(),true
               FROM voting_rounds WHERE event_id=%s
               HAVING EXISTS (SELECT 1 FROM event_tracks WHERE event_id=%s AND status='active')
               RETURNING id""",
            (eid, eid, eid),
        )
    if current:
        await conn.execute(
            """INSERT INTO round_tracks(id,event_id,round_id,event_track_id,position,
                                        title_snapshot,artist_snapshot)
               SELECT gen_random_uuid(),et.event_id,%s,et.id,
                      (SELECT coalesce(max(position),0) FROM round_tracks WHERE round_id=%s)
                      +row_number() OVER (ORDER BY et.created_at,et.id),
                      coalesce(et.display_title,t.title),coalesce(t.artist_name,t.uploader_name)
               FROM event_tracks et JOIN tracks t ON t.id=et.track_id
               WHERE et.event_id=%s AND et.status='active'
                 AND NOT EXISTS (SELECT 1 FROM round_tracks rt
                                 WHERE rt.round_id=%s AND rt.event_track_id=et.id)""",
            (current["id"], current["id"], eid, current["id"]),
        )


async def rounds(eid: UUID, actor: Actor, conn: Connection):
    item = await event(conn, eid, actor)
    await sync_automatic_round(conn, item)
    rows = await fetchall(
        conn,
        """SELECT vr.*, (SELECT count(*) FROM round_tracks rt
                         WHERE rt.round_id=vr.id AND NOT rt.is_excluded) AS card_count
           FROM voting_rounds vr WHERE vr.event_id=%s AND (%s OR vr.status<>'draft')
           ORDER BY vr.round_number""",
        (eid, actor["role"] == "admin"),
    )
    if deadline_passed(item):
        cutoff = schedule_view(item)["submission_closes_at"]
        return [
            row | {"status": "closed", "closed_at": cutoff} if row["status"] == "open" else row
            for row in rows
        ]
    return rows


async def cards(eid: UUID, rid: UUID, actor: Actor, conn: Connection):
    await event(conn, eid, actor)
    status = (await get_round(conn, eid, rid))["status"]
    if status == "draft" and actor["role"] != "admin":
        fail(404, "ROUND_NOT_FOUND")
    return await fetchall(
        conn,
        """SELECT rt.id,rt.event_track_id,coalesce(rt.title_snapshot,et.display_title,t.title) AS title,
           coalesce(rt.artist_snapshot,t.artist_name,t.uploader_name) AS artist,
           t.permalink_url,t.artwork_url,t.provider,t.external_id,t.availability,t.duration_ms,"""
        + EMBED_URL
        + """,
           v.value AS vote,coalesce(v.version,0) AS version
           FROM round_tracks rt JOIN event_tracks et ON et.id=rt.event_track_id
           JOIN tracks t ON t.id=et.track_id
           LEFT JOIN votes v ON v.round_track_id=rt.id AND v.participant_id=%s
           WHERE rt.round_id=%s AND NOT rt.is_excluded ORDER BY rt.position""",
        (actor["id"] if actor["role"] == "participant" else None, rid),
    )


async def excluded_cards(eid: UUID, rid: UUID, actor: Actor, conn: Connection):
    await event(conn, eid, actor)
    await get_round(conn, eid, rid)
    return await fetchall(
        conn,
        """SELECT id,title_snapshot AS title,artist_snapshot AS artist,excluded_at,exclusion_reason
           FROM round_tracks WHERE round_id=%s AND is_excluded ORDER BY excluded_at,id""",
        (rid,),
    )


async def results(eid: UUID, rid: UUID, actor: Actor, conn: Connection):
    item = await event(conn, eid, actor)
    status = (await get_round(conn, eid, rid))["status"]
    if status == "draft" or (
        status != "closed" and not deadline_passed(item) and actor["role"] != "admin"
    ):
        fail(409, "RESULTS_NOT_AVAILABLE")
    return await fetchall(
        conn,
        """SELECT rt.id,rt.event_track_id,rt.title_snapshot AS title,rt.artist_snapshot AS artist,
           t.provider,t.external_id,t.permalink_url,t.artwork_url,t.duration_ms,"""
        + EMBED_URL
        + """,
           count(*) FILTER(WHERE v.value='like') AS likes,
           count(*) FILTER(WHERE v.value='dislike') AS dislikes,
           count(*) FILTER(WHERE v.value IN ('like','dislike')) AS voters,
           count(*) FILTER(WHERE v.value='like')-count(*) FILTER(WHERE v.value='dislike') AS score
           FROM round_tracks rt JOIN event_tracks et ON et.id=rt.event_track_id
           JOIN tracks t ON t.id=et.track_id LEFT JOIN votes v ON v.round_track_id=rt.id
           WHERE rt.round_id=%s AND NOT rt.is_excluded GROUP BY rt.id,t.id
           ORDER BY score DESC,likes DESC,rt.id""",
        (rid,),
    )


PLAYLIST_FIELDS = (
    "event_track_id",
    "title",
    "artist",
    "provider",
    "external_id",
    "permalink_url",
    "embed_url",
    "artwork_url",
    "duration_ms",
    "score",
    "likes",
    "dislikes",
)


async def playlist(eid: UUID, rid: UUID, actor: Actor, conn: Connection):
    return [
        {key: row[key] for key in PLAYLIST_FIELDS}
        for row in await results(eid, rid, actor, conn)
        if row["score"] > 0
    ]


async def exclude_card(
    eid: UUID, rid: UUID, cid: UUID, data: Exclusion, actor: Actor, conn: Connection
):
    require_accepting(await event(conn, eid, actor))
    if (await get_round(conn, eid, rid))["status"] != "open":
        fail(409, "ROUND_NOT_OPEN")
    reason = clean(data.reason)
    if not await fetchone(
        conn,
        """UPDATE round_tracks SET is_excluded=true,excluded_at=now(),exclusion_reason=%s
           WHERE round_id=%s AND id=%s AND NOT is_excluded RETURNING id""",
        (reason, rid, cid),
    ):
        fail(404, "CARD_NOT_FOUND")
    await conn.execute(
        """INSERT INTO audit_log(id,event_id,actor_admin_id,action,entity_type,entity_id,reason)
           VALUES (%s,%s,%s,'card.exclude','round_track',%s,%s)""",
        (uuid4(), eid, actor["id"], cid, reason),
    )
    return {"id": cid, "is_excluded": True}
