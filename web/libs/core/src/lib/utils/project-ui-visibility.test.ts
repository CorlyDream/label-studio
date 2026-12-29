import {
  NON_MANAGER_UI_VISIBILITY,
  buildDataManagerToolbar,
  buildDataManagerUiOverrides,
  getProjectUiVisibility,
  isProjectManager,
} from "./project-ui-visibility";

describe("project-ui-visibility", () => {
  it("recognizes managers only when access.can_manage is strictly true", () => {
    expect(isProjectManager({ access: { can_manage: true } })).toBe(true);
    expect(isProjectManager({ access: { can_manage: false } })).toBe(false);
    expect(isProjectManager({ access: {} })).toBe(false);
    expect(isProjectManager({})).toBe(false);
    expect(isProjectManager(null)).toBe(false);
  });

  it("enables all UI entry points for managers", () => {
    const visibility = getProjectUiVisibility({ access: { can_manage: true } });

    expect(visibility.isManager).toBe(true);
    expect(visibility.showSettingsButton).toBe(true);
    expect(visibility.showProjectCardSettings).toBe(true);
    expect(visibility.showImageUpload).toBe(true);
    expect(visibility.showWebhookManageActions).toBe(true);
    expect(visibility.dmInterfaces).toEqual({ import: true, export: true });
    expect(visibility.dmRole).toBeNull();
    expect(visibility.lsfHiddenInterfaces).toEqual([]);
  });

  it("applies NON_MANAGER_UI_VISIBILITY defaults for non-managers", () => {
    const visibility = getProjectUiVisibility({ access: { can_manage: false } });

    expect(visibility.isManager).toBe(false);
    expect(visibility.showSettingsButton).toBe(NON_MANAGER_UI_VISIBILITY.showSettingsButton);
    expect(visibility.showProjectCardSettings).toBe(NON_MANAGER_UI_VISIBILITY.showProjectCardSettings);
    expect(visibility.showImageUpload).toBe(true);
    expect(visibility.showWebhookManageActions).toBe(NON_MANAGER_UI_VISIBILITY.showWebhookManageActions);
    expect(visibility.dmRole).toBe("ANNOTATOR");
    expect(visibility.lsfHiddenInterfaces).toEqual(["predictions:delete"]);
  });

  it("builds DataManager toolbar cleanly from boolean flags", () => {
    expect(
      buildDataManagerToolbar({
        actions: false,
        columns: false,
        importButton: false,
        exportButton: false,
      }),
    ).toBe(
      "grid-select-all filters ordering label-button loading-possum error-box | refresh density-toggle grid-size view-toggle",
    );

    expect(
      buildDataManagerToolbar({
        actions: true,
        columns: true,
        importButton: true,
        exportButton: true,
      }),
    ).toBe(
      "grid-select-all actions columns filters ordering label-button loading-possum error-box | refresh import-button export-button density-toggle grid-size view-toggle",
    );
  });

  it("builds upstream DataManager overrides with interfacesModifier for non-managers", () => {
    const managerOverrides = buildDataManagerUiOverrides({ access: { can_manage: true } }, { autoAnnotation: true });
    expect(managerOverrides).toEqual({
      interfaces: {
        import: true,
        export: true,
        backButton: false,
        labelingHeader: false,
        autoAnnotation: true,
      },
    });

    const memberOverrides = buildDataManagerUiOverrides({ access: { can_manage: false } }, { autoAnnotation: false });
    expect(memberOverrides.interfaces).toEqual({
      import: false,
      export: false,
      backButton: false,
      labelingHeader: false,
      autoAnnotation: false,
    });
    expect(memberOverrides.role).toBe("ANNOTATOR");
    expect(memberOverrides.tabControls).toEqual({
      add: false,
      delete: false,
      edit: false,
      duplicate: false,
      lock: false,
    });
    expect(memberOverrides.interfacesModifier?.(["basic", "predictions:delete", "annotations:delete"])).toEqual([
      "basic",
      "annotations:delete",
    ]);
  });
});
