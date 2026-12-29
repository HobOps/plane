# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import json
from uuid import uuid4

import pytest
from django.db import IntegrityError, transaction
from rest_framework import status
from rest_framework.test import APIClient

from plane.bgtasks.issue_activities_task import create_worklog_activity
from plane.db.models import Issue, IssueActivity, IssueComment, Project, ProjectMember, State, User, WorkspaceMember

from plane.ext.models import IssueWorkLog


@pytest.fixture(autouse=True)
def mock_issue_activity(mocker):
    """Keep API contract tests independent from the external Celery broker."""
    mocker.patch("plane.ext.views.worklog.issue_activity.delay")
    mocker.patch("plane.db.mixins.soft_delete_related_objects.delay")


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(
        name="Worklog Project",
        identifier="WLG",
        workspace=workspace,
        created_by=create_user,
        is_time_tracking_enabled=True,
    )
    ProjectMember.objects.create(project=project, member=create_user, role=20, is_active=True)
    return project


@pytest.fixture
def state(db, project, workspace):
    return State.objects.create(
        name="Todo", group="unstarted", color="#fff", project=project, workspace=workspace, default=True
    )


@pytest.fixture
def issue(db, project, workspace, state):
    return Issue.objects.create(name="Timed work", project=project, workspace=workspace, state=state)


def worklogs_url(workspace, project, issue):
    return f"/api/workspaces/{workspace.slug}/projects/{project.id}/issues/{issue.id}/worklogs/"


def make_role_client(workspace, project, role, workspace_role=None):
    uid = uuid4().hex[:8]
    user = User.objects.create(email=f"user-{uid}@hangar.test", username=f"user_{uid}")
    WorkspaceMember.objects.create(
        workspace=workspace,
        member=user,
        role=workspace_role if workspace_role is not None else role,
        is_active=True,
    )
    ProjectMember.objects.create(project=project, member=user, role=role, is_active=True)
    client = APIClient()
    client.force_authenticate(user=user)
    return client, user


@pytest.mark.contract
class TestWorklogCRUD:
    @pytest.mark.django_db
    def test_create_and_total(self, session_client, workspace, project, issue, create_user):
        response = session_client.post(
            worklogs_url(workspace, project, issue), {"duration": 90, "description": "review"}, format="json"
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["logged_by"] == create_user.id

        session_client.post(worklogs_url(workspace, project, issue), {"duration": 30}, format="json")
        listing = session_client.get(worklogs_url(workspace, project, issue))
        assert listing.status_code == status.HTTP_200_OK
        assert listing.data["total_duration"] == 120
        assert len(listing.data["worklogs"]) == 2

    @pytest.mark.django_db
    def test_logged_by_spoofing_ignored(self, session_client, workspace, project, issue, create_user):
        other = User.objects.create(email=f"o-{uuid4().hex[:8]}@hangar.test", username=f"o_{uuid4().hex[:8]}")
        response = session_client.post(
            worklogs_url(workspace, project, issue), {"duration": 10, "logged_by": str(other.id)}, format="json"
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert IssueWorkLog.objects.get(pk=response.data["id"]).logged_by_id == create_user.id

    @pytest.mark.django_db
    def test_duration_bounds(self, session_client, workspace, project, issue):
        # HobOps: 0 minutes is valid in this fork (see TestWorklogCloudData).
        for bad in (24 * 60 + 1, -5):
            response = session_client.post(
                worklogs_url(workspace, project, issue), {"duration": bad}, format="json"
            )
            assert response.status_code == status.HTTP_400_BAD_REQUEST, bad

    @pytest.mark.django_db
    def test_description_length_boundary(self, session_client, workspace, project, issue):
        accepted = session_client.post(
            worklogs_url(workspace, project, issue),
            {"duration": 10, "description": "x" * 5000},
            format="json",
        )
        assert accepted.status_code == status.HTTP_201_CREATED
        assert len(accepted.data["description"]) == 5000

        rejected = session_client.post(
            worklogs_url(workspace, project, issue),
            {"duration": 10, "description": "x" * 5001},
            format="json",
        )
        assert rejected.status_code == status.HTTP_400_BAD_REQUEST

    @pytest.mark.django_db
    def test_disabled_flag_blocks(self, session_client, workspace, project, issue):
        project.is_time_tracking_enabled = False
        project.save()
        response = session_client.post(worklogs_url(workspace, project, issue), {"duration": 10}, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    @pytest.mark.django_db
    def test_missing_issue_returns_not_found(self, session_client, workspace, project):
        response = session_client.get(
            f"/api/workspaces/{workspace.slug}/projects/{project.id}/issues/{uuid4()}/worklogs/"
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.django_db
    def test_guest_cannot_log(self, workspace, project, issue):
        guest_client, _ = make_role_client(workspace, project, role=5)
        response = guest_client.post(worklogs_url(workspace, project, issue), {"duration": 10}, format="json")
        assert response.status_code == status.HTTP_403_FORBIDDEN

    @pytest.mark.django_db
    def test_guest_cannot_list_worklogs(self, workspace, project, issue):
        guest_client, _ = make_role_client(workspace, project, role=5)

        response = guest_client.get(worklogs_url(workspace, project, issue))

        assert response.status_code == status.HTTP_403_FORBIDDEN

    @pytest.mark.django_db
    @pytest.mark.parametrize("role", [15, 20])
    def test_member_and_admin_can_list_worklogs(self, workspace, project, issue, role):
        client, _ = make_role_client(workspace, project, role=role)

        response = client.get(worklogs_url(workspace, project, issue))

        assert response.status_code == status.HTTP_200_OK

    @pytest.mark.django_db
    def test_workspace_admin_with_guest_project_role_can_list_worklogs(self, workspace, project, issue):
        client, _ = make_role_client(workspace, project, role=5, workspace_role=20)

        response = client.get(worklogs_url(workspace, project, issue))

        assert response.status_code == status.HTTP_200_OK


@pytest.mark.contract
class TestGuestWorklogActivityConfidentiality:
    @pytest.mark.django_db
    @pytest.mark.parametrize("query", ["", "?activity_type=issue-property", "?created_at__gt=2000-01-01T00:00:00Z"])
    def test_guest_history_omits_worklogs_but_keeps_other_activity_and_comments(
        self, workspace, project, issue, query
    ):
        guest_client, guest = make_role_client(workspace, project, role=5)
        Issue.objects.filter(pk=issue.pk).update(created_by=guest)
        worklog_activity = IssueActivity.objects.create(
            issue=issue,
            project=project,
            workspace=workspace,
            actor=guest,
            field="worklog",
            verb="created",
        )
        normal_activity = IssueActivity.objects.create(
            issue=issue,
            project=project,
            workspace=workspace,
            actor=guest,
            field="priority",
            verb="updated",
        )
        comment = IssueComment.objects.create(
            issue=issue,
            project=project,
            workspace=workspace,
            actor=guest,
            comment_html="<p>visible</p>",
            comment_stripped="visible",
        )

        response = guest_client.get(
            f"/api/workspaces/{workspace.slug}/projects/{project.id}/issues/{issue.id}/history/{query}"
        )

        assert response.status_code == status.HTTP_200_OK
        returned_ids = {str(item["id"]) for item in response.data}
        assert str(worklog_activity.id) not in returned_ids
        assert str(normal_activity.id) in returned_ids
        if "activity_type=issue-property" not in query:
            assert str(comment.id) in returned_ids

    @pytest.mark.django_db
    @pytest.mark.parametrize("role, sees_worklogs", [(5, False), (15, True)])
    def test_other_activity_endpoints_follow_the_same_rule(
        self, workspace, project, issue, create_user, role, sees_worklogs
    ):
        client, user = make_role_client(workspace, project, role=role)
        Issue.objects.filter(pk=issue.pk).update(created_by=user)
        rows = {
            field: IssueActivity.objects.create(
                issue=issue, project=project, workspace=workspace, actor=create_user, field=field, verb="updated"
            )
            for field in ("worklog", "priority")
        }
        # A row without a field, like the creation of the work item, is never hidden
        rows[None] = IssueActivity.objects.create(
            issue=issue, project=project, workspace=workspace, actor=create_user, verb="created"
        )
        v1 = f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}/issues/{issue.id}/activities/"

        for url in (v1, f"/api/workspaces/{workspace.slug}/user-activity/{create_user.id}/"):
            response = client.get(url)
            assert response.status_code == status.HTTP_200_OK
            ids = {str(item["id"]) for item in response.data["results"]}
            assert str(rows["priority"].id) in ids
            assert str(rows[None].id) in ids
            assert (str(rows["worklog"].id) in ids) is sees_worklogs

        detail = client.get(f"{v1}{rows['worklog'].id}/")
        assert detail.status_code == (status.HTTP_200_OK if sees_worklogs else status.HTTP_404_NOT_FOUND)

    @pytest.mark.django_db
    def test_workspace_admin_with_guest_project_role_sees_worklog_activity(self, workspace, project, issue):
        client, user = make_role_client(workspace, project, role=5, workspace_role=20)
        # A project guest only sees others' work items with guest_view_all_features,
        # whatever their workspace role; this test is about the worklog rows.
        project.guest_view_all_features = True
        project.save(update_fields=["guest_view_all_features"])
        worklog_activity = IssueActivity.objects.create(
            issue=issue,
            project=project,
            workspace=workspace,
            actor=user,
            field="worklog",
            verb="created",
        )

        response = client.get(
            f"/api/workspaces/{workspace.slug}/projects/{project.id}/issues/{issue.id}/history/"
        )

        assert response.status_code == status.HTTP_200_OK
        assert str(worklog_activity.id) in {str(item["id"]) for item in response.data}


@pytest.mark.contract
class TestWorklogOwnership:
    @pytest.mark.django_db
    def test_member_cannot_edit_others_entry(self, session_client, workspace, project, issue):
        created = session_client.post(
            worklogs_url(workspace, project, issue), {"duration": 60}, format="json"
        ).data
        member_client, _ = make_role_client(workspace, project, role=15)
        response = member_client.patch(
            f"{worklogs_url(workspace, project, issue)}{created['id']}/", {"duration": 5}, format="json"
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    @pytest.mark.django_db
    def test_author_can_edit_own_entry(self, workspace, project, issue):
        member_client, _ = make_role_client(workspace, project, role=15)
        created = member_client.post(
            worklogs_url(workspace, project, issue), {"duration": 60}, format="json"
        ).data
        response = member_client.patch(
            f"{worklogs_url(workspace, project, issue)}{created['id']}/", {"duration": 45}, format="json"
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["duration"] == 45

    @pytest.mark.django_db
    def test_admin_can_delete_any_entry(self, session_client, workspace, project, issue):
        member_client, _ = make_role_client(workspace, project, role=15)
        created = member_client.post(
            worklogs_url(workspace, project, issue), {"duration": 60}, format="json"
        ).data
        response = session_client.delete(f"{worklogs_url(workspace, project, issue)}{created['id']}/")
        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not IssueWorkLog.objects.filter(pk=created["id"]).exists()

    @pytest.mark.django_db
    def test_workspace_admin_can_delete_any_entry(self, workspace, project, issue):
        member_client, _ = make_role_client(workspace, project, role=15)
        created = member_client.post(
            worklogs_url(workspace, project, issue), {"duration": 60}, format="json"
        ).data
        admin_client, admin = make_role_client(workspace, project, role=15)
        WorkspaceMember.objects.filter(workspace=workspace, member=admin).update(role=20)

        response = admin_client.delete(f"{worklogs_url(workspace, project, issue)}{created['id']}/")

        assert response.status_code == status.HTTP_204_NO_CONTENT

    @pytest.mark.django_db
    def test_disabled_flag_blocks_detail_mutations(self, session_client, workspace, project, issue):
        created = session_client.post(
            worklogs_url(workspace, project, issue), {"duration": 60}, format="json"
        ).data
        project.is_time_tracking_enabled = False
        project.save(update_fields=["is_time_tracking_enabled"])

        detail_url = f"{worklogs_url(workspace, project, issue)}{created['id']}/"
        patch_response = session_client.patch(detail_url, {"duration": 5}, format="json")
        delete_response = session_client.delete(detail_url)

        assert patch_response.status_code == status.HTTP_400_BAD_REQUEST
        assert delete_response.status_code == status.HTTP_400_BAD_REQUEST
        assert IssueWorkLog.objects.filter(pk=created["id"], duration=60).exists()

    @pytest.mark.django_db
    def test_missing_worklog_returns_not_found(self, session_client, workspace, project, issue):
        response = session_client.patch(
            f"{worklogs_url(workspace, project, issue)}{uuid4()}/",
            {"duration": 5},
            format="json",
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.django_db
    def test_cross_project_scoping(self, session_client, workspace, project, issue, create_user):
        created = session_client.post(
            worklogs_url(workspace, project, issue), {"duration": 60}, format="json"
        ).data
        # Same workspace, different project — the entry must not be reachable
        other_project = Project.objects.create(
            name="Other", identifier="OTW", workspace=workspace, created_by=create_user,
            is_time_tracking_enabled=True,
        )
        ProjectMember.objects.create(project=other_project, member=create_user, role=20, is_active=True)
        response = session_client.delete(
            f"/api/workspaces/{workspace.slug}/projects/{other_project.id}/issues/{issue.id}/worklogs/{created['id']}/"
        )
        assert response.status_code in (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND)
        assert IssueWorkLog.objects.filter(pk=created["id"]).exists()


# HobOps (see FORK.md): what the model accepts so that Plane Cloud's data fits. Cloud
# has 0-minute entries, and a logged_at field that is null on entries older than
# 2026-11-03. The 1,440-minute cap stays.
@pytest.mark.contract
class TestWorklogCloudData:
    @pytest.mark.django_db
    def test_zero_minutes_is_valid(self, session_client, workspace, project, issue):
        url = worklogs_url(workspace, project, issue)
        response = session_client.post(url, {"duration": 0}, format="json")
        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert response.data["duration"] == 0

        listing = session_client.get(url)
        assert listing.status_code == status.HTTP_200_OK
        assert listing.data["total_duration"] == 0
        assert len(listing.data["worklogs"]) == 1

    @pytest.mark.django_db
    def test_negative_and_over_a_day_are_rejected(self, session_client, workspace, project, issue):
        for bad in (-1, 24 * 60 + 1):
            response = session_client.post(worklogs_url(workspace, project, issue), {"duration": bad}, format="json")
            assert response.status_code == status.HTTP_400_BAD_REQUEST, bad

    @pytest.mark.django_db
    def test_logged_at_is_optional(self, session_client, workspace, project, issue):
        response = session_client.post(worklogs_url(workspace, project, issue), {"duration": 30}, format="json")
        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert response.data["logged_at"] is None

    @pytest.mark.django_db
    def test_logged_at_round_trips_and_can_be_cleared(self, session_client, workspace, project, issue):
        url = worklogs_url(workspace, project, issue)
        created = session_client.post(url, {"duration": 45, "logged_at": "2026-10-04T12:00:00Z"}, format="json")
        assert created.status_code == status.HTTP_201_CREATED, created.data
        assert created.data["logged_at"] == "2026-10-04T12:00:00Z"

        cleared = session_client.patch(f"{url}{created.data['id']}/", {"logged_at": None}, format="json")
        assert cleared.status_code == status.HTTP_200_OK, cleared.data
        assert cleared.data["logged_at"] is None
        assert IssueWorkLog.objects.get(pk=created.data["id"]).logged_at is None

    @pytest.mark.django_db
    def test_database_enforces_the_range(self, workspace, project, issue, create_user):
        fields = {"issue": issue, "project": project, "workspace": workspace, "logged_by": create_user}
        IssueWorkLog.objects.create(duration=0, **fields)
        with pytest.raises(IntegrityError), transaction.atomic():
            IssueWorkLog.objects.create(duration=24 * 60 + 1, **fields)

    @pytest.mark.django_db
    def test_zero_minute_entry_reads_well_in_the_activity(self, workspace, project, issue, create_user):
        activities = []
        create_worklog_activity(
            requested_data=json.dumps({"duration": 0}),
            current_instance=None,
            issue_id=issue.id,
            project_id=project.id,
            actor_id=create_user.id,
            workspace_id=workspace.id,
            issue_activities=activities,
            epoch=0,
        )
        assert len(activities) == 1
        assert activities[0].field == "worklog"
        assert activities[0].comment == "logged time"
        assert activities[0].new_value == "0m"
