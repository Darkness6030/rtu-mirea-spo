"""YouTube search without an API key; playback uses the official embedded player."""

import os
import re
from typing import Any

import httpx
from anyio import CapacityLimiter, to_thread
from yt_dlp import YoutubeDL
from yt_dlp.networking.exceptions import HTTPError as YouTubeHTTPError
from yt_dlp.networking.exceptions import TransportError
from yt_dlp.utils import DownloadError

from backend.errors import fail

VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
SEARCH_LIMIT = 10
search_workers = CapacityLimiter(2)


def watch_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def embed_url(video_id: str) -> str:
    return f"https://www.youtube-nocookie.com/embed/{video_id}"


def search_sync(query: str, page: int = 1) -> list[dict[str, Any]]:
    options = {
        "extract_flat": "in_playlist",
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "socket_timeout": 8,
        "retries": 0,
        "extractor_retries": 0,
    }
    if proxy := os.environ.get("TRACK_VOTE_YOUTUBE_PROXY"):
        options["proxy"] = proxy
    with YoutubeDL(options) as downloader:
        info = downloader.extract_info(f"ytsearch{SEARCH_LIMIT * page}:{query}", download=False)
    result = []
    entries = (info or {}).get("entries") or []
    for entry in list(entries)[SEARCH_LIMIT * (page - 1) :]:
        if not entry:
            continue
        video_id, title = entry.get("id"), entry.get("title")
        if not isinstance(video_id, str) or not VIDEO_ID.fullmatch(video_id) or not title:
            continue
        duration = entry.get("duration")
        duration_ms = round(duration * 1000) if isinstance(duration, (int, float)) else None
        result.append(
            {
                "external_id": video_id,
                "title": title,
                "uploader": entry.get("channel") or entry.get("uploader"),
                "duration_ms": duration_ms,
                "artwork_url": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
                "permalink_url": watch_url(video_id),
                "embed_url": embed_url(video_id),
            }
        )
    return result


async def search(query: str, page: int = 1) -> list[dict[str, Any]]:
    try:
        return await to_thread.run_sync(search_sync, query, page, limiter=search_workers)
    except DownloadError as error:
        source = error.exc_info[1] if error.exc_info else error
        if isinstance(source, YouTubeHTTPError) and source.status == 429:
            fail(429, "YOUTUBE_RATE_LIMIT")
        if (
            isinstance(source, (TimeoutError, TransportError))
            and "timed out" in str(source).lower()
        ):
            fail(504, "YOUTUBE_SEARCH_TIMEOUT")
        fail(502, "YOUTUBE_SEARCH_UNAVAILABLE")
    except TimeoutError:
        fail(504, "YOUTUBE_SEARCH_TIMEOUT")
    except OSError:
        fail(502, "YOUTUBE_SEARCH_UNAVAILABLE")


async def lookup(video_id: str) -> dict[str, Any]:
    if not VIDEO_ID.fullmatch(video_id):
        fail(422, "INVALID_TRACK_ID")
    try:
        async with httpx.AsyncClient(
            timeout=8, proxy=os.environ.get("TRACK_VOTE_YOUTUBE_PROXY") or None
        ) as client:
            response = await client.get(
                "https://www.youtube.com/oembed",
                params={"url": watch_url(video_id), "format": "json"},
            )
        if response.status_code in (401, 403, 404):
            fail(404, "YOUTUBE_VIDEO_NOT_AVAILABLE")
        response.raise_for_status()
        info = response.json()
        if (
            not isinstance(info, dict)
            or not isinstance(info.get("title"), str)
            or not info["title"]
        ):
            fail(502, "INVALID_YOUTUBE_RESPONSE")
        return {
            "title": info["title"],
            "uploader": info.get("author_name") or "",
            "artwork_url": info.get("thumbnail_url"),
        }
    except (httpx.HTTPError, ValueError):
        fail(502, "YOUTUBE_LOOKUP_UNAVAILABLE")
