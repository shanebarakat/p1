from unittest.mock import Mock

from sentry.features.base import (
    FeatureHandlerStrategy,
    OrganizationFeature,
    ProjectFeature,
    ProjectPluginFeature,
    SystemFeature,
)
from sentry.features.manager import FeatureManager
from sentry.features.temporary import register_temporary_features


def test_register_temporary_features():
    """
    Test that register_temporary_features registers all expected features without error.
    """
    manager = Mock(spec=FeatureManager)
    register_temporary_features(manager)
    assert manager.add.called


def test_register_temporary_features_system_flags():
    """
    Test specific system features are registered correctly.
    """
    manager = Mock(spec=FeatureManager)
    register_temporary_features(manager)
    
    # Check auth:register
    calls = manager.add.call_args_list
    auth_call = next((call for call in calls if call.args[0] == "auth:register"), None)
    assert auth_call is not None
    assert auth_call.args[1] == SystemFeature
    assert auth_call.args[2] == FeatureHandlerStrategy.INTERNAL
    assert auth_call.kwargs["default"] == True
    
    # Check organizations:create
    org_create_call = next((call for call in calls if call.args[0] == "organizations:create"), None)
    assert org_create_call is not None
    assert org_create_call.args[1] == SystemFeature
    assert org_create_call.kwargs["default"] == True
    
    # Check relocation:enabled
    relocation_call = next((call for call in calls if call.args[0] == "relocation:enabled"), None)
    assert relocation_call is not None
    assert relocation_call.args[1] == SystemFeature


def test_register_temporary_features_organization_flags():
    """
    Test some organization features are registered.
    """
    manager = Mock(spec=FeatureManager)
    register_temporary_features(manager)
    
    calls = manager.add.call_args_list
    org_calls = [call for call in calls if isinstance(call.args[1], OrganizationFeature)]
    assert len(org_calls) > 150  # Approximate count based on original file
    
    # Check a specific one, e.g., organizations:alert-allow-indexed
    alert_call = next((call for call in calls if call.args[0] == "organizations:alert-allow-indexed"), None)
    assert alert_call is not None
    assert isinstance(alert_call.args[1], OrganizationFeature)
    assert alert_call.args[2] == FeatureHandlerStrategy.FLAGPOLE
    assert alert_call.kwargs["api_expose"] == True


def test_register_temporary_features_project_flags():
    """
    Test project features are registered.
    """
    manager = Mock(spec=FeatureManager)
    register_temporary_features(manager)
    
    calls = manager.add.call_args_list
    project_calls = [call for call in calls if call.args[1] in (ProjectFeature, ProjectPluginFeature)]
    assert len(project_calls) > 20  # Approximate
    
    # Check projects:plugins
    plugins_call = next((call for call in calls if call.args[0] == "projects:plugins"), None)
    assert plugins_call is not None
    assert plugins_call.args[1] == ProjectPluginFeature
    assert plugins_call.kwargs["default"] == True
    assert plugins_call.kwargs["api_expose"] == True
