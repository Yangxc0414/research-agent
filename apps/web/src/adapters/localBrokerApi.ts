export interface BrokerStatus {
  schema_version: string;
  root_name: string;
  allow_process: boolean;
  allow_executables: string[];
  remote_allowed: boolean;
  limits: { list: number; read_bytes: number; write_bytes: number; output_bytes: number; plan_ttl_sec: number };
  boundary: string;
}

export interface BrokerFileEntry {
  name: string;
  path: string;
  kind: "file" | "directory";
  bytes: number;
}

export interface BrokerPlan {
  plan_id: string;
  plan_sha256: string;
  kind: "file" | "command";
  payload: Record<string, unknown>;
  expires_in_sec: number;
  boundary: string;
}

export interface BrokerReceipt {
  status: string;
  path?: string;
  bytes?: number;
  sha256?: string;
  returncode?: number;
  argv?: string[];
  cwd?: string;
  duration_sec?: number;
  stdout?: { text: string; truncated: boolean; bytes: number };
  stderr?: { text: string; truncated: boolean; bytes: number };
  plan_id: string;
  plan_sha256: string;
  human_reason: string;
  boundary?: string;
}

const URL_KEY = "researchAgent.localBrokerUrl";
const TOKEN_KEY = "researchAgent.localBrokerToken";

export function loadBrokerConnection(): { url: string; token: string } {
  let url = "http://127.0.0.1:8793";
  let token = "";
  try {
    url = localStorage.getItem(URL_KEY) || url;
    token = sessionStorage.getItem(TOKEN_KEY) || "";
  } catch {
    /* storage can be unavailable */
  }
  return { url, token };
}

export function saveBrokerConnection(url: string, token: string): void {
  localStorage.setItem(URL_KEY, url);
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
}

async function request<T>(base: string, token: string, path: string, init?: RequestInit): Promise<T> {
  const url = base.replace(/\/$/, "") + path;
  const response = await fetch(url, {
    ...init,
    headers: { Accept: "application/json", ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(init?.headers || {}) }
  });
  if (!response.ok) {
    const detail = await response.text().catch(() => "");
    throw new Error(detail || `${response.status} ${response.statusText}`);
  }
  return await response.json() as T;
}

export const localBrokerApi = {
  status: (base: string, token: string) => request<BrokerStatus>(base, token, "/api/status"),
  list: (base: string, token: string, path: string) => request<{ path: string; entries: BrokerFileEntry[]; truncated: boolean }>(
    base, token, `/api/fs/list?path=${encodeURIComponent(path)}`),
  read: (base: string, token: string, path: string) => request<{ path: string; bytes: number; truncated: boolean; content: string }>(
    base, token, `/api/fs/read?path=${encodeURIComponent(path)}`),
  filePlan: (base: string, token: string, payload: { op: "write" | "mkdir" | "delete"; path: string; content?: string }) =>
    request<BrokerPlan>(base, token, "/api/fs/plan", { method: "POST", body: JSON.stringify(payload) }),
  commandPlan: (base: string, token: string, payload: { argv: string[]; cwd: string; timeout_sec: number }) =>
    request<BrokerPlan>(base, token, "/api/command/plan", { method: "POST", body: JSON.stringify(payload) }),
  execute: (base: string, token: string, plan: BrokerPlan, reason: string) =>
    request<BrokerReceipt>(base, token, "/api/execute", { method: "POST", body: JSON.stringify({
      plan_id: plan.plan_id, plan_sha256: plan.plan_sha256, reason
    }) }),
  audit: (base: string, token: string) => request<{ records: Array<Record<string, unknown>> }>(base, token, "/api/audit?limit=20")
};
