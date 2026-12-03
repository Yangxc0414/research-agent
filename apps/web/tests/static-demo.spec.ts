import { expect, test } from "@playwright/test";

async function selectedTaskState(page: import("@playwright/test").Page) {
  return page.evaluate(() => {
    const snapshot = JSON.parse(localStorage.getItem("researchAgent.web.v1") || "{}");
    const task = snapshot.tasks?.find((item: { id: string }) => item.id === snapshot.selectedTaskId);
    return task ? { evidence: task.evidence, gates: task.gates, status: task.status, auto: task.auto } : null;
  });
}

test("static default opens the six-stage read-only preview", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "六阶段科研智能体主线" })).toBeVisible();
  await expect(page.getByRole("list", { name: "六阶段流程预览" }).locator("li")).toHaveCount(6);
  await expect(page.getByRole("link", { name: "旧版九阶段演示" })).toHaveAttribute("href", /view=advanced/);
  await expect(page.getByRole("button", { name: "评估选题" })).toHaveCount(0);
});

test("real replay cannot be changed by demo claim or gate actions", async ({ page }) => {
  await page.goto("/?view=advanced");
  await page.getByRole("button", { name: /^ESE：缺陷修复更常触碰测试？/ }).click();
  await expect.poll(async () => (await selectedTaskState(page)) !== null).toBe(true);
  const before = await selectedTaskState(page);
  await page.getByRole("button", { name: /签署 claim · 人工门|查看 claim 签署来源/ }).first().click();
  const claimDialog = page.getByRole("dialog", { name: "claim 签署：网页不代签" });
  await expect(claimDialog).toBeVisible();
  await expect(claimDialog.getByRole("button", { name: /在网页上签署/ })).toHaveCount(0);
  await expect(claimDialog.getByLabel("选择 claim.json")).toHaveCount(0);
  await expect(claimDialog).toContainText("回放只读");
  await claimDialog.getByRole("button", { name: "关闭", exact: true }).click();
  await page.getByRole("button", { name: "G5 闭合签署 · 人工门", exact: true }).first().click();
  const gateDialog = page.getByRole("dialog", { name: /闭合签署/ });
  await expect(gateDialog).toBeVisible();
  await expect(gateDialog.getByRole("button", { name: /应用决策（演示预览）/ })).toHaveCount(0);
  await gateDialog.getByRole("button", { name: "关闭", exact: true }).click();
  expect(await selectedTaskState(page)).toEqual(before);
});

test("teaching replay keeps its explicitly labelled demo preview", async ({ page }) => {
  await page.goto("/?view=advanced&demo=1");
  await page.getByRole("button", { name: /签署 claim · 人工门|查看 claim 签署来源/ }).first().click();
  const dialog = page.getByRole("dialog", { name: "claim 签署：网页不代签" });
  await expect(dialog.getByRole("button", { name: /在网页上签署（演示预览）/ })).toBeVisible();
  await expect.poll(async () => (await selectedTaskState(page)) !== null).toBe(true);
  const after = await selectedTaskState(page);
  expect(after?.auto.paused).toBe(false);
  expect(after?.gates.find((gate: { id: string }) => gate.id === "G5")?.status).toBe("blocked");
});

test("a new static task can run its teaching pipeline", async ({ page }) => {
  await page.goto("/?view=advanced");
  await page.getByRole("button", { name: /^新建任务/ }).click();
  await expect(page.getByRole("textbox", { name: "新会话输入" })).toBeVisible();
  await page.getByRole("button", { name: /^新建任务/ }).click();
  const dialog = page.getByRole("dialog", { name: "新建任务", exact: true });
  await dialog.getByLabel("任务名称").fill("静态新建任务检查");
  await dialog.getByLabel("研究目标").fill("检查静态教学推演是否能从新任务开始。");
  await dialog.getByRole("button", { name: "创建任务", exact: true }).click();
  await page.getByRole("button", { name: "开始检索", exact: true }).first().click();
  await expect(page.getByRole("log", { name: "Agent 会话" })).toContainText(/span|来源/, { timeout: 15_000 });
  await page.getByRole("button", { name: "推演一次 pipeline（演示）", exact: true }).click();
  const permission = page.getByRole("alertdialog", { name: "启动受治理全自动" });
  if (await permission.isVisible()) await permission.getByRole("button", { name: "允许本次", exact: true }).click();
  await expect(page.getByRole("log", { name: "Agent 会话" })).toContainText(/G1|RUN-\d+/, { timeout: 15_000 });
});

test("the static frontier sample deep link explains its boundary", async ({ page }) => {
  await page.goto("/?view=advanced&frontier=sample");
  const panel = page.getByRole("region", { name: "静态前沿示例" });
  await expect(panel).toContainText("静态演示不调用选题评估服务");
  await expect(panel.getByRole("link", { name: "查看 AutoResearch 示例" })).toHaveAttribute("href", /demo\/autoresearch/);
});

test("method page reports clipboard refusal instead of fake success", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
      writeText: () => Promise.reject(new DOMException("denied", "NotAllowedError"))
    } });
  });
  await page.route("**/data/orchestration-review.json", (route) => route.abort());
  await page.goto("http://127.0.0.1:4174/method/");
  const copyCli = page.locator("#copy-cli");
  await expect(copyCli).toBeVisible();
  await copyCli.click();
  await expect(copyCli).toHaveText("复制失败");
  await expect(copyCli).not.toHaveText(/已复制/);
  const copyReview = page.locator("#review-copy");
  await copyReview.click();
  await expect(copyReview).toHaveText("无可复制报告");
});

test("an unverified imported claim does not pass the browser gate", async ({ page }) => {
  await page.goto("/?view=advanced&demo=1");
  await page.getByRole("button", { name: /签署 claim · 人工门|查看 claim 签署来源/ }).first().click();
  const demoDialog = page.getByRole("dialog", { name: "claim 签署：网页不代签" });
  await demoDialog.getByRole("button", { name: /在网页上签署（演示预览）/ }).click();
  await page.getByRole("button", { name: /签署 claim · 人工门|查看 claim 签署来源/ }).first().click();
  const dialog = page.getByRole("dialog", { name: "claim 签署：网页不代签" });
  const artifact = {
    claim_id: "CLM-import-unverified",
    statement: "演示断言（无真实数值来源）：用于预览签署后的界面布局。",
    scope: "S5/demo",
    evidence_refs: ["EA-demo"],
    status: "supported",
    human_reason: "checked the local EA manually",
    warnings: []
  };
  await dialog.getByLabel("选择 claim.json").setInputFiles({
    name: "claim.json",
    mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify(artifact))
  });
  await expect(page.locator(".gate-card").filter({ hasText: "未验签" }).first()).toBeVisible();
  await expect(page.locator(".gate-card").filter({ hasText: "未验签" }).first()).not.toHaveClass(/is-pass/);
  await page.getByRole("button", { name: "G5 闭合签署 · 人工门", exact: true }).first().click();
  const readiness = page.getByRole("dialog", { name: /闭合签署/ }).locator(".gate-ready-row").filter({ hasText: "claim" }).first();
  await expect(readiness).toContainText("未验签");
  await expect(readiness).not.toHaveClass(/is-ok/);
});
