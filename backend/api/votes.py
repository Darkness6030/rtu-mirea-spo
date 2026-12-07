from uuid import UUID

from fastapi import APIRouter

from backend.api.dependencies import CurrentActor, CurrentAdmin, Db
from backend.schemas import (
    BulkVoid,
    VoteData,
)
from backend.services import votes as service

router = APIRouter()


@router.get("/events/{eid}/rounds/{rid}/votes")
async def list_votes(eid: UUID, rid: UUID, actor: CurrentAdmin, conn: Db):
    return await service.list_votes(eid, rid, actor, conn)


@router.post("/events/{eid}/rounds/{rid}/participants/{pid}/votes/void")
async def bulk_void(eid: UUID, rid: UUID, pid: UUID, data: BulkVoid, actor: CurrentAdmin, conn: Db):
    return await service.bulk_void(eid, rid, pid, data.reason, actor, conn)


@router.put("/events/{eid}/rounds/{rid}/cards/{cid}/vote")
async def vote(eid: UUID, rid: UUID, cid: UUID, data: VoteData, actor: CurrentActor, conn: Db):
    return await service.vote(eid, rid, cid, data, actor, conn)


@router.put("/events/{eid}/rounds/{rid}/cards/{cid}/votes/{pid}")
async def edit_vote(
    eid: UUID, rid: UUID, cid: UUID, pid: UUID, data: VoteData, actor: CurrentAdmin, conn: Db
):
    return await service.edit_vote(eid, rid, cid, pid, data, actor, conn)
