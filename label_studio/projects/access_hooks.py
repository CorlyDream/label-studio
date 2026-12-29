"""This file and its contents are licensed under the Apache License 2.0. Please see the included NOTICE for copyright information and LICENSE for a copy of the license."""

from django.db.models import QuerySet
from django.utils.functional import cached_property
from projects.mixins import ProjectMixin


class ProjectAccessMixin(ProjectMixin):
    """Project model mixin wired via ``settings.PROJECT_MIXIN``.

    Responsibility: enforce project-level membership on ``Project.has_permission``
    and scope ``Project.all_members`` to authorized project members, without
    modifying upstream ``projects/mixins.py``.
    """

    def has_permission(self, user):
        from projects.access import can_access_project

        allowed = can_access_project(user, self)
        if allowed:
            user.project = self
        return allowed

    @cached_property
    def all_members(self) -> QuerySet:
        from projects.access import project_member_users

        return project_member_users(self)
