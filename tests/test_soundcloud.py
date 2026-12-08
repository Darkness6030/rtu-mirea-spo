from uuid import uuid4

from test_api import P, client, new_link, open_link, setup_event  # noqa: F401

from backend.integrations import soundcloud

TRACK_ID = "88335161"
EMBED = (
    "https://w.soundcloud.com/player/?url=https%3A//api.soundcloud.com/tracks/88335161"
    "&auto_play=false&visual=true&show_comments=false&show_reposts=false&hide_related=true"
)
ENTRY = {
    "id": TRACK_ID,
    "title": "Get Lucky",
    "uploader": "DJ",
    "duration": 246.381,
    "webpage_url": "https://soundcloud.com/dj/get-lucky",
    "thumbnails": [
        {"id": "large", "url": "https://i1.sndcdn.com/a-large.jpg"},
        {"id": "t500x500", "url": "https://i1.sndcdn.com/a-t500x500.jpg"},
    ],
}
RESULT = {
    "external_id": TRACK_ID,
    "title": "Get Lucky",
    "uploader": "DJ",
    "duration_ms": 246381,
    "artwork_url": "https://i1.sndcdn.com/a-t500x500.jpg",
    "permalink_url": "https://soundcloud.com/dj/get-lucky",
    "embed_url": EMBED,
}


def test_flat_search_and_lookup_use_soundcloud_ids(monkeypatch):
    class FakeYoutubeDL:
        def __init__(self, options):
            assert options["proxy"] == "socks5h://127.0.0.1:1080"

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def add_info_extractor(self, extractor):
            assert extractor.ie_key() in {"Soundcloud", "SoundcloudSearch"}

        def extract_info(self, query, *, download, process=True):
            assert download is False
            if query == soundcloud.api_url(TRACK_ID):
                assert process is False
                return ENTRY | {"webpage_url": None}
            assert query == "scsearch10:Daft Punk"
            return {"entries": [None, {"id": "abc", "title": "Ignore"}, ENTRY]}

    monkeypatch.setenv("TRACK_VOTE_SOUNDCLOUD_PROXY", "socks5h://127.0.0.1:1080")
    monkeypatch.setattr(soundcloud, "YoutubeDL", FakeYoutubeDL)
    assert soundcloud.search_sync("Daft Punk") == [RESULT]
    assert soundcloud.lookup_sync(TRACK_ID) == RESULT | {
        "permalink_url": "https://api.soundcloud.com/tracks/88335161"
    }


def test_soundcloud_tracks_and_playlist(client, monkeypatch):  # noqa: F811
    h, path = setup_event(client)
    invitation = open_link(client, new_link(client, h, path), uuid4().hex).json()
    joined = client.post(
        P + "/auth/join", json={"pass_token": invitation["pass_token"], "name": "Guest"}
    )
    p = {"Authorization": "Bearer " + joined.json()["access_token"]}

    async def fake_search(query, page):
        assert (query, page) == ("Daft Punk", 1)
        return [RESULT]

    async def fake_lookup(external_id):
        return RESULT | {"external_id": external_id, "title": "Track " + external_id}

    monkeypatch.setattr(soundcloud, "search", fake_search)
    monkeypatch.setattr(soundcloud, "lookup", fake_lookup)
    found = client.get(path + "/soundcloud/search", headers=p, params={"q": "Daft Punk"})
    assert found.status_code == 200, found.text
    assert found.json() == [RESULT | {"provider": "soundcloud"}]
    bad = client.post(
        path + "/tracks", headers=p, json={"provider": "soundcloud", "external_id": "x"}
    )
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_TRACK_ID"
    bad = client.post(path + "/tracks", headers=p, json={"external_id": TRACK_ID})
    assert bad.json()["error"]["code"] == "INVALID_TRACK_ID"
    ids = []
    for external_id in (TRACK_ID, "42"):
        r = client.post(
            path + "/tracks", headers=p, json={"provider": "soundcloud", "external_id": external_id}
        )
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    stored = client.get(path + "/tracks", headers=p).json()[0]
    assert stored["provider"] == "soundcloud"
    assert stored["embed_url"] == EMBED
    assert stored["permalink_url"] == RESULT["permalink_url"]
    r = client.post(path + "/rounds", headers=h, json={"title": "Round", "track_ids": ids})
    rp = path + "/rounds/" + r.json()["id"]
    assert client.post(rp + "/state/open", headers=h).status_code == 200
    cards = client.get(rp + "/cards", headers=p).json()
    assert cards[0]["embed_url"] == EMBED and cards[0]["duration_ms"] == 246381
    vote = rp + "/cards/" + cards[1]["id"] + "/vote"
    assert client.put(vote, headers=p, json={"value": "like"}).status_code == 200
    assert client.get(rp + "/playlist", headers=p).status_code == 403
    results = client.get(rp + "/results", headers=h).json()
    assert [row["external_id"] for row in results] == ["42", TRACK_ID]
    assert results[0]["embed_url"] == EMBED.replace(TRACK_ID, "42")
    playlist = client.get(rp + "/playlist", headers=h)
    assert playlist.status_code == 200, playlist.text
    assert playlist.json() == [
        {
            "event_track_id": ids[1],
            "title": "Track 42",
            "artist": "DJ",
            "provider": "soundcloud",
            "external_id": "42",
            "permalink_url": RESULT["permalink_url"],
            "embed_url": EMBED.replace(TRACK_ID, "42"),
            "artwork_url": RESULT["artwork_url"],
            "duration_ms": 246381,
            "score": 1,
            "likes": 1,
            "dislikes": 0,
        }
    ]
