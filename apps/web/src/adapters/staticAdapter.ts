import { builtinSkills, MODE_META, STORAGE_KEY, STORAGE_VERSION } from "../domain/catalog";
import { normalizeFrontierReferences } from "../domain/frontierReferences";
import { emptyEvaluation } from "../domain/seed";
import type { PersistedWorkspace, Skill } from "../domain/types";
import { isoDateOffset } from "../domain/utils";
import type { WorkspaceAdapter } from "./types";

export function normalizeSkill(skill: Skill & { enabled?: boolean }): Skill {
  const requested =
    skill.activation ??
    (skill.enabled === false ? "off" : skill.source === "builtin" ? "auto" : "manual");
  return {
    ...skill,
    activation: requested === "auto" && skill.source !== "builtin" ? "manual" : requested
  };
}

export function isSnapshot(value: unknown): value is PersistedWorkspace {
  if (!value || typeof value !== "object") return false;
  const candidate = value as Partial<PersistedWorkspace>;
  return (
    candidate.version === STORAGE_VERSION &&
    typeof candidate.selectedTaskId === "string" &&
    typeof candidate.activeWorkspaceId === "string" &&
    Array.isArray(candidate.workspaces) &&
    candidate.workspaces.length > 0 &&
    candidate.workspaces.every((workspace) => workspace
      && typeof workspace.id === "string" && typeof workspace.name === "string") &&
    Array.isArray(candidate.tasks) &&
    candidate.tasks.length > 0 &&
    candidate.tasks.every((task) => task
      && typeof task.id === "string"
      && typeof task.name === "string"
      && typeof task.goal === "string"
      && typeof task.workspaceId === "string"
      && typeof task.updatedAt === "string"
      && Object.prototype.hasOwnProperty.call(MODE_META, task.mode)
      && [task.auto, task.model, task.harness, task.budget, task.coverage, task.evolution].every(
        (entry) => entry && typeof entry === "object" && !Array.isArray(entry)
      )
      && [task.completedStages, task.guidance, task.plugins, task.toolCalls, task.gates, task.evidence, task.autoStages, task.evolution.history].every(Array.isArray)
      && Array.isArray(task.messages)
      && task.messages.every((entry) => entry && typeof entry.id === "string" && typeof entry.text === "string")) &&
    Array.isArray(candidate.plugins) &&
    candidate.plugins.every((plugin) => plugin && typeof plugin.id === "string" && Array.isArray(plugin.toolsets)) &&
    (!Array.isArray(candidate.skills) || candidate.skills.every((skill) => skill && typeof skill.id === "string")) &&
    (!Array.isArray(candidate.memory) || candidate.memory.every((entry) => entry && typeof entry.id === "string"))
  );
}

export function normalizeWorkspaceSnapshot(snapshot: PersistedWorkspace): PersistedWorkspace {
  const archivedTaskIds = Array.isArray(snapshot.archivedTaskIds)
    ? snapshot.archivedTaskIds.filter((id) => snapshot.tasks.some((task) => task.id === id))
    : [];
  const selected = snapshot.tasks.find((task) => task.id === snapshot.selectedTaskId && !archivedTaskIds.includes(task.id))
    ?? snapshot.tasks.find((task) => !archivedTaskIds.includes(task.id))
    ?? snapshot.tasks[0];
  return {
    ...snapshot,
    selectedTaskId: selected.id,
    activeWorkspaceId: snapshot.workspaces.some((workspace) => workspace.id === snapshot.activeWorkspaceId)
      ? snapshot.activeWorkspaceId : selected.workspaceId,
    tasks: snapshot.tasks.map((task) => {
      const usage = task.usage ?? {};
      const usageDays = task.usageDays ?? (Object.keys(usage).length ? { [isoDateOffset(0)]: usage } : {});
      return {
        ...task,
        access: task.access ?? "ask",
        evaluation: task.evaluation ?? emptyEvaluation(),
        usage,
        usageDays,
        frontierReferences: normalizeFrontierReferences(task.frontierReferences),
        auto: { ...task.auto, running: false, paused: false }
      };
    }),
    skills: Array.isArray(snapshot.skills) && snapshot.skills.length
      ? snapshot.skills.map((skill) => normalizeSkill(skill as Skill & { enabled?: boolean }))
      : builtinSkills(),
    memory: Array.isArray(snapshot.memory) ? snapshot.memory : [],
    archivedTaskIds
  };
}

const BACKUP_SUFFIX = ".backup-v";

/**
 * A schema-version mismatch used to silently discard the whole workspace (load →
 * null → seed data). Now the old payload is parked under a versioned backup key
 * first, so a migration bug can never lose user work beyond recovery.
 */
function parkIncompatibleSnapshot(parsed: unknown, version: unknown): void {
  if (!parsed || typeof parsed !== "object") return;
  try {
    const key = `${STORAGE_KEY}${BACKUP_SUFFIX}${String(version ?? "unknown")}`;
    const existing = localStorage.getItem(key);
    if (!existing) localStorage.setItem(key, JSON.stringify(parsed));
  } catch {
    /* quota / private mode: nothing more we can do here */
  }
}

export const staticAdapter: WorkspaceAdapter = {
  kind: "static",
  label: "STATIC · localStorage",
  load() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return null;
      const parsed: unknown = JSON.parse(raw);
      if (!isSnapshot(parsed)) {
        const version = (parsed as { version?: unknown } | null)?.version;
        if (version !== STORAGE_VERSION && version !== undefined) {
          parkIncompatibleSnapshot(parsed, version);
        }
        return null;
      }
      return normalizeWorkspaceSnapshot(parsed);
    } catch {
      return null;
    }
  },
  save(snapshot) {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(snapshot));
      return true;
    } catch {
      return false;
    }
  },
  clear() {
    try {
      localStorage.removeItem(STORAGE_KEY);
    } catch {
      /* ignore */
    }
  }
};
