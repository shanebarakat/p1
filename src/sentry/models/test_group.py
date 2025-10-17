"""Tests for the Group model."""

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from sentry.models import Group, Project
from sentry.models.organization import Organization


class GroupModelTest(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="Test Org")
        self.project = Project.objects.create(
            name="Test Project",
            organization=self.org,
            team=User.objects.create(username="test").team_set.first() if hasattr(User.objects.create(username="test"), 'team_set') else None,
        )

    def test_create_group(self):
        group = Group.objects.create(
            project=self.project,
            message="Test message",
            logger="tests",
        )
        self.assertEqual(group.message, "Test message")
        self.assertEqual(group.times_seen, 1)
        self.assertIsNotNone(group.first_seen)
        self.assertIsNotNone(group.last_seen)
        self.assertEqual(group.status, Group.GroupStatus.UNRESOLVED)

    def test_save_sets_dates(self):
        group = Group(
            project=self.project,
            message="Test message",
        )
        now = timezone.now()
        group.save()
        self.assertAlmostEqual(group.first_seen, now, delta=timezone.timedelta(seconds=1))
        self.assertAlmostEqual(group.last_seen, now, delta=timezone.timedelta(seconds=1))

    def test_title_property(self):
        group = Group.objects.create(
            project=self.project,
            message="Test error",
            data={
                "type": "error",
                "metadata": {
                    "title": "My Error Title"
                }
            },
        )
        self.assertEqual(group.title, "My Error Title")

    def test_qualified_short_id(self):
        group = Group.objects.create(
            project=self.project,
            message="Test",
            short_id=12345,
        )
        qualified_id = group.qualified_short_id
        self.assertIn(self.project.slug.upper(), qualified_id)
        self.assertIn("7H", qualified_id)  # base32 for 12345

    def test_get_status_unresolved(self):
        group = Group.objects.create(
            project=self.project,
            message="Test",
        )
        self.assertEqual(group.get_status(), Group.GroupStatus.UNRESOLVED)

    def test_is_unresolved(self):
        group = Group.objects.create(
            project=self.project,
            message="Test",
        )
        self.assertTrue(group.is_unresolved())

    def test_is_resolved(self):
        group = Group.objects.create(
            project=self.project,
            message="Test",
            status=Group.GroupStatus.RESOLVED,
        )
        self.assertTrue(group.is_resolved())
