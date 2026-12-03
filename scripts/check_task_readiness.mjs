#!/usr/bin/env node
/**
 * Task readiness check for the static workbench demo.
 *
 * Answers one question repeatably: can every session in the sidebar actually be
 * walked through in front of an audience? It clicks each task and asserts the
 * things a viewer would notice:
 *
 *   - the session has a real transcript (messages + at least one card);
 *   - nothing 404s and no JS error fires;
 *   - the thread and 运行 panel report the same stage counts;
 *   - a task with a run record does not show "not run / not sealed" in EVIDENCE;
 *   - the method or stage panel distinguishes recorded stages from missing
 *     plans, and each jump reaches a message in the current conversation;
 *   - teaching playback can seek, step, switch stories and exit.
 *
 * Usage (after `npm run build:site`):
 *   node scripts/check_task_readiness.mjs
 *
 * Exits 1 on any failure so it can gate a release step. Read-only: it serves
 * site/ from a temporary localhost port and never writes.
 */
import { chromium } from "../apps/web/node_modules/playwright/index.mjs";
import http from "http";
import fs from "fs";
import path from "path";

const ROOT = path.resolve("site");
const MIME = {
  ".html": "text/html",
  ".js": "text/javascript",
  ".css": "text/css",
  ".json": "application/json",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".woff2": "font/woff2"
};

function serve() {
  return http.createServer((req, res) => {
    let rel = decodeURIComponent(req.url.split("?")[0]);
    let file = path.join(ROOT, rel);
    if (fs.existsSync(file) && fs.statSync(file).isDirectory()) file = path.join(file, "index.html");
    if (!fs.existsSync(file)) {
      res.writeHead(404);
      res.end();
      return;
    }
    res.writeHead(200, {
      "Content-Type": MIME[path.extname(file)] || "application/octet-stream",
      "Cache-Control": "no-store"
    });
    fs.createReadStream(file).pipe(res);
  });
}

const failures = [];
const rows = [];

function fail(task, message) {
  failures.push(`${task}: ${message}`);
}

async function openPanel(page, label) {
  await page.getByRole("tab", { name: label, exact: true }).click();
}

async function textOf(page, selector) {
  return (await page.locator(selector).allTextContents()).join(" ").replace(/\s+/g, " ").trim();
}

async function stageIsInView(page) {
  const focused = page.locator('#thread [data-stage="S4"]:focus.is-stage-focused');
  if (!await focused.count()) return false;
  return focused.evaluate((target) => {
    const thread = target.closest("#thread").getBoundingClientRect();
    const message = target.getBoundingClientRect();
    return message.top >= thread.top - 2 && Math.min(message.bottom, message.top + 24) <= thread.bottom;
  });
}

async function checkPlayback(page) {
  await page.getByRole("button", { name: "打开教学回放", exact: true }).click();
  const player = page.getByRole("region", { name: "演示播放器" });
  if (await page.locator(".composer textarea").count()) fail("演示播放器", "a new research prompt was shown during playback");
  const rail = player.getByRole("list", { name: "阶段进度" });
  const stage = (id) => rail.getByRole("button", { name: id, exact: true });
  await stage("S1").click();
  await player.getByRole("button", { name: "播放", exact: true }).click();
  await player.getByRole("button", { name: "暂停", exact: true }).click();
  await openPanel(page, "演示流程");
  const jump = page.getByRole("button", { name: /跳到会话中 S4 / }).first();
  if (await page.locator('#thread [data-stage="S4"]').count()) fail("教学播放器", "S4 was visible before seeking");
  await jump.press("Enter");
  if (!await stageIsInView(page)) {
    fail("教学播放器", "jump did not show the focused S4 message inside the visible thread");
  }
  if (await stage("S4").getAttribute("aria-current") !== "step") fail("教学播放器", "stage rail did not follow the jump");
  const stageDetails = jump.locator("..").locator(".flow-stage-head");
  const initiallyExpanded = await stageDetails.getAttribute("aria-expanded");
  await stageDetails.click();
  if (await stageDetails.getAttribute("aria-expanded") === initiallyExpanded) fail("教学播放器", "details did not toggle independently");
  await player.getByRole("button", { name: "下一阶段", exact: true }).click();
  if (await stage("S5a").getAttribute("aria-current") !== "step") fail("教学播放器", "next did not reveal one stage");
  await player.getByRole("button", { name: "上一阶段", exact: true }).click();
  if (await stage("S4").getAttribute("aria-current") !== "step") fail("教学播放器", "previous did not return to S4");
  await stage("S5b").click();
  if (!await player.getByRole("button", { name: "模拟人签（演示）", exact: true }).count()) {
    fail("教学播放器", "the teaching gate did not expose its simulation action");
  }
  for (const name of ["真实闭环", "ESE 闭环"]) {
    const story = player.getByRole("button", { name, exact: true });
    await story.click();
    if (await story.getAttribute("aria-pressed") !== "true") fail(name, "story selection is not indicated");
    await stage("S5b").click();
    if (await player.getByRole("button", { name: "模拟人签（演示）", exact: true }).count()) {
      fail(name, "recorded result exposed a simulation action");
    }
  }
  await player.getByRole("button", { name: "退出", exact: true }).click();
  if (await player.count()) fail("演示播放器", "exit did not dismiss the playback controls");
  if (!await page.locator(".composer textarea").count()) fail("演示播放器", "exit did not restore the conversation composer");
  await page.getByRole("button", { name: "打开教学回放", exact: true }).click();
  await stage("META").click();
  await player.getByRole("button", { name: "下一阶段", exact: true }).click();
  await player.getByRole("button", { name: "重播", exact: true }).click();
  if (await page.locator('#thread [data-stage="META"]').count()) fail("演示播放器", "replay did not rewind");
  await player.getByRole("button", { name: "退出", exact: true }).click();
}

async function checkPhonePlayback(browser, url) {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  page.setDefaultTimeout(5000);
  try {
    await page.goto(url, { waitUntil: "networkidle" });
    await page.getByRole("button", { name: "打开教学回放", exact: true }).click();
    const context = page.getByRole("complementary", { name: "运行上下文" });
    await context.getByRole("button", { name: "关闭运行上下文", exact: true }).click();
    await page.getByRole("list", { name: "阶段进度" }).getByRole("button", { name: "S1", exact: true }).click();
    await page.getByRole("banner").getByRole("button", { name: "打开运行上下文", exact: true }).click();
    await context.getByRole("tab", { name: "演示流程", exact: true }).click();
    await context.getByRole("button", { name: /跳到会话中 S4 / }).first().click();
    if (await page.locator(".context-panel.is-open").count() || !await stageIsInView(page)) {
      fail("手机回放", "jump did not dismiss the context drawer and show the S4 message");
    }
    const thread = await page.locator("#thread").boundingBox();
    if (!thread || thread.height < 270 || thread.y + thread.height > 844) {
      fail("手机回放", "replay chrome left too little visible space for the conversation");
    }
  } finally {
    await page.close();
  }
}

const server = serve();
server.listen(0, "127.0.0.1", async () => {
  const port = server.address().port;
  let launch = { headless: true };
  for (const channel of ["chrome", "msedge"]) {
    try {
      const probe = await chromium.launch({ ...launch, channel });
      await probe.close();
      launch.channel = channel;
      break;
    } catch {
      /* try the next installed browser */
    }
  }

  const browser = await chromium.launch(launch);
  const page = await browser.newPage({ viewport: { width: 1680, height: 1050 } });
  page.setDefaultTimeout(5000);
  const problems = [];
  page.on("pageerror", (e) => problems.push(`JS ${e.message.slice(0, 100)}`));
  page.on("response", (r) => {
    if (r.status() >= 400) problems.push(`HTTP ${r.status()} ${r.url().split("/").slice(-1)[0]}`);
  });
  page.on("request", (request) => {
    if (new URL(request.url()).pathname.startsWith("/api/")) problems.push("static page requested " + request.url());
  });

  const url = `http://127.0.0.1:${port}/app/`;
  await page.goto(url, { waitUntil: "networkidle" });
  await page.waitForTimeout(500);

  const tasks = page.locator(".task-row");
  const count = await tasks.count();
  if (!count) fail("workspace", "no task rows found - is site/app built?");

  for (let i = 0; i < count; i++) {
    await tasks.nth(i).click();
    await page.waitForTimeout(320);
    const title = (await tasks.nth(i).locator(".task-row-title").innerText().catch(() => "?")).trim();
    const status = (await tasks.nth(i).locator(".task-row-time").innerText().catch(() => "")).trim();
    const messages = await page.locator(".message").count();
    const cards = await page.locator(".artifact").count();
    const chars = (await page.locator(".thread-inner").innerText().catch(() => "")).replace(/\s+/g, " ").length;
    const threadDone = (await textOf(page, ".task-head .chip")).match(/(\d+\/\d+) stages/)?.[1];

    if (messages < 3) fail(title, `only ${messages} messages`);
    if (cards < 1) fail(title, "no artifact card");
    if (chars < 400) fail(title, `transcript too thin (${chars} chars)`);

    await openPanel(page, "运行");
    const runDone = (await textOf(page, ".run-state-row")).match(/(\d+\/\d+) stages/)?.[1];
    if (!threadDone || !runDone || threadDone !== runDone) {
      fail(title, `stage counts disagree or are missing: thread ${threadDone} vs 运行 ${runDone}`);
    }

    await openPanel(page, "证据");
    const chain = await textOf(page, ".chain");
    const threadText = await page.locator(".thread-inner").innerText().catch(() => "");
    const hasRunRecord = /运行记录\s*1 capsule/.test(chain);
    // Require evidence of an actual artifact, not advice to create one: a task
    // with no run legitimately says "先跑出 RunCapsule / EA", which is a next
    // step, not a claim that the capsule exists.
    const citesArtifact =
      /EA-[0-9a-f]{6,}/.test(threadText) || /RunCapsule[^\n]{0,12}(✓|completed|完成)/.test(threadText);
    if (citesArtifact && !hasRunRecord) {
      fail(title, "transcript cites a capsule/EA but EVIDENCE says not run");
    }
    if (/证据制品\s*not sealed/.test(chain) && /EA-[0-9a-f]{6,}/.test(threadText)) {
      fail(title, "transcript cites an EA id but EVIDENCE says not sealed");
    }

    await openPanel(page, "任务简报");
    const briefNext = await textOf(page, ".brief-next");
    const briefKpi = (await page.locator(".brief-kpis b").allTextContents()).map((value) => value.trim());
    if (!briefNext || !chain) fail(title, "missing task brief or evidence chain");
    // A task that already produced a capsule must not be told to start retrieval.
    if (hasRunRecord && /先跑文献调研|先跑一轮检索/.test(briefNext)) {
      fail(title, `BRIEF NEXT asks for retrieval although the run exists: ${briefNext.slice(0, 40)}`);
    }
    if (/写作/.test(title) && /文献调研/.test(briefNext)) {
      fail(title, "BRIEF NEXT sends a writing task back to retrieval");
    }
    // A delegated signature must never read as plain "signed" in the KPI cell.
    if (/委托签|\[delegated:autopilot\]/.test(threadText) && briefKpi.includes("signed")) {
      fail(title, "BRIEF KPI reports a delegated signature as signed");
    }

    await openPanel(page, "演示流程");
    const banner = await textOf(page, ".flow-banner-title");
    const threadStageTags = await page.locator("#thread [data-stage]").count();
    const jumps = page.locator(".flow-stage-jump");
    if (threadStageTags > 0) {
      if (!/SESSION PATH|METHOD PLAN/.test(banner) || !await jumps.count()) {
        fail(title, "recorded stages do not have a method or conversation view with jump targets");
      }
    } else if (!/先确定研究方法|METHOD PLAN/.test(banner) || await jumps.count()) {
      fail(title, "an untagged conversation exposes a recorded-stage jump");
    }

    let checkedJumps = 0;
    for (const jump of await jumps.all()) {
      await jump.press("Enter");
      const focused = page.locator("#thread [data-stage]:focus.is-stage-focused");
      if (!await focused.count()) fail(title, `unreachable stage link ${await jump.getAttribute("aria-label")}`);
      else checkedJumps++;
    }
    rows.push({ title, status, messages, cards, chars, stages: runDone, checkedJumps });
  }

  await checkPlayback(page);
  await checkPhonePlayback(browser, url);

  if (problems.length) fail("page", [...new Set(problems)].join(" | "));

  console.log("task readiness report");
  console.log("-".repeat(78));
  for (const r of rows) {
    console.log(
      `${r.title.padEnd(24, " ")} [${r.status}]  msgs=${String(r.messages).padStart(2)}  cards=${String(r.cards).padStart(2)}  chars=${String(r.chars).padStart(5)}  stages=${r.stages}  jumps=${r.checkedJumps}`
    );
  }
  console.log("-".repeat(78));
  if (failures.length) {
    console.log(`FAILED (${failures.length})`);
    for (const f of failures) console.log("  - " + f);
  } else {
    console.log("OK - every session is demonstrable and internally consistent");
  }

  await browser.close();
  server.close();
  process.exit(failures.length ? 1 : 0);
});
