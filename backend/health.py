"""Process and database checks used by the deployment."""

import asyncio
import os

import psycopg
from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter(include_in_schema=False)


@router.get("/health/live")
async def live():
    return {"status": "live"}


@router.get("/health/ready")
async def ready():
    database_url = os.environ.get("DATABASE_URL")
    if database_url:
        try:
            async with asyncio.timeout(2):
                async with await psycopg.AsyncConnection.connect(database_url) as conn:
                    cursor = await conn.execute("SELECT 1 FROM admins LIMIT 1")
                    if await cursor.fetchone():
                        return {"status": "ready"}
        except (psycopg.Error, TimeoutError):
            pass
    return JSONResponse({"status": "unavailable"}, status_code=503)
