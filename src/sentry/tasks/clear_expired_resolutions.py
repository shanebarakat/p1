import orjson
import logging
from django.db.models import Q
from sentry_relay.processing import compare_version as compare_version_relay
from sentry_relay.processing import parse_release

from sentry import features
from sentry.models.activity import Activity
from sentry.models.groupresolution import GroupResolution
from sentry.models.release import Release
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import issues_tasks
from sentry.types.activity import ActivityType

logger = logging.getLogger(__name__)


def _update_resolution_activity(resolution, release):
    activity = (
        Activity.objects.filter(
            group=resolution.group_id,
            type=ActivityType.SET_RESOLVED_IN_RELEASE.value,
            ident=resolution.id,
        )
        .order_by("-datetime")
        .first()
    )
    if activity:
        activity.update(data={"version": release.version})
        # No GroupHistory row needed as this is an automated batch update via task, not a direct user action.


def clear_next_release_resolutions(release):
    """
    Clear group resolutions of type `in_next_release` (or legacy null type) where the
    resolution's release is older than the provided release, shares projects with it,
    and is still pending. Updates them to resolved in the provided release and
    updates associated activity data.
    """
    resolution_list = list(
        GroupResolution.objects.filter(
            Q(type=GroupResolution.Type.in_next_release) | Q(type__isnull=True),
            release__projects__in=[p.id for p in release.projects.all()],
            release__date_added__lt=release.date_added,
            status=GroupResolution.Status.pending,
        ).exclude(release=release)
    )

    if not resolution_list:
        return

    GroupResolution.objects.filter(id__in=[r.id for r in resolution_list]).update(
        release=release,
        type=GroupResolution.Type.in_release,
        status=GroupResolution.Status.resolved,
    )

    for resolution in resolution_list:
        _update_resolution_activity(resolution, release)


def clear_future_release_resolutions(
    release,
    parse_release=parse_release,
    compare_version_relay=compare_version_relay,
):
    """
    Clear group resolutions of type `in_future_release` where:
    1. The organization the release belongs to has the "resolve-in-future-release" feature flag enabled
    2. The future_release_version is <= the newly created release version (using semver comparison)
    3. The resolution is still pending
    4. The resolution belongs to the same organization as the release
    """
    if not features.has(
        "organizations:resolve-in-future-release", release.organization
    ) or not Release.is_semver_version(release.version):
        return

    release_parsed = parse_release(release.version, json_loads=orjson.loads).get("version_raw")

    # TODO: Consider adding a database index on future_release_version or a semver_valid flag
    # for faster filtering of valid semver versions.
    resolution_candidates = GroupResolution.objects.filter(
        type=GroupResolution.Type.in_future_release,
        status=GroupResolution.Status.pending,
        group__project__organization=release.organization,
        future_release_version__isnull=False,
    )

    resolution_list = []
    for resolution in resolution_candidates:
        if not Release.is_semver_version(resolution.future_release_version):
            continue

        # If release.version >= future_release_version, clear the resolution
        try:
            future_parsed = parse_release(
                resolution.future_release_version, json_loads=orjson.loads
            ).get("version_raw")

            if compare_version_relay(release_parsed, future_parsed) >= 0:
                resolution_list.append(resolution)
        except (ValueError, TypeError, KeyError) as e:
            logger.warning(
                f"Failed to parse or compare semver for future_release_version "
                f"'{resolution.future_release_version}' in group {resolution.group_id}: {e}"
            )
            continue

    if not resolution_list:
        return

    GroupResolution.objects.filter(id__in=[r.id for r in resolution_list]).update(
        release=release,
        type=GroupResolution.Type.in_release,
        status=GroupResolution.Status.resolved,
    )

    for resolution in resolution_list:
        _update_resolution_activity(resolution, release)


@instrumented_task(
    name="sentry.tasks.clear_expired_resolutions",
    namespace=issues_tasks,
    processing_deadline_duration=15,
    silo_mode=SiloMode.REGION,
)
def clear_expired_resolutions(release_id):
    """
    This should be fired when ``release_id`` is created, and will indicate to
    the system that any pending resolutions older than the given release can now
    be safely transitioned to resolved.

    This is currently only used for ``in_next_release`` and ``in_future_release`` resolutions.
    """
    try:
        release = Release.objects.get(id=release_id)
    except Release.DoesNotExist:
        return

    clear_next_release_resolutions(release)
    clear_future_release_resolutions(release)
