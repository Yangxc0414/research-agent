import test from "node:test";
import assert from "node:assert/strict";
import { jobCoordinates } from "../src/domain/evidenceGraph.ts";

test("Windows runtime job paths resolve to parent directory and job id", () => {
  assert.deepEqual(
    jobCoordinates("D:\\workspace\\runtime_data\\jobs\\JOB-20261128-01\\"),
    { projectDir: "D:/workspace/runtime_data/jobs", runId: "JOB-20261128-01" }
  );
});

test("POSIX runtime job paths resolve to parent directory and job id", () => {
  assert.deepEqual(
    jobCoordinates("/home/user/project/runs/RUN-01/"),
    { projectDir: "/home/user/project/runs", runId: "RUN-01" }
  );
});

test("a bare directory name is rejected instead of guessing the project root", () => {
  assert.equal(jobCoordinates("JOB-01"), null);
});
