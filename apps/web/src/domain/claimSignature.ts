import type { EvidenceItem } from "./types";

/**
 * Q0 / S5b is a human gate: the browser never creates a signature. But the workbench
 * still has to *display* a signed state in two legitimate cases — a claim.json produced
 * by `python -m research_agent run claim` and imported by the user, and a static-demo
 * preview that only walks the UI through later stages. Keeping the wording in one place
 * is what stops a demo preview from being read as a real human signature.
 */

export type ClaimSignatureState =
  | "missing"
  | "unsigned"
  | "signed-cli"
  | "signed-import"
  | "signed-demo"
  | "signed-delegated";

export interface ClaimSignatureLabel {
  state: ClaimSignatureState;
  badge: string;
  short: string;
  detail: string;
  /** One word for compact KPI cells. Keeps BRIEF from printing a raw
   *  `status` ("signed") that hides the difference between a human signature
   *  and an autopilot delegation. */
  kpi: "none" | "unsigned" | "signed" | "delegated" | "demo";
  demo: boolean;
}

export function claimSignatureLabel(claim?: EvidenceItem): ClaimSignatureLabel {
  if (!claim) {
    return {
      state: "missing",
      kpi: "none",
      badge: "n/a",
      short: "NOT CREATED",
      detail: "还没有 claim draft；先跑出 RunCapsule / EA。",
      demo: false
    };
  }
  if (claim.status !== "signed") {
    return {
      state: "unsigned",
      kpi: "unsigned",
      badge: "待人工签署",
      short: "待人工签署",
      detail: "EA 已封存，但 claim 必须由作者/PI 在终端签核；系统不会自动签署。",
      demo: false
    };
  }
  if (claim.origin === "demo") {
    return {
      state: "signed-demo",
      kpi: "demo",
      badge: "DEMO · 无真实签名",
      short: "演示态预览（未签署）",
      detail:
        "演示态预览：仅用于展示签署后的界面流程。浏览器没有产生签名，未写入证据层；closure 与导出签名仍需 CLI 人签。",
      demo: true
    };
  }
  if (claim.origin === "cli-import") {
    if (!claim.signatureVerified) {
      return {
        state: "signed-import",
        kpi: "unsigned",
        badge: "已导入 · 未验签",
        short: "已导入签署产物（未验签）",
        detail:
          "文件字段完整，但浏览器没有签名链或发布者身份，不能把导入 JSON 本身当作已验证人签；closure 与导出签名仍需 CLI 完成。",
        demo: false
      };
    }
    return {
      state: "signed-import",
      kpi: "signed",
      badge: "signed · CLI 产物",
      short: "已导入 CLI 签署产物",
      detail: "签名来自用户在终端执行 run claim 后导入的 claim.json；工作台只读取，不代签、不回写。",
      demo: false
    };
  }
  if (claim.origin === "delegated") {
    // Autopilot can sign under a written policy. That produces a signature record but
    // is not a human signature, so it must never read as "已人工签署".
    return {
      state: "signed-delegated",
      kpi: "delegated",
      badge: "委托签 · 非人签",
      short: "委托签署（非人签）",
      detail:
        "签名由 autopilot 按事先写好的策略代签（submission=false）。它留了策略哈希与委托标记，但**不是作者人签**；人工门在治理语义上仍未通过。",
      demo: false
    };
  }
  return {
    state: "signed-cli",
      kpi: "signed",
    badge: "signed",
    short: "已人工签署（证据来自 CLI）",
    detail: "签名来自本地 CLI 的证据文件；工作台只读取该状态，不会代为签署。",
    demo: false
  };
}

export function claimSignatureIsVerified(claim?: EvidenceItem): boolean {
  return claimSignatureLabel(claim).kpi === "signed";
}

/** Result of validating a local `claim/claim.json` produced by `research_agent run claim`. */
export interface SignedClaimRecord {
  claimId: string;
  statement: string;
  scope: string;
  humanReason: string;
  evidenceRefs: string[];
  status: string;
  warnings: string[];
  signatureKind: "human" | "delegated";
}

export type ParseClaimResult =
  | { ok: true; record: SignedClaimRecord; scopeMismatch?: string }
  | { ok: false; error: string };

/**
 * Read-only validation of the CLI artifact. We deliberately do not require a
 * `signature` field: `run claim` writes claim_id / human_reason, and the separate
 * `closure sign` command owns the export signature. Requiring one here would reject
 * every genuine artifact.
 */
export function parseSignedClaim(
  input: unknown,
  expectedScope?: string,
  expectedEvidenceRefs: string[] = []
): ParseClaimResult {
  if (!input || typeof input !== "object" || Array.isArray(input)) {
    return { ok: false, error: "不是 JSON 对象；请选择 run claim 产出的 claim.json" };
  }
  const data = input as Record<string, unknown>;
  const str = (key: string): string =>
    typeof data[key] === "string" ? (data[key] as string).trim() : "";

  const claimId = str("claim_id");
  const statement = str("statement");
  const scope = str("scope");
  const humanReason = str("human_reason");
  const status = str("status");

  for (const [key, value] of [
    ["claim_id", claimId],
    ["statement", statement],
    ["scope", scope],
    ["human_reason", humanReason]
  ] as const) {
    if (!value) return { ok: false, error: `缺少人签字段 ${key}；这不是 run claim 的完整产物` };
  }
  if (status !== "supported") {
    return { ok: false, error: `claim.json 的 status=${status || "missing"} 不是 supported；请先在终端完成签署` };
  }
  const evidenceRefs = Array.isArray(data.evidence_refs)
    ? data.evidence_refs.filter((item): item is string => typeof item === "string").map((item) => item.trim()).filter(Boolean)
    : [];
  if (!evidenceRefs.length) {
    return { ok: false, error: "claim.json 没有 evidence_refs；不能绑定到当前 EA" };
  }
  if (expectedEvidenceRefs.length && !evidenceRefs.every((ref) => expectedEvidenceRefs.includes(ref))) {
    return { ok: false, error: "claim.json 的 evidence_refs 与当前任务的 EA 不一致；拒绝跨 run 导入" };
  }
  const warnings = Array.isArray(data.warnings)
    ? data.warnings.filter((item): item is string => typeof item === "string")
    : [];

  const record: SignedClaimRecord = {
    claimId,
    statement,
    scope,
    humanReason,
    evidenceRefs,
    status,
    warnings,
    signatureKind: humanReason.includes("[delegated:autopilot]") ? "delegated" : "human"
  };
  if (expectedScope && expectedScope !== scope) {
    return { ok: false, error: `导入文件 scope=${scope}，当前 claim scope=${expectedScope}；拒绝跨 scope 导入` };
  }
  return { ok: true, record };
}
