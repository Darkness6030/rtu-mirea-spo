from uuid import UUID

from fastapi import APIRouter

from backend.api.dependencies import CurrentAdmin, Db
from backend.schemas import (
    ParticipantEdit,
)
from backend.services import participants as service

router = APIRouter()


@router.get("/events/{eid}/participants")
async def participants(eid: UUID, actor: CurrentAdmin, conn: Db):
    return await service.participants(eid, actor, conn)


@router.put("/events/{eid}/participants/{pid}")
async def edit_participant(
    eid: UUID, pid: UUID, data: ParticipantEdit, actor: CurrentAdmin, conn: Db
):
    return await service.edit_participant(eid, pid, data, actor, conn)
