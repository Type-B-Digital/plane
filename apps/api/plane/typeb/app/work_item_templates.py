# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Work item templates for the web app, which signs in with its session rather than an API key: the v1 endpoints
(plane/typeb/api/work_item_templates.py) behind session sign-in, so the app and the API follow the same rules. The
project settings page manages them and the create work item form lists them, then applies one by its id alone."""

# Module imports
from plane.app.views.base import BaseAPIView
from plane.typeb.api import work_item_templates as v1


class WorkItemTemplateListCreateEndpoint(v1.TemplateListCreate, BaseAPIView):
    pass


class WorkItemTemplateDetailEndpoint(v1.TemplateDetail, BaseAPIView):
    pass


class WorkspaceWorkItemTemplateDetailEndpoint(v1.WorkspaceTemplateDetail, BaseAPIView):
    pass
