from uuid import UUID, uuid4

from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb

from backend.db import Connection, Row
from backend.security import Actor


async def admin_change(
    conn: Connection,
    eid: UUID,
    actor: Actor,
    action: str,
    entity_type: str,
    entity_id: UUID,
    before: Row | None = None,
    after: Row | None = None,
    reason: str | None = None,
):
    await conn.execute(
        """INSERT INTO audit_log(id,event_id,actor_admin_id,action,entity_type,entity_id,
                                 before_data,after_data,reason)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            uuid4(),
            eid,
            actor["id"],
            action,
            entity_type,
            entity_id,
            Jsonb(jsonable_encoder(before)) if before is not None else None,
            Jsonb(jsonable_encoder(after)) if after is not None else None,
            reason,
        ),
    )
