export interface ProjectAccessLike {
  access?: {
    can_manage?: boolean;
  } | null;
}

export interface ProjectUiVisibility {
  isManager: boolean;
  showSettingsButton: boolean;
  showProjectCardSettings: boolean;
  showImageUpload: boolean;
  showWebhookManageActions: boolean;
  dmInterfaces: {
    import: boolean;
    export: boolean;
  };
  dmToolbar: {
    actions: boolean;
    columns: boolean;
    importButton: boolean;
    exportButton: boolean;
  };
  dmTabControls: {
    add: boolean;
    delete: boolean;
    edit: boolean;
    duplicate: boolean;
    lock: boolean;
  };
  dmRole: string | null;
  lsfHiddenInterfaces: readonly string[];
}

/**
 * Centralized frontend-only UI visibility config for non-manager project members.
 *
 * Pure UX decluttering (not a security boundary — see docs/adr/0001-project-isolation-via-upstream-hooks.md).
 * Flip any boolean below to show or hide the corresponding entry point for authorized members.
 */
export const NON_MANAGER_UI_VISIBILITY = {
  showSettingsButton: false,
  showProjectCardSettings: false,
  showImageUpload: true,
  showWebhookManageActions: false,
  dmInterfaces: {
    import: false,
    export: false,
  },
  dmToolbar: {
    actions: false,
    columns: false,
    importButton: false,
    exportButton: false,
  },
  dmTabControls: {
    add: false,
    delete: false,
    edit: false,
    duplicate: false,
    lock: false,
  },
  dmRole: "ANNOTATOR" as string | null,
  lsfHiddenInterfaces: ["predictions:delete"] as readonly string[],
} as const;

export const MANAGER_UI_VISIBILITY: ProjectUiVisibility = {
  isManager: true,
  showSettingsButton: true,
  showProjectCardSettings: true,
  showImageUpload: true,
  showWebhookManageActions: true,
  dmInterfaces: {
    import: true,
    export: true,
  },
  dmToolbar: {
    actions: true,
    columns: true,
    importButton: true,
    exportButton: true,
  },
  dmTabControls: {
    add: true,
    delete: true,
    edit: true,
    duplicate: true,
    lock: true,
  },
  dmRole: null,
  lsfHiddenInterfaces: [],
};

export function isProjectManager(project?: ProjectAccessLike | null): boolean {
  return project?.access?.can_manage === true;
}

export function getProjectUiVisibility(project?: ProjectAccessLike | null): ProjectUiVisibility {
  if (isProjectManager(project)) {
    return MANAGER_UI_VISIBILITY;
  }
  return {
    isManager: false,
    ...NON_MANAGER_UI_VISIBILITY,
    dmInterfaces: { ...NON_MANAGER_UI_VISIBILITY.dmInterfaces },
    dmToolbar: { ...NON_MANAGER_UI_VISIBILITY.dmToolbar },
    dmTabControls: { ...NON_MANAGER_UI_VISIBILITY.dmTabControls },
    lsfHiddenInterfaces: [...NON_MANAGER_UI_VISIBILITY.lsfHiddenInterfaces],
  };
}

export function buildDataManagerToolbar(toolbar: ProjectUiVisibility["dmToolbar"]): string {
  const left = [
    "grid-select-all",
    toolbar.actions ? "actions" : null,
    toolbar.columns ? "columns" : null,
    "filters",
    "ordering",
    "label-button",
    "loading-possum",
    "error-box",
  ].filter(Boolean);

  const right = [
    "refresh",
    toolbar.importButton ? "import-button" : null,
    toolbar.exportButton ? "export-button" : null,
    "density-toggle",
    "grid-size",
    "view-toggle",
  ].filter(Boolean);

  return `${left.join(" ")} | ${right.join(" ")}`;
}

export interface DataManagerUiOverrides {
  interfaces: {
    import: boolean;
    export: boolean;
    backButton: false;
    labelingHeader: false;
    autoAnnotation?: boolean;
  };
  toolbar?: string;
  tabControls?: ProjectUiVisibility["dmTabControls"];
  role?: string | null;
  interfacesModifier?: (interfaces: string[]) => string[];
}

export function buildDataManagerUiOverrides(
  project?: ProjectAccessLike | null,
  options: { autoAnnotation?: boolean } = {},
): DataManagerUiOverrides {
  const visibility = getProjectUiVisibility(project);
  const interfaces = {
    import: visibility.dmInterfaces.import,
    export: visibility.dmInterfaces.export,
    backButton: false as const,
    labelingHeader: false as const,
    autoAnnotation: options.autoAnnotation,
  };

  if (visibility.isManager) {
    return { interfaces };
  }

  const overrides: DataManagerUiOverrides = {
    interfaces,
    toolbar: buildDataManagerToolbar(visibility.dmToolbar),
    tabControls: visibility.dmTabControls,
  };

  if (visibility.dmRole) {
    overrides.role = visibility.dmRole;
  }

  if (visibility.lsfHiddenInterfaces.length > 0) {
    const hidden = new Set(visibility.lsfHiddenInterfaces);
    overrides.interfacesModifier = (currentInterfaces: string[]) =>
      currentInterfaces.filter((item) => !hidden.has(item));
  }

  return overrides;
}
