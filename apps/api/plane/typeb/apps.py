# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.apps import AppConfig


class TypeBConfig(AppConfig):
    """Type B's additions to Plane. Kept apart from upstream apps so upstream merges stay simple."""

    name = "plane.typeb"
    label = "typeb"
    verbose_name = "Type B"

    def ready(self):
        # Work item types: default type for new work items, and turning types on from any project update.
        from plane.typeb import signals  # noqa: F401
