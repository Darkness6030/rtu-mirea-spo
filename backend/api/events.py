from uuid import UUID

from fastapi import APIRouter

from backend.api.dependencies import CurrentActor, CurrentAdmin, Db
from backend.schemas import (
    EventData,
)
from backend.services import events as service

router = APIRouter()


@router.get("/events")
async def list_events(actor: CurrentAdmin, conn: Db):
    return await service.list_events(actor, conn)


@router.post("/events", status_code=201)
async def create_event(data: EventData, actor: CurrentAdmin, conn: Db):
    return await service.create_event(data, actor, conn)


@router.get("/events/{eid}")
async def read_event(eid: UUID, actor: CurrentActor, conn: Db):
    return await service.read_event(eid, actor, conn)


@router.put("/events/{eid}")
async def edit_event(eid: UUID, data: EventData, actor: CurrentAdmin, conn: Db):
    return await service.edit_event(eid, data, actor, conn)


@router.post("/events/{eid}/state/{target}")
async def event_state(eid: UUID, target: str, actor: CurrentAdmin, conn: Db):
    return await service.event_state(eid, target, actor, conn)
