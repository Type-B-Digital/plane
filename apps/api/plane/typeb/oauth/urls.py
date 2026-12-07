# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""OAuth routes, mounted at /auth/o/ in plane/urls.py (see TYPEB_CHANGES.md), at Plane's paid-edition paths."""

from django.urls import path

from plane.typeb.oauth.views import AppInstallationView, AuthorizeView, ConnectionsView, RevokeView, TokenView

urlpatterns = [
    path("authorize-app/", AuthorizeView.as_view(), name="typeb-oauth-authorize"),
    path("token/", TokenView.as_view(), name="typeb-oauth-token"),
    path("revoke/", RevokeView.as_view(), name="typeb-oauth-revoke"),
    path("app-installation/", AppInstallationView.as_view(), name="typeb-oauth-app-installation"),
    path("connections/", ConnectionsView.as_view(), name="typeb-oauth-connections"),
]
