---
status: accepted
---

# Adopt Upstream Hook-First Cross-Project Isolation Without Intra-Project Backend RBAC

To keep this Label Studio fork easy to merge with upstream `HumanSignal/label-studio`, we enforce strict server-side access control only at the **project isolation** boundary (via upstream's `PROJECT_MIXIN` and `ACCESSIBLE_PROJECTS_FUNCTION` hooks plus minimal list/file scoping gaps), alongside a thin management guard limited to organization-level writes and three project-level actions (`members` management, `PATCH/PUT` project settings, and `DELETE` project). Once a user is authorized to access a project, all inside-project workflows (labeling, drafts, Data Manager views/bulk actions, import/export, storages, ML backends, webhooks, and labels manager) follow upstream default behavior without custom backend action checks; any hiding of noisy buttons for regular members is handled solely in the outer frontend shell through a centralized configuration file.

## Considered Options

- **Global DRF action-permission matrix (`ProjectActionPermission`) with intra-project RBAC**: Previously implemented across ~70+ backend and ~30+ frontend upstream files; caused heavy merge conflicts across high-churn files (`tasks`, `data_manager`, `io_storages`, `lsf-sdk`, `Tabs`, `editor`) whenever upstream evolved.
- **Pure project gate with zero manager distinction**: Slightly smaller diff, but allows any authorized member to delete the project, alter label config, or change project membership.

## Consequences

- **Intentional frontend-only UI hiding**: Hiding buttons such as Import, Export, Bulk Actions, or View Tab controls in the frontend UI config is **UX decluttering, not a security boundary**. Future contributors must not "fix" this by re-introducing backend 403 checks on intra-project endpoints.
- **Native upstream status codes**: Unauthorized cross-project requests return upstream's native `404` (queryset-scoped) or `403` (`HasObjectPermission`), avoiding custom per-view `403 -> 404` wrappers.
- **Preserved database compatibility**: Existing `ProjectMember` unique-constraint migrations (`0039` / `0040`) remain intact; only application-layer enforcement is simplified.
