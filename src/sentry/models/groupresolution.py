import orjson
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sentry.models import Group, Release

from sentry_relay.exceptions import RelayError
from sentry_relay.processing import compare_version as compare_version_relay
from sentry_relay.processing import parse_release

from sentry import features
from sentry.backup.scopes import RelocationScope
from sentry.db.models import (
    BoundedPositiveIntegerField,
    FlexibleForeignKey,
    Model,
    region_silo_model,
    sane_repr,
)
from sentry.models.release import Release, follows_semver_versioning_scheme
from sentry.models.releases.constants import DB_VERSION_LENGTH
from sentry.utils import metrics


@region_silo_model
class GroupResolution(Model):
    """
    Describes when a group was marked as resolved, including options for resolving
    in the current release, next release, or a specified future release.
    """

    __relocation_scope__ = RelocationScope.Excluded

    class Type:
        """Constants representing the type of resolution applied to the group."""

        in_release = 0  # Resolved in a specific release
        in_next_release = 1  # Resolved in the next release after the current one
        in_future_release = 2  # Resolved in a specified future release (semver projects only)

    class Status:
        pending = 0
        resolved = 1

    group = FlexibleForeignKey("sentry.Group", unique=True)
    # The release in which it was suggested this was resolved, allowing detection of regressions
    release = FlexibleForeignKey("sentry.Release")
    # Stores the version of the release that was current when the user chose "resolve in next release"
    # Used for both semver and non-semver projects to determine if a later release still has the resolution
    current_release_version = models.CharField(max_length=DB_VERSION_LENGTH, null=True, blank=True)
    # Stores the user-specified future release version when choosing "resolve in future release"
    # Only applicable to semver-versioned projects
    future_release_version = models.CharField(max_length=DB_VERSION_LENGTH, null=True, blank=True)
    type = BoundedPositiveIntegerField(
        choices=(
            (Type.in_next_release, "in_next_release"),
            (Type.in_release, "in_release"),
            (Type.in_future_release, "in_future_release"),
        ),
        null=True,
    )
    actor_id = BoundedPositiveIntegerField(null=True)
    datetime = models.DateTimeField(default=timezone.now, db_index=True)
    status = BoundedPositiveIntegerField(
        default=Status.pending,
        choices=((Status.pending, _("Pending")), (Status.resolved, _("Resolved"))),
    )

    class Meta:
        db_table = "sentry_groupresolution"
        app_label = "sentry"
        indexes = [
            models.Index(
                fields=["type", "status", "future_release_version"],
                name="groupres_future_release_idx",
            ),
        ]

    __repr__ = sane_repr("group_id", "release_id")

    @classmethod
    def _get_resolution_data(cls, group: "Group") -> tuple | None:
        """
        Retrieve the resolution data for the given group.

        Returns:
            Tuple of (type, release_id, release_version, release_date_added, current_release_version, future_release_version)
            or None if no resolution exists.
        """
        try:
            return (
                cls.objects.filter(group=group)
                .select_related("release")
                .values_list(
                    "type",
                    "release__id",
                    "release__version",
                    "release__date_added",
                    "current_release_version",
                    "future_release_version",
                )[0]
            )
        except IndexError:
            return None

    @staticmethod
    def _compare_release_dates_for_in_next_release(
        res_release: int, res_release_datetime: "datetime.datetime", release: "Release"
    ) -> bool:
        """
        Determine if a resolution exists based on release ID or date for in_next_release type.

        Returns True if the resolved release matches or is after the given release.
        """
        # Resolution exists if it's the same release or the resolved date is after the given release's date
        return res_release == release.id or res_release_datetime > release.date_added

    @classmethod
    def _check_current_version_resolution(
        cls, group: "Group", release: "Release", current_release_version: str, follows_semver: bool
    ) -> bool | None:
        """
        Check resolution logic specific to current_release_version.

        Returns:
            bool: The resolution status if check succeeds.
            None: If an exception occurs, indicating to fall back to general logic.
        """
        if follows_semver:
            try:
                current_release_raw = parse_release(
                    current_release_version, json_loads=orjson.loads
                ).get("version_raw")
                release_raw = parse_release(release.version, json_loads=orjson.loads).get("version_raw")
                # Resolution exists if current version >= given release version (no newer release yet)
                # compare(current, release) >= 0 means current >= release
                return compare_version_relay(current_release_raw, release_raw) >= 0
            except RelayError:
                return None
        else:
            try:
                current_release_obj = Release.objects.get(
                    organization_id=group.organization.id, version=current_release_version
                )
                return cls._compare_release_dates_for_in_next_release(
                    current_release_obj.id,
                    current_release_obj.date_added,
                    release,
                )
            except Release.DoesNotExist:
                return None
        return None  # Should not reach here

    @classmethod
    def _check_future_release_resolution(cls, future_release_version: str, release_version: str) -> bool:
        """
        Check resolution for in_future_release type using semver comparison.

        Returns True if the future version is greater than the given release version
        (resolution still valid, no regression).
        """
        future_release_raw = parse_release(future_release_version, json_loads=orjson.loads).get(
            "version_raw"
        )
        release_raw = parse_release(release_version, json_loads=orjson.loads).get("version_raw")
        # compare(future, release) > 0 means future > release: resolution exists
        # If future <= release, it's a regression (resolution no longer valid)
        return compare_version_relay(future_release_raw, release_raw) > 0

    @classmethod
    def has_resolution(cls, group: "Group", release: "Release") -> bool:
        """
        Determine if a resolution exists for the given group and release.

        This is used to suggest if a regression has occurred. Returns True if the
        issue is still considered resolved in the given release.

        Args:
            group: The group to check resolution for.
            release: The release to compare against.

        Returns:
            bool: True if resolution exists (no regression detected).
        """
        data = cls._get_resolution_data(group)
        if data is None:
            return False

        (
            res_type,
            res_release,
            res_release_version,
            res_release_datetime,
            current_release_version,
            future_release_version,
        ) = data

        # If no release provided, assume resolution exists (configuration change)
        if not release:
            return True

        follows_semver = follows_semver_versioning_scheme(
            project_id=group.project.id,
            org_id=group.organization.id,
            release_version=release.version,
        )

        # Handle resolution with current_release_version (for 'in next release')
        if current_release_version:
            checked = cls._check_current_version_resolution(
                group, release, current_release_version, follows_semver
            )
            if checked is not None:
                return checked
            # Fall through to general logic if check failed

        # Handle 'in future release' (semver only)
        elif (
            future_release_version
            and Release.is_semver_version(release.version)
            and Release.is_semver_version(future_release_version)
            and features.has("organizations:resolve-in-future-release", group.organization)
        ):
            # No exception handling here, as per original; may raise if parse fails
            return cls._check_future_release_resolution(future_release_version, release.version)

        # Fallback to type-based logic
        if res_type in (None, cls.Type.in_next_release, cls.Type.in_future_release):
            # Metric for legacy/ fallback usage
            metrics.incr("groupresolution.has_resolution.in_next_release", sample_rate=1.0)

            return cls._compare_release_dates_for_in_next_release(
                res_release, res_release_datetime, release
            )
        elif res_type == cls.Type.in_release:
            # For exact match, no resolution needed (already resolved)
            if res_release == release.id:
                return False

            if follows_semver:
                try:
                    res_release_raw = parse_release(
                        res_release_version, json_loads=orjson.loads
                    ).get("version_raw")
                    release_raw = parse_release(release.version, json_loads=orjson.loads).get(
                        "version_raw"
                    )
                    # Resolution exists only if resolved release > given release (semver)
                    return compare_version_relay(res_release_raw, release_raw) == 1
                except RelayError:
                    # Fall back to date comparison
                    pass

            # Date-based fallback: resolution if resolved date >= given release date
            return res_release_datetime >= release.date_added
        else:
            raise NotImplementedError("Unknown resolution type")
