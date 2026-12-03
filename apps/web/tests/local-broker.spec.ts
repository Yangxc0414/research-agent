import { expect, test } from "@playwright/test";

test("local broker panel confirms file and command plans before execution", async ({ page }) => {
  const executions: Array<Record<string, unknown>> = [];
  await page.route("**/api/status", (route) => route.fulfill({ json: {
    schema_version: "local-broker-0.1", root_name: "research-project", allow_process: true,
    allow_executables: ["python"], remote_allowed: false,
    limits: { list: 500, read_bytes: 524288, write_bytes: 1048576, output_bytes: 262144, plan_ttl_sec: 600 },
    boundary: "approved root only"
  } }));
  await page.route("**/api/fs/list?*", (route) => route.fulfill({ json: { path: "", truncated: false, entries: [
    { name: "notes", path: "notes", kind: "directory", bytes: 0 },
    { name: "idea.md", path: "idea.md", kind: "file", bytes: 12 }
  ] } }));
  await page.route("**/api/fs/read?*", (route) => route.fulfill({ json: {
    path: "idea.md", bytes: 12, truncated: false, content: "# Old idea\n"
  } }));
  await page.route("**/api/fs/plan", (route) => route.fulfill({ json: {
    plan_id: "PLAN-file", plan_sha256: "a".repeat(64), kind: "file", payload: route.request().postDataJSON(),
    expires_in_sec: 600, boundary: "plan only"
  } }));
  await page.route("**/api/command/plan", (route) => route.fulfill({ json: {
    plan_id: "PLAN-command", plan_sha256: "b".repeat(64), kind: "command", payload: route.request().postDataJSON(),
    expires_in_sec: 600, boundary: "plan only"
  } }));
  await page.route("**/api/execute", (route) => {
    executions.push(route.request().postDataJSON());
    return route.fulfill({ json: {
      status: "completed", plan_id: "PLAN-file", plan_sha256: "a".repeat(64), human_reason: "checked",
      stdout: { text: "ok", truncated: false, bytes: 2 }, stderr: { text: "", truncated: false, bytes: 0 }
    } });
  });
  await page.route("**/api/audit?*", (route) => route.fulfill({ json: { records: [] } }));
  await page.goto("/?view=advanced");
  await page.getByRole("button", { name: /^ESE：缺陷修复更常触碰测试？/ }).click();
  await page.getByRole("tab", { name: "本地", exact: true }).click();
  await page.getByRole("button", { name: "连接", exact: true }).click();
  await expect(page.getByText("已连接本地目录「research-project」", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: /idea\.md/ }).click();
  await expect(page.getByLabel("文件内容")).toHaveValue("# Old idea\n");
  await page.getByLabel("文件内容").fill("# New idea\n");
  await page.getByRole("button", { name: "生成写入计划" }).click();
  await expect(page.getByRole("region", { name: "待确认操作计划" })).toContainText("a".repeat(64));
  expect(executions).toEqual([]);
  await page.getByLabel("人工确认理由").fill("checked the local edit");
  await page.getByRole("button", { name: "确认并执行" }).click();
  await expect(page.getByRole("region", { name: "操作回执" })).toContainText("completed");
  expect(executions[0]).toMatchObject({ plan_id: "PLAN-file", plan_sha256: "a".repeat(64), reason: "checked the local edit" });
  await page.getByLabel("argv 命令").fill('["python", "--version"]');
  await page.getByRole("button", { name: "生成命令计划" }).click();
  await page.getByLabel("人工确认理由").fill("checked the command");
  await page.getByRole("button", { name: "确认并执行" }).click();
  expect(executions[1]).toMatchObject({ plan_id: "PLAN-command", plan_sha256: "b".repeat(64), reason: "checked the command" });
});
