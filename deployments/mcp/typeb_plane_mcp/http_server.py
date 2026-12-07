# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Runs Plane's official MCP server over HTTP, once for the whole team, next to Plane.

It serves the same hidden tools and instructions as the stdio set-up, at <Plane URL>/mcp, and takes two kinds of
sign-in there:

- OAuth, for Claude apps that connect with a sign-in (claude.ai, Claude's mobile and desktop apps, Claude Code): the
  official server's OAuth mode, in front of our Plane's own OAuth (plane/typeb/oauth in the API). The person signs in
  to Plane and approves; Claude then gets tokens of its own, and this server keeps Plane's, encrypted, in Redis.
- A Plane API key as "Authorization: Bearer plane_api_...", as before, for clients set up that way.

Either way, each person acts as themselves, with their own permissions and rate limit. Without OAuth settings, only
API keys work, as before.

Settings:
    PLANE_BASE_URL                       Plane's public address, e.g. https://plane.example.com (required)
    PLANE_INTERNAL_BASE_URL              where this server reaches Plane's API, e.g. http://api:8000 in Compose
    PLANE_WORKSPACE_SLUG                 the workspace for API key requests that don't send x-workspace-slug
    PLANE_OAUTH_PROVIDER_CLIENT_ID       this server's app in Plane (typeb_oauth_app create); turns OAuth on
    PLANE_OAUTH_PROVIDER_CLIENT_SECRET   its secret
    MCP_OAUTH_SIGNING_KEY                signs Claude's tokens and encrypts stored ones; defaults to the client secret
    REDIS_URL                            where OAuth state is kept, e.g. redis://plane-redis:6379/3 (needed with OAuth)
    PLANE_OAUTH_ALLOWED_REDIRECT_URIS    more client redirect URIs to allow, comma-separated, besides the built-in ones
    MCP_HOST, MCP_PORT                   where to listen; 0.0.0.0 and 8211 by default

/healthz answers 200 for health checks.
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
from cryptography.fernet import Fernet  # noqa: E402
from fastmcp import FastMCP  # noqa: E402
from fastmcp.server.auth import MultiAuth, TokenVerifier  # noqa: E402
from fastmcp.server.auth.auth import AccessToken  # noqa: E402
from fastmcp.server.auth.jwt_issuer import derive_jwt_key  # noqa: E402
from key_value.aio.wrappers.encryption import FernetEncryptionWrapper  # noqa: E402
from plane_mcp.auth import PlaneHeaderAuthProvider, PlaneOAuthProvider  # noqa: E402
from plane_mcp.instructions import SERVER_INSTRUCTIONS  # noqa: E402
from plane_mcp.server import _configured, get_allowed_client_redirect_uris, get_header_mcp  # noqa: E402
from plane_mcp.storage import build_token_store  # noqa: E402

from typeb_plane_mcp.server import configure  # noqa: E402

WORKSPACE_HEADER = b"x-workspace-slug"
API_KEY_PREFIX = "plane_api_"
SCOPES = ["read", "write"]
MCP_PATH = "/mcp"

# How long a key Plane accepted lets requests in without asking Plane again.
KEY_CHECK_SECONDS = 300
# How long an OAuth token Plane accepted does. Kept well under REFRESH_EARLY_SECONDS, so a remembered answer never
# outlives the token itself.
TOKEN_CHECK_SECONDS = 60
# Refresh Plane's tokens this long before they expire (they last an hour), rather than after a request fails.
REFRESH_EARLY_SECONDS = 300
# Claude's own callbacks, besides the official server's list (which has claude.ai's).
EXTRA_REDIRECT_URIS = ["https://claude.com/api/mcp/auth_callback"]


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _plane_url():
    return (os.getenv("PLANE_INTERNAL_BASE_URL") or os.getenv("PLANE_BASE_URL", "")).rstrip("/")


class RememberedKeyCheck(PlaneHeaderAuthProvider):
    """The official API key check, with two changes for a server the whole team shares.

    The official check asks Plane on every request and treats any answer but 200 as a bad key. So when a busy session
    hit Plane's per-key rate limit, it got 401 instead of 429, and its client dropped the connection. This check:

    - counts a 429 as a good key: Plane authenticates before it rate-limits, so a bad key gets 401 and never 429. The
      request goes in, and its tool call gets the 429, which clients wait out;
    - remembers keys Plane accepted, by their hash, for KEY_CHECK_SECONDS, which also halves the API calls a request
      costs.

    Neither weakens anything: this check only lets a request in, and every tool call still sends the key to Plane's
    API, so a revoked key fails there at once. Only API keys are checked here; OAuth tokens are left to the OAuth side.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._accepted = {}

    async def verify_token(self, token):
        if not token or not token.startswith(API_KEY_PREFIX):
            return None
        return await super().verify_token(token)

    async def _validate_api_key(self, token):
        digest = _digest(token)
        now = time.monotonic()
        if self._accepted.get(digest, 0) > now:
            return True
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.get(f"{_plane_url()}/api/v1/users/me/", headers={"x-api-key": token})
        except httpx.RequestError:
            return False
        accepted = response.status_code in (200, 429)
        if accepted:
            self._accepted = {key: until for key, until in self._accepted.items() if until > now}
            self._accepted[digest] = now + KEY_CHECK_SECONDS
        return accepted


class RememberedOAuthCheck(TokenVerifier):
    """Checks Plane's OAuth access tokens as the official check does, with the same two changes as for API keys.

    The official check asks Plane twice on every request (who the person is, and which workspace the token is for)
    and fails on a 429. This one remembers an accepted token, by its hash, for TOKEN_CHECK_SECONDS, and when Plane
    answers 429 for a token it accepted before, it keeps the earlier answer. As with keys, every tool call still sends
    the token to Plane, so a revoked one fails there at once.
    """

    def __init__(self, timeout_seconds=10):
        super().__init__(required_scopes=SCOPES)
        self.timeout_seconds = timeout_seconds
        self._accepted = {}

    async def verify_token(self, token):
        digest = _digest(token)
        now = time.monotonic()
        checked_at, known = self._accepted.get(digest, (0, None))
        if known is not None and checked_at > now - TOKEN_CHECK_SECONDS:
            return known
        headers = {"Authorization": f"Bearer {token}"}
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                me = await client.get(f"{_plane_url()}/api/v1/users/me/", headers=headers)
                if me.status_code == 429 and known is not None:
                    return known
                if me.status_code != 200:
                    return None
                installations = await client.get(f"{_plane_url()}/auth/o/app-installation/", headers=headers)
                if installations.status_code != 200:
                    return None
        except httpx.RequestError:
            return None
        user = me.json()
        installation = next(iter(installations.json() or []), None)
        if not installation:
            return None
        workspace = installation.get("workspace_detail") or {}
        # The same claims as the official check, which the official server reads (workspace_slug above all).
        access = AccessToken(
            token=token,
            client_id=user.get("id") or "unknown",
            scopes=SCOPES,
            expires_at=int(time.time() + 3600),
            claims={
                "auth_method": "oauth",
                "sub": user.get("id") or "unknown",
                "email": user.get("email"),
                "first_name": user.get("first_name"),
                "last_name": user.get("last_name"),
                "display_name": user.get("display_name"),
                "avatar": user.get("avatar"),
                "avatar_url": user.get("avatar_url"),
                "plane_user_data": user,
                "workspace_slug": workspace.get("slug"),
                "workspace": workspace,
            },
        )
        # Forget answers old enough that the token behind them has expired anyway.
        self._accepted = {key: entry for key, entry in self._accepted.items() if entry[0] > now - 3600}
        self._accepted[digest] = (now, access)
        return access


def oauth_settings():
    """The OAuth settings, or None when OAuth isn't set up (only API keys work then)."""
    client_id = os.getenv("PLANE_OAUTH_PROVIDER_CLIENT_ID", "").strip()
    client_secret = os.getenv("PLANE_OAUTH_PROVIDER_CLIENT_SECRET", "").strip()
    if not (client_id and client_secret):
        return None
    return {
        "client_id": client_id,
        "client_secret": client_secret,
        "signing_key": os.getenv("MCP_OAUTH_SIGNING_KEY", "").strip() or client_secret,
        "public_url": os.getenv("PLANE_BASE_URL", "").rstrip("/"),
    }


def build_oauth(settings):
    """The official OAuth provider in front of our Plane's OAuth, set up for this server."""
    # Plane's tokens are kept in Redis; the official server stores them unencrypted there, so encrypt them.
    storage_key = derive_jwt_key(high_entropy_material=settings["signing_key"], salt="typeb-mcp-storage")
    store = FernetEncryptionWrapper(
        key_value=build_token_store(), fernet=Fernet(key=storage_key), raise_on_decryption_error=False
    )
    oauth = PlaneOAuthProvider(
        client_id=settings["client_id"],
        client_secret=settings["client_secret"],
        # The OAuth endpoints live under /mcp (/mcp/authorize, /mcp/token, /mcp/auth/callback...), the only paths
        # Plane's proxy sends here besides the discovery documents. TeamDefaults maps them to the app's own paths.
        base_url=settings["public_url"] + MCP_PATH,
        plane_base_url=settings["public_url"],
        plane_internal_base_url=os.getenv("PLANE_INTERNAL_BASE_URL", ""),
        client_storage=store,
        jwt_signing_key=settings["signing_key"],
        required_scopes=SCOPES,
        allowed_client_redirect_uris=get_allowed_client_redirect_uris() + EXTRA_REDIRECT_URIS,
    )
    # Pinned to plane-mcp-server 0.3.7 / FastMCP 3.4.11: replace the per-request check (see RememberedOAuthCheck), and
    # refresh before expiry, so a remembered answer never covers an expired token.
    oauth._token_validator = RememberedOAuthCheck()
    oauth._token_expiry_threshold_seconds = REFRESH_EARLY_SECONDS
    return oauth


def build_http_server():
    settings = oauth_settings()
    key_check = RememberedKeyCheck(required_scopes=SCOPES)
    if settings is None:
        server = configure(get_header_mcp())
        server.auth = key_check
        return server
    server = FastMCP(
        "Plane",
        instructions=SERVER_INSTRUCTIONS,
        # OAuth first, then API keys. The resource is <Plane URL>/mcp, where clients connect.
        auth=MultiAuth(server=build_oauth(settings), verifiers=[key_check], resource_base_url=settings["public_url"]),
    )
    return configure(_configured(server))


class TeamDefaults:
    """ASGI middleware for a server that sits behind Plane's proxy.

    - Answers /healthz.
    - Gives requests without x-workspace-slug the team's workspace, so API key clients only configure their key.
    - Maps the public paths to the app's own: /mcp/authorize to /authorize and so on (/mcp itself stays), and the
      path-specific discovery document RFC 8414 clients ask for to the one FastMCP serves.
    """

    def __init__(self, app, workspace_slug):
        self.app = app
        self.workspace_slug = workspace_slug.encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope["path"]
            if path == "/healthz":
                await send(
                    {"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]}
                )
                await send({"type": "http.response.body", "body": b"ok"})
                return
            if path.startswith(MCP_PATH + "/"):
                path = path[len(MCP_PATH) :]
            elif path == "/.well-known/oauth-authorization-server" + MCP_PATH:
                path = "/.well-known/oauth-authorization-server"
            if path != scope["path"]:
                scope = {**scope, "path": path, "raw_path": path.encode()}
            headers = scope["headers"]
            if self.workspace_slug and not any(name.lower() == WORKSPACE_HEADER for name, _ in headers):
                scope = {**scope, "headers": [*headers, (WORKSPACE_HEADER, self.workspace_slug)]}
        await self.app(scope, receive, send)


def http_app():
    """The ASGI app: the MCP endpoint at /mcp, stateless so any request can go to any worker."""
    app = build_http_server().http_app(path=MCP_PATH, stateless_http=True)
    return TeamDefaults(app, os.getenv("PLANE_WORKSPACE_SLUG", "").strip())


def main():
    if not (os.getenv("PLANE_BASE_URL") or os.getenv("PLANE_INTERNAL_BASE_URL")):
        # Without it, the server would check keys against, and send them to, Plane's cloud.
        sys.exit(
            "Set PLANE_BASE_URL (and PLANE_INTERNAL_BASE_URL inside Plane's network). See deployments/mcp/README.md."
        )
    if oauth_settings() is not None and not os.getenv("PLANE_BASE_URL"):
        sys.exit("OAuth needs PLANE_BASE_URL, Plane's public address. See deployments/mcp/README.md.")
    uvicorn.run(
        http_app(),
        host=os.getenv("MCP_HOST", "0.0.0.0"),
        port=int(os.getenv("MCP_PORT", "8211")),
        # Request lines and headers stay out of the logs: requests carry keys and tokens.
        access_log=False,
    )


if __name__ == "__main__":
    main()
