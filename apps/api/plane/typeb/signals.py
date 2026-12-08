# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Signals that keep work item types consistent whichever code path writes the rows (the app, the v1 API, intake,
imports), so upstream views need no change for them. Connected in apps.py.

- A new work item in a project with types on gets the project's default type when it names none.
- Setting Project.is_issue_type_enabled through any project update turns types on properly (default type, existing
  work items); clearing it leaves types on, as types can't be turned off.
- Deleting an epic (soft delete, by any route: the app's work item or epic routes, the v1 work item or epic routes)
  first takes its work items out of it, so they're kept.
"""

import logging

from crum import get_current_user
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from plane.db.models import Issue, Project
from plane.typeb.epics import release_work_items
from plane.typeb.work_item_types import default_type_id, enable_work_item_types

logger = logging.getLogger("plane.typeb")


@receiver(pre_save, sender=Issue, dispatch_uid="typeb_work_item_default_type")
def give_new_work_item_the_default_type(sender, instance, raw=False, **kwargs):
    if raw or not instance._state.adding or instance.type_id is not None or instance.project_id is None:
        return
    instance.type_id = default_type_id(instance.project_id)


@receiver(pre_save, sender=Project, dispatch_uid="typeb_project_types_stay_on")
def keep_work_item_types_on(sender, instance, raw=False, **kwargs):
    if raw or instance._state.adding or instance.is_issue_type_enabled:
        return
    if Project.all_objects.filter(pk=instance.pk, is_issue_type_enabled=True).exists():
        logger.info("Work item types stay on for project %s: they can't be turned off", instance.pk)
        instance.is_issue_type_enabled = True


@receiver(post_save, sender=Project, dispatch_uid="typeb_project_types_turned_on")
def set_up_work_item_types(sender, instance, raw=False, **kwargs):
    if raw or not instance.is_issue_type_enabled or default_type_id(instance.pk) is not None:
        return
    enable_work_item_types(instance.pk)


@receiver(pre_save, sender=Issue, dispatch_uid="typeb_deleted_epic_keeps_work_items")
def release_work_items_of_deleted_epic(sender, instance, raw=False, **kwargs):
    # Plane's soft delete saves deleted_at, then soft-deletes the rows that point at the work item with CASCADE, which
    # includes its children (Issue.parent).
    if raw or instance._state.adding or instance.deleted_at is None or not instance.type_id:
        return
    if not Issue.all_objects.filter(pk=instance.pk, deleted_at__isnull=True, type__is_epic=True).exists():
        return
    user = get_current_user()
    release_work_items(instance, actor_id=user.id if user is not None and user.is_authenticated else None)
