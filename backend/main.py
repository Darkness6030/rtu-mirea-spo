import hashlib
import os
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
import psycopg
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

app = FastAPI(title="Track Vote", version="1.0")
P = "/api/v1"
HASHER = PasswordHasher()
BEARER = HTTPBearer(auto_error=False)


def fail(status, code):
    raise HTTPException(status, detail=code)


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return JSONResponse(
        {"error": {"code": exc.detail}},
        status_code=exc.status_code,
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse({"error": {"code": "VALIDATION_ERROR"}}, status_code=422)


@app.exception_handler(psycopg.IntegrityError)
async def integrity_error(request: Request, exc: psycopg.IntegrityError):
    return JSONResponse({"error": {"code": "CONSTRAINT_CONFLICT"}}, status_code=409)


def db():
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        yield conn


def now():
    return datetime.now(UTC)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def key():
    value = os.environ.get("JWT_SECRET", "")
    if len(value.encode()) < 32:
        raise RuntimeError("JWT_SECRET must contain at least 32 bytes")
    return value


def issue(conn, role, subject):
    table, column = (
        ("admin_sessions", "admin_id")
        if role == "admin"
        else ("participant_sessions", "participant_id")
    )
    sid, issued = uuid4(), now()
    expiry = issued + timedelta(hours=2)
    token = jwt.encode(
        dict(
            sub=str(subject),
            jti=str(sid),
            role=role,
            iat=issued,
            exp=expiry,
            iss="track-vote",
            aud="track-vote-api",
        ),
        key(),
        algorithm="HS256",
    )
    conn.execute(
        f"INSERT INTO {table}(id,{column},token_hash,expires_at) VALUES (%s,%s,%s,%s)",
        (sid, subject, digest(token), expiry),
    )
    return {"access_token": token, "token_type": "bearer"}


def identity(
    credentials: HTTPAuthorizationCredentials | None = Depends(BEARER),
    conn=Depends(db, scope="function"),
):
    if not credentials:
        fail(401, "INVALID_TOKEN")
    token = credentials.credentials
    try:
        claims = jwt.decode(
            token,
            key(),
            algorithms=["HS256"],
            issuer="track-vote",
            audience="track-vote-api",
            options={"require": ["exp", "iat", "sub", "jti", "role"]},
        )
        sid, subject = UUID(claims["jti"]), UUID(claims["sub"])
    except (jwt.PyJWTError, ValueError, TypeError):
        fail(401, "INVALID_TOKEN")
    role = claims["role"]
    if role == "admin":
        query = """SELECT a.id FROM admin_sessions s JOIN admins a ON a.id=s.admin_id
                   WHERE a.is_active"""
    elif role == "participant":
        query = """SELECT a.id,a.event_id,a.status FROM participant_sessions s
                   JOIN participants a ON a.id=s.participant_id WHERE true"""
    else:
        fail(401, "INVALID_TOKEN")
    actor = conn.execute(
        query
        + """ AND a.id=%s AND s.id=%s AND s.token_hash=%s
                     AND s.revoked_at IS NULL AND s.expires_at>now()""",
        (subject, sid, digest(token)),
    ).fetchone()
    if not actor:
        fail(401, "INVALID_TOKEN")
    if actor.get("status") == "blocked":
        fail(403, "PARTICIPANT_BLOCKED")
    return actor | {"role": role, "sid": sid}


def admin(actor=Depends(identity)):
    if actor["role"] != "admin":
        fail(403, "ADMIN_REQUIRED")
    return actor


def event(conn, eid, actor=None):
    item = conn.execute("SELECT * FROM events WHERE id=%s FOR UPDATE", (eid,)).fetchone()
    if not item:
        fail(404, "EVENT_NOT_FOUND")
    if actor and (
        (actor["role"] == "admin" and actor["id"] != item["owner_id"])
        or (actor["role"] == "participant" and actor["event_id"] != eid)
    ):
        fail(404, "EVENT_NOT_FOUND")
    if actor and actor["role"] == "participant":
        state = conn.execute(
            "SELECT status FROM participants WHERE id=%s", (actor["id"],)
        ).fetchone()
        if not state or state["status"] != "active":
            fail(403, "PARTICIPANT_BLOCKED")
    return item


def require_open(item):
    if item["status"] != "open":
        fail(409, "EVENT_NOT_OPEN")


class Credentials(BaseModel):
    login: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=256)


class EventData(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    starts_at: datetime | None = None
    ends_at: datetime | None = None


class InviteData(BaseModel):
    limit: int = Field(gt=0)
    expires_at: datetime | None = None


class JoinData(BaseModel):
    pass_token: str = Field(min_length=32, max_length=150)
    name: str = Field(min_length=1, max_length=50)


class RoundData(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    track_ids: list[UUID] = Field(min_length=1, max_length=500)


class TrackData(BaseModel):
    external_id: str = Field(min_length=1, max_length=160)


class ParticipantEdit(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    status: str = Field(pattern="^(active|blocked)$")


class TrackEdit(BaseModel):
    display_title: str | None = Field(default=None, max_length=200)
    status: str = Field(pattern="^(active|hidden)$")


class VoteData(BaseModel):
    value: str = Field(pattern="^(like|dislike|void)$")
    version: int = Field(default=0, ge=0)
    reason: str | None = Field(default=None, max_length=1000)


def clean(value, code="INVALID_TEXT"):
    value = value.strip()
    if not value or any(ord(ch) < 32 or 127 <= ord(ch) <= 159 for ch in value):
        fail(422, code)
    return value


def update_event(conn, eid, data):
    fields = data.model_dump()
    fields["title"] = clean(data.title)
    for name in ("starts_at", "ends_at"):
        if fields[name] and fields[name].utcoffset() is None:
            fail(422, "TIMEZONE_REQUIRED")
    if data.ends_at and (not data.starts_at or data.ends_at <= data.starts_at):
        fail(422, "INVALID_DATES")
    return conn.execute(
        """UPDATE events SET title=%(title)s,description=%(description)s,
           starts_at=%(starts_at)s,ends_at=%(ends_at)s,updated_at=now()
           WHERE id=%(id)s RETURNING *""",
        fields | {"id": eid},
    ).fetchone()


@app.post(P + "/auth/admin")
def login(data: Credentials, conn=Depends(db, scope="function")):
    row = conn.execute(
        "SELECT * FROM admins WHERE login=%s AND is_active",
        (data.login.strip().lower(),),
    ).fetchone()
    try:
        if not row or not HASHER.verify(row["password_hash"], data.password):
            fail(401, "INVALID_CREDENTIALS")
    except VerificationError:
        fail(401, "INVALID_CREDENTIALS")
    return issue(conn, "admin", row["id"])


@app.post(P + "/auth/logout", status_code=204)
def logout(actor=Depends(identity), conn=Depends(db, scope="function")):
    table = "admin_sessions" if actor["role"] == "admin" else "participant_sessions"
    conn.execute(f"UPDATE {table} SET revoked_at=now() WHERE id=%s", (actor["sid"],))


@app.get(P + "/events")
def list_events(actor=Depends(admin), conn=Depends(db, scope="function")):
    return conn.execute(
        "SELECT * FROM events WHERE owner_id=%s AND status<>'archived' ORDER BY created_at DESC",
        (actor["id"],),
    ).fetchall()


@app.post(P + "/events", status_code=201)
def create_event(data: EventData, actor=Depends(admin), conn=Depends(db, scope="function")):
    eid = uuid4()
    conn.execute(
        "INSERT INTO events(id,owner_id,title) VALUES (%s,%s,%s)",
        (eid, actor["id"], clean(data.title)),
    )
    return update_event(conn, eid, data)


@app.get(P + "/events/{eid}")
def read_event(eid: UUID, actor=Depends(identity), conn=Depends(db, scope="function")):
    return event(conn, eid, actor)


@app.put(P + "/events/{eid}")
def edit_event(
    eid: UUID, data: EventData, actor=Depends(admin), conn=Depends(db, scope="function")
):
    if event(conn, eid, actor)["status"] not in ("draft", "open"):
        fail(409, "EVENT_READ_ONLY")
    return update_event(conn, eid, data)


@app.post(P + "/events/{eid}/state/{target}")
def event_state(eid: UUID, target: str, actor=Depends(admin), conn=Depends(db, scope="function")):
    old = event(conn, eid, actor)["status"]
    if old == target:
        return {"status": old}
    if {"draft": "open", "open": "closed", "closed": "archived"}.get(old) != target:
        fail(409, "INVALID_TRANSITION")
    if target == "closed":
        conn.execute(
            """UPDATE voting_rounds SET status='closed',closed_at=clock_timestamp()
               WHERE event_id=%s AND status='open'""",
            (eid,),
        )
    conn.execute("UPDATE events SET status=%s,updated_at=now() WHERE id=%s", (target, eid))
    return {"status": target}


@app.post(P + "/events/{eid}/invites", status_code=201)
def create_invite(
    eid: UUID,
    data: InviteData,
    actor=Depends(admin),
    conn=Depends(db, scope="function"),
):
    if event(conn, eid, actor)["status"] not in ("draft", "open"):
        fail(409, "EVENT_READ_ONLY")
    if data.expires_at and (data.expires_at.utcoffset() is None or data.expires_at <= now()):
        fail(422, "INVALID_EXPIRY")
    secret = secrets.token_urlsafe(32)
    iid = uuid4()
    conn.execute(
        """INSERT INTO invite_links(id,event_id,token_hash,max_visits,expires_at)
           VALUES (%s,%s,%s,%s,%s)""",
        (iid, eid, digest(secret), data.limit, data.expires_at),
    )
    return {"id": iid, "invite_token": secret, "max_visits": data.limit}


@app.delete(P + "/events/{eid}/invites/{iid}", status_code=204)
def revoke_invite(eid: UUID, iid: UUID, actor=Depends(admin), conn=Depends(db, scope="function")):
    event(conn, eid, actor)
    if not conn.execute(
        """UPDATE invite_links SET revoked_at=coalesce(revoked_at,now())
           WHERE event_id=%s AND id=%s RETURNING id""",
        (eid, iid),
    ).fetchone():
        fail(404, "INVITE_NOT_FOUND")


def live_invite(row):
    if not row or row["revoked_at"] or (row["expires_at"] and row["expires_at"] <= now()):
        fail(404, "INVITE_NOT_AVAILABLE")


@app.post(P + "/invites/open")
def open_invite(request: Request, conn=Depends(db, scope="function")):
    # Header keeps the invitation secret out of API request URLs.
    secret = request.headers.get("X-Invite-Token", "")
    nonce = request.headers.get("Idempotency-Key", "")
    if not 32 <= len(nonce) <= 150:
        fail(422, "OPEN_KEY_REQUIRED")
    item = conn.execute(
        "SELECT id,event_id FROM invite_links WHERE token_hash=%s", (digest(secret),)
    ).fetchone()
    if not item:
        fail(404, "INVITE_NOT_AVAILABLE")
    e = event(conn, item["event_id"])
    require_open(e)
    iid = item["id"]
    invite = conn.execute("SELECT * FROM invite_links WHERE id=%s FOR UPDATE", (iid,)).fetchone()
    live_invite(invite)
    import hmac

    pass_token = hmac.new(
        key().encode(), f"invite-opening:{iid}:{nonce}".encode(), hashlib.sha256
    ).hexdigest()
    previous = conn.execute(
        "SELECT expires_at FROM invite_visits WHERE invite_link_id=%s AND request_key_hash=%s",
        (iid, digest(nonce)),
    ).fetchone()
    if previous:
        if previous["expires_at"] <= now():
            fail(409, "OPEN_KEY_EXPIRED")
        expiry = previous["expires_at"].astimezone(UTC)
    else:
        if not conn.execute(
            """UPDATE invite_links SET used_visits=used_visits+1
               WHERE id=%s AND used_visits<max_visits RETURNING id""",
            (iid,),
        ).fetchone():
            fail(409, "INVITE_LIMIT_REACHED")
        expiry = now() + timedelta(minutes=30)
        conn.execute(
            """INSERT INTO invite_visits
               (id,event_id,invite_link_id,request_key_hash,pass_token_hash,expires_at)
               VALUES (%s,%s,%s,%s,%s,%s)""",
            (uuid4(), e["id"], iid, digest(nonce), digest(pass_token), expiry),
        )
    return {
        "event_id": e["id"],
        "title": e["title"],
        "pass_token": pass_token,
        "expires_at": expiry,
    }


@app.post(P + "/auth/join")
def join(data: JoinData, conn=Depends(db, scope="function")):
    visit = conn.execute(
        "SELECT * FROM invite_visits WHERE pass_token_hash=%s",
        (digest(data.pass_token),),
    ).fetchone()
    if not visit or visit["expires_at"] <= now():
        fail(404, "PASS_NOT_AVAILABLE")
    eid = visit["event_id"]
    require_open(event(conn, eid))
    if visit["expires_at"] <= now():
        fail(404, "PASS_NOT_AVAILABLE")
    live_invite(
        conn.execute(
            "SELECT * FROM invite_links WHERE id=%s FOR UPDATE",
            (visit["invite_link_id"],),
        ).fetchone()
    )
    row = conn.execute(
        "SELECT id,status FROM participants WHERE invite_visit_id=%s", (visit["id"],)
    ).fetchone()
    if row and row["status"] == "blocked":
        fail(403, "PARTICIPANT_BLOCKED")
    pid = row["id"] if row else uuid4()
    if not row:
        conn.execute(
            "INSERT INTO participants(id,event_id,invite_visit_id,display_name) VALUES (%s,%s,%s,%s)",
            (pid, eid, visit["id"], clean(data.name)),
        )
    return issue(conn, "participant", pid) | {"participant_id": pid, "event_id": eid}


@app.get(P + "/events/{eid}/participants")
def participants(eid: UUID, actor=Depends(admin), conn=Depends(db, scope="function")):
    event(conn, eid, actor)
    return conn.execute(
        """SELECT id,display_name,status,joined_at FROM participants
           WHERE event_id=%s ORDER BY joined_at""",
        (eid,),
    ).fetchall()


@app.put(P + "/events/{eid}/participants/{pid}")
def edit_participant(
    eid: UUID,
    pid: UUID,
    data: ParticipantEdit,
    actor=Depends(admin),
    conn=Depends(db, scope="function"),
):
    require_open(event(conn, eid, actor))
    row = conn.execute(
        """UPDATE participants SET display_name=%s,status=%s,updated_at=now()
           WHERE event_id=%s AND id=%s RETURNING id,display_name,status""",
        (clean(data.name), data.status, eid, pid),
    ).fetchone()
    if not row:
        fail(404, "PARTICIPANT_NOT_FOUND")
    return row


def soundcloud(path, params=None):
    import httpx

    token = os.environ.get("SOUNDCLOUD_ACCESS_TOKEN")
    if not token:
        fail(503, "SOUNDCLOUD_NOT_CONFIGURED")
    try:
        response = httpx.get(
            f"https://api.soundcloud.com/{path}",
            params=params,
            headers={"Authorization": f"OAuth {token}"},
            timeout=5,
        )
        if response.status_code == 404:
            fail(404, "TRACK_NOT_FOUND")
        if response.status_code == 429:
            fail(503, "SOUNDCLOUD_RATE_LIMIT")
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError):
        fail(502, "SOUNDCLOUD_UNAVAILABLE")


@app.get(P + "/events/{eid}/soundcloud/search")
def search_tracks(eid: UUID, q: str, actor=Depends(identity), conn=Depends(db, scope="function")):
    event(conn, eid, actor)
    conn.commit()
    q = clean(q)
    if not 2 <= len(q) <= 200:
        fail(422, "INVALID_QUERY")
    result = soundcloud("tracks", {"q": q, "limit": 20})
    if isinstance(result, dict):
        result = result.get("collection", [])
    return [
        {k: t.get(k) for k in ("urn", "title", "duration", "artwork_url", "permalink_url")}
        | {"uploader": (t.get("user") or {}).get("username")}
        for t in result
    ]


@app.post(P + "/events/{eid}/tracks", status_code=201)
def add_track(
    eid: UUID,
    data: TrackData,
    actor=Depends(identity),
    conn=Depends(db, scope="function"),
):
    import re
    from urllib.parse import quote

    require_open(event(conn, eid, actor))
    conn.commit()
    if not re.fullmatch(r"soundcloud:tracks:[0-9]+", data.external_id):
        fail(422, "INVALID_TRACK_ID")
    t = soundcloud("tracks/" + quote(data.external_id, safe=""))
    if (
        not isinstance(t, dict)
        or t.get("urn") != data.external_id
        or not (t.get("title") and t.get("permalink_url"))
    ):
        fail(502, "INVALID_SOUNDCLOUD_RESPONSE")
    require_open(event(conn, eid, actor))
    tid = conn.execute(
        """INSERT INTO tracks(id,external_id,title,artist_name,uploader_name,permalink_url,
           artwork_url,duration_ms) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT(provider,external_id) DO UPDATE SET fetched_at=now(),title=excluded.title,
           artist_name=excluded.artist_name,uploader_name=excluded.uploader_name,
           permalink_url=excluded.permalink_url,artwork_url=excluded.artwork_url,
           duration_ms=excluded.duration_ms RETURNING id""",
        (
            uuid4(),
            data.external_id,
            t["title"],
            t.get("metadata_artist"),
            (t.get("user") or {}).get("username", ""),
            t["permalink_url"],
            t.get("artwork_url"),
            t.get("duration"),
        ),
    ).fetchone()["id"]
    return conn.execute(
        """INSERT INTO event_tracks(id,event_id,track_id,added_by_participant_id,added_by_admin_id)
           VALUES (%s,%s,%s,%s,%s) ON CONFLICT(event_id,track_id)
           DO UPDATE SET track_id=excluded.track_id RETURNING *""",
        (
            uuid4(),
            eid,
            tid,
            actor["id"] if actor["role"] == "participant" else None,
            actor["id"] if actor["role"] == "admin" else None,
        ),
    ).fetchone()


@app.get(P + "/events/{eid}/tracks")
def tracks(eid: UUID, actor=Depends(identity), conn=Depends(db, scope="function")):
    event(conn, eid, actor)
    return conn.execute(
        """SELECT et.id,et.status,coalesce(et.display_title,t.title) AS title,
           coalesce(t.artist_name,t.uploader_name) AS artist,t.permalink_url,t.artwork_url
           FROM event_tracks et JOIN tracks t ON t.id=et.track_id
           WHERE et.event_id=%s AND (%s OR et.status='active') ORDER BY et.created_at""",
        (eid, actor["role"] == "admin"),
    ).fetchall()


@app.put(P + "/events/{eid}/tracks/{tid}")
def edit_track(
    eid: UUID,
    tid: UUID,
    data: TrackEdit,
    actor=Depends(admin),
    conn=Depends(db, scope="function"),
):
    require_open(event(conn, eid, actor))
    row = conn.execute(
        """UPDATE event_tracks SET display_title=%s,status=%s,updated_at=now()
           WHERE event_id=%s AND id=%s RETURNING *""",
        (
            clean(data.display_title) if data.display_title is not None else None,
            data.status,
            eid,
            tid,
        ),
    ).fetchone()
    if not row:
        fail(404, "TRACK_NOT_FOUND")
    return row


@app.post(P + "/events/{eid}/rounds", status_code=201)
def create_round(
    eid: UUID, data: RoundData, actor=Depends(admin), conn=Depends(db, scope="function")
):
    require_open(event(conn, eid, actor))
    rid = uuid4()
    row = conn.execute(
        """INSERT INTO voting_rounds(id,event_id,round_number,title)
           SELECT %s,%s,coalesce(max(round_number),0)+1,%s FROM voting_rounds WHERE event_id=%s
           RETURNING *""",
        (rid, eid, clean(data.title), eid),
    ).fetchone()
    if len(set(data.track_ids)) != len(data.track_ids):
        fail(422, "DUPLICATE_TRACK")
    for i, tid in enumerate(data.track_ids, 1):
        if not conn.execute(
            """INSERT INTO round_tracks(id,event_id,round_id,event_track_id,position)
               SELECT %s,%s,%s,id,%s FROM event_tracks WHERE id=%s AND event_id=%s AND status='active'
               RETURNING id""",
            (uuid4(), eid, rid, i, tid, eid),
        ).fetchone():
            fail(404, "TRACK_NOT_FOUND")
    return row


def get_round(conn, eid, rid):
    row = conn.execute(
        "SELECT * FROM voting_rounds WHERE event_id=%s AND id=%s FOR UPDATE", (eid, rid)
    ).fetchone()
    if not row:
        fail(404, "ROUND_NOT_FOUND")
    return row


@app.post(P + "/events/{eid}/rounds/{rid}/state/{target}")
def round_state(
    eid: UUID,
    rid: UUID,
    target: str,
    actor=Depends(admin),
    conn=Depends(db, scope="function"),
):
    require_open(event(conn, eid, actor))
    old = get_round(conn, eid, rid)["status"]
    if target == old:
        return {"status": old}
    if {"draft": "open", "open": "closed"}.get(old) != target:
        fail(409, "INVALID_TRANSITION")
    if target == "open":
        cards = conn.execute(
            """UPDATE round_tracks rt SET title_snapshot=coalesce(et.display_title,t.title),
               artist_snapshot=coalesce(t.artist_name,t.uploader_name)
               FROM event_tracks et JOIN tracks t ON t.id=et.track_id
               WHERE rt.round_id=%s AND et.id=rt.event_track_id AND et.status='active'""",
            (rid,),
        ).rowcount
        total = conn.execute(
            "SELECT count(*) AS n FROM round_tracks WHERE round_id=%s", (rid,)
        ).fetchone()["n"]
        if not cards or cards != total:
            fail(409, "ROUND_TRACKS_UNAVAILABLE")
        conn.execute(
            "UPDATE voting_rounds SET status='open',opened_at=clock_timestamp() WHERE id=%s",
            (rid,),
        )
    else:
        conn.execute(
            "UPDATE voting_rounds SET status='closed',closed_at=clock_timestamp() WHERE id=%s",
            (rid,),
        )
    return {"status": target}


@app.get(P + "/events/{eid}/rounds")
def rounds(eid: UUID, actor=Depends(identity), conn=Depends(db, scope="function")):
    event(conn, eid, actor)
    return conn.execute(
        """SELECT * FROM voting_rounds WHERE event_id=%s AND (%s OR status<>'draft')
           ORDER BY round_number""",
        (eid, actor["role"] == "admin"),
    ).fetchall()


@app.get(P + "/events/{eid}/rounds/{rid}/cards")
def cards(eid: UUID, rid: UUID, actor=Depends(identity), conn=Depends(db, scope="function")):
    event(conn, eid, actor)
    status = get_round(conn, eid, rid)["status"]
    if status == "draft" and actor["role"] != "admin":
        fail(404, "ROUND_NOT_FOUND")
    return conn.execute(
        """SELECT rt.id,coalesce(rt.title_snapshot,et.display_title,t.title) AS title,
           coalesce(rt.artist_snapshot,t.artist_name,t.uploader_name) AS artist,
           t.permalink_url,t.artwork_url,v.value AS vote,coalesce(v.version,0) AS version
           FROM round_tracks rt JOIN event_tracks et ON et.id=rt.event_track_id
           JOIN tracks t ON t.id=et.track_id
           LEFT JOIN votes v ON v.round_track_id=rt.id AND v.participant_id=%s
           WHERE rt.round_id=%s AND NOT rt.is_excluded ORDER BY rt.position""",
        (actor["id"] if actor["role"] == "participant" else None, rid),
    ).fetchall()


def record_vote(conn, eid, rid, cid, pid, data, actor):
    require_open(event(conn, eid, actor))
    if get_round(conn, eid, rid)["status"] != "open":
        fail(409, "ROUND_NOT_OPEN")
    if not conn.execute(
        "SELECT id FROM round_tracks WHERE id=%s AND round_id=%s AND NOT is_excluded",
        (cid, rid),
    ).fetchone():
        fail(404, "CARD_NOT_FOUND")
    old = conn.execute(
        "SELECT id,value,version FROM votes WHERE round_track_id=%s AND participant_id=%s",
        (cid, pid),
    ).fetchone()
    is_admin = actor["role"] == "admin"
    reason = clean(data.reason or "", "REASON_REQUIRED") if is_admin else None
    if not old and (is_admin or data.value == "void"):
        fail(404, "VOTE_NOT_FOUND")
    if old and old["value"] == data.value:
        return old
    if (old["version"] if old else 0) != data.version:
        fail(409, "VOTE_VERSION_CONFLICT")
    if old:
        row = conn.execute(
            """UPDATE votes SET value=%s,version=version+1,updated_at=now() WHERE id=%s
               RETURNING id,value,version""",
            (data.value, old["id"]),
        ).fetchone()
    else:
        row = conn.execute(
            """INSERT INTO votes(id,event_id,round_track_id,participant_id,value)
               VALUES (%s,%s,%s,%s,%s) RETURNING id,value,version""",
            (uuid4(), eid, cid, pid, data.value),
        ).fetchone()
    if old:
        conn.execute(
            """INSERT INTO audit_log(id,event_id,actor_admin_id,actor_participant_id,action,
               entity_type,entity_id,before_data,after_data,reason)
               VALUES (%s,%s,%s,%s,'vote.update','vote',%s,%s,%s,%s)""",
            (
                uuid4(),
                eid,
                actor["id"] if is_admin else None,
                None if is_admin else actor["id"],
                row["id"],
                Jsonb({"value": old["value"], "version": old["version"]}),
                Jsonb({"value": row["value"], "version": row["version"]}),
                reason,
            ),
        )
    return row


@app.put(P + "/events/{eid}/rounds/{rid}/cards/{cid}/vote")
def vote(
    eid: UUID,
    rid: UUID,
    cid: UUID,
    data: VoteData,
    actor=Depends(identity),
    conn=Depends(db, scope="function"),
):
    if actor["role"] != "participant":
        fail(403, "PARTICIPANT_REQUIRED")
    return record_vote(conn, eid, rid, cid, actor["id"], data, actor)


@app.put(P + "/events/{eid}/rounds/{rid}/cards/{cid}/votes/{pid}")
def edit_vote(
    eid: UUID,
    rid: UUID,
    cid: UUID,
    pid: UUID,
    data: VoteData,
    actor=Depends(admin),
    conn=Depends(db, scope="function"),
):
    return record_vote(conn, eid, rid, cid, pid, data, actor)


@app.get(P + "/events/{eid}/rounds/{rid}/results")
def results(eid: UUID, rid: UUID, actor=Depends(identity), conn=Depends(db, scope="function")):
    event(conn, eid, actor)
    status = get_round(conn, eid, rid)["status"]
    if status == "draft" or (status != "closed" and actor["role"] != "admin"):
        fail(409, "RESULTS_NOT_AVAILABLE")
    return conn.execute(
        """SELECT rt.id,rt.title_snapshot AS title,rt.artist_snapshot AS artist,
           count(*) FILTER(WHERE v.value='like') AS likes,
           count(*) FILTER(WHERE v.value='dislike') AS dislikes,
           count(*) FILTER(WHERE v.value IN ('like','dislike')) AS voters,
           count(*) FILTER(WHERE v.value='like')-count(*) FILTER(WHERE v.value='dislike') AS score
           FROM round_tracks rt LEFT JOIN votes v ON v.round_track_id=rt.id
           WHERE rt.round_id=%s AND NOT rt.is_excluded GROUP BY rt.id
           ORDER BY score DESC,likes DESC,rt.id""",
        (rid,),
    ).fetchall()


@app.get(P + "/events/{eid}/invites")
def list_invites(eid: UUID, actor=Depends(admin), conn=Depends(db, scope="function")):
    event(conn, eid, actor)
    return conn.execute(
        """SELECT id,max_visits,used_visits,expires_at,revoked_at FROM invite_links
           WHERE event_id=%s ORDER BY created_at""",
        (eid,),
    ).fetchall()


@app.put(P + "/events/{eid}/invites/{iid}")
def edit_invite(
    eid: UUID,
    iid: UUID,
    data: InviteData,
    actor=Depends(admin),
    conn=Depends(db, scope="function"),
):
    if event(conn, eid, actor)["status"] not in ("open", "draft"):
        fail(409, "EVENT_READ_ONLY")
    row = conn.execute(
        "SELECT * FROM invite_links WHERE event_id=%s AND id=%s FOR UPDATE", (eid, iid)
    ).fetchone()
    if not row:
        fail(404, "INVITE_NOT_FOUND")
    if row["revoked_at"] or data.limit < row["used_visits"]:
        fail(409, "INVITE_NOT_EDITABLE")
    if data.expires_at and (data.expires_at.utcoffset() is None or data.expires_at <= now()):
        fail(422, "INVALID_EXPIRY")
    return conn.execute(
        """UPDATE invite_links SET max_visits=%s,expires_at=%s WHERE id=%s
           RETURNING id,max_visits,used_visits,expires_at,revoked_at""",
        (data.limit, data.expires_at, iid),
    ).fetchone()


class Exclusion(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


@app.post(P + "/events/{eid}/rounds/{rid}/cards/{cid}/exclude")
def exclude_card(
    eid: UUID,
    rid: UUID,
    cid: UUID,
    data: Exclusion,
    actor=Depends(admin),
    conn=Depends(db, scope="function"),
):
    require_open(event(conn, eid, actor))
    if get_round(conn, eid, rid)["status"] != "open":
        fail(409, "ROUND_NOT_OPEN")
    reason = clean(data.reason)
    if not conn.execute(
        """UPDATE round_tracks SET is_excluded=true,excluded_at=now(),exclusion_reason=%s
           WHERE round_id=%s AND id=%s AND NOT is_excluded RETURNING id""",
        (reason, rid, cid),
    ).fetchone():
        fail(404, "CARD_NOT_FOUND")
    conn.execute(
        """INSERT INTO audit_log(id,event_id,actor_admin_id,action,entity_type,entity_id,reason)
           VALUES (%s,%s,%s,'card.exclude','round_track',%s,%s)""",
        (uuid4(), eid, actor["id"], cid, reason),
    )
    return {"id": cid, "is_excluded": True}
