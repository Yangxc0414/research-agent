import { expect, test } from "@playwright/test";

test("host model handoff rejects empty answers and submits a validated response", async ({ page }) => {
  const responses: Array<Record<string, unknown>> = [];
  const turn = {
    turn_id: "TURN-test", status: "pending", module: "idea", purpose: "生成候选", profile_id: "host",
    messages_sha256: "a".repeat(64), created_at: "2026-11-28T00:00:00+00:00",
    expires_at: new Date(Date.now() + 600_000).toISOString(), reject_count: 0, binding: {},
    expects: { json: true, object: true, array_field: "", min_items: 0, require_keys: [] },
    request: { system: "system", turns: [{ role: "user", content: "question" }] }
  };
  await page.route("**/api/host-model/turns?*", (route) => route.fulfill({ json: {
    schema_version: "host-model-queue-0.1", counts: { pending: 1 }, returned: 1, turns: [turn],
    how_to_respond: "submit", boundary: "capability output only"
  } }));
  await page.route("**/api/host-model/panel", (route) => route.fulfill({ json: {
    schema_version: "critic-panel-0.1", roles: [], distinct_supplies: 0, usable_profiles: [], supplies: [],
    proposer_profile: "", proposer_excluded: false, panel_possible: false, suggested: {}, missing_supplies: 0,
    note: "", boundary: "read only"
  } }));
  await page.route("**/api/host-model/respond", (route) => {
    responses.push(route.request().postDataJSON());
    return route.fulfill({ json: { accepted: true, receipt: {
      turn_id: "TURN-test", module: "idea", purpose: "生成候选", messages_sha256: "a".repeat(64),
      text_sha256: "b".repeat(64), host_label: "Qoder Desktop", submitted_at: "2026-11-28T00:00:00+00:00"
    } } });
  });
  await page.goto("/?view=advanced");
  await page.getByRole("button", { name: /^ESE：缺陷修复更常触碰测试？/ }).click();
  await page.getByRole("tab", { name: "演化", exact: true }).click();
  const answer = page.getByPlaceholder("用你自己的模型产出这一步的结果；提交后仍要过引用白名单与数值上限审计。");
  await expect(answer).toBeVisible();
  await page.getByRole("button", { name: "提交宿主回答" }).click();
  await expect(page.getByText("回答为空：空的交接不会推进流程。", { exact: true })).toBeVisible();
  expect(responses).toEqual([]);
  await answer.fill('{"candidates":[]}');
  await page.getByRole("button", { name: "提交宿主回答" }).click();
  await expect(page.getByText(/已绑定 bbbbbbbbbbbb/)).toBeVisible();
  expect(responses).toEqual([{ turn_id: "TURN-test", text: '{"candidates":[]}', host_label: "Qoder Desktop" }]);
});
