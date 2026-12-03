export interface EvidenceGraphCoordinates {
  projectDir: string;
  runId: string;
}

/** Runtime jobs are direct run directories; standard projects use <project>/runs/<run-id>. */
export function jobCoordinates(jobDir: string): EvidenceGraphCoordinates | null {
  const normalized = jobDir.replace(/\\/g, "/").replace(/\/+$/, "");
  const index = normalized.lastIndexOf("/");
  if (index < 0 || !normalized.slice(index + 1)) return null;
  return {
    projectDir: normalized.slice(0, index) || ".",
    runId: normalized.slice(index + 1)
  };
}
