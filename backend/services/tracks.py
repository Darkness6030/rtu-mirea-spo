from uuid import UUID, uuid4

from backend.db import Connection, fetchall, fetchone
from backend.errors import fail
from backend.integrations import soundcloud, youtube
from backend.schemas import TrackData, TrackEdit
from backend.security import Actor
from backend.services.events import event, require_accepting
from backend.services.rounds import EMBED_URL, sync_automatic_round
from backend.validation import clean

PROVIDERS = {"youtube": youtube, "soundcloud": soundcloud}
TRACK_IDS = {"youtube": youtube.VIDEO_ID, "soundcloud": soundcloud.TRACK_ID}
PERMALINKS = {"youtube": youtube.watch_url, "soundcloud": soundcloud.api_url}


async def search_tracks(
    eid: UUID, q: str, actor: Actor, conn: Connection, page: int = 1, provider: str = "youtube"
):
    await event(conn, eid, actor)
    # Do not hold the event lock while waiting for the provider.
    await conn.commit()
    q = clean(q)
    if not 2 <= len(q) <= 200:
        fail(422, "INVALID_QUERY")
    return [row | {"provider": provider} for row in await PROVIDERS[provider].search(q, page)]


async def add_track(eid: UUID, data: TrackData, actor: Actor, conn: Connection):
    if not TRACK_IDS[data.provider].fullmatch(data.external_id):
        fail(422, "INVALID_TRACK_ID")
    require_accepting(await event(conn, eid, actor))
    # Release the event lock during the provider request.
    await conn.commit()
    t = await PROVIDERS[data.provider].lookup(data.external_id)
    item = await event(conn, eid, actor)
    require_accepting(item)
    tid = (
        await fetchone(
            conn,
            """INSERT INTO tracks(id,provider,external_id,title,uploader_name,permalink_url,
                                artwork_url,duration_ms)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT(provider,external_id) DO UPDATE SET fetched_at=now(),title=excluded.title,
           uploader_name=excluded.uploader_name,permalink_url=excluded.permalink_url,
           artwork_url=excluded.artwork_url,
           duration_ms=coalesce(excluded.duration_ms,tracks.duration_ms) RETURNING id""",
            (
                uuid4(),
                data.provider,
                data.external_id,
                t["title"],
                t.get("uploader") or "",
                t.get("permalink_url") or PERMALINKS[data.provider](data.external_id),
                t.get("artwork_url"),
                t.get("duration_ms"),
            ),
        )
    )["id"]
    track = await fetchone(
        conn,
        """INSERT INTO event_tracks(id,event_id,track_id,added_by_participant_id,added_by_admin_id)
           VALUES (%s,%s,%s,%s,%s) ON CONFLICT(event_id,track_id)
           DO UPDATE SET track_id=excluded.track_id RETURNING *""",
        (
            uuid4(),
            eid,
            tid,
            actor["id"] if actor["role"] == "participant" else None,
            actor["id"] if actor["role"] == "admin" else None,
        ),
    )
    await sync_automatic_round(conn, item)
    require_accepting(item)
    return track


async def tracks(eid: UUID, actor: Actor, conn: Connection):
    await event(conn, eid, actor)
    return await fetchall(
        conn,
        """SELECT et.id,et.status,et.display_title,coalesce(et.display_title,t.title) AS title,
           coalesce(t.artist_name,t.uploader_name) AS artist,t.permalink_url,t.artwork_url,
           t.provider,t.external_id,p.display_name AS suggested_by,
           coalesce(et.added_by_participant_id=%s AND et.status='active' AND NOT EXISTS (
               SELECT 1 FROM round_tracks rt JOIN voting_rounds vr ON vr.id=rt.round_id
               WHERE rt.event_track_id=et.id AND vr.status IN ('open','closed')
           ),false) AS can_hide,"""
        + EMBED_URL
        + """
           FROM event_tracks et JOIN tracks t ON t.id=et.track_id
           LEFT JOIN participants p ON p.id=et.added_by_participant_id
           WHERE et.event_id=%s AND (%s OR et.status='active') ORDER BY et.created_at""",
        (actor["id"] if actor["role"] == "participant" else None, eid, actor["role"] == "admin"),
    )


async def edit_track(eid: UUID, tid: UUID, data: TrackEdit, actor: Actor, conn: Connection):
    require_accepting(await event(conn, eid, actor))
    row = await fetchone(
        conn,
        """UPDATE event_tracks SET display_title=%s,status=%s,updated_at=now()
           WHERE event_id=%s AND id=%s RETURNING *""",
        (
            clean(data.display_title) if data.display_title is not None else None,
            data.status,
            eid,
            tid,
        ),
    )
    if not row:
        fail(404, "TRACK_NOT_FOUND")
    return row


async def hide_own_track(eid: UUID, tid: UUID, actor: Actor, conn: Connection):
    if actor["role"] != "participant":
        fail(403, "PARTICIPANT_REQUIRED")
    require_accepting(await event(conn, eid, actor))
    own = await fetchone(
        conn,
        """SELECT id FROM event_tracks
                 WHERE event_id=%s AND id=%s AND added_by_participant_id=%s""",
        (eid, tid, actor["id"]),
    )
    if not own:
        fail(404, "TRACK_NOT_FOUND")
    if await fetchone(
        conn,
        """SELECT 1 FROM round_tracks rt JOIN voting_rounds vr ON vr.id=rt.round_id
                 WHERE rt.event_track_id=%s AND vr.status IN ('open','closed') LIMIT 1""",
        (tid,),
    ):
        fail(409, "TRACK_ALREADY_IN_ROUND")
    await conn.execute(
        "UPDATE event_tracks SET status='hidden',updated_at=now() WHERE id=%s AND status='active'",
        (tid,),
    )
