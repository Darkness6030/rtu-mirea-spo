import os

import httpx

from backend.errors import fail


async def request(path, params=None):
    token = os.environ.get("SOUNDCLOUD_ACCESS_TOKEN")
    if not token:
        fail(503, "SOUNDCLOUD_NOT_CONFIGURED")
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get(
                f"https://api.soundcloud.com/{path}",
                params=params,
                headers={"Authorization": f"OAuth {token}"},
            )
        if response.status_code == 404:
            fail(404, "TRACK_NOT_FOUND")
        if response.status_code == 429:
            fail(503, "SOUNDCLOUD_RATE_LIMIT")
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError):
        fail(502, "SOUNDCLOUD_UNAVAILABLE")
