from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from backend.api.dependencies import CurrentActor, CurrentAdmin, Db
from backend.schemas import TrackData, TrackEdit, TrackSearchResult
from backend.services import tracks as service

router = APIRouter()


@router.get("/events/{eid}/youtube/search", response_model=list[TrackSearchResult])
async def search_tracks(
    eid: UUID, q: str, actor: CurrentActor, conn: Db, page: Annotated[int, Query(ge=1, le=5)] = 1
):
    return await service.search_tracks(eid, q, actor, conn, page)


@router.get("/events/{eid}/soundcloud/search", response_model=list[TrackSearchResult])
async def search_soundcloud(
    eid: UUID, q: str, actor: CurrentActor, conn: Db, page: Annotated[int, Query(ge=1, le=5)] = 1
):
    return await service.search_tracks(eid, q, actor, conn, page, "soundcloud")


@router.post("/events/{eid}/tracks", status_code=201)
async def add_track(eid: UUID, data: TrackData, actor: CurrentActor, conn: Db):
    return await service.add_track(eid, data, actor, conn)


@router.get("/events/{eid}/tracks")
async def tracks(eid: UUID, actor: CurrentActor, conn: Db):
    return await service.tracks(eid, actor, conn)


@router.put("/events/{eid}/tracks/{tid}")
async def edit_track(eid: UUID, tid: UUID, data: TrackEdit, actor: CurrentAdmin, conn: Db):
    return await service.edit_track(eid, tid, data, actor, conn)


@router.post("/events/{eid}/tracks/{tid}/hide", status_code=204)
async def hide_own_track(eid: UUID, tid: UUID, actor: CurrentActor, conn: Db):
    return await service.hide_own_track(eid, tid, actor, conn)
