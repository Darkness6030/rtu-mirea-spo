"""SoundCloud search without an API key; playback uses the official widget player."""

import os
import re
from typing import Any

from anyio import CapacityLimiter, to_thread
from yt_dlp import YoutubeDL
from yt_dlp.extractor.soundcloud import SoundcloudIE, SoundcloudSearchIE
from yt_dlp.networking.exceptions import HTTPError as SoundCloudHTTPError
from yt_dlp.networking.exceptions import TransportError
from yt_dlp.utils import DownloadError

from backend.errors import fail

TRACK_ID = re.compile(r"[0-9]{1,20}")
SEARCH_LIMIT = 10
search_workers = CapacityLimiter(2)


class MetadataArtwork:
    def _extract_thumbnails(self, info):
        url = info.get("artwork_url") or (info.get("user") or {}).get("avatar_url")
        return [{"url": url}] if url else None


class MetadataTrackIE(MetadataArtwork, SoundcloudIE):
    @classmethod
    def ie_key(cls):
        return SoundcloudIE.ie_key()

    def _extract_info_dict(self, info, *args, **kwargs):
        return super()._extract_info_dict(info, *args, **(kwargs | {"extract_flat": True}))


class MetadataSearchIE(MetadataArtwork, SoundcloudSearchIE):
    @classmethod
    def ie_key(cls):
        return SoundcloudSearchIE.ie_key()


def api_url(track_id: str) -> str:
    return f"https://api.soundcloud.com/tracks/{track_id}"


def embed_url(track_id: str) -> str:
    return (
        "https://w.soundcloud.com/player/?url=https%3A//api.soundcloud.com/tracks/"
        f"{track_id}&auto_play=false&visual=true&show_comments=false"
        "&show_reposts=false&hide_related=true"
    )


def options() -> dict[str, Any]:
    result = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "socket_timeout": 8,
        "retries": 0,
        "extractor_retries": 0,
    }
    if proxy := os.environ.get("TRACK_VOTE_SOUNDCLOUD_PROXY"):
        result["proxy"] = proxy
    return result


def artwork(info: dict[str, Any]) -> str | None:
    urls = {t.get("id"): t.get("url") for t in info.get("thumbnails") or [] if t.get("url")}
    return urls.get("t500x500") or urls.get("t300x300") or info.get("thumbnail")


def track(info: dict[str, Any]) -> dict[str, Any] | None:
    track_id, title = str(info.get("id") or ""), info.get("title")
    if not TRACK_ID.fullmatch(track_id) or not isinstance(title, str) or not title:
        return None
    duration = info.get("duration")
    permalink = info.get("webpage_url")
    return {
        "external_id": track_id,
        "title": title,
        "uploader": info.get("uploader"),
        "duration_ms": round(duration * 1000) if isinstance(duration, (int, float)) else None,
        "artwork_url": artwork(info),
        "permalink_url": permalink
        if isinstance(permalink, str) and permalink.startswith("https://soundcloud.com/")
        else api_url(track_id),
        "embed_url": embed_url(track_id),
    }


def search_sync(query: str, page: int = 1) -> list[dict[str, Any]]:
    with YoutubeDL(options() | {"extract_flat": "in_playlist"}) as downloader:
        downloader.add_info_extractor(MetadataSearchIE())
        info = downloader.extract_info(f"scsearch{SEARCH_LIMIT * page}:{query}", download=False)
    entries = (info or {}).get("entries") or []
    return [
        item
        for entry in list(entries)[SEARCH_LIMIT * (page - 1) :]
        if entry and (item := track(entry))
    ]


def lookup_sync(track_id: str) -> dict[str, Any] | None:
    with YoutubeDL(options()) as downloader:
        downloader.add_info_extractor(MetadataTrackIE())
        return track(downloader.extract_info(api_url(track_id), download=False, process=False))


def source(error: DownloadError) -> BaseException:
    return error.exc_info[1] if error.exc_info else error


async def search(query: str, page: int = 1) -> list[dict[str, Any]]:
    try:
        return await to_thread.run_sync(search_sync, query, page, limiter=search_workers)
    except DownloadError as error:
        cause = source(error)
        if isinstance(cause, SoundCloudHTTPError) and cause.status == 429:
            fail(429, "SOUNDCLOUD_RATE_LIMIT")
        if isinstance(cause, (TimeoutError, TransportError)) and "timed out" in str(cause).lower():
            fail(504, "SOUNDCLOUD_SEARCH_TIMEOUT")
        fail(502, "SOUNDCLOUD_SEARCH_UNAVAILABLE")
    except TimeoutError:
        fail(504, "SOUNDCLOUD_SEARCH_TIMEOUT")
    except OSError:
        fail(502, "SOUNDCLOUD_SEARCH_UNAVAILABLE")


async def lookup(track_id: str) -> dict[str, Any]:
    if not TRACK_ID.fullmatch(track_id):
        fail(422, "INVALID_TRACK_ID")
    try:
        info = await to_thread.run_sync(lookup_sync, track_id, limiter=search_workers)
    except DownloadError as error:
        cause = source(error)
        if isinstance(cause, SoundCloudHTTPError) and cause.status in (401, 403, 404):
            fail(404, "SOUNDCLOUD_TRACK_NOT_AVAILABLE")
        if isinstance(cause, SoundCloudHTTPError) and cause.status == 429:
            fail(429, "SOUNDCLOUD_RATE_LIMIT")
        fail(502, "SOUNDCLOUD_LOOKUP_UNAVAILABLE")
    except OSError:
        fail(502, "SOUNDCLOUD_LOOKUP_UNAVAILABLE")
    if not info or info["external_id"] != track_id:
        fail(502, "INVALID_SOUNDCLOUD_RESPONSE")
    return info
