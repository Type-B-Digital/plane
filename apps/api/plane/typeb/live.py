# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Client for this fork's page-content route on the live (collaboration) server.

An open editor keeps the page in the live server's memory and saves it there every few seconds, so an API write that
only changed the database would be overwritten. The API sends the change to the live server instead. The live server
applies it to the page's document (the open one, or one loaded from the stored content sent along) and returns the
result, which the API saves. The live server never calls the API back during the write: the API is waiting on it,
and with one API worker that call would never be answered.
"""

# Python imports
import base64
import json
import os

# Third party imports
import requests

# Module imports
from plane.utils.exception_logger import log_exception

PAGE_CONTENT_MEDIA_TYPE = "application/vnd.typeb.page-content+json"
REQUEST_TIMEOUT_SECONDS = 30

# Values that ship in Plane's example env files, so anyone could know them. Mirrors apps/live/src/typeb/secret.ts.
PUBLISHED_SECRETS = {"secret-key", "change-this-key-on-deployment"}
MIN_SECRET_LENGTH = 32


class LiveServiceError(Exception):
    """The live server isn't set up, or couldn't apply the change. Carries the HTTP status to answer with."""

    def __init__(self, message, status_code):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def is_strong_secret(secret):
    return bool(secret) and len(secret) >= MIN_SECRET_LENGTH and secret not in PUBLISHED_SECRETS


def live_settings():
    """The live server's internal URL (TYPEB_LIVE_URL, e.g. http://live:3000/live) and the shared secret."""
    return os.environ.get("TYPEB_LIVE_URL", "").strip().rstrip("/"), os.environ.get("LIVE_SERVER_SECRET_KEY", "")


def configuration_problem():
    """Why page content can't be changed through the live server, or None if it can."""
    url, secret = live_settings()
    if not url:
        return "Changing this page's content or title needs the collaboration service: set TYPEB_LIVE_URL."
    if not is_strong_secret(secret):
        return (
            "Changing this page's content or title needs LIVE_SERVER_SECRET_KEY set to a random value of at least "
            f"{MIN_SECRET_LENGTH} characters, the same for the API and the live server."
        )
    return None


def is_configured():
    return configuration_problem() is None


def replace_page_content(*, page, workspace_slug, project_id, user_id, description_html=None, name=None):
    """Replace a page's body and/or title through the live server.

    Returns the page's new description_binary (base64), description_html and description_json, for the caller to
    save. Raises LiveServiceError if the live server isn't set up (503) or the write fails (502).
    """
    problem = configuration_problem()
    if problem:
        raise LiveServiceError(problem, 503)
    url, secret = live_settings()

    payload = {
        "workspace_slug": workspace_slug,
        "project_id": str(project_id),
        "user_id": str(user_id),
        "current": {
            "description_binary": (
                base64.b64encode(bytes(page.description_binary)).decode() if page.description_binary else ""
            ),
            "description_html": page.description_html or "<p></p>",
            "name": page.name or "",
        },
    }
    if description_html is not None:
        payload["description_html"] = description_html
    if name is not None:
        payload["name"] = name

    try:
        response = requests.post(
            f"{url}/typeb/pages/{page.id}/content/",
            data=json.dumps(payload),
            headers={"Content-Type": PAGE_CONTENT_MEDIA_TYPE, "live-server-secret-key": secret},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as e:
        log_exception(e)
        raise LiveServiceError("The collaboration service could not be reached.", 502) from e

    if response.status_code != 200:
        log_exception(
            Exception(f"Live page write for {page.id} failed: HTTP {response.status_code} {response.text[:500]}")
        )
        raise LiveServiceError("The collaboration service could not update the page.", 502)

    try:
        result = response.json()
        return {
            "description_binary": result["description_binary"],
            "description_html": result["description_html"],
            "description_json": result["description_json"],
        }
    except (ValueError, KeyError, TypeError) as e:
        log_exception(e)
        raise LiveServiceError("The collaboration service sent an unexpected response.", 502) from e
