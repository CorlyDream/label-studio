"""This file and its contents are licensed under the Apache License 2.0. Please see the included NOTICE for copyright information and LICENSE for a copy of the license."""

from core.permissions import all_permissions
from users.serializers import BaseWhoAmIUserSerializer

ORG_OWNER_ONLY_PERMISSIONS = frozenset(
    {
        all_permissions.projects_create,
        all_permissions.organizations_create,
        all_permissions.organizations_change,
        all_permissions.organizations_delete,
        all_permissions.organizations_invite,
    }
)


class ProjectAccessWhoAmIUserSerializer(BaseWhoAmIUserSerializer):
    """WhoAmI serializer wired via ``settings.WHOAMI_USER_SERIALIZER``.

    Responsibility: preserve upstream project-level permissions for UI widgets
    while withholding organization-owner-only permissions from non-owners.
    """

    def get_permissions(self, user) -> list[str]:
        from projects.access import can_create_project

        perms = [perm for _, perm in all_permissions]
        if can_create_project(user):
            return perms
        return [perm for perm in perms if perm not in ORG_OWNER_ONLY_PERMISSIONS]
