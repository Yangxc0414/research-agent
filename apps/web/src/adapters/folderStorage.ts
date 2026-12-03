import type { PersistedWorkspace } from "../domain/types";
import { isSnapshot, normalizeWorkspaceSnapshot } from "./staticAdapter";

const DB_NAME = "researchAgent.fs";
const DB_STORE = "handles";
const HANDLE_KEY = "workspace-directory";
const WORKSPACE_FILE = "workspace.json";
const META_FILE = "storage.json";

export interface FolderStorageStatus {
  supported: boolean;
  active: boolean;
  folderName: string;
  lastSavedAt: string | null;
  needsPermission: boolean;
  restoreRequired: boolean;
  error: string;
}

type Listener = (status: FolderStorageStatus) => void;

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, 1);
    request.onupgradeneeded = () => {
      if (!request.result.objectStoreNames.contains(DB_STORE)) {
        request.result.createObjectStore(DB_STORE);
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function idbGet(): Promise<FileSystemDirectoryHandle | null> {
  const db = await openDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(DB_STORE, "readonly");
    const request = tx.objectStore(DB_STORE).get(HANDLE_KEY);
    request.onsuccess = () => {
      db.close();
      resolve((request.result as FileSystemDirectoryHandle | undefined) ?? null);
    };
    request.onerror = () => {
      db.close();
      reject(request.error);
    };
  });
}

async function idbSet(handle: FileSystemDirectoryHandle): Promise<void> {
  const db = await openDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(DB_STORE, "readwrite");
    tx.objectStore(DB_STORE).put(handle, HANDLE_KEY);
    tx.oncomplete = () => {
      db.close();
      resolve();
    };
    tx.onerror = () => {
      db.close();
      reject(tx.error);
    };
  });
}

async function idbDelete(): Promise<void> {
  const db = await openDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(DB_STORE, "readwrite");
    tx.objectStore(DB_STORE).delete(HANDLE_KEY);
    tx.oncomplete = () => {
      db.close();
      resolve();
    };
    tx.onerror = () => {
      db.close();
      reject(tx.error);
    };
  });
}

async function permissionState(
  handle: FileSystemDirectoryHandle,
  request: boolean
): Promise<boolean> {
  const options = { mode: "readwrite" as const };
  if (handle.queryPermission) {
    const state = await handle.queryPermission(options);
    if (state === "granted") return true;
    if (!request) return false;
  }
  if (!request) return true;
  if (handle.requestPermission) {
    return (await handle.requestPermission(options)) === "granted";
  }
  return true;
}

async function writeJson(
  handle: FileSystemDirectoryHandle,
  name: string,
  value: unknown
): Promise<void> {
  const file = await handle.getFileHandle(name, { create: true });
  const writable = await file.createWritable();
  try {
    await writable.write(JSON.stringify(value, null, 2));
    await writable.close();
  } catch (error) {
    await writable.abort().catch(() => undefined);
    throw error;
  }
}

async function writeSnapshot(
  handle: FileSystemDirectoryHandle,
  snapshot: PersistedWorkspace
): Promise<string> {
  await writeJson(handle, WORKSPACE_FILE, snapshot);
  const savedAt = new Date().toISOString();
  await writeJson(handle, META_FILE, {
    app: "Research Agent",
    schema_version: snapshot.version,
    file: WORKSPACE_FILE,
    saved_at: savedAt,
    note: "Local workspace snapshot; no API keys are written here."
  });
  return savedAt;
}

async function readSnapshot(
  handle: FileSystemDirectoryHandle
): Promise<unknown> {
  try {
    const fileHandle = await handle.getFileHandle(WORKSPACE_FILE);
    const text = await (await fileHandle.getFile()).text();
    const snapshot: unknown = JSON.parse(text);
    if (snapshot === null) throw new SyntaxError("workspace.json is null");
    return snapshot;
  } catch (error) {
    if (error instanceof DOMException && error.name === "NotFoundError") return null;
    throw error;
  }
}

async function hasSnapshot(handle: FileSystemDirectoryHandle): Promise<boolean> {
  try {
    await handle.getFileHandle(WORKSPACE_FILE);
    return true;
  } catch (error) {
    if (error instanceof DOMException && error.name === "NotFoundError") return false;
    throw error;
  }
}

class FolderStorageController {
  status: FolderStorageStatus = {
    supported: typeof window !== "undefined" && typeof window.showDirectoryPicker === "function",
    active: false,
    folderName: "",
    lastSavedAt: null,
    needsPermission: false,
    restoreRequired: false,
    error: ""
  };

  private handle: FileSystemDirectoryHandle | null = null;
  private lastSnapshot: PersistedWorkspace | null = null;
  private timer: number | null = null;
  private pendingWrite: Promise<string | null> = Promise.resolve(null);
  private listeners = new Set<Listener>();
  private initPromise: Promise<void> | null = null;
  private connection = 0;

  subscribe(listener: Listener): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  private emit(patch: Partial<FolderStorageStatus> = {}): void {
    this.status = { ...this.status, ...patch };
    for (const listener of this.listeners) listener(this.status);
  }

  prime(snapshot: PersistedWorkspace): void {
    this.lastSnapshot = snapshot;
  }

  private clearTimer(): void {
    if (this.timer === null) return;
    window.clearTimeout(this.timer);
    this.timer = null;
  }

  async init(): Promise<void> {
    if (this.initPromise) return this.initPromise;
    this.initPromise = this._init();
    return this.initPromise;
  }

  private async _init(): Promise<void> {
    if (!this.status.supported) {
      this.emit({ supported: false });
      return;
    }
    const connection = this.connection;
    try {
      const handle = await idbGet();
      if (!handle || connection !== this.connection) return;
      const permitted = await permissionState(handle, false);
      if (connection !== this.connection) return;
      this.handle = handle;
      this.emit({ folderName: handle.name, needsPermission: !permitted, restoreRequired: true });
      if (!permitted) return;
      try {
        const snapshot = await readSnapshot(handle);
        if (connection !== this.connection) return;
        let matches = false;
        if (this.lastSnapshot && isSnapshot(snapshot)) {
          const current = this.lastSnapshot;
          const saved = normalizeWorkspaceSnapshot(snapshot);
          matches = (Object.keys(current) as Array<keyof PersistedWorkspace>)
            .every((key) => JSON.stringify(current[key]) === JSON.stringify(saved[key]));
        }
        this.emit({ active: matches, restoreRequired: !matches, error: "" });
      } catch {
        if (connection === this.connection) this.emit({ error: "无法读取所选文件夹中的 workspace.json" });
      }
    } catch {
      if (connection === this.connection) this.emit({ error: "无法恢复文件夹权限，请重新选择目录" });
    }
  }

  async choose(): Promise<"existing" | "saved"> {
    const picker = window.showDirectoryPicker;
    if (!picker) throw new Error("当前浏览器不支持文件夹存储");
    const handle = await picker({
      id: "research-agent-storage",
      mode: "readwrite",
      startIn: "documents"
    });
    if (!(await permissionState(handle, true))) throw new Error("未获得文件夹读写权限");
    this.connection += 1;
    this.clearTimer();
    await this.pendingWrite;
    const existing = await hasSnapshot(handle);
    await idbSet(handle);
    this.handle = handle;
    this.emit({ active: !existing, folderName: handle.name, lastSavedAt: null, needsPermission: false, restoreRequired: existing, error: "" });
    if (existing) return "existing";
    if (!(await this.saveNow())) throw new Error(this.status.error || "本地备份尚未写入");
    return "saved";
  }

  async restore(): Promise<unknown> {
    const handle = this.handle ?? (await idbGet());
    if (!handle) throw new Error("尚未选择文件夹");
    if (!(await permissionState(handle, true))) throw new Error("未获得文件夹读写权限");
    this.clearTimer();
    this.handle = handle;
    this.emit({ active: false, folderName: handle.name, needsPermission: false, restoreRequired: true, error: "" });
    await this.pendingWrite;
    return readSnapshot(handle);
  }

  resumeAfterRestore(): void {
    if (this.handle) this.emit({ active: true, restoreRequired: false, needsPermission: false, error: "" });
  }

  async saveNow(): Promise<string | null> {
    const handle = this.handle;
    const connection = this.connection;
    const write = this.pendingWrite.then(async () => {
      if (!handle || handle !== this.handle || connection !== this.connection || !this.status.active || !this.lastSnapshot) return null;
      try {
        const permitted = await permissionState(handle, false);
        if (handle !== this.handle || connection !== this.connection || !this.status.active) return null;
        if (!permitted) {
          this.emit({ active: false, needsPermission: true, restoreRequired: true, error: "文件夹权限已失效，请重新连接" });
          return null;
        }
        const savedAt = await writeSnapshot(handle, this.lastSnapshot);
        if (handle === this.handle && connection === this.connection) this.emit({ lastSavedAt: savedAt, error: "" });
        return savedAt;
      } catch {
        if (handle === this.handle && connection === this.connection) this.emit({ error: "写入本地文件夹失败，请检查权限与可用空间" });
        return null;
      }
    });
    this.pendingWrite = write;
    return write;
  }

  async disconnect(): Promise<void> {
    this.connection += 1;
    this.clearTimer();
    this.handle = null;
    this.emit({
      active: false,
      folderName: "",
      lastSavedAt: null,
      needsPermission: false,
      restoreRequired: false,
      error: ""
    });
    await this.pendingWrite;
    try {
      await idbDelete();
    } catch {
      this.emit({ error: "自动备份已暂停。浏览器未能清除目录权限，下次打开时可重新检查。" });
    }
  }

  queue(snapshot: PersistedWorkspace): void {
    this.lastSnapshot = snapshot;
    if (!this.status.active || !this.handle) return;
    this.clearTimer();
    this.timer = window.setTimeout(() => {
      this.timer = null;
      void this.saveNow();
    }, 700);
  }
}

export const folderStorage = new FolderStorageController();
export const folderStorageFileName = WORKSPACE_FILE;
