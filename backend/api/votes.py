from uuid import UUID

from fastapi import APIRouter

from backend.api.dependencies import CurrentActor, CurrentAdmin, Db
from backend.schemas import (
    VoteData,
)
from backend.services import votes as service

router = APIRouter()


@router.put("/events/{eid}/rounds/{rid}/cards/{cid}/vote")
async def vote(eid: UUID, rid: UUID, cid: UUID, data: VoteData, actor: CurrentActor, conn: Db):
    return await service.vote(eid, rid, cid, data, actor, conn)


@router.put("/events/{eid}/rounds/{rid}/cards/{cid}/votes/{pid}")
async def edit_vote(
    eid: UUID, rid: UUID, cid: UUID, pid: UUID, data: VoteData, actor: CurrentAdmin, conn: Db
):
    return await service.edit_vote(eid, rid, cid, pid, data, actor, conn)
