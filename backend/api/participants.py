from uuid import UUID

from fastapi import APIRouter

from backend.api.dependencies import CurrentActor, CurrentAdmin, Db
from backend.schemas import (
    Exclusion,
    ParticipantEdit,
    ParticipantName,
    RecoveryData,
)
from backend.services import participants as service

router = APIRouter()


@router.post("/auth/recover")
async def claim_recovery(data: RecoveryData, conn: Db):
    return await service.claim_recovery(data.token, conn)


@router.post("/events/{eid}/participants/{pid}/recovery", status_code=201)
async def start_recovery(eid: UUID, pid: UUID, data: Exclusion, actor: CurrentAdmin, conn: Db):
    return await service.start_recovery(eid, pid, data.reason, actor, conn)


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
