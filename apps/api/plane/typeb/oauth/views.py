# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The OAuth endpoints under /auth/o/. See plane/typeb/oauth/__init__.py for the flow."""

import base64
import binascii
import re
import secrets
import uuid
from urllib.parse import unquote, urlencode

from django.core.cache import cache
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt

from plane.authentication.utils.host import base_host
from plane.typeb.models import OAuthConnection
from plane.typeb.oauth.authentication import bearer_token
from plane.typeb.oauth.grants import (
    OAuthError,
    authenticate_client,
    exchange_code,
    find_access_token,
    find_application,
    issue_code,
    member_workspaces,
    parse_scope,
    refresh,
    revoke_connection,
    revoke_token,
    touch,
)
from plane.utils.path_validator import get_safe_redirect_url

AUTHORIZE_PARAMS = (
    "client_id",
    "redirect_uri",
    "response_type",
    "state",
    "scope",
    "code_challenge",
    "code_challenge_method",
)
# How long someone has to sign in to Plane and approve, once an app sends them here.
PENDING_SECONDS = 30 * 60
CODE_CHALLENGE = re.compile(r"^[A-Za-z0-9\-._~]{43,128}$")


def _pending_key(request_id):
    return f"typeb:oauth:authorize:{request_id}"


def _page(request, template, status=200, **context):
    response = render(request, f"typeb/oauth/{template}", context, status=status)
    response["Cache-Control"] = "no-store"
    return response


def _error_page(request, title, message, status=400):
    return _page(request, "error.html", status=status, title=title, message=message)


def _redirect_to_app(redirect_uri, **params):
    """Back to the app, at the redirect URI it registered, with a code or an error."""
    params = {name: value for name, value in params.items() if value}
    separator = "&" if "?" in redirect_uri else "?"
    return HttpResponseRedirect(f"{redirect_uri}{separator}{urlencode(params)}")


def _sign_in_first(request, next_path):
    """To Plane's sign-in, which comes back to next_path, a page of the web app (see TYPEB_CHANGES.md)."""
    return HttpResponseRedirect(
        get_safe_redirect_url(base_url=base_host(request=request, is_app=True), next_path=next_path, params={})
    )


def _check_client(request, params):
    """The app and its redirect URI. Problems here are shown, not sent anywhere: the redirect URI isn't trusted yet."""
    application = find_application(params.get("client_id"))
    if application is None:
        return None, _error_page(request, "Unknown app", "This app isn't registered with this Plane.")
    if params.get("redirect_uri") not in application.redirect_uris:
        return None, _error_page(
            request, "Unknown redirect", "This app asked to send you somewhere it isn't registered to use."
        )
    return application, None


def _request_problem(params):
    """Problems the app should hear about, at its redirect URI: (error, description) or None."""
    if params.get("response_type") != "code":
        return "unsupported_response_type", "Only the authorization code flow is supported."
    if params.get("code_challenge_method") != "S256" or not CODE_CHALLENGE.match(params.get("code_challenge") or ""):
        return "invalid_request", "PKCE with code_challenge_method S256 is required."
    if parse_scope(params.get("scope")) is None:
        return "invalid_scope", "The scopes are read and write."
    return None


@method_decorator(never_cache, name="dispatch")
class AuthorizeView(View):
    """The person approves an app: signs in to Plane if needed, picks a workspace and allows it."""

    http_method_names = ["get", "post"]

    def get(self, request):
        request_id = request.GET.get("request")
        if request_id:
            params = cache.get(_pending_key(request_id))
            if params is None:
                return _error_page(
                    request, "This link has expired", "Go back to the app you were connecting, and start again."
                )
        else:
            params = {name: request.GET.get(name, "") for name in AUTHORIZE_PARAMS}

        application, problem_page = _check_client(request, params)
        if problem_page:
            return problem_page
        problem = _request_problem(params)
        if problem:
            return _redirect_to_app(
                params["redirect_uri"], error=problem[0], error_description=problem[1], state=params.get("state")
            )

        if not request_id:
            # Kept here rather than carried through sign-in, which limits how long its return path can be.
            request_id = secrets.token_urlsafe(24)
            cache.set(_pending_key(request_id), params, PENDING_SECONDS)
        if not request.user.is_authenticated:
            return _sign_in_first(request, f"/oauth/continue?request={request_id}")

        workspaces = member_workspaces(request.user)
        if not workspaces:
            return _error_page(request, "No workspace", "You aren't a member of any workspace here yet.", status=403)
        return _page(
            request,
            "authorize.html",
            application=application,
            request_id=request_id,
            user=request.user,
            workspaces=workspaces,
            can_write="write" in parse_scope(params.get("scope")).split(),
        )

    def post(self, request):
        request_id = request.POST.get("request", "")
        params = cache.get(_pending_key(request_id)) if request_id else None
        if params is None:
            return _error_page(
                request, "This link has expired", "Go back to the app you were connecting, and start again."
            )
        application, problem_page = _check_client(request, params)
        if problem_page:
            return problem_page
        if not request.user.is_authenticated:
            return _sign_in_first(request, f"/oauth/continue?request={request_id}")

        # One answer per request: a second post finds nothing.
        cache.delete(_pending_key(request_id))
        if request.POST.get("decision") != "allow":
            return _redirect_to_app(
                params["redirect_uri"],
                error="access_denied",
                error_description="The person didn't allow access.",
                state=params.get("state"),
            )
        workspace_id = request.POST.get("workspace", "")
        workspace = next((item for item in member_workspaces(request.user) if str(item.id) == workspace_id), None)
        if workspace is None:
            return _error_page(request, "No workspace picked", "Pick a workspace you're a member of, and try again.")
        code = issue_code(
            application,
            request.user,
            workspace,
            params["redirect_uri"],
            parse_scope(params.get("scope")),
            params["code_challenge"],
        )
        return _redirect_to_app(params["redirect_uri"], code=code, state=params.get("state"))


def _client_credentials(request):
    """client_secret_basic (RFC 6749 section 2.3.1) or client_secret_post."""
    scheme, _, value = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() == "basic":
        try:
            client_id, _, client_secret = base64.b64decode(value.strip()).decode().partition(":")
        except (binascii.Error, UnicodeDecodeError):
            raise OAuthError("invalid_client", "Malformed Basic credentials.", status=401)
        return unquote(client_id), unquote(client_secret)
    return request.POST.get("client_id", ""), request.POST.get("client_secret", "")


def _oauth_json(body, status=200):
    response = JsonResponse(body, status=status)
    response["Cache-Control"] = "no-store"
    response["Pragma"] = "no-cache"
    return response


def _oauth_error(error):
    response = _oauth_json({"error": error.code, "error_description": error.description}, status=error.status)
    if error.status == 401:
        response["WWW-Authenticate"] = 'Basic realm="oauth"'
    return response


@method_decorator(csrf_exempt, name="dispatch")
class TokenView(View):
    """Codes and refresh tokens for access tokens. Only for apps with their client secret."""

    http_method_names = ["post"]

    def post(self, request):
        try:
            application = authenticate_client(*_client_credentials(request))
            grant_type = request.POST.get("grant_type")
            if grant_type == "authorization_code":
                body = exchange_code(
                    application,
                    request.POST.get("code"),
                    request.POST.get("redirect_uri"),
                    request.POST.get("code_verifier"),
                )
            elif grant_type == "refresh_token":
                body = refresh(application, request.POST.get("refresh_token"), request.POST.get("scope"))
            else:
                raise OAuthError("unsupported_grant_type", "grant_type must be authorization_code or refresh_token.")
        except OAuthError as error:
            return _oauth_error(error)
        return _oauth_json(body)


@method_decorator(csrf_exempt, name="dispatch")
class RevokeView(View):
    """RFC 7009: the app ends a connection with one of its tokens. Unknown tokens get 200 too, as the RFC says."""

    http_method_names = ["post"]

    def post(self, request):
        try:
            application = authenticate_client(*_client_credentials(request))
        except OAuthError as error:
            return _oauth_error(error)
        revoke_token(application, request.POST.get("token"))
        return _oauth_json({})


class AppInstallationView(View):
    """The workspace an access token is for, in the shape of Plane's paid-edition app installations.

    plane-mcp-server reads workspace_detail.slug from it to know which workspace its calls go to.
    """

    http_method_names = ["get"]

    def get(self, request):
        access = find_access_token(bearer_token(request))
        if access is None:
            response = JsonResponse({"error": "invalid_token"}, status=401)
            response["WWW-Authenticate"] = 'Bearer error="invalid_token"'
            return response
        connection = access.connection
        touch(connection)
        workspace = connection.workspace
        installation = {
            "id": str(connection.id),
            "workspace_detail": {
                "name": workspace.name,
                "slug": workspace.slug,
                "id": str(workspace.id),
                "logo_url": workspace.logo_url,
            },
            "created_at": connection.created_at.isoformat(),
            "updated_at": connection.created_at.isoformat(),
            "deleted_at": None,
            "status": "installed",
            "created_by": str(connection.user_id),
            "updated_by": str(connection.user_id),
            "workspace": str(workspace.id),
            "application": str(connection.application_id),
            "installed_by": str(connection.user_id),
            # The paid editions act through a bot user; here the app acts as the person who approved it.
            "app_bot": str(connection.user_id),
            "webhook": None,
        }
        return JsonResponse([installation], safe=False)


@method_decorator(never_cache, name="dispatch")
class ConnectionsView(View):
    """A person's connected apps, which they can disconnect. Disconnecting ends the app's access at once."""

    http_method_names = ["get", "post"]

    def get(self, request):
        if not request.user.is_authenticated:
            return _sign_in_first(request, "/oauth/connections")
        connections = (
            OAuthConnection.objects.filter(
                user=request.user, revoked_at__isnull=True, refresh_expires_at__gt=timezone.now()
            )
            .select_related("application", "workspace")
            .order_by("-created_at")
        )
        return _page(request, "connections.html", user=request.user, connections=connections)

    def post(self, request):
        if not request.user.is_authenticated:
            return _sign_in_first(request, "/oauth/connections")
        try:
            connection_id = uuid.UUID(request.POST.get("connection", ""))
        except ValueError:
            return HttpResponseRedirect(reverse("typeb-oauth-connections"))
        connection = OAuthConnection.objects.filter(
            pk=connection_id, user=request.user, revoked_at__isnull=True
        ).first()
        if connection is not None:
            revoke_connection(connection)
        return HttpResponseRedirect(reverse("typeb-oauth-connections"))
