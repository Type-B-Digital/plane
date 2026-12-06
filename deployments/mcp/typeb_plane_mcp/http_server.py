# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Runs Plane's official MCP server over HTTP, once for the whole team, next to Plane.

It's plane-mcp-server's header-HTTP mode with the same hidden tools and instructions as the stdio set-up. There's no
login of its own: every request carries the caller's Plane API key as "Authorization: Bearer <key>", and the server
checks it against Plane (/api/v1/users/me/) before doing anything, so each person acts as themselves, with their own
permissions and rate limit. A key Plane accepted is remembered, by its hash, for a few minutes; keys themselves are
never stored.

The official server also needs an x-workspace-slug header. With PLANE_WORKSPACE_SLUG set, a request without one gets
that workspace, so clients only need the key.

Settings:
    PLANE_BASE_URL            Plane's public address, e.g. https://plane.example.com (required)
    PLANE_INTERNAL_BASE_URL   where the server reaches Plane's API, e.g. http://api:8000 inside Plane's Compose network
    PLANE_WORKSPACE_SLUG      the workspace used when a request doesn't name one
    MCP_HOST, MCP_PORT        where to listen; 0.0.0.0 and 8211 by default

The MCP endpoint is /mcp; /healthz answers 200 for health checks.
"""

import hashlib
import os
import sys
import time

# Before plane_mcp.server is imported, which reads it once: the official server logs every tool call's arguments and
# results by default, and on a shared server those logs hold everyone's work items. Keep them out unless someone turns
# it on to debug.
os.environ.setdefault("LOG_PAYLOADS", "false")

import httpx  # noqa: E402
import uvicorn  # noqa: E402
from plane_mcp.auth import PlaneHeaderAuthProvider  # noqa: E402
from plane_mcp.server import get_header_mcp  # noqa: E402

from typeb_plane_mcp.server import configure  # noqa: E402

WORKSPACE_HEADER = b"x-workspace-slug"


# How long a key Plane accepted lets requests in without asking Plane again.
KEY_CHECK_SECONDS = 300


class RememberedKeyCheck(PlaneHeaderAuthProvider):
    """The official key check, with two changes for a server the whole team shares.

    The official check asks Plane on every request and treats any answer but 200 as a bad key. So when a busy session
    hit Plane's per-key rate limit, it got 401 instead of 429, and its client dropped the connection. This check:

    - counts a 429 as a good key: Plane authenticates before it rate-limits, so a bad key gets 401 and never 429. The
      request goes in, and its tool call gets the 429, which clients wait out;
    - remembers keys Plane accepted, by their hash, for KEY_CHECK_SECONDS, which also halves the API calls a request
      costs.

    Neither weakens anything: this check only lets a request in, and every tool call still sends the key to Plane's
    API, so a revoked key fails there at once.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._accepted = {}

    async def _validate_api_key(self, token):
        digest = hashlib.sha256(token.encode()).hexdigest()
        now = time.monotonic()
        if self._accepted.get(digest, 0) > now:
            return True
        base_url = (os.getenv("PLANE_INTERNAL_BASE_URL") or os.getenv("PLANE_BASE_URL", "")).rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.get(f"{base_url}/api/v1/users/me/", headers={"x-api-key": token})
        except httpx.RequestError:
            return False
        accepted = response.status_code in (200, 429)
        if accepted:
            self._accepted = {key: until for key, until in self._accepted.items() if until > now}
            self._accepted[digest] = now + KEY_CHECK_SECONDS
        return accepted


def build_http_server():
    server = configure(get_header_mcp())
    # Same settings as the official header mode's own check.
    server.auth = RememberedKeyCheck(required_scopes=["read", "write"])
    return server


class TeamDefaults:
    """ASGI middleware: answers /healthz, and gives requests without x-workspace-slug the team's workspace."""

    def __init__(self, app, workspace_slug):
        self.app = app
        self.workspace_slug = workspace_slug.encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            if scope["path"] == "/healthz":
                await send(
                    {"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]}
                )
                await send({"type": "http.response.body", "body": b"ok"})
                return
            headers = scope["headers"]
            if self.workspace_slug and not any(name.lower() == WORKSPACE_HEADER for name, _ in headers):
                scope = {**scope, "headers": [*headers, (WORKSPACE_HEADER, self.workspace_slug)]}
        await self.app(scope, receive, send)


def http_app():
    """The ASGI app: the MCP endpoint at /mcp, stateless so any request can go to any worker."""
    app = build_http_server().http_app(path="/mcp", stateless_http=True)
    return TeamDefaults(app, os.getenv("PLANE_WORKSPACE_SLUG", "").strip())


def main():
    if not (os.getenv("PLANE_BASE_URL") or os.getenv("PLANE_INTERNAL_BASE_URL")):
        # Without it, the server would check keys against, and send them to, Plane's cloud.
        sys.exit(
            "Set PLANE_BASE_URL (and PLANE_INTERNAL_BASE_URL inside Plane's network). See deployments/mcp/README.md."
        )
    uvicorn.run(
        http_app(),
        host=os.getenv("MCP_HOST", "0.0.0.0"),
        port=int(os.getenv("MCP_PORT", "8211")),
        # Request lines and headers stay out of the logs: requests carry API keys.
        access_log=False,
    )


if __name__ == "__main__":
    main()
