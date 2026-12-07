# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""OAuth for apps such as Claude: approving, tokens, refreshing, revoking, and Bearer tokens on the v1 API."""

import base64
import hashlib
import secrets
from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client
from django.utils import timezone
from rest_framework.test import APIClient

from plane.db.models import WorkspaceMember
from plane.tests.factories import UserFactory, WorkspaceFactory
from plane.typeb.models import OAuthAccessToken, OAuthApplication, OAuthAuthorizationCode, OAuthConnection
from plane.typeb.oauth.grants import hash_secret

AUTHORIZE = "/auth/o/authorize-app/"
TOKEN = "/auth/o/token/"
REVOKE = "/auth/o/revoke/"
INSTALLATION = "/auth/o/app-installation/"
CONNECTIONS = "/auth/o/connections/"
REDIRECT = "https://plane.example.com/mcp/auth/callback"
SECRET = "plane_oauth_secret_test"


def pkce_pair():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge


@pytest.fixture
def oauth(db):
    cache.clear()
    person = UserFactory()
    workspace = WorkspaceFactory(owner=person, name="Alpha")
    other_workspace = WorkspaceFactory(owner=person, name="Beta")
    stranger_workspace = WorkspaceFactory(owner=UserFactory(), name="Gamma")
    for item in (workspace, other_workspace):
        WorkspaceMember.objects.create(workspace=item, member=person, role=15)
    application = OAuthApplication.objects.create(
        name="Claude",
        client_id="plane_oauth_client_test",
        client_secret_hash=hash_secret(SECRET),
        redirect_uris=[REDIRECT],
    )
    browser = Client()
    browser.force_login(person)
    return SimpleNamespace(
        person=person,
        workspace=workspace,
        other_workspace=other_workspace,
        stranger_workspace=stranger_workspace,
        application=application,
        browser=browser,
    )


def authorize_params(oauth, challenge, **overrides):
    return {
        "client_id": oauth.application.client_id,
        "redirect_uri": REDIRECT,
        "response_type": "code",
        "state": "xyz",
        "scope": "read write",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        **overrides,
    }


def start(oauth, challenge, browser=None, **overrides):
    """Opens the consent page and returns the pending request's id."""
    response = (browser or oauth.browser).get(AUTHORIZE, authorize_params(oauth, challenge, **overrides))
    assert response.status_code == 200, response.content
    return response.context["request_id"]


def approve(oauth, workspace=None):
    """Runs the consent page through to a code. Returns (code, verifier)."""
    verifier, challenge = pkce_pair()
    request_id = start(oauth, challenge)
    response = oauth.browser.post(
        AUTHORIZE, {"request": request_id, "decision": "allow", "workspace": str((workspace or oauth.workspace).id)}
    )
    assert response.status_code == 302
    query = parse_qs(urlparse(response["Location"]).query)
    assert query["state"] == ["xyz"]
    return query["code"][0], verifier


def token(data, secret=SECRET, client_id="plane_oauth_client_test"):
    return Client().post(TOKEN, {"client_id": client_id, "client_secret": secret, **data})


def connect(oauth, workspace=None):
    code, verifier = approve(oauth, workspace)
    response = token(
        {"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "code_verifier": verifier}
    )
    assert response.status_code == 200, response.content
    return response.json()


def api(access_token):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {access_token}")
    return client


@pytest.mark.unit
@pytest.mark.django_db
class TestAuthorize:
    def test_unknown_client_is_shown_an_error_not_redirected(self, oauth):
        _, challenge = pkce_pair()
        response = oauth.browser.get(AUTHORIZE, authorize_params(oauth, challenge, client_id="nope"))
        assert response.status_code == 400
        assert b"Unknown app" in response.content

    def test_unregistered_redirect_uri_is_shown_an_error_not_redirected(self, oauth):
        _, challenge = pkce_pair()
        response = oauth.browser.get(
            AUTHORIZE, authorize_params(oauth, challenge, redirect_uri="https://evil.example.com/cb")
        )
        assert response.status_code == 400
        assert "Location" not in response

    def test_pkce_is_required(self, oauth):
        response = oauth.browser.get(AUTHORIZE, authorize_params(oauth, "", code_challenge_method=""))
        assert response.status_code == 302
        query = parse_qs(urlparse(response["Location"]).query)
        assert query["error"] == ["invalid_request"]
        assert query["state"] == ["xyz"]

    def test_unknown_scopes_are_refused(self, oauth):
        _, challenge = pkce_pair()
        response = oauth.browser.get(AUTHORIZE, authorize_params(oauth, challenge, scope="read admin"))
        assert parse_qs(urlparse(response["Location"]).query)["error"] == ["invalid_scope"]

    def test_signed_out_people_sign_in_first_and_come_back(self, oauth):
        _, challenge = pkce_pair()
        response = Client().get(AUTHORIZE, authorize_params(oauth, challenge))
        assert response.status_code == 302
        next_path = parse_qs(urlparse(response["Location"]).query)["next_path"][0]
        assert next_path.startswith("/oauth/continue?request=")
        request_id = parse_qs(urlparse(next_path).query)["request"][0]

        # Back from sign-in, the pending request is picked up by its id.
        response = oauth.browser.get(AUTHORIZE, {"request": request_id})
        assert response.status_code == 200
        assert [item.name for item in response.context["workspaces"]] == ["Alpha", "Beta"]

    def test_expired_request_ids_are_explained(self, oauth):
        response = oauth.browser.get(AUTHORIZE, {"request": "gone"})
        assert response.status_code == 400
        assert b"expired" in response.content

    def test_allowing_sends_a_code_back_once(self, oauth):
        _, challenge = pkce_pair()
        request_id = start(oauth, challenge)
        allow = {"request": request_id, "decision": "allow", "workspace": str(oauth.workspace.id)}
        response = oauth.browser.post(AUTHORIZE, allow)
        assert response["Location"].startswith(REDIRECT + "?")
        assert OAuthAuthorizationCode.objects.filter(user=oauth.person, workspace=oauth.workspace).count() == 1

        again = oauth.browser.post(AUTHORIZE, allow)
        assert again.status_code == 400
        assert OAuthAuthorizationCode.objects.count() == 1

    def test_cancelling_tells_the_app(self, oauth):
        _, challenge = pkce_pair()
        request_id = start(oauth, challenge)
        response = oauth.browser.post(AUTHORIZE, {"request": request_id, "decision": "deny"})
        query = parse_qs(urlparse(response["Location"]).query)
        assert query["error"] == ["access_denied"]
        assert query["state"] == ["xyz"]

    def test_only_the_persons_own_workspaces_can_be_picked(self, oauth):
        _, challenge = pkce_pair()
        request_id = start(oauth, challenge)
        response = oauth.browser.post(
            AUTHORIZE, {"request": request_id, "decision": "allow", "workspace": str(oauth.stranger_workspace.id)}
        )
        assert response.status_code == 400
        assert not OAuthAuthorizationCode.objects.exists()

    def test_the_consent_form_needs_its_csrf_token(self, oauth):
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(oauth.person)
        _, challenge = pkce_pair()
        request_id = start(oauth, challenge, browser=browser)
        response = browser.post(
            AUTHORIZE, {"request": request_id, "decision": "allow", "workspace": str(oauth.workspace.id)}
        )
        # Plane's CSRF failure page (CSRF_FAILURE_VIEW) answers 200, so check for it rather than a 403.
        assert "csrf_failure.html" in [template.name for template in response.templates]
        assert not OAuthAuthorizationCode.objects.exists()


@pytest.mark.unit
@pytest.mark.django_db
class TestToken:
    def test_a_code_and_its_verifier_get_tokens(self, oauth):
        tokens = connect(oauth)
        assert tokens["token_type"] == "Bearer"
        assert tokens["access_token"].startswith("plane_oauth_at_")
        assert tokens["refresh_token"].startswith("plane_oauth_rt_")
        assert tokens["expires_in"] == 3600
        assert tokens["scope"] == "read write"
        # Only hashes are stored.
        assert not OAuthAccessToken.objects.filter(token_hash=tokens["access_token"]).exists()

    def test_basic_client_authentication_works_too(self, oauth):
        code, verifier = approve(oauth)
        credentials = base64.b64encode(f"plane_oauth_client_test:{SECRET}".encode()).decode()
        response = Client().post(
            TOKEN,
            {"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "code_verifier": verifier},
            HTTP_AUTHORIZATION=f"Basic {credentials}",
        )
        assert response.status_code == 200
        assert response["Cache-Control"] == "no-store"

    def test_a_wrong_client_secret_is_refused(self, oauth):
        code, verifier = approve(oauth)
        response = token(
            {"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "code_verifier": verifier},
            secret="wrong",
        )
        assert response.status_code == 401
        assert response.json()["error"] == "invalid_client"

    def test_a_wrong_verifier_is_refused(self, oauth):
        code, _ = approve(oauth)
        other_verifier, _ = pkce_pair()
        response = token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": REDIRECT,
                "code_verifier": other_verifier,
            }
        )
        assert response.status_code == 400
        assert response.json()["error"] == "invalid_grant"

    def test_a_different_redirect_uri_is_refused(self, oauth):
        code, verifier = approve(oauth)
        response = token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": REDIRECT + "x",
                "code_verifier": verifier,
            }
        )
        assert response.json()["error"] == "invalid_grant"

    def test_an_expired_code_is_refused(self, oauth):
        code, verifier = approve(oauth)
        OAuthAuthorizationCode.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        response = token(
            {"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "code_verifier": verifier}
        )
        assert response.json()["error"] == "invalid_grant"

    def test_reusing_a_code_revokes_what_it_made(self, oauth):
        code, verifier = approve(oauth)
        data = {"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "code_verifier": verifier}
        first = token(data).json()
        assert api(first["access_token"]).get("/api/v1/users/me/").status_code == 200

        second = token(data)
        assert second.json()["error"] == "invalid_grant"
        assert OAuthConnection.objects.get().revoked_at is not None
        assert api(first["access_token"]).get("/api/v1/users/me/").status_code in (401, 403)

    def test_refreshing_rotates_the_refresh_token(self, oauth):
        first = connect(oauth)
        refreshed = token({"grant_type": "refresh_token", "refresh_token": first["refresh_token"]})
        assert refreshed.status_code == 200
        second = refreshed.json()
        assert second["refresh_token"] != first["refresh_token"]

        # The old refresh token is spent; the old access token lasts until it expires.
        stale = token({"grant_type": "refresh_token", "refresh_token": first["refresh_token"]})
        assert stale.json()["error"] == "invalid_grant"
        assert api(first["access_token"]).get("/api/v1/users/me/").status_code == 200
        assert api(second["access_token"]).get("/api/v1/users/me/").status_code == 200

    def test_refreshing_cant_add_scopes(self, oauth):
        first = connect(oauth)
        OAuthConnection.objects.update(scope="read")
        response = token({"grant_type": "refresh_token", "refresh_token": first["refresh_token"], "scope": "write"})
        assert response.json()["error"] == "invalid_scope"

    def test_leaving_the_workspace_ends_the_connection(self, oauth):
        first = connect(oauth)
        WorkspaceMember.objects.filter(member=oauth.person, workspace=oauth.workspace).update(is_active=False)
        response = token({"grant_type": "refresh_token", "refresh_token": first["refresh_token"]})
        assert response.json()["error"] == "invalid_grant"
        assert OAuthConnection.objects.get().revoked_at is not None

    def test_unknown_grant_types_are_refused(self, oauth):
        response = token({"grant_type": "client_credentials"})
        assert response.json()["error"] == "unsupported_grant_type"


@pytest.mark.unit
@pytest.mark.django_db
class TestBearerOnTheApi:
    def test_the_token_acts_as_the_person(self, oauth):
        tokens = connect(oauth)
        response = api(tokens["access_token"]).get("/api/v1/users/me/")
        assert response.status_code == 200
        assert response.json()["id"] == str(oauth.person.id)
        assert "X-RateLimit-Remaining" in response

    def test_the_token_works_in_its_workspace_only(self, oauth):
        tokens = connect(oauth)
        client = api(tokens["access_token"])
        assert client.get(f"/api/v1/workspaces/{oauth.workspace.slug}/projects/").status_code == 200
        response = client.get(f"/api/v1/workspaces/{oauth.other_workspace.slug}/projects/")
        assert response.status_code in (401, 403)
        assert "another workspace" in response.json()["detail"]

    def test_expired_tokens_are_refused(self, oauth):
        tokens = connect(oauth)
        OAuthAccessToken.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        assert api(tokens["access_token"]).get("/api/v1/users/me/").status_code in (401, 403)

    def test_deactivated_people_are_refused(self, oauth):
        tokens = connect(oauth)
        oauth.person.is_active = False
        oauth.person.save(update_fields=["is_active"])
        assert api(tokens["access_token"]).get("/api/v1/users/me/").status_code in (401, 403)

    def test_other_bearer_values_are_left_alone(self, oauth):
        # Not one of ours, so this class doesn't answer for it; with no API key the request is simply unauthenticated.
        assert api("something-else").get("/api/v1/users/me/").status_code in (401, 403)

    def test_api_keys_still_work(self, oauth):
        from plane.typeb.tests.helpers import client_for

        assert client_for(oauth.person).get("/api/v1/users/me/").status_code == 200

    def test_app_installation_names_the_workspace(self, oauth):
        tokens = connect(oauth, workspace=oauth.other_workspace)
        response = Client().get(INSTALLATION, HTTP_AUTHORIZATION=f"Bearer {tokens['access_token']}")
        assert response.status_code == 200
        [installation] = response.json()
        assert installation["workspace_detail"]["slug"] == oauth.other_workspace.slug
        assert Client().get(INSTALLATION, HTTP_AUTHORIZATION="Bearer nope").status_code == 401


@pytest.mark.unit
@pytest.mark.django_db
class TestRevoking:
    def test_the_app_can_revoke_with_either_token(self, oauth):
        for kind in ("access_token", "refresh_token"):
            tokens = connect(oauth)
            response = Client().post(
                REVOKE, {"client_id": "plane_oauth_client_test", "client_secret": SECRET, "token": tokens[kind]}
            )
            assert response.status_code == 200
            assert api(tokens["access_token"]).get("/api/v1/users/me/").status_code in (401, 403)

    def test_people_can_disconnect_their_apps(self, oauth):
        tokens = connect(oauth)
        assert api(tokens["access_token"]).get("/api/v1/users/me/").status_code == 200
        page = oauth.browser.get(CONNECTIONS)
        assert page.status_code == 200
        assert b"last used just now" in page.content
        [connection] = page.context["connections"]
        response = oauth.browser.post(CONNECTIONS, {"connection": str(connection.id)})
        assert response["Location"] == CONNECTIONS
        assert api(tokens["access_token"]).get("/api/v1/users/me/").status_code in (401, 403)
        assert not oauth.browser.get(CONNECTIONS).context["connections"]

    def test_people_cant_disconnect_someone_elses(self, oauth):
        connect(oauth)
        someone = Client()
        someone.force_login(UserFactory())
        connection = OAuthConnection.objects.get()
        someone.post(CONNECTIONS, {"connection": str(connection.id)})
        connection.refresh_from_db()
        assert connection.revoked_at is None

    def test_the_command_registers_apps_and_revokes(self, oauth, capsys):
        call_command("typeb_oauth_app", "create", "--name", "Other", "--redirect-uri", REDIRECT)
        assert "client secret: plane_oauth_secret_" in capsys.readouterr().out
        assert OAuthApplication.objects.filter(name="Other").exists()

        tokens = connect(oauth)
        call_command("typeb_oauth_app", "revoke", "--email", oauth.person.email)
        assert api(tokens["access_token"]).get("/api/v1/users/me/").status_code in (401, 403)
