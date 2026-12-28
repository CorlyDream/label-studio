import { render, screen } from "@testing-library/react";
import { Actions } from "../Actions";

test.each([
  [1, true, false, true],
  [2, true, false, true],
  [null, true, false, true],
  [1, false, false, false],
  [1, true, true, false],
])("toolbar delete respects read-only state (owner=%j, editable=%j, viewAll=%j)", (owner, editable, viewAll, allowed) => {
  const entity = {
    id: "editor-id",
    pk: "41",
    type: "annotation",
    user: owner ? { id: owner } : null,
    editable,
  };
  const store = {
    user: { id: 1 },
    annotationStore: { selected: entity, viewingAll: viewAll },
    hasInterface: (name: string) => name === "annotations:delete",
  };

  render(<Actions store={store} />);

  expect(screen.queryByRole("button", { name: "Delete", exact: true }) !== null).toBe(allowed);
});
