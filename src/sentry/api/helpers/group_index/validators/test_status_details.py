"""Tests for StatusDetailsValidator."""

import pytest
from unittest.mock import patch, Mock
from rest_framework import serializers

from sentry.models import Organization, Project, Release
from sentry import features
from sentry.api.helpers.group_index.validators.status_details import StatusDetailsValidator


class TestStatusDetailsValidator:
    @pytest.fixture(autouse=True)
    def setup(self):
        self.organization = Organization.objects.create(name="testorg")
        self.project = Project.objects.create(
            name="testproj",
            organization=self.organization,
        )
        self.context = {"project": self.project}
        self.release = Release.objects.create(
            version="1.0.0",
            organization=self.organization,
            projects=[self.project],
        )

    def test_in_release_latest(self):
        latest_release = Release.objects.create(
            version="2.0.0",
            organization=self.organization,
            projects=[self.project],
        )
        serializer = StatusDetailsValidator(
            data={"inRelease": "latest"},
            context=self.context,
        )
        assert serializer.is_valid()
        assert serializer.validated_data["inRelease"] == latest_release

    def test_in_release_specific(self):
        specific_release = Release.objects.create(
            version="3.0.0",
            organization=self.organization,
            projects=[self.project],
        )
        serializer = StatusDetailsValidator(
            data={"inRelease": "3.0.0"},
            context=self.context,
        )
        assert serializer.is_valid()
        assert serializer.validated_data["inRelease"] == specific_release

    def test_in_release_no_releases(self):
        Release.objects.all().delete()
        serializer = StatusDetailsValidator(
            data={"inRelease": "latest"},
            context=self.context,
        )
        assert not serializer.is_valid()
        assert "inRelease" in serializer.errors
        assert (
            serializer.errors["inRelease"][0]
            == "No release data present in the system to form a basis for 'Next Release'"
        )

    def test_in_release_invalid_version(self):
        serializer = StatusDetailsValidator(
            data={"inRelease": "invalid"},
            context=self.context,
        )
        assert not serializer.is_valid()
        assert "inRelease" in serializer.errors
        assert (
            "Unable to find a release with the given version."
            in serializer.errors["inRelease"]
        )

    def test_in_next_release_true(self):
        serializer = StatusDetailsValidator(
            data={"inNextRelease": True},
            context=self.context,
        )
        assert serializer.is_valid()
        assert isinstance(serializer.validated_data["inNextRelease"], Release)
        assert serializer.validated_data["inNextRelease"].version == "1.0.0"

    def test_in_next_release_false(self):
        serializer = StatusDetailsValidator(
            data={"inNextRelease": False},
            context=self.context,
        )
        assert serializer.is_valid()
        assert isinstance(serializer.validated_data["inNextRelease"], Release)
        assert serializer.validated_data["inNextRelease"].version == "1.0.0"

    def test_in_next_release_no_releases(self):
        Release.objects.all().delete()
        serializer = StatusDetailsValidator(
            data={"inNextRelease": True},
            context=self.context,
        )
        assert not serializer.is_valid()
        assert "inNextRelease" in serializer.errors
        assert (
            serializer.errors["inNextRelease"][0]
            == "No release data present in the system to form a basis for 'Next Release'"
        )

    @patch("sentry.features.has")
    def test_in_future_release_valid_existing(self, mock_has):
        mock_has.return_value = True
        existing_release = Release.objects.create(
            version="4.0.0",
            organization=self.organization,
            projects=[self.project],
        )
        serializer = StatusDetailsValidator(
            data={"inFutureRelease": "4.0.0"},
            context=self.context,
        )
        assert serializer.is_valid()
        assert serializer.validated_data["inFutureRelease"] == existing_release
        assert serializer.validated_data.get("_future_release_version") == "4.0.0"

    @patch("sentry.features.has")
    def test_in_future_release_valid_non_existing_semver(self, mock_has):
        mock_has.return_value = True
        serializer = StatusDetailsValidator(
            data={"inFutureRelease": "1.2.3"},
            context=self.context,
        )
        assert serializer.is_valid()
        assert serializer.validated_data["inFutureRelease"] is None
        assert serializer.validated_data.get("_future_release_version") == "1.2.3"

    @patch("sentry.features.has")
    def test_in_future_release_no_feature(self, mock_has):
        mock_has.return_value = False
        serializer = StatusDetailsValidator(
            data={"inFutureRelease": "1.2.3"},
            context=self.context,
        )
        assert not serializer.is_valid()
        assert "inFutureRelease" in serializer.errors
        assert (
            "Your organization does not have access to this feature."
            in serializer.errors["inFutureRelease"]
        )

    @patch("sentry.models.release.Release.is_valid_version")
    @patch("sentry.features.has")
    def test_in_future_release_invalid_format(self, mock_has, mock_is_valid):
        mock_has.return_value = True
        mock_is_valid.return_value = False
        serializer = StatusDetailsValidator(
            data={"inFutureRelease": "invalid"},
            context=self.context,
        )
        assert not serializer.is_valid()
        assert "inFutureRelease" in serializer.errors
        assert (
            "Invalid release version format. Please use semver format: package@major.minor.patch[-prerelease][+build]."
            in serializer.errors["inFutureRelease"]
        )

    @patch("sentry.models.release.Release.is_semver_version")
    @patch("sentry.models.release.Release.is_valid_version")
    @patch("sentry.features.has")
    def test_in_future_release_non_semver_non_existing(
        self, mock_has, mock_is_valid, mock_is_semver
    ):
        mock_has.return_value = True
        mock_is_valid.return_value = True
        mock_is_semver.return_value = False
        serializer = StatusDetailsValidator(
            data={"inFutureRelease": "non-semver"},
            context=self.context,
        )
        assert not serializer.is_valid()
        assert "inFutureRelease" in serializer.errors
        assert (
            "Invalid semver format. Please use format: package@major.minor.patch[-prerelease][+build]"
            in serializer.errors["inFutureRelease"]
        )

    def test_ignore_duration(self):
        serializer = StatusDetailsValidator(
            data={"ignoreDuration": 60},
            context=self.context,
        )
        assert serializer.is_valid()
        assert serializer.validated_data["ignoreDuration"] == 60

    def test_ignore_window_max(self):
        max_value = 7 * 24 * 60
        serializer = StatusDetailsValidator(
            data={"ignoreWindow": max_value},
            context=self.context,
        )
        assert serializer.is_valid()
        assert serializer.validated_data["ignoreWindow"] == max_value

    def test_ignore_window_exceed(self):
        max_value = 7 * 24 * 60
        serializer = StatusDetailsValidator(
            data={"ignoreWindow": max_value + 1},
            context=self.context,
        )
        assert not serializer.is_valid()
        assert "ignoreWindow" in serializer.errors

    def test_ignore_user_window_max(self):
        max_value = 7 * 24 * 60
        serializer = StatusDetailsValidator(
            data={"ignoreUserWindow": max_value},
            context=self.context,
        )
        assert serializer.is_valid()
        assert serializer.validated_data["ignoreUserWindow"] == max_value

    def test_ignore_user_window_exceed(self):
        max_value = 7 * 24 * 60
        serializer = StatusDetailsValidator(
            data={"ignoreUserWindow": max_value + 1},
            context=self.context,
        )
        assert not serializer.is_valid()
        assert "ignoreUserWindow" in serializer.errors

    def test_empty_data(self):
        serializer = StatusDetailsValidator(
            data={},
            context=self.context,
        )
        assert serializer.is_valid()
        assert serializer.validated_data == {}
