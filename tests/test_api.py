import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql

from backend import main
from backend.integrations import youtube
from backend.security import HASHER

P = "/api/v1"
SCHEMA = Path(__file__).resolve().parents[1] / "database/schema.sql"


@pytest.fixture
def client(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.fail("Set TEST_DATABASE_URL to a dedicated PostgreSQL test database")
    schema = "test_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            test_url = psycopg.conninfo.make_conninfo(url, options=f"-c search_path={schema}")
            monkeypatch.setenv("DATABASE_URL", test_url)
            monkeypatch.setenv("JWT_SECRET", "local-test-key-" * 5)
            with psycopg.connect(test_url) as db:
                db.execute(SCHEMA.read_text())
                for name in ("owner", "other"):
                    db.execute(
                        "INSERT INTO admins(id,login,password_hash,display_name) VALUES (%s,%s,%s,%s)",
                        (uuid4(), name, HASHER.hash("long-test-password"), name),
                    )
            yield TestClient(main.app)
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def auth(client, name="owner"):
    r = client.post(P + "/auth/admin", json={"login": name, "password": "long-test-password"})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def setup_event(client):
    h = auth(client)
    r = client.post(P + "/events", json={"title": "Party"}, headers=h)
    assert r.status_code == 201, r.text
    path = P + "/events/" + r.json()["id"]
    assert client.post(path + "/state/open", headers=h).status_code == 200
    return h, path


def new_link(client, h, path):
    r = client.post(path + "/invites", headers=h, json={"limit": 1})
    assert r.status_code == 201, r.text
    return {"X-Invite-Token": r.json()["invite_token"]}


def open_link(client, h, key):
    return client.post(P + "/invites/open", headers=h | {"Idempotency-Key": key})


def test_auth_event_and_logout(client):
    h, path = setup_event(client)
    assert client.get(path).status_code == 401
    assert client.get(path, headers=auth(client, "other")).status_code == 404
    assert client.put(path, headers=h, json={"title": "New"}).json()["title"] == "New"
    assert client.post(path + "/state/archived", headers=h).status_code == 409
    assert client.post(path + "/state/closed", headers=h).status_code == 200
    assert client.post(path + "/state/archived", headers=h).status_code == 200
    assert client.get(P + "/events", headers=h).json() == []
    assert client.post(P + "/auth/logout", headers=h).status_code == 204
    assert client.get(path, headers=h).status_code == 401


def test_invite_concurrency_and_retry(client):
    h, path = setup_event(client)
    ih = new_link(client, h, path)
    keys = [uuid4().hex, uuid4().hex]
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda k: open_link(client, ih, k), keys))
    assert sorted(r.status_code for r in responses) == [200, 409]
    i = next(i for i, r in enumerate(responses) if r.status_code == 200)
    assert open_link(client, ih, keys[i]).json() == responses[i].json()
    data = {"pass_token": responses[i].json()["pass_token"], "name": "Guest"}
    a = client.post(P + "/auth/join", json=data)
    b = client.post(P + "/auth/join", json=data)
    assert a.status_code == b.status_code == 200
    assert a.json()["participant_id"] == b.json()["participant_id"]
    guest = {"Authorization": "Bearer " + b.json()["access_token"]}
    profile = path + "/profile"
    assert client.get(profile, headers=h).status_code == 403
    assert client.get(profile, headers=guest).json()["display_name"] == "Guest"
    assert client.put(profile, headers=guest, json={"name": "  "}).status_code == 422
    renamed = client.put(profile, headers=guest, json={"name": "  New name  "})
    assert renamed.json() == {"id": a.json()["participant_id"], "display_name": "New name"}
    assert client.post(path + "/state/closed", headers=h).status_code == 200
    assert client.put(profile, headers=guest, json={"name": "Late"}).status_code == 409


def test_round_vote_and_results(client, monkeypatch):
    h, path = setup_event(client)
    ih = new_link(client, h, path)
    invitation = open_link(client, ih, uuid4().hex).json()
    joined = client.post(
        P + "/auth/join", json={"pass_token": invitation["pass_token"], "name": "Guest"}
    )
    assert joined.status_code == 200, joined.text
    p = {"Authorization": "Bearer " + joined.json()["access_token"]}
    video_id = "M7lc1UVf-VE"

    async def fake_lookup(external_id):
        assert external_id == video_id
        return {"title": "Demo", "uploader": "Test channel"}

    async def fake_search(query):
        assert query == "Demo"
        return [
            {
                "external_id": video_id,
                "title": "Demo",
                "permalink_url": youtube.watch_url(video_id),
                "embed_url": youtube.embed_url(video_id),
            }
        ]

    monkeypatch.setattr(youtube, "lookup", fake_lookup)
    monkeypatch.setattr(youtube, "search", fake_search)
    found = client.get(path + "/youtube/search", headers=p, params={"q": "Demo"})
    assert found.status_code == 200, found.text
    assert found.json()[0]["external_id"] == video_id
    first = client.post(path + "/tracks", headers=p, json={"external_id": video_id})
    assert first.status_code == 201, first.text
    tid = first.json()["id"]
    assert (
        client.post(path + "/tracks", headers=p, json={"external_id": video_id}).json()["id"] == tid
    )
    stored = client.get(path + "/tracks", headers=p).json()[0]
    assert stored["provider"] == "youtube"
    assert stored["permalink_url"] == youtube.watch_url(video_id)
    r = client.post(path + "/rounds", headers=h, json={"title": "Round", "track_ids": [tid]})
    assert r.status_code == 201, r.text
    rp = path + "/rounds/" + r.json()["id"]
    assert client.post(rp + "/state/open", headers=h).status_code == 200
    card = client.get(rp + "/cards", headers=p).json()[0]
    assert card["embed_url"] == youtube.embed_url(video_id)
    vp = rp + "/cards/" + card["id"] + "/vote"
    assert client.get(rp + "/results", headers=p).status_code == 409
    a = client.put(vp, headers=p, json={"value": "like", "version": 0})
    assert a.status_code == 200, a.text
    assert client.put(vp, headers=p, json={"value": "like", "version": 0}).json() == a.json()
    assert client.put(vp, headers=p, json={"value": "dislike", "version": 0}).status_code == 409
    correct = vp + "s/" + joined.json()["participant_id"]
    assert (
        client.put(correct, headers=h, json={"value": "dislike", "version": 1}).status_code == 422
    )
    assert (
        client.put(
            correct,
            headers=h,
            json={"value": "dislike", "version": 1, "reason": "Correction"},
        ).json()["version"]
        == 2
    )
    assert client.post(path + "/state/closed", headers=h).status_code == 200
    assert client.put(vp, headers=p, json={"value": "like", "version": 2}).status_code == 409
    assert client.get(rp + "/results", headers=p).json()[0]["score"] == -1


def test_revoked_invite_cannot_register(client):
    h, path = setup_event(client)
    link = client.post(path + "/invites", headers=h, json={"limit": 1}).json()
    ih = {"X-Invite-Token": link["invite_token"]}
    ticket = open_link(client, ih, uuid4().hex).json()
    assert client.delete(path + "/invites/" + link["id"], headers=h).status_code == 204
    assert (
        client.post(
            P + "/auth/join", json={"pass_token": ticket["pass_token"], "name": "Guest"}
        ).status_code
        == 404
    )


def test_participant_scoped_and_blocked(client):
    h, path = setup_event(client)
    _, other = setup_event(client)
    ticket = open_link(client, new_link(client, h, path), uuid4().hex).json()
    joined = client.post(
        P + "/auth/join", json={"pass_token": ticket["pass_token"], "name": "Guest"}
    ).json()
    ph = {"Authorization": "Bearer " + joined["access_token"]}
    assert client.get(path, headers=ph).status_code == 200
    assert client.get(other, headers=ph).status_code == 404
    assert client.get(path + "/participants", headers=ph).status_code == 403
    assert (
        client.put(
            path + "/participants/" + joined["participant_id"],
            headers=h,
            json={"name": "Guest", "status": "blocked"},
        ).status_code
        == 200
    )
    assert client.get(path, headers=ph).status_code == 403


def test_event_creation_rolls_back_when_validation_fails(client):
    headers = auth(client)
    response = client.post(
        P + "/events",
        headers=headers,
        json={"title": "Invalid schedule", "ends_at": "2030-01-01T00:00:00Z"},
    )
    assert response.status_code == 422
    assert response.json() == {"error": {"code": "INVALID_DATES"}}
    assert client.get(P + "/events", headers=headers).json() == []
