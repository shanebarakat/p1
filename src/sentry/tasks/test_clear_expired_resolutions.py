from __future__ import annotations

import pytest
from datetime import timedelta
from django.utils import timezone

from sentry.models import Activity, GroupResolution, Release
from sentry.models.groupresolution import GroupResolution
from sentry.sentry_types import GroupResolutionStatus
from sentry.testutils.cases import TestCase
from sentry.testutils.factories import Factories
from sentry.types.activity import ActivityType
from sentry import features

from src.sentry.tasks.clear_expired_resolutions import (
    clear_next_release_resolutions,
    clear_future_release_resolutions,
    clear_expired_resolutions,
)


class TestClearExpiredResolutions(TestCase):
    def test_clear_next_release_resolutions(self):
        organization = self.create_organization()
        project = self.create_project(organization=organization)
        group = self.create_group(project=project)
        old_release = self.create_release(
            version="1.0.0",
            projects=[project],
            date_added=timezone.now() - timedelta(days=1),
        )
        resolution = GroupResolution.objects.create(
            group=group,
            release=old_release,
            type=GroupResolution.Type.in_next_release,
            status=GroupResolution.Status.pending,
        )
        activity = Activity.objects.create(
            project_id=project.id,
            group=group,
            type=ActivityType.SET_RESOLVED_IN_RELEASE.value,
            ident=resolution.id,
            data={"version": old_release.version},
        )

        new_release = self.create_release(
            version="2.0.0",
            projects=[project],
        )

        clear_next_release_resolutions(new_release)

        resolution.refresh_from_db()
        assert resolution.release == new_release
        assert resolution.type == GroupResolution.Type.in_release
        assert resolution.status == GroupResolution.Status.resolved

        activity.refresh_from_db()
        assert activity.data == {"version": new_release.version}

    def test_clear_next_release_no_match(self):
        organization = self.create_organization()
        project = self.create_project(organization=organization)
        group = self.create_group(project=project)
        old_release = self.create_release(
            version="1.0.0",
            projects=[project],
            date_added=timezone.now() + timedelta(days=1),  # future date
        )
        resolution = GroupResolution.objects.create(
            group=group,
            release=old_release,
            type=GroupResolution.Type.in_next_release,
            status=GroupResolution.Status.pending,
        )

        new_release = self.create_release(
            version="2.0.0",
            projects=[project],
        )

        clear_next_release_resolutions(new_release)

        resolution.refresh_from_db()
        assert resolution.release == old_release
        assert resolution.type == GroupResolution.Type.in_next_release
        assert resolution.status == GroupResolution.Status.pending

    def test_clear_future_release_resolutions(self):
        organization = self.create_organization()
        features.add_feature("organizations:resolve-in-future-release", organization)
        project = self.create_project(organization=organization)
        group = self.create_group(project=project)
        resolution = GroupResolution.objects.create(
            group=group,
            type=GroupResolution.Type.in_future_release,
            future_release_version="1.5.0",
            status=GroupResolution.Status.pending,
        )
        activity = Activity.objects.create(
            project_id=project.id,
            group=group,
            type=ActivityType.SET_RESOLVED_IN_RELEASE.value,
            ident=resolution.id,
            data={"version": "1.0.0"},
        )

        release = self.create_release(
            version="2.0.0",
            projects=[project],
            organization=organization,
        )

        clear_future_release_resolutions(release)

        resolution.refresh_from_db()
        assert resolution.release == release
        assert resolution.type == GroupResolution.Type.in_release
        assert resolution.status == GroupResolution.Status.resolved

        activity.refresh_from_db()
        assert activity.data == {"version": release.version}

    def test_clear_future_release_no_feature(self):
        organization = self.create_organization()
        # Feature not enabled
        project = self.create_project(organization=organization)
        group = self.create_group(project=project)
        resolution = GroupResolution.objects.create(
            group=group,
            type=GroupResolution.Type.in_future_release,
            future_release_version="1.5.0",
            status=GroupResolution.Status.pending,
        )

        release = self.create_release(
            version="2.0.0",
            projects=[project],
            organization=organization,
        )

        clear_future_release_resolutions(release)

        resolution.refresh_from_db()
        assert resolution.status == GroupResolution.Status.pending

    def test_clear_future_release_non_semver_release(self):
        organization = self.create_organization()
        features.add_feature("organizations:resolve-in-future-release", organization)
        project = self.create_project(organization=organization)
        group = self.create_group(project=project)
        resolution = GroupResolution.objects.create(
            group=group,
            type=GroupResolution.Type.in_future_release,
            future_release_version="1.5.0",
            status=GroupResolution.Status.pending,
        )

        release = self.create_release(
            version="abc",
            projects=[project],
            organization=organization,
        )

        clear_future_release_resolutions(release)

        resolution.refresh_from_db()
        assert resolution.status == GroupResolution.Status.pending

    def test_clear_future_release_lower_version(self):
        organization = self.create_organization()
        features.add_feature("organizations:resolve-in-future-release", organization)
        project = self.create_project(organization=organization)
        group = self.create_group(project=project)
        resolution = GroupResolution.objects.create(
            group=group,
            type=GroupResolution.Type.in_future_release,
            future_release_version="2.5.0",  # higher than release
            status=GroupResolution.Status.pending,
        )

        release = self.create_release(
            version="2.0.0",
            projects=[project],
            organization=organization,
        )

        clear_future_release_resolutions(release)

        resolution.refresh_from_db()
        assert resolution.status == GroupResolution.Status.pending

    def test_clear_future_release_invalid_semver_resolution(self):
        organization = self.create_organization()
        features.add_feature("organizations:resolve-in-future-release", organization)
        project = self.create_project(organization=organization)
        group = self.create_group(project=project)
        resolution = GroupResolution.objects.create(
            group=group,
            type=GroupResolution.Type.in_future_release,
            future_release_version="invalid",
            status=GroupResolution.Status.pending,
        )

        release = self.create_release(
            version="2.0.0",
            projects=[project],
            organization=organization,
        )

        clear_future_release_resolutions(release)

        resolution.refresh_from_db()
        assert resolution.status == GroupResolution.Status.pending

    def test_clear_future_release_no_activity(self):
        organization = self.create_organization()
        features.add_feature("organizations:resolve-in-future-release", organization)
        project = self.create_project(organization=organization)
        group = self.create_group(project=project)
        resolution = GroupResolution.objects.create(
            group=group,
            type=GroupResolution.Type.in_future_release,
            future_release_version="1.0.0",
            status=GroupResolution.Status.pending,
        )
        # No activity

        release = self.create_release(
            version="2.0.0",
            projects=[project],
            organization=organization,
        )

        clear_future_release_resolutions(release)

        resolution.refresh_from_db()
        assert resolution.release == release
        assert resolution.type == GroupResolution.Type.in_release
        assert resolution.status == GroupResolution.Status.resolved

    def test_clear_expired_resolutions(self):
        organization = self.create_organization()
        project = self.create_project(organization=organization)
        group = self.create_group(project=project)
        release = self.create_release(
            version="2.0.0",
            projects=[project],
            organization=organization,
        )
        # Create a resolution that should be cleared
        resolution = GroupResolution.objects.create(
            group=group,
            type=GroupResolution.Type.in_next_release,
            status=GroupResolution.Status.pending,
        )

        clear_expired_resolutions(release.id)

        resolution.refresh_from_db()
        assert resolution.release == release
        assert resolution.type == GroupResolution.Type.in_release
        assert resolution.status == GroupResolution.Status.resolved

    def test_clear_expired_resolutions_no_release(self):
        # Should not raise error
        clear_expired_resolutions(999999)
