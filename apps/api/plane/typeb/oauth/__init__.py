# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""OAuth sign-in for apps that act as a person, as in Plane's paid editions.

It serves the endpoints plane-mcp-server's OAuth mode expects, so the official MCP server runs unchanged in front of
it, and claude.ai, Claude's mobile apps and Claude Desktop can connect with a Plane sign-in instead of an API key:

- GET/POST /auth/o/authorize-app/  the person signs in to Plane if needed, picks a workspace and approves (with PKCE)
- POST /auth/o/token/              codes and refresh tokens for access tokens (client secret required)
- GET /auth/o/app-installation/    the workspace an access token is for
- POST /auth/o/revoke/             ends a connection (RFC 7009)
- GET/POST /auth/o/connections/    a person's connected apps, which they can disconnect

The v1 API accepts the access tokens as "Authorization: Bearer ...", each limited to the workspace it was approved
for, with the person's own permissions. Apps are made with the typeb_oauth_app management command; there's no
self-service registration here. The MCP server does that for MCP clients, in front of this.
"""
