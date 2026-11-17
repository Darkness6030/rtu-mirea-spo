from uuid import UUID

from fastapi import APIRouter

from backend.api.dependencies import CurrentActor, CurrentAdmin, Db
from backend.schemas import TrackData, TrackEdit, YouTubeSearchResult
from backend.services import tracks as service

router = APIRouter()


@router.get("/events/{eid}/youtube/search", response_model=list[YouTubeSearchResult])
async def search_tracks(eid: UUID, q: str, actor: CurrentActor, conn: Db):
    return await service.search_tracks(eid, q, actor, conn)


@router.post("/events/{eid}/tracks", status_code=201)
async def add_track(eid: UUID, data: TrackData, actor: CurrentActor, conn: Db):
    return await service.add_track(eid, data, actor, conn)


@router.get("/events/{eid}/tracks")
async def tracks(eid: UUID, actor: CurrentActor, conn: Db):
    return await service.tracks(eid, actor, conn)


@router.put("/events/{eid}/tracks/{tid}")
async def edit_track(eid: UUID, tid: UUID, data: TrackEdit, actor: CurrentAdmin, conn: Db):
    return await service.edit_track(eid, tid, data, actor, conn)
