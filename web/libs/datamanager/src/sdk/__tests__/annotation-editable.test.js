import { annotationEditable, LSFWrapper, shouldHoldProjectAccessDenied } from "../lsf-sdk";

// Keep the SDK constructor and permission setup real; replace only editor mounting.
class UnmountedWrapper extends LSFWrapper {
  initLabelStudio(options) {
    this.editorOptions = options;
  }
}

function createWrapper(canManage = false, isLabelStream = false) {
  const task = { id: 10, annotations: [], drafts: [], deleteAnnotation: mock(), deleteDraft: mock() };
  const wrapper = new UnmountedWrapper(
    {
      store: { project: { access: { can_manage: canManage } }, users: [] },
      hasInterface: () => false,
      apiCall: mock(async () => ({ $meta: { status: 204 } })),
      invoke: mock(),
    },
    null,
    { task, user: { id: 1 }, isLabelStream },
  );
  wrapper.lsf = { user: { id: 1 }, annotationStore: { annotations: [], selected: null, viewingAll: false } };
  wrapper.loadTask = mock(async () => {});
  wrapper.withinLoadingState = (callback) => callback();
  return wrapper;
}

test("members keep annotation deletion without delete-own restriction and hide prediction delete", () => {
  const wrapper = createWrapper();

  expect(wrapper.editorOptions.interfaces).toContain("annotations:delete");
  expect(wrapper.editorOptions.interfaces).not.toContain("annotations:delete-own");
  expect(wrapper.editorOptions.interfaces).not.toContain("predictions:delete");
});

test("member label stream does not add delete-own or delete controls", () => {
  const previousLocation = globalThis.location;
  globalThis.location = window.location;
  try {
    const wrapper = createWrapper(false, true);

    expect(wrapper.editorOptions.interfaces).not.toContain("annotations:delete-own");
    expect(wrapper.editorOptions.interfaces).not.toContain("annotations:delete");
  } finally {
    if (previousLocation === undefined) delete globalThis.location;
    else globalThis.location = previousLocation;
  }
});

test.each([
  [false, { pk: "41", user: { id: 1 }, editable: true }, "deleteAnnotation"],
  [false, { pk: "41", user: { id: 2 }, editable: true }, "deleteAnnotation"],
  [false, { pk: "41", user: null, editable: true }, "deleteAnnotation"],
  [true, { pk: "41", user: { id: 2 }, editable: true }, "deleteAnnotation"],
  [false, { pk: "41", user: { id: 2 }, editable: false }, null],
  [
    false,
    { pk: null, user: { id: 1 }, userGenerate: true, sentUserGenerate: false, draftId: 12, editable: true },
    "deleteDraft",
  ],
])("SDK delete respects read-only state without author restriction (manager=%j, annotation=%j)", async (canManage, data, endpoint) => {
  const wrapper = createWrapper(canManage);
  const annotation = { id: "editor-id", type: "annotation", ...data };

  await wrapper.onDeleteAnnotation(wrapper.lsf, annotation);

  if (endpoint) {
    expect(wrapper.datamanager.apiCall).toHaveBeenCalledWith(
      endpoint,
      endpoint === "deleteDraft" ? { draftID: 12 } : { taskID: 10, annotationID: "41" },
    );
  } else {
    expect(wrapper.datamanager.apiCall).not.toHaveBeenCalled();
    expect(wrapper.task.deleteAnnotation).not.toHaveBeenCalled();
  }
});

test("another annotator's result stays editable for a project member unless read-only", () => {
  expect(annotationEditable({ completed_by: 2 }, 1, false)).toBe(true);
  expect(annotationEditable({ completed_by: 1 }, 1, false)).toBe(true);
  expect(annotationEditable({ completed_by: 2, editable: false }, 1, false)).toBe(false);
  expect(annotationEditable({ completed_by: 2, readonly: true }, 1, true)).toBe(false);
});

test("project denial stays on the page", () => {
  expect(shouldHoldProjectAccessDenied("/projects/5/data", 403)).toBe(true);
  expect(shouldHoldProjectAccessDenied("/projects/5/data", 404)).toBe(true);
  expect(shouldHoldProjectAccessDenied("/organization", 404)).toBe(false);
  expect(shouldHoldProjectAccessDenied("/projects/5/data", 401)).toBe(false);
});
