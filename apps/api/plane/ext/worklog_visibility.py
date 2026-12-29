# Copyright (c) 2026-present HobOps and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Who can read worklog entries through the generic activity endpoints (fork, see FORK.md)."""

from django.db.models import Exists, OuterRef, Q

from plane.app.permissions import ROLE
from plane.db.models import ProjectMember, WorkspaceMember


def hide_worklogs_from_guests(queryset, user):
    """Drop worklog activity unless ``user`` is a member or admin of its project, or a workspace admin."""
    in_project = ProjectMember.objects.filter(
        project_id=OuterRef("project_id"), member=user, is_active=True, role__gt=ROLE.GUEST.value
    )
    workspace_admin = WorkspaceMember.objects.filter(
        workspace_id=OuterRef("workspace_id"), member=user, is_active=True, role=ROLE.ADMIN.value
    )
    return queryset.filter(~Q(field="worklog") | Q(field__isnull=True) | Exists(in_project) | Exists(workspace_admin))
