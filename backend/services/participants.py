from uuid import UUID

from backend.db import Connection, fetchall, fetchone
from backend.errors import fail
from backend.schemas import ParticipantEdit
from backend.security import Actor
from backend.services.events import event, require_open
from backend.validation import clean


async def participants(eid: UUID, actor: Actor, conn: Connection):
    await event(conn, eid, actor)
    return await fetchall(
        conn,
        """SELECT id,display_name,status,joined_at FROM participants
           WHERE event_id=%s ORDER BY joined_at""",
        (eid,),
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
