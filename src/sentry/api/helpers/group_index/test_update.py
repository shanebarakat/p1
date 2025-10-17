from unittest.mock import Mock, patch
from django.test import TestCase
from django.utils import timezone

from sentry.models import Group, Project, Organization, Release, GroupResolution
from sentry.models.groupresolution import GroupResolution as Resolution
from sentry.testutils import TestCase
from sentry.api.helpers.group_index.update import handle_resolve_in_release, process_group_resolution
from sentry.types.group import GroupStatus


class UpdateTest(TestCase):
    def setUp(self):
        super().setUp()
        self.org = self.create_organization()
        self.project = self.create_project(organization=self.org)
        self.group = self.create_group(project=self.project)
        self.release = self.create_release(project=self.project, version="1.0.0")
        self.user = self.create_user()

    def test_handle_resolve_in_future_release(self):
        status = "resolvedInFutureRelease"
        status_details = {"inFutureRelease": "2.0.0"}
        groups = [self.group]
        projects = [self.project]
        project_lookup = {self.project.id: self.project}
        acting_user = self.user
        result = {}

        with patch("sentry.api.helpers.group_index.update.get_release_to_resolve_by") as mock_get_release:
            mock_release = Mock()
            mock_release.version = "1.0.0"
            mock_get_release.return_value = mock_release

            returned_result, res_type = handle_resolve_in_release(
                status, status_details, groups, projects, project_lookup, acting_user, result
            )

        self.assertEqual(returned_result["status"], "resolved")
        self.assertIn("statusDetails", returned_result)
        status_details_result = returned_result["statusDetails"]
        self.assertIn("inFutureRelease", status_details_result)
        self.assertEqual(status_details_result["inFutureRelease"], "2.0.0")
        self.assertEqual(res_type, Resolution.Type.in_future_release)

        # Check that group is resolved
        self.group = Group.objects.get(id=self.group.id)
        self.assertEqual(self.group.status, GroupStatus.RESOLVED)

        # Check resolution
        resolution = GroupResolution.objects.get(group=self.group)
        self.assertEqual(resolution.type, Resolution.Type.in_future_release)
        self.assertEqual(resolution.future_release_version, "2.0.0")
        self.assertEqual(resolution.status, Resolution.Status.pending)
        self.assertEqual(resolution.release.version, "1.0.0")  # placeholder

    def test_process_group_resolution_future_release(self):
        release = self.release
        future_release_version = "2.0.0"
        group_list = [self.group]
        res_type = Resolution.Type.in_future_release
        res_status = Resolution.Status.pending
        acting_user = self.user
        self_assign_issue = "0"
        activity_type = 21  # SET_RESOLVED_IN_RELEASE
        activity_data = {"future_release_version": future_release_version}
        result = {}

        process_group_resolution(
            self.group, group_list, release, future_release_version, None, res_type, res_status,
            acting_user, self_assign_issue, activity_type, activity_data, result
        )

        self.group = Group.objects.get(id=self.group.id)
        self.assertEqual(self.group.status, GroupStatus.RESOLVED)

        resolution = GroupResolution.objects.get(group=self.group)
        self.assertEqual(resolution.type, res_type)
        self.assertEqual(resolution.future_release_version, future_release_version)
        self.assertEqual(resolution.release, release)