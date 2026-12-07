# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Lets the v1 API accept OAuth access tokens next to API keys (see TYPEB_CHANGES.md, plane/api/views/base.py)."""

from rest_framework import authentication
from rest_framework.exceptions import AuthenticationFailed

from plane.typeb.oauth.grants import ACCESS_TOKEN_PREFIX, find_access_token, touch


def bearer_token(request):
    """The value of an "Authorization: Bearer <token>" header, if it's one of our access tokens."""
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token.startswith(ACCESS_TOKEN_PREFIX):
        return None
    return token


class OAuthBearerAuthentication(authentication.BaseAuthentication):
    """An OAuth access token, as the person who approved it, in the one workspace they approved it for.

    Only our own tokens (plane_oauth_at_...) are looked at; any other Authorization header is left to other classes.
    The person's own permissions apply as for an API key. A token used on another workspace's URL is refused, so
    approving one workspace never opens another.
    """

    def authenticate(self, request):
        token = bearer_token(request)
        if token is None:
            return None
        access = find_access_token(token)
        if access is None:
            raise AuthenticationFailed("Given access token is not valid")
        connection = access.connection
        slug = (getattr(request, "parser_context", None) or {}).get("kwargs", {}).get("slug")
        if slug is not None and slug != connection.workspace.slug:
            raise AuthenticationFailed("This access token is for another workspace")
        touch(connection)
        return connection.user, access
