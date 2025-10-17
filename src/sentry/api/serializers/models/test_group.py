from __future__ import annotations

from unittest import mock

from django.contrib.auth.models import AnonymousUser

from sentry.api.serializers.models.group import GroupSerializer

from sentry.models.group import Group

from sentry.testutils.factories import *

from sentry.testutils import TestCase


class GroupSerializerTest(TestCase):
    def test_basic_serialization(self):
        project = self.create_project()
        group = self.create_group(project=project)
        serializer = GroupSerializer(group)
        attrs = serializer.get_attrs([group], AnonymousUser())
        result = serializer.serialize(group, attrs[group], AnonymousUser())
        assert result['id'] == str(group.id)
        assert result['title'] == group.title
        assert result['project']['id'] == str(project.id)
        assert result['status'] == 'unresolved'

    def test_status_resolved(self):
        project = self.create_project()
        group = self.create_group(project=project, status=Group.RESOLVED)
        serializer = GroupSerializer(group)
        attrs = serializer.get_attrs([group], AnonymousUser())
        result = serializer.serialize(group, attrs[group], AnonymousUser())
        assert result['status'] == 'resolved'

    def test_with_assignee(self):
        project = self.create_project()
        user = self.create_user()
        group = self.create_group(project=project)
        GroupAssignee.objects.create(group=group, user=user)
        serializer = GroupSerializer(group)
        attrs = serializer.get_attrs([group], AnonymousUser())
        result = serializer.serialize(group, attrs[group], user)
        assert result['assignedTo']['id'] == str(user.id)
