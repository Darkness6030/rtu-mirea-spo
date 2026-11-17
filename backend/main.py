from fastapi import FastAPI

from backend.api import auth, events, invites, participants, rounds, tracks, votes
from backend.errors import register_handlers

app = FastAPI(title="Track Vote", version="1.0")
register_handlers(app)

for module in (auth, events, invites, participants, tracks, rounds, votes):
    app.include_router(module.router, prefix="/api/v1")
