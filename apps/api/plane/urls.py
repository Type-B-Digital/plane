# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""plane URL Configuration"""

from django.apps import apps
from django.conf import settings
from django.urls import include, path, re_path
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)

handler404 = "plane.app.views.error_404.custom_404_view"

urlpatterns = [
    path("api/", include("plane.app.urls")),
    # Type B: our additions to the web app's API (see TYPEB_CHANGES.md)
    path("api/", include("plane.typeb.app.urls")),
    path("api/public/", include("plane.space.urls")),
    path("api/instances/", include("plane.license.urls")),
    # Type B: v1 routes where our view replaces Plane's; they must come first (see TYPEB_CHANGES.md)
    path("api/v1/", include("plane.typeb.api.overrides")),
    path("api/v1/", include("plane.api.urls")),
    # Type B: our additions to the v1 API (see TYPEB_CHANGES.md)
    path("api/v1/", include("plane.typeb.api.urls")),
    # Type B: the parts of Plane's v2 API we serve (see TYPEB_CHANGES.md)
    path("api/v2/", include("plane.typeb.api.v2_urls")),
    # Type B: OAuth for apps such as Claude, at Plane's paid-edition paths (see TYPEB_CHANGES.md)
    path("auth/o/", include("plane.typeb.oauth.urls")),
    path("auth/", include("plane.authentication.urls")),
    path("", include("plane.web.urls")),
]

if settings.ENABLE_DRF_SPECTACULAR:
    urlpatterns += [
        path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
        path(
            "api/schema/swagger-ui/",
            SpectacularSwaggerView.as_view(url_name="schema"),
            name="swagger-ui",
        ),
        path(
            "api/schema/redoc/",
            SpectacularRedocView.as_view(url_name="schema"),
            name="redoc",
        ),
    ]

if settings.DEBUG and apps.is_installed("debug_toolbar"):
    try:
        import debug_toolbar

        urlpatterns = [re_path(r"^__debug__/", include(debug_toolbar.urls))] + urlpatterns
    except ImportError:
        pass
