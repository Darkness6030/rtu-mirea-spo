from backend.integrations import youtube


def test_flat_search_returns_video_ids_without_downloading(monkeypatch):
    class FakeYoutubeDL:
        def __init__(self, options):
            assert options["extract_flat"] == "in_playlist"
            assert options["proxy"] == "socks5h://127.0.0.1:1080"

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def extract_info(self, query, *, download):
            assert query == "ytsearch10:Demo artist"
            assert download is False
            return {
                "entries": [
                    None,
                    {"id": "invalid", "title": "Ignore"},
                    {"id": "M7lc1UVf-VE", "title": "Demo", "channel": "Artist", "duration": 42},
                ]
            }

    monkeypatch.setenv("TRACK_VOTE_YOUTUBE_PROXY", "socks5h://127.0.0.1:1080")
    monkeypatch.setattr(youtube, "YoutubeDL", FakeYoutubeDL)
    assert youtube.search_sync("Demo artist") == [
        {
            "external_id": "M7lc1UVf-VE",
            "title": "Demo",
            "uploader": "Artist",
            "duration_ms": 42000,
            "artwork_url": "https://i.ytimg.com/vi/M7lc1UVf-VE/hqdefault.jpg",
            "permalink_url": "https://www.youtube.com/watch?v=M7lc1UVf-VE",
            "embed_url": "https://www.youtube-nocookie.com/embed/M7lc1UVf-VE",
        }
    ]
