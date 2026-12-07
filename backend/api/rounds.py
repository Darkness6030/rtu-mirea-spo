from uuid import UUID

from fastapi import APIRouter

from backend.api.dependencies import CurrentActor, CurrentAdmin, Db
from backend.schemas import (
    Exclusion,
    RoundData,
)
from backend.services import rounds as service

router = APIRouter()


@router.post("/events/{eid}/rounds", status_code=201)
async def create_round(eid: UUID, data: RoundData, actor: CurrentAdmin, conn: Db):
    return await service.create_round(eid, data, actor, conn)


@router.put("/events/{eid}/rounds/{rid}")
async def edit_round(eid: UUID, rid: UUID, data: RoundData, actor: CurrentAdmin, conn: Db):
    return await service.edit_round(eid, rid, data, actor, conn)


@router.post("/events/{eid}/rounds/{rid}/state/{target}")
async def round_state(eid: UUID, rid: UUID, target: str, actor: CurrentAdmin, conn: Db):
    return await service.round_state(eid, rid, target, actor, conn)


@router.get("/events/{eid}/rounds")
async def rounds(eid: UUID, actor: CurrentActor, conn: Db):
    return await service.rounds(eid, actor, conn)


@router.get("/events/{eid}/rounds/{rid}/cards")
async def cards(eid: UUID, rid: UUID, actor: CurrentActor, conn: Db):
    return await service.cards(eid, rid, actor, conn)


@router.get("/events/{eid}/rounds/{rid}/excluded")
async def excluded_cards(eid: UUID, rid: UUID, actor: CurrentAdmin, conn: Db):
    return await service.excluded_cards(eid, rid, actor, conn)


@router.get("/events/{eid}/rounds/{rid}/results")
async def results(eid: UUID, rid: UUID, actor: CurrentActor, conn: Db):
    return await service.results(eid, rid, actor, conn)


@router.get("/events/{eid}/rounds/{rid}/playlist")
async def playlist(eid: UUID, rid: UUID, actor: CurrentAdmin, conn: Db):
    return await service.playlist(eid, rid, actor, conn)


@router.post("/events/{eid}/rounds/{rid}/cards/{cid}/exclude")
async def exclude_card(
    eid: UUID, rid: UUID, cid: UUID, data: Exclusion, actor: CurrentAdmin, conn: Db
):
    return await service.exclude_card(eid, rid, cid, data, actor, conn)
