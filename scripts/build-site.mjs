import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { execSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const site = path.join(root, "site");
const demoSource = path.join(root, "demo", "index.html");
const demoDir = path.join(site, "demo");
const docsDir = path.join(site, "docs");

function ensureDir(dir) {
  fs.mkdirSync(dir, { recursive: true });
}

function copyTree(source, target) {
  ensureDir(target);
  for (const entry of fs.readdirSync(source, { withFileTypes: true })) {
    const from = path.join(source, entry.name);
    const to = path.join(target, entry.name);
    if (entry.isDirectory()) copyTree(from, to);
    else fs.copyFileSync(from, to);
  }
}

function copyDemo() {
  if (!fs.existsSync(demoSource)) {
    throw new Error("demo/index.html not found");
  }
  // Copy the whole replay tree: index.html plus generated variants (e.g. frontier/).
  // Copying only index.html left new replay pages out of the site and out of the release.
  fs.rmSync(demoDir, { recursive: true, force: true });
  ensureDir(demoDir);
  copyTree(path.join(root, "demo"), demoDir);
  const hash = crypto.createHash("sha256").update(fs.readFileSync(demoSource)).digest("hex").slice(0, 16);
  return hash;
}

function rewriteDocLinks(markdown, sourceRelative, publishedDocs) {
  const sourcePath = path.join(root, sourceRelative);
  const mapRef = (ref) => {
    if (/^(?:https?:|mailto:|#|\/)/i.test(ref)) return ref;
    const hashIndex = ref.indexOf("#");
    const hash = hashIndex >= 0 ? ref.slice(hashIndex) : "";
    const clean = ref.split(/[?#]/, 1)[0];
    let absolute = path.resolve(path.dirname(sourcePath), clean);
    const rootCandidate = path.join(root, clean);
    if (!fs.existsSync(absolute) && fs.existsSync(rootCandidate)) absolute = rootCandidate;
    if (clean.startsWith("oss/")) return "oss-skills.md" + hash;
    if (!fs.existsSync(absolute) && clean.startsWith("../")) {
      const designCandidate = path.join(root, "design", path.basename(clean));
      if (fs.existsSync(designCandidate)) absolute = designCandidate;
    }
    const relative = path.relative(root, absolute).split(path.sep).join("/");
    if (publishedDocs[relative]) return publishedDocs[relative] + hash;
    if (fs.existsSync(absolute)) {
      const encoded = relative.split("/").map(encodeURIComponent).join("/");
      return "https://github.com/Yangxc0414/research-agent/blob/main/" + encoded + hash;
    }
    return ref;
  };
  return markdown
    .replace(/(!?\[[^\]]*\]\()([^)]+)(\))/g, (whole, before, ref, after) => before + mapRef(ref) + after)
    .replace(/^(\s*\[[^\]]+\]:\s*)([^\s]+)(\s*)$/gm, (whole, before, ref, after) => before + mapRef(ref) + after);
}

function copyDocs() {
  ensureDir(docsDir);
  // Design docs moved into design/ (2026-11-11). The old root paths silently copied
  // nothing, so the committed site/docs copies went stale. Keep one list, one location.
  const docs = [
    ["README.md", "README.md"],
    ["design/16-科研Skill生态调研与动态流程编排.md", "16-科研Skill生态调研.md"],
    ["design/17-基于Skill契约的上层微服务架构.md", "17-上层微服务架构.md"],
    ["design/18-GitHub Pages部署与多智能体Skill设计.md", "18-GitHub Pages部署与多智能体Skill设计.md"],
    ["design/71-四图对照与解耦设计-判定总线与反馈环一等化.md", "71-四图对照与解耦设计.md"],
    ["prototypes/ese/README.md", "ese-figure.md"],
    ["oss/README.md", "oss-skills.md"]
  ];
  const copied = [];
  const publishedDocs = Object.fromEntries(docs.map(([source, target]) => [source, target]));
  for (const [source, target] of docs) {
    const sourcePath = path.join(root, source);
    if (!fs.existsSync(sourcePath)) {
      // a missing doc is a build error, not a warning: silently skipping is how the
      // committed copies drifted from the design archive in the first place
      throw new Error("missing doc declared for site: " + source);
    }
    const markdown = fs.readFileSync(sourcePath, "utf8");
    fs.writeFileSync(path.join(docsDir, target), rewriteDocLinks(markdown, source, publishedDocs));
    copied.push(target);
  }
  const readmePath = path.join(root, "README.md");
  const siteReadme = rewriteDocLinks(fs.readFileSync(readmePath, "utf8"), "README.md", publishedDocs)
    .replace(/\]\(oss-skills\.md/g, "](./docs/oss-skills.md");
  fs.writeFileSync(path.join(site, "README.md"), siteReadme.replace(/\r\n/g, "\n"));
  return copied;
}

function copyInnovationData() {
  const sourceDir = path.join(root, "research_agent", "web", "data");
  const targetDir = path.join(site, "innovation", "data");
  ensureDir(targetDir);
  const copied = [];
  if (fs.existsSync(sourceDir)) {
    const names = [
      "demo.json",
      "figure.svg",
      "figure.scene.json",
      "figure.manifest.json",
      "paper.json",
      "grant.json"
    ];
    for (const name of names) {
      const source = path.join(sourceDir, name);
      if (!fs.existsSync(source)) continue;
      fs.copyFileSync(source, path.join(targetDir, name));
      copied.push(name);
    }
  } else {
    console.warn("skip innovation runtime data: research_agent/web/data not found");
  }
  // Single source of truth: the innovation demo and the app workbench both read the
  // workspace registry exported from modules/*/SPEC.md, so their module versions and
  // statuses can never drift apart.
  const registryPath = path.join(root, "apps", "web", "public", "agent-registry.json");
  if (fs.existsSync(registryPath)) {
    const registry = JSON.parse(fs.readFileSync(registryPath, "utf8"));
    fs.writeFileSync(path.join(targetDir, "specs.json"), JSON.stringify(registry.agents || [], null, 2) + "\n");
    copied.push("specs.json");
  }
  return copied;
}

function applyLandingStats(stats) {
  const landingPath = path.join(site, "index.html");
  let landing = fs.readFileSync(landingPath, "utf8");
  if (stats && Number.isFinite(stats.tests_run)) {
    landing = landing.replace(/data-site-stat="tests">\d+/g, `data-site-stat="tests">${stats.tests_run}`);
    fs.writeFileSync(landingPath, landing);
  }
}

function copyStats() {
  // The showcase must not hard-code a test count that rots. Pull the recorded verdict (which
  // carries the code fingerprint it covers) so the page can show a number with a provenance, or
  // honestly show "—" when no verdict exists.
  const source = path.join(root, "runtime_data", "test-verdict.json");
  const targetDir = path.join(site, "innovation", "data");
  if (!fs.existsSync(source)) return null;
  try {
    const verdict = JSON.parse(fs.readFileSync(source, "utf8"));
    ensureDir(targetDir);
    const stats = {
      tests_run: verdict.tests_run ?? null,
      ok: verdict.ok ?? false,
      source_fingerprint: verdict.source_fingerprint ?? "",
      finished_at: verdict.finished_at ?? "",
    };
    fs.writeFileSync(path.join(targetDir, "stats.json"), JSON.stringify(stats, null, 2) + "\n");
    return stats;
  } catch {
    return null;
  }
}

function copyHarness2Story() {
  // The RSI page must show a real run, never a hard-coded number. The story is produced by
  // `rsi harness2 run` next to the artifact; if it is absent (fresh clone, CI) the committed
  // copy stays in place rather than being replaced by an empty file.
  const source = path.join(root, "runtime_data", "harness2", "story.json");
  const target = path.join(site, "data", "harness2.json");
  if (!fs.existsSync(source)) {
    return fs.existsSync(target) ? "kept committed copy" : "missing";
  }
  ensureDir(path.dirname(target));
  const raw = fs.readFileSync(source, "utf8");
  try {
    const story = JSON.parse(raw);
    if (!story || story.schema !== "harness2-story-0.1") {
      throw new Error("unexpected schema: " + (story && story.schema));
    }
  } catch (error) {
    throw new Error("invalid harness2 story: " + source + " — " + error.message);
  }
  fs.writeFileSync(target, raw);
  return "copied";
}

function copyEvolutionStory() {
  // Two-track lineage: adopted agent harness generations + platform code generations.
  // Same rule as the Harness² story: a missing local file keeps the committed copy.
  const source = path.join(root, "runtime_data", "evolution", "story.json");
  const target = path.join(site, "data", "evolution.json");
  if (!fs.existsSync(source)) {
    return fs.existsSync(target) ? "kept committed copy" : "missing";
  }
  const raw = fs.readFileSync(source, "utf8");
  try {
    const story = JSON.parse(raw);
    if (!story || story.schema !== "evolution-story-0.1") {
      throw new Error("unexpected schema: " + (story && story.schema));
    }
  } catch (error) {
    throw new Error("invalid evolution story: " + source + " — " + error.message);
  }
  ensureDir(path.dirname(target));
  fs.writeFileSync(target, raw);
  return "copied";
}

function validateJsonDir(dir) {
  if (!fs.existsSync(dir)) return [];
  const files = fs.readdirSync(dir).filter((name) => name.endsWith(".json"));
  for (const file of files) {
    const full = path.join(dir, file);
    try {
      JSON.parse(fs.readFileSync(full, "utf8"));
    } catch (error) {
      throw new Error("invalid JSON: " + full + " — " + error.message);
    }
  }
  return files;
}

function copyMethodPlans() {
  // Derived from modules/method-registry via Python (topological order + sourced
  // rationale). A failed regeneration aborts the build rather than serving stale data.
  const target = path.join(site, "data", "method-plans.json");
  const script = path.join(root, "scripts", "export_method_plans.py");
  for (const py of ["python", "python3"]) {
    try {
      execSync(`"${py}" "${script}"`, { cwd: root, stdio: "pipe" });
      return "regenerated";
    } catch (error) { /* try next interpreter */ }
  }
  throw new Error("failed to regenerate method plans; refusing to publish stale data");
}

function copyOrchestrationReview() {
  const target = path.join(site, "data", "orchestration-review.json");
  const script = path.join(root, "scripts", "export_orchestration_review.py");
  for (const py of ["python", "python3"]) {
    try {
      execSync(`"${py}" "${script}"`, { cwd: root, stdio: "pipe" });
      return "regenerated";
    } catch (error) { /* try next interpreter */ }
  }
  throw new Error("failed to regenerate orchestration review; refusing to publish stale data");
}

function copyDemoDiagrams() {
  const script = path.join(root, "scripts", "build_demo_diagrams.py");
  for (const py of ["python", "python3"]) {
    try {
      execSync(`"${py}" "${script}"`, { cwd: root, stdio: "pipe" });
      return "regenerated";
    } catch (error) { /* try next interpreter */ }
  }
  const dir = path.join(site, "assets", "diagrams");
  const names = ["01-process-loop.svg", "02-memory-admission.svg", "03-delegation-loop.svg", "04-execution-routing.svg"];
  throw new Error("failed to regenerate demo diagrams; refusing to publish stale figures");
}

const demoHash = copyDemo();
const demoDiagrams = copyDemoDiagrams();
const docs = copyDocs();
const innovationData = copyInnovationData();
const stats = copyStats();
applyLandingStats(stats);
const harness2Story = copyHarness2Story();
const evolutionStory = copyEvolutionStory();
const methodPlans = copyMethodPlans();
const orchestrationReview = copyOrchestrationReview();
const jsonFiles = validateJsonDir(path.join(site, "data"));

const buildInfo = {
  built_at: new Date().toISOString(),
  demo_sha256_16: demoHash,
  demo_diagrams: demoDiagrams,
  docs,
  data_files: jsonFiles,
  innovation_data: innovationData,
  harness2_story: harness2Story,
  evolution_story: evolutionStory,
  method_plans: methodPlans,
  orchestration_review: orchestrationReview,
  stats
};
fs.writeFileSync(path.join(site, "data", "build.json"), JSON.stringify(buildInfo, null, 2) + "\n");

console.log("site build ok");
console.log("  demo:", "site/demo/index.html", "sha256:" + demoHash);
console.log("  docs:", docs.length ? docs.join(", ") : "(none)");
console.log("  data:", jsonFiles.length ? jsonFiles.join(", ") : "(none)");
console.log("  innovation data:", innovationData.length ? innovationData.join(", ") : "(none)");
console.log("  harness2 story:", harness2Story);
console.log("  evolution story:", evolutionStory);
console.log("  preview: npx serve site");
