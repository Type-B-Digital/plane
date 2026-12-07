# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Issuing, checking and revoking OAuth codes and tokens. The views in views.py are thin wrappers over these."""

import base64
import hashlib
import hmac
import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from plane.db.models import WorkspaceMember
from plane.typeb.models import OAuthAccessToken, OAuthApplication, OAuthAuthorizationCode, OAuthConnection

ACCESS_TOKEN_PREFIX = "plane_oauth_at_"
REFRESH_TOKEN_PREFIX = "plane_oauth_rt_"
CODE_PREFIX = "plane_oauth_code_"
CLIENT_SECRET_PREFIX = "plane_oauth_secret_"

ACCESS_TOKEN_LIFETIME = timedelta(hours=1)
# Each refresh starts it again, so a connection lasts as long as it's used at least this often.
REFRESH_TOKEN_LIFETIME = timedelta(days=90)
CODE_LIFETIME = timedelta(minutes=10)

SCOPES = ("read", "write")


class OAuthError(Exception):
    """An error the token endpoint reports as {"error": code, "error_description": description}."""

    def __init__(self, code, description, status=400):
        super().__init__(description)
        self.code = code
        self.description = description
        self.status = status


def hash_secret(value):
    return hashlib.sha256(value.encode()).hexdigest()


def new_secret(prefix):
    return prefix + secrets.token_urlsafe(32)


def parse_scope(scope):
    """The scopes asked for, as Plane's own OAuth has them: read and write. None if any other is asked for."""
    asked = set((scope or "").split()) or set(SCOPES)
    if not asked <= set(SCOPES):
        return None
    return " ".join(name for name in SCOPES if name in asked)


def find_application(client_id):
    return OAuthApplication.objects.filter(client_id=client_id or "", is_active=True).first()


def authenticate_client(client_id, client_secret):
    application = find_application(client_id)
    if not application or not client_secret:
        raise OAuthError("invalid_client", "Unknown client or wrong client secret.", status=401)
    if not hmac.compare_digest(application.client_secret_hash, hash_secret(client_secret)):
        raise OAuthError("invalid_client", "Unknown client or wrong client secret.", status=401)
    return application


def is_active_member(user, workspace):
    return WorkspaceMember.objects.filter(member=user, workspace=workspace, is_active=True).exists()


def member_workspaces(user):
    """The workspaces the person can approve an app for: the ones they're an active member of."""
    memberships = WorkspaceMember.objects.filter(member=user, is_active=True).select_related("workspace")
    workspaces = [membership.workspace for membership in memberships if membership.workspace.deleted_at is None]
    return sorted(workspaces, key=lambda workspace: workspace.name.lower())


def issue_code(application, user, workspace, redirect_uri, scope, code_challenge):
    """A one-time code for the app, after the person approved."""
    now = timezone.now()
    # Codes are short-lived; drop old ones as new ones are made.
    OAuthAuthorizationCode.objects.filter(expires_at__lt=now - timedelta(days=1)).delete()
    code = new_secret(CODE_PREFIX)
    OAuthAuthorizationCode.objects.create(
        code_hash=hash_secret(code),
        application=application,
        user=user,
        workspace=workspace,
        redirect_uri=redirect_uri,
        scope=scope,
        code_challenge=code_challenge,
        expires_at=now + CODE_LIFETIME,
    )
    return code


def pkce_matches(code_verifier, code_challenge):
    """S256 only (RFC 7636): the challenge is the unpadded base64url SHA-256 of the verifier."""
    if not code_verifier or not 43 <= len(code_verifier) <= 128:
        return False
    digest = hashlib.sha256(code_verifier.encode("ascii", errors="replace")).digest()
    expected = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return hmac.compare_digest(expected, code_challenge)


def _token_response(connection, access_token, refresh_token):
    return {
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": int(ACCESS_TOKEN_LIFETIME.total_seconds()),
        "refresh_token": refresh_token,
        # Not in RFC 6749, but the MCP server's OAuth proxy reads it, so its own refresh tokens last as long.
        "refresh_expires_in": max(0, int((connection.refresh_expires_at - timezone.now()).total_seconds())),
        "scope": connection.scope,
    }


def _new_access_token(connection):
    access_token = new_secret(ACCESS_TOKEN_PREFIX)
    OAuthAccessToken.objects.create(
        connection=connection,
        token_hash=hash_secret(access_token),
        expires_at=timezone.now() + ACCESS_TOKEN_LIFETIME,
    )
    return access_token


def exchange_code(application, code, redirect_uri, code_verifier):
    """Tokens for a code, once. A second try with the same code revokes what the first one made."""
    with transaction.atomic():
        grant = (
            OAuthAuthorizationCode.objects.select_for_update(of=("self",))
            .select_related("user", "workspace", "connection")
            .filter(code_hash=hash_secret(code or ""), application=application)
            .first()
        )
        if grant is None:
            raise OAuthError("invalid_grant", "Unknown authorization code.")
        reused = grant.used_at is not None
        if reused and grant.connection is not None:
            revoke_connection(grant.connection)
    # Raised after the block, so the revocation above is committed rather than rolled back.
    if reused:
        raise OAuthError("invalid_grant", "This authorization code was already used.")

    with transaction.atomic():
        grant = (
            OAuthAuthorizationCode.objects.select_for_update(of=("self",))
            .select_related("user", "workspace")
            .get(pk=grant.pk)
        )
        if grant.used_at is not None:
            raise OAuthError("invalid_grant", "This authorization code was already used.")
        if grant.expires_at <= timezone.now():
            raise OAuthError("invalid_grant", "This authorization code has expired.")
        if redirect_uri != grant.redirect_uri:
            raise OAuthError("invalid_grant", "redirect_uri doesn't match the authorization request.")
        if not pkce_matches(code_verifier, grant.code_challenge):
            raise OAuthError("invalid_grant", "code_verifier doesn't match the code challenge.")
        if not grant.user.is_active or not is_active_member(grant.user, grant.workspace):
            raise OAuthError("invalid_grant", "The person is no longer an active member of this workspace.")

        refresh_token = new_secret(REFRESH_TOKEN_PREFIX)
        connection = OAuthConnection.objects.create(
            application=application,
            user=grant.user,
            workspace=grant.workspace,
            scope=grant.scope,
            refresh_token_hash=hash_secret(refresh_token),
            refresh_expires_at=timezone.now() + REFRESH_TOKEN_LIFETIME,
        )
        grant.used_at = timezone.now()
        grant.connection = connection
        grant.save(update_fields=["used_at", "connection"])
        return _token_response(connection, _new_access_token(connection), refresh_token)


def refresh(application, refresh_token, scope=None):
    """New tokens for a refresh token. The refresh token changes each time; the old one stops working."""
    with transaction.atomic():
        connection = (
            OAuthConnection.objects.select_for_update(of=("self",))
            .select_related("user", "workspace")
            .filter(refresh_token_hash=hash_secret(refresh_token or ""), application=application)
            .first()
        )
        if connection is None or connection.revoked_at is not None:
            raise OAuthError("invalid_grant", "Unknown or revoked refresh token.")
        if connection.refresh_expires_at <= timezone.now():
            raise OAuthError("invalid_grant", "This refresh token has expired. Connect again.")
        if scope is not None:
            asked = parse_scope(scope)
            if asked is None or not set(asked.split()) <= set(connection.scope.split()):
                raise OAuthError("invalid_scope", "A refresh can't add scopes.")
        left = not connection.user.is_active or not is_active_member(connection.user, connection.workspace)
        if left:
            revoke_connection(connection)
        else:
            new_refresh_token = new_secret(REFRESH_TOKEN_PREFIX)
            connection.refresh_token_hash = hash_secret(new_refresh_token)
            connection.refresh_expires_at = timezone.now() + REFRESH_TOKEN_LIFETIME
            connection.save(update_fields=["refresh_token_hash", "refresh_expires_at"])
            # Earlier access tokens stay valid until they expire, so requests already on their way still go through.
            connection.access_tokens.filter(expires_at__lt=timezone.now() - timedelta(days=1)).delete()
            return _token_response(connection, _new_access_token(connection), new_refresh_token)
    # Raised after the block, so the revocation above is committed rather than rolled back.
    raise OAuthError("invalid_grant", "The person is no longer an active member of this workspace.")


def find_access_token(token):
    """The valid access token for a Bearer value, with its connection, person and workspace, or None."""
    if not token or not token.startswith(ACCESS_TOKEN_PREFIX):
        return None
    access = (
        OAuthAccessToken.objects.select_related(
            "connection", "connection__user", "connection__workspace", "connection__application"
        )
        .filter(token_hash=hash_secret(token), expires_at__gt=timezone.now())
        .first()
    )
    if access is None:
        return None
    connection = access.connection
    if (
        connection.revoked_at is not None
        or not connection.application.is_active
        or not connection.user.is_active
        or connection.workspace.deleted_at is not None
    ):
        return None
    return access


def touch(connection):
    """Records when a connection was last used, at most once a minute so requests don't each write."""
    now = timezone.now()
    if connection.last_used_at is None or connection.last_used_at < now - timedelta(minutes=1):
        OAuthConnection.objects.filter(pk=connection.pk).update(last_used_at=now)
        connection.last_used_at = now


def revoke_connection(connection):
    if connection.revoked_at is None:
        connection.revoked_at = timezone.now()
        connection.save(update_fields=["revoked_at"])
    connection.access_tokens.all().delete()


def revoke_token(application, token):
    """RFC 7009: ends the connection an access or refresh token of this app belongs to. Unknown tokens are ignored."""
    token = token or ""
    connection = None
    if token.startswith(REFRESH_TOKEN_PREFIX):
        connection = OAuthConnection.objects.filter(
            refresh_token_hash=hash_secret(token), application=application
        ).first()
    elif token.startswith(ACCESS_TOKEN_PREFIX):
        access = (
            OAuthAccessToken.objects.select_related("connection")
            .filter(token_hash=hash_secret(token), connection__application=application)
            .first()
        )
        connection = access.connection if access else None
    if connection is not None:
        revoke_connection(connection)
