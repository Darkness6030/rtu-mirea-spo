from uuid import UUID

from fastapi import APIRouter

from backend.api.dependencies import CurrentActor, CurrentAdmin, Db
from backend.schemas import (
    ParticipantEdit,
    ParticipantName,
)
from backend.services import participants as service

router = APIRouter()


@router.get("/events/{eid}/profile")
async def own_profile(eid: UUID, actor: CurrentActor, conn: Db):
    return await service.own_profile(eid, actor, conn)


@router.put("/events/{eid}/profile")
async def edit_own_profile(eid: UUID, data: ParticipantName, actor: CurrentActor, conn: Db):
    return await service.own_profile(eid, actor, conn, data.name)


@router.get("/events/{eid}/participants")
async def participants(eid: UUID, actor: CurrentAdmin, conn: Db):
    return await service.participants(eid, actor, conn)


@router.put("/events/{eid}/participants/{pid}")
async def edit_participant(
    eid: UUID, pid: UUID, data: ParticipantEdit, actor: CurrentAdmin, conn: Db
):
    return await service.edit_participant(eid, pid, data, actor, conn)
