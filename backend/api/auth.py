from fastapi import APIRouter

from backend.api.dependencies import CurrentActor, Db
from backend.schemas import Credentials
from backend.services import auth as service

router = APIRouter()


@router.post("/auth/admin")
async def login(data: Credentials, conn: Db):
    return await service.login(data, conn)


@router.post("/auth/logout", status_code=204)
async def logout(actor: CurrentActor, conn: Db):
    return await service.logout(actor, conn)
