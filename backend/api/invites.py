from uuid import UUID

from fastapi import APIRouter, Request

from backend.api.dependencies import CurrentAdmin, Db
from backend.schemas import (
    InviteData,
    JoinData,
)
from backend.services import invites as service

router = APIRouter()


@router.post("/events/{eid}/invites", status_code=201)
async def create_invite(eid: UUID, data: InviteData, actor: CurrentAdmin, conn: Db):
    return await service.create_invite(eid, data, actor, conn)


@router.delete("/events/{eid}/invites/{iid}", status_code=204)
async def revoke_invite(eid: UUID, iid: UUID, actor: CurrentAdmin, conn: Db):
    return await service.revoke_invite(eid, iid, actor, conn)


@router.post("/invites/open")
async def open_invite(request: Request, conn: Db):
    return await service.open_invite(
        request.headers.get("X-Invite-Token", ""), request.headers.get("Idempotency-Key", ""), conn
    )


@router.post("/auth/join")
async def join(data: JoinData, conn: Db):
    return await service.join(data, conn)


@router.get("/events/{eid}/invites")
async def list_invites(eid: UUID, actor: CurrentAdmin, conn: Db):
    return await service.list_invites(eid, actor, conn)


@router.put("/events/{eid}/invites/{iid}")
async def edit_invite(eid: UUID, iid: UUID, data: InviteData, actor: CurrentAdmin, conn: Db):
    return await service.edit_invite(eid, iid, data, actor, conn)
