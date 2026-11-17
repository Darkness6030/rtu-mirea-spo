from uuid import UUID, uuid4

from backend.db import Connection, fetchall, fetchone
from backend.errors import fail
from backend.integrations import soundcloud
from backend.schemas import TrackData, TrackEdit
from backend.security import Actor
from backend.services.events import event, require_open
from backend.validation import clean


async def search_tracks(eid: UUID, q: str, actor: Actor, conn: Connection):
    await event(conn, eid, actor)
    # Do not hold the event lock while waiting for SoundCloud.
    await conn.commit()
    q = clean(q)
    if not 2 <= len(q) <= 200:
        fail(422, "INVALID_QUERY")
    result = await soundcloud.request("tracks", {"q": q, "limit": 20})
    if isinstance(result, dict):
        result = result.get("collection", [])
    return [
        {k: t.get(k) for k in ("urn", "title", "duration", "artwork_url", "permalink_url")}
        | {"uploader": (t.get("user") or {}).get("username")}
        for t in result
    ]


async def add_track(eid: UUID, data: TrackData, actor: Actor, conn: Connection):
    import re
    from urllib.parse import quote

    require_open(await event(conn, eid, actor))
    # Do not hold the event lock while waiting for SoundCloud.
    await conn.commit()
    if not re.fullmatch("soundcloud:tracks:[0-9]+", data.external_id):
        fail(422, "INVALID_TRACK_ID")
    t = await soundcloud.request("tracks/" + quote(data.external_id, safe=""))
    if (
        not isinstance(t, dict)
        or t.get("urn") != data.external_id
        or (not (t.get("title") and t.get("permalink_url")))
    ):
        fail(502, "INVALID_SOUNDCLOUD_RESPONSE")
    require_open(await event(conn, eid, actor))
    tid = (
        await fetchone(
            conn,
            """INSERT INTO tracks(id,external_id,title,artist_name,uploader_name,permalink_url,
           artwork_url,duration_ms) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT(provider,external_id) DO UPDATE SET fetched_at=now(),title=excluded.title,
           artist_name=excluded.artist_name,uploader_name=excluded.uploader_name,
           permalink_url=excluded.permalink_url,artwork_url=excluded.artwork_url,
           duration_ms=excluded.duration_ms RETURNING id""",
            (
                uuid4(),
                data.external_id,
                t["title"],
                t.get("metadata_artist"),
                (t.get("user") or {}).get("username", ""),
                t["permalink_url"],
                t.get("artwork_url"),
                t.get("duration"),
            ),
        )
    )["id"]
    return await fetchone(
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


async def tracks(eid: UUID, actor: Actor, conn: Connection):
    await event(conn, eid, actor)
    return await fetchall(
        conn,
        """SELECT et.id,et.status,coalesce(et.display_title,t.title) AS title,
           coalesce(t.artist_name,t.uploader_name) AS artist,t.permalink_url,t.artwork_url
           FROM event_tracks et JOIN tracks t ON t.id=et.track_id
           WHERE et.event_id=%s AND (%s OR et.status='active') ORDER BY et.created_at""",
        (eid, actor["role"] == "admin"),
    )


async def edit_track(eid: UUID, tid: UUID, data: TrackEdit, actor: Actor, conn: Connection):
    require_open(await event(conn, eid, actor))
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
