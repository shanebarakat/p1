from typing import Any, NotRequired, TypedDict

from drf_spectacular.utils import extend_schema_serializer
from rest_framework import serializers

from sentry import features
from sentry.api.helpers.group_index.validators.in_commit import InCommitResult, InCommitValidator
from sentry.models.release import Release


class StatusDetailsResult(TypedDict):
    inFutureRelease: NotRequired[bool]
    inNextRelease: NotRequired[bool]
    inRelease: NotRequired[str]
    inCommit: NotRequired[InCommitResult]
    ignoreDuration: NotRequired[int]
    ignoreCount: NotRequired[int]
    ignoreWindow: NotRequired[int]
    ignoreUserCount: NotRequired[int]
    ignoreUserWindow: NotRequired[int]


@extend_schema_serializer()
class StatusDetailsValidator(serializers.Serializer[StatusDetailsResult]):
    inFutureRelease = serializers.CharField(
        help_text=(
            "The version of the semver release that the issue should be resolved in."
            "This release can be a future release that doesn't exist yet."
        )
    )
    inNextRelease = serializers.BooleanField(
        help_text="If true, marks the issue as resolved in the next release."
    )
    inRelease = serializers.CharField(
        help_text=(
            "The version of the release that the issue should be resolved in."
            "If set to `latest`, the latest release will be used."
        )
    )
    inCommit = InCommitValidator(
        help_text="The commit data that the issue should use for resolution.", required=False
    )
    ignoreDuration = serializers.IntegerField(
        help_text="Ignore the issue until for this many minutes."
    )
    ignoreCount = serializers.IntegerField(
        help_text="Ignore the issue until it has occurred this many times in `ignoreWindow` minutes."
    )
    ignoreWindow = serializers.IntegerField(
        help_text="Ignore the issue until it has occurred `ignoreCount` times in this many minutes. (Max: 1 week)",
        max_value=7 * 24 * 60,
    )
    ignoreUserCount = serializers.IntegerField(
        help_text="Ignore the issue until it has affected this many users in `ignoreUserWindow` minutes."
    )
    ignoreUserWindow = serializers.IntegerField(
        help_text="Ignore the issue until it has affected `ignoreUserCount` users in this many minutes. (Max: 1 week)",
        max_value=7 * 24 * 60,
    )

    def validate_inRelease(self, value: str) -> Release:
        project = self.context["project"]
        if value == "latest":
            try:
                return (
                    Release.objects.filter(
                        projects=project, organization_id=project.organization_id
                    )
                    .extra(select={"sort": "COALESCE(date_released, date_added)"})
                    .order_by("-sort")[0]
                )
            except IndexError:
                raise serializers.ValidationError(
                    "No releases found for the project. Cannot resolve in next release."
                )
        else:
            try:
                return Release.objects.get(
                    projects=project, organization_id=project.organization_id, version=value
                )
            except Release.DoesNotExist:
                raise serializers.ValidationError(
                    f"Release with version '{value}' not found."
                )

    def validate_inNextRelease(self, value: bool) -> "Release":
        project = self.context["project"]
        try:
            return (
                Release.objects.filter(projects=project, organization_id=project.organization_id)
                .extra(select={"sort": "COALESCE(date_released, date_added)"})
                .order_by("-sort")[0]
            )
        except IndexError:
            raise serializers.ValidationError(
                "No releases found for the project. Cannot resolve in next release."
            )

    def validate_inFutureRelease(self, value: str) -> "Release | None":
        """
        Validate the 'inFutureRelease' field.

        This method first checks if the organization has the 'organizations:resolve-in-future-release'
        feature enabled. Then, it validates the provided release version.

        - If the release exists in the database, it accepts any valid release version format.
        - If the release does not exist, it must conform to the semver format.

        Args:
            value: The release version string to validate.

        Returns:
            The Release object if it exists, otherwise None for future releases.

        Raises:
            ValidationError: If the feature is not enabled, the version is invalid,
                             or other validation issues occur.
        """
        project = self.context["project"]

        if not features.has("organizations:resolve-in-future-release", project.organization):
            raise serializers.ValidationError(
                "Your organization does not have access to this feature."
            )

        if not Release.is_valid_version(value):
            raise serializers.ValidationError(
                "Invalid release version format. Please use semver format: package@major.minor.patch[-prerelease][+build]."
            )

        try:
            # If release exists, accept it even if not semver
            release = Release.objects.get(
                projects=project, organization_id=project.organization_id, version=value
            )
        except Release.DoesNotExist:
            # For non-existing releases, enforce semver
            if not Release.is_semver_version(value):
                raise serializers.ValidationError(
                    "Invalid semver format for future release. Please use: major.minor.patch[-prerelease][+build] or package@major.minor.patch[-prerelease][+build]."
                )
            release = None

        return release

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """
        Cross-field validation hook called by DRF after individual field validation.
        """
        return self._preserve_future_release_version(attrs)

    def _preserve_future_release_version(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """
        Preserve the original future release version string for later use.

        The validate_inFutureRelease method returns a Release object or None, but the original
        version string is needed in process_group_resolution to set the future_release_version field.

        This method retrieves the original string from initial_data (handling nested serializer cases)
        and stores it in attrs under the key '_future_release_version'.

        Args:
            attrs: The dictionary of validated attributes.

        Returns:
            The attrs dictionary with the preserved version added if applicable.
        """
        if "inFutureRelease" in attrs:
            initial_data = getattr(self, "initial_data", {})
            # If this is a nested serializer, try to get the data from the parent's initial_data
            if not initial_data and hasattr(self, "parent"):
                parent_initial_data = getattr(self.parent, "initial_data", {})
                initial_data = parent_initial_data.get("statusDetails", {})

            future_release_version = initial_data.get("inFutureRelease")
            if future_release_version:
                attrs["_future_release_version"] = future_release_version
        return attrs
