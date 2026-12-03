import assert from "node:assert/strict";
import test from "node:test";

import { usePreviewStore } from "../src/state/previewStore.ts";

function artifact(name: string): File {
  return new File(["{}"], name, { type: "application/json" });
}

test("removing a task releases its preview files and closes an empty preview", () => {
  const state = usePreviewStore.getState();
  state.clear();
  state.close();
  state.addFile(artifact("claim.json"), "run/claim.json", { taskId: "task-a" });
  assert.equal(usePreviewStore.getState().files[0].taskId, "task-a");
  state.removeTask("task-a");
  assert.deepEqual(usePreviewStore.getState().files, []);
  assert.equal(usePreviewStore.getState().open, false);
});

test("removing a task preserves other owners and selects a remaining preview", () => {
  const state = usePreviewStore.getState();
  state.clear();
  state.addFile(artifact("a.json"), "a.json", { taskId: "task-a" });
  state.addFile(artifact("b.json"), "b.json", { taskId: "task-b" });
  const first = usePreviewStore.getState().files.find((item) => item.taskId === "task-a");
  assert.ok(first);
  state.setActive(first.id);
  state.removeTask("task-a");
  const remaining = usePreviewStore.getState();
  assert.equal(remaining.files.length, 1);
  assert.equal(remaining.files[0].taskId, "task-b");
  assert.equal(remaining.activeId, remaining.files[0].id);
});
