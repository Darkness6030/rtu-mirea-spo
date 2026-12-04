from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend import health
from backend.api import auth, events, invites, participants, rounds, tracks, votes
from backend.errors import register_handlers

app = FastAPI(title="Track Vote", version="1.0")
register_handlers(app)
app.include_router(health.router)

for module in (auth, events, invites, participants, tracks, rounds, votes):
    app.include_router(module.router, prefix="/api/v1")

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
app.mount("/assets", StaticFiles(directory=FRONTEND), name="assets")


@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(FRONTEND / "index.html", headers={"Cache-Control": "no-cache"})
