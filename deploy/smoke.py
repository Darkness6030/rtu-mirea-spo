"""Verify HTTPS, readiness and a database-backed request on a running deployment."""

import json
import os
import ssl
from pathlib import Path
from urllib.request import Request, urlopen

SECRETS = Path(os.environ.get("TRACK_VOTE_SECRETS_DIR", "deploy/.secrets"))
BASE_URL = f"https://127.0.0.1:{os.environ.get('TRACK_VOTE_TLS_PORT', '8443')}"
TLS_CONTEXT = ssl.create_default_context(cafile=str(SECRETS / "tls.crt"))


def request(path, *, data=None, token=None):
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    payload = json.dumps(data).encode() if data is not None else None
    with urlopen(
        Request(BASE_URL + path, data=payload, headers=headers),
        context=TLS_CONTEXT,
        timeout=8,
    ) as response:
        print(f"{response.status} {path}")
        return json.load(response)


def main():
    if request("/health/live") != {"status": "live"}:
        raise RuntimeError("API liveness check failed")
    if request("/health/ready") != {"status": "ready"}:
        raise RuntimeError("Database readiness check failed")
    login = request(
        "/api/v1/auth/admin",
        data={"login": "admin", "password": (SECRETS / "admin_password").read_text().strip()},
    )
    if not isinstance(request("/api/v1/events", token=login["access_token"]), list):
        raise RuntimeError("Expected the administrator's event list")


if __name__ == "__main__":
    main()
