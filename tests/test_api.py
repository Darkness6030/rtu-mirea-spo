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

    async def fake_search(query, page):
        assert query == "Demo"
        assert page in (1, 2)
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
    assert found.json()[0]["provider"] == "youtube"
    assert (
        client.get(path + "/youtube/search", headers=p, params={"q": "Demo", "page": 2}).status_code
        == 200
    )
    assert (
        client.get(path + "/youtube/search", headers=p, params={"q": "Demo", "page": 6}).status_code
        == 422
    )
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


def join_guest(client, headers, event_path, name="Guest"):
    link = new_link(client, headers, event_path)
    entrance = open_link(client, link, uuid4().hex)
    response = client.post(
        P + "/auth/join",
        json={
            "pass_token": entrance.json()["pass_token"],
            "name": name,
        },
    )
    assert response.status_code == 200
    actor = response.json()
    return {"Authorization": "Bearer " + actor["access_token"]}, actor["participant_id"], entrance


def test_edit_draft_and_moderate_votes(client, monkeypatch):
    admin_headers, path = setup_event(client)
    guest, pid, _ = join_guest(client, admin_headers, path)

    async def lookup(external_id):
        return {"title": external_id, "uploader": "Artist"}

    monkeypatch.setattr(youtube, "lookup", lookup)
    tracks = []
    for external_id in ("aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"):
        response = client.post(path + "/tracks", headers=guest, json={"external_id": external_id})
        assert response.status_code == 201
        tracks.append(response.json()["id"])
    own_hide = path + f"/tracks/{tracks[2]}/hide"
    other_guest, _, _ = join_guest(client, admin_headers, path, "Other")
    assert client.post(own_hide, headers=other_guest).status_code == 404
    assert client.post(own_hide, headers=guest).status_code == 204

    created = client.post(
        path + "/rounds",
        headers=admin_headers,
        json={
            "title": "Original",
            "track_ids": tracks[:1],
        },
    )
    assert created.status_code == 201
    route = path + "/rounds/" + created.json()["id"]
    proposed = {"title": "Edited", "track_ids": tracks[:2][::-1]}
    assert client.put(route, headers=guest, json=proposed).status_code == 403
    assert client.put(route, headers=admin_headers, json=proposed).json()["title"] == "Edited"
    invalid = {"title": "Unsaved", "track_ids": [tracks[0], str(uuid4())]}
    assert client.put(route, headers=admin_headers, json=invalid).status_code == 404
    invalid["track_ids"] = [tracks[0], tracks[0]]
    assert client.put(route, headers=admin_headers, json=invalid).status_code == 422
    cards = client.get(route + "/cards", headers=admin_headers).json()
    assert [card["event_track_id"] for card in cards] == proposed["track_ids"]
    assert client.get(path + "/rounds", headers=admin_headers).json()[0]["title"] == "Edited"
    assert client.post(route + "/state/open", headers=admin_headers).status_code == 200
    assert client.put(route, headers=admin_headers, json=proposed).status_code == 409
    assert client.post(path + f"/tracks/{tracks[0]}/hide", headers=guest).status_code == 409
    for card in cards:
        response = client.put(
            route + f"/cards/{card['id']}/vote",
            headers=guest,
            json={
                "value": "like",
                "version": 0,
            },
        )
        assert response.status_code == 200
    assert client.get(route + "/votes", headers=guest).status_code == 403
    entries = client.get(route + "/votes", headers=admin_headers).json()
    replaced = client.put(
        route + f"/cards/{entries[0]['card_id']}/votes/{pid}",
        headers=admin_headers,
        json={"value": "dislike", "version": entries[0]["version"], "reason": "Correction"},
    )
    assert replaced.status_code == 200
    assert replaced.json()["value"] == "dislike"

    correction = route + f"/participants/{pid}/votes/void"
    body = {"reason": "Confirmed moderation", "confirmed": True}
    assert client.post(correction, headers=admin_headers, json=body).status_code == 409
    assert (
        client.put(
            path + f"/participants/{pid}",
            headers=admin_headers,
            json={"name": "Guest", "status": "blocked"},
        ).status_code
        == 200
    )
    assert (
        client.post(correction, headers=admin_headers, json=body | {"confirmed": False}).status_code
        == 422
    )
    assert (
        client.post(correction, headers=admin_headers, json=body | {"reason": " "}).status_code
        == 422
    )
    assert client.post(correction, headers=auth(client, "other"), json=body).status_code == 404
    assert client.post(correction, headers=admin_headers, json=body).json() == {"updated": 2}
    assert client.post(correction, headers=admin_headers, json=body).json() == {"updated": 0}
    assert all(
        row["score"] == row["voters"] == 0
        for row in client.get(route + "/results", headers=admin_headers).json()
    )
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        history = db.execute(
            """SELECT before_data,after_data,reason FROM audit_log
               WHERE action='vote.bulk_void' ORDER BY before_data->>'value'"""
        ).fetchall()
    assert len(history) == 2
    assert [prior["value"] for prior, _, _ in history] == ["dislike", "like"]
    assert all(
        after["value"] == "void"
        and prior["participant_id"] == pid
        and prior["version"] + 1 == after["version"]
        and reason == body["reason"]
        for prior, after, reason in history
    )

    card_id = cards[0]["id"]
    assert (
        client.post(
            route + f"/cards/{card_id}/exclude", headers=admin_headers, json={"reason": "Excluded"}
        ).status_code
        == 200
    )
    assert client.post(route + "/state/closed", headers=admin_headers).status_code == 200
    assert client.get(route + "/excluded", headers=admin_headers).json()[0]["id"] == card_id
    assert client.post(correction, headers=admin_headers, json=body).status_code == 409


def test_labeled_invite_audit_and_session_recovery(client):
    admin_headers, path = setup_event(client)
    assert client.put(path, headers=admin_headers, json={"title": "Renamed"}).status_code == 200
    response = client.post(
        path + "/invites", headers=admin_headers, json={"label": "Team", "limit": 1}
    )
    assert response.status_code == 201
    invite_id = response.json()["id"]
    link = {"X-Invite-Token": response.json()["invite_token"]}
    entrance = open_link(client, link, uuid4().hex).json()
    request_data = {"pass_token": entrance["pass_token"], "name": "Guest"}
    guest = client.post(P + "/auth/join", json=request_data).json()
    guest_headers = {"Authorization": "Bearer " + guest["access_token"]}
    people = client.get(path + "/participants", headers=admin_headers).json()
    assert people[0]["invite_label"] == "Team" and people[0]["invite_id"] == invite_id

    recovery_url = path + "/participants/" + guest["participant_id"] + "/recovery"
    first = client.post(recovery_url, headers=admin_headers, json={"reason": "New device"})
    assert first.status_code == 201
    second = client.post(recovery_url, headers=admin_headers, json={"reason": "Second device"})
    assert second.status_code == 201
    assert client.get(path + "/profile", headers=guest_headers).status_code == 401
    assert client.post(P + "/auth/join", json=request_data).status_code == 409
    assert (
        client.post(P + "/auth/recover", json={"token": first.json()["recovery_token"]}).status_code
        == 404
    )
    token = second.json()["recovery_token"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        recovery = list(
            pool.map(lambda _: client.post(P + "/auth/recover", json={"token": token}), range(2))
        )
    assert sorted(result.status_code for result in recovery) == [200, 404]
    accepted = next(result.json() for result in recovery if result.status_code == 200)
    assert accepted["participant_id"] == guest["participant_id"]
    assert (
        client.get(
            path + "/profile",
            headers={
                "Authorization": "Bearer " + accepted["access_token"],
            },
        ).json()["display_name"]
        == "Guest"
    )
    invites = client.get(path + "/invites", headers=admin_headers).json()
    assert invites[0]["used_visits"] == 1
    assert "invite_token" not in invites[0]
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        events = db.execute("SELECT action,reason FROM audit_log ORDER BY created_at").fetchall()
    assert events == [
        ("event.edit", None),
        ("participant.recover", "New device"),
        ("participant.recover", "Second device"),
    ]


def test_calendar_automatic_voting_until_moscow_midnight(client, monkeypatch):
    from datetime import UTC, datetime

    from backend.services import events

    class TestClock(datetime):
        instant = datetime(2032, 4, 9, 20, 59, tzinfo=UTC)

        @classmethod
        def now(cls, tz=None):
            return cls.instant.astimezone(tz)

    monkeypatch.setattr(events, "datetime", TestClock)
    owner = auth(client)
    schedule = {"title": "Session", "submission_deadline": "2032-04-10", "event_date": "2032-04-10"}
    assert (
        client.post(
            P + "/events", headers=owner, json=schedule | {"event_date": "2032-04-09"}
        ).status_code
        == 422
    )
    assert (
        client.post(P + "/events", headers=owner, json=schedule | {"event_date": None}).status_code
        == 422
    )
    response = client.post(P + "/events", headers=owner, json=schedule)
    assert response.status_code == 201
    result = response.json()
    assert result["status"] == "open"
    assert result["submission_closes_at"] == "2032-04-10T00:00:00+03:00"
    assert result["starts_at"] is None
    path = P + "/events/" + result["id"]
    guest, _, _ = join_guest(client, owner, path)
    assert client.get(path + "/rounds", headers=guest).json() == []
    assert client.post(path + "/state/closed", headers=owner).status_code == 409

    async def lookup(external_id):
        return {"title": external_id, "uploader": "Artist"}

    monkeypatch.setattr(youtube, "lookup", lookup)
    for video_id in ("aaaaaaaaaaa", "bbbbbbbbbbb"):
        assert (
            client.post(path + "/tracks", headers=guest, json={"external_id": video_id}).status_code
            == 201
        )
    rounds = client.get(path + "/rounds", headers=guest).json()
    assert len(rounds) == 1 and rounds[0]["automatic"]
    route = path + "/rounds/" + rounds[0]["id"]
    cards = client.get(route + "/cards", headers=guest).json()
    assert [card["external_id"] for card in cards] == ["aaaaaaaaaaa", "bbbbbbbbbbb"]
    vote = route + "/cards/" + cards[0]["id"] + "/vote"
    assert client.put(vote, headers=guest, json={"value": "like"}).status_code == 200
    assert client.get(route + "/results", headers=guest).status_code == 409
    assert client.post(route + "/state/closed", headers=owner).status_code == 409

    TestClock.instant = datetime(2032, 4, 9, 21, 0, tzinfo=UTC)
    assert client.get(path, headers=guest).json()["submission_closed"]
    assert client.put(vote, headers=guest, json={"value": "dislike", "version": 1}).json() == {
        "error": {"code": "SUBMISSION_DEADLINE_PASSED"},
    }
    assert (
        client.post(
            path + "/tracks", headers=guest, json={"external_id": "ccccccccccc"}
        ).status_code
        == 409
    )
    assert (
        client.put(
            path,
            headers=owner,
            json=schedule | {"submission_deadline": "2032-04-11", "event_date": "2032-04-11"},
        ).status_code
        == 409
    )
    assert client.get(path + "/rounds", headers=guest).json()[0]["status"] == "closed"
    scores = client.get(route + "/results", headers=guest)
    assert scores.status_code == 200
    assert scores.json()[0]["score"] == 1
