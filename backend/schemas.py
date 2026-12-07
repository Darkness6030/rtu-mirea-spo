from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class Credentials(BaseModel):
    login: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=256)


class EventData(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    submission_deadline: date | None = None
    event_date: date | None = None


class InviteData(BaseModel):
    limit: int = Field(gt=0)
    expires_at: datetime | None = None
    label: str | None = Field(default=None, max_length=100)


class JoinData(BaseModel):
    pass_token: str = Field(min_length=32, max_length=150)
    name: str = Field(min_length=1, max_length=50)


class RoundData(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    track_ids: list[UUID] = Field(min_length=1, max_length=500)


Provider = Literal["youtube", "soundcloud"]


class TrackData(BaseModel):
    provider: Provider = "youtube"
    external_id: str = Field(min_length=1, max_length=20)


class ParticipantName(BaseModel):
    name: str = Field(min_length=1, max_length=50)


class ParticipantEdit(ParticipantName):
    status: str = Field(pattern="^(active|blocked)$")


class TrackEdit(BaseModel):
    display_title: str | None = Field(default=None, max_length=200)
    status: str = Field(pattern="^(active|hidden)$")


class VoteData(BaseModel):
    value: str = Field(pattern="^(like|dislike|void)$")
    version: int = Field(default=0, ge=0)
    reason: str | None = Field(default=None, max_length=1000)


class Exclusion(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


class BulkVoid(Exclusion):
    confirmed: Literal[True]


class RecoveryData(BaseModel):
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


class TrackSearchResult(BaseModel):
    provider: Provider
    external_id: str
    title: str
    uploader: str | None = None
    duration_ms: int | None = None
    artwork_url: str | None = None
    permalink_url: str
    embed_url: str
