import fs from "node:fs";
import path from "node:path";

const root = path.resolve(process.cwd(), "site");
const failures = [];

function check(condition, message) {
  if (!condition) failures.push(message);
}

function read(relative) {
  return fs.readFileSync(path.join(root, relative), "utf8");
}

for (const file of [
  "index.html",
  "app/index.html",
  "404.html",
  "manifest.webmanifest",
  ".nojekyll"
]) {
  check(fs.existsSync(path.join(root, file)), `missing ${file}`);
}

const appHtml = read("app/index.html");
const assetRefs = [
  ...appHtml.matchAll(/(?:src|href)="\.\/(assets\/[^"]+)"/g)
].map((match) => match[1]);
check(assetRefs.length >= 2, "app/index.html has fewer than 2 local asset refs");
for (const ref of assetRefs) {
  check(fs.existsSync(path.join(root, "app", ref)), `missing app asset ${ref}`);
}

const appAssets = path.join(root, "app", "assets");
const jsFiles = fs.existsSync(appAssets)
  ? fs.readdirSync(appAssets).filter((file) => file.endsWith(".js"))
  : [];
check(jsFiles.length > 0, "app/assets has no JavaScript bundle");
const appJs = jsFiles
  .map((file) => fs.readFileSync(path.join(appAssets, file), "utf8"))
  .join("\n");
check(
  appJs.includes("runtime disabled in static build"),
  "app bundle is not built in static mode (missing static runtime guard)"
);

const landing = read("index.html");
check(landing.includes("./app/"), "landing page does not link to ./app/");
check(fs.existsSync(path.join(root, "app", "favicon.svg")), "missing app/favicon.svg");

// Every hand-written demo page must carry the shared legibility layer: without it
// the pages revert to unexplained ids, hashes and English abbreviations.
const legibilityPages = [
  ["index.html", "home"],
  ["innovation/index.html", "innovation"],
  ["rsi/index.html", "rsi"],
  ["qoder/index.html", "qoder"],
  ["models/index.html", "models"],
  ["live/index.html", "live"],
  ["agent/index.html", "agent"],
  ["docs/index.html", "docs"],
  ["method/index.html", "method"],
  ["demo/index.html", "demo"],
  ["demo/frontier/index.html", "demo"],
  ["demo/run/index.html", "demo"],
  ["demo/run-frontier/index.html", "demo"],
  ["demo/ese-ms-03/index.html", "demo"]
];
check(fs.existsSync(path.join(root, "assets/demo-shell.css")), "missing shared demo shell CSS");
check(read("assets/subpage.css").includes('@import url("./demo-shell.css")'), "subpage styles do not import the shared shell");
check(read("assets/demo-legibility.js").includes("mountSharedNavigation"), "shared navigation is not mounted from one source");
check(read("assets/demo-legibility.js").includes('["method/", "方法编排"]'), "shared navigation omits method orchestration");
check(fs.existsSync(path.join(root, "assets/demo-legibility.css")), "missing shared legibility CSS");
check(fs.existsSync(path.join(root, "assets/demo-legibility.js")), "missing shared legibility JS");
for (const [file, page] of legibilityPages) {
  const html = read(file);
  check(html.includes("demo-legibility.css"), `${file} missing shared legibility CSS`);
  check(html.includes("demo-legibility.js"), `${file} missing shared legibility JS`);
  check(html.includes(`data-dl-page="${page}"`), `${file} missing data-dl-page=${page}`);
}
const demoSource = path.join(root, "..", "demo", "index.html");
check(
  fs.existsSync(demoSource) && fs.readFileSync(demoSource, "utf8").includes("demo-legibility.js"),
  "demo/index.html source missing shared legibility JS (build-site would overwrite the copy)"
);
const frontierSource = path.join(root, "..", "demo", "frontier", "index.html");
const chainSource = path.join(root, "..", "demo", "run", "index.html");
const frontierChainSource = path.join(root, "..", "demo", "run-frontier", "index.html");
check(
  fs.existsSync(frontierSource) && fs.readFileSync(frontierSource, "utf8").includes("demo-legibility.js"),
  "demo/frontier/index.html source missing shared legibility JS"
);
check(
  fs.existsSync(chainSource) && fs.readFileSync(chainSource, "utf8").includes("demo-legibility.js"),
  "demo/run/index.html source missing shared legibility JS"
);
check(
  fs.existsSync(frontierChainSource) && fs.readFileSync(frontierChainSource, "utf8").includes("demo-legibility.js"),
  "demo/run-frontier/index.html source missing shared legibility JS"
);

const diagramNames = [
  "01-process-loop.svg", "02-memory-admission.svg",
  "03-delegation-loop.svg", "04-execution-routing.svg"
];
for (const name of diagramNames) {
  const file = path.join(root, "assets", "diagrams", name);
  check(fs.existsSync(file), `missing current-state diagram ${name}`);
  if (fs.existsSync(file)) {
    const svg = fs.readFileSync(file, "utf8");
    check(svg.includes('class="edge"'), `${name} missing forward edge grammar`);
    check(/width="\d+" height="\d+" viewBox=/.test(svg), `${name} missing intrinsic dimensions`);
    check(svg.includes(".blue{"), `${name} node fill selectors do not match emitted classes`);
    check(svg.includes('class="feedback"'), `${name} missing implemented feedback grammar`);
    check(svg.includes('class="road"'), `${name} missing roadmap grammar`);
    if (name === "01-process-loop.svg" || name === "04-execution-routing.svg") {
      check(svg.includes('class="gate"') || svg.includes(' gate"'), `${name} missing human-gate grammar`);
    }
  }
}
const flowGallery = landing.split('<div class="flow-gallery panel">')[1]?.split('<div class="gate-map">')[0] || "";
check(!flowGallery.includes("<svg"), "landing still contains stale inline flow SVGs");
check((flowGallery.match(/<img src="\.\/assets\/diagrams\//g) || []).length === 4,
  "landing must reference exactly four generated current-state diagrams");
check(flowGallery.includes("orchestration_review"), "landing diagram copy omits orchestration self-review");
const methodCss = read("method/styles.css");
const methodEdge = methodCss.match(/\.edge\{([^}]+)\}/)?.[1] || "";
check(methodEdge && !methodEdge.includes("stroke-dasharray"),
  "method dependency edges must be solid; dashed is reserved for feedback");
check(read("method/index.html").includes("实线 · 证据依赖边（前向，不是反馈）"),
  "method page missing local dependency-line legend");

function contentFiles(dir) {
  if (!fs.existsSync(dir)) return [];
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) return contentFiles(full);
    return /\.(?:html|md)$/.test(entry.name) ? [full] : [];
  });
}
for (const file of contentFiles(root)) {
  const content = fs.readFileSync(file, "utf8");
  if (file.endsWith(".html")) {
    const ids = [...content.matchAll(/\sid="([^"]+)"/g)].map((match) => match[1]);
    const duplicateIds = ids.filter((id, index) => ids.indexOf(id) !== index);
    if (duplicateIds.length) failures.push(`${path.relative(root, file)} has duplicate id ${[...new Set(duplicateIds)].join(", ")}`);
  }
  const refs = file.endsWith(".html")
    ? [...content.matchAll(/(?:href|src)="([^"]+)"/g)].map((match) => match[1])
    : [...content.matchAll(/\]\(([^)]+)\)/g)].map((match) => match[1]);
  for (const ref of refs) {
    if (/^(?:https?:|mailto:|tel:|data:|javascript:|#|\/)/i.test(ref)) continue;
    const clean = ref.split(/[?#]/, 1)[0];
    if (!clean) continue;
    let target = path.resolve(path.dirname(file), clean);
    if (fs.existsSync(target) && fs.statSync(target).isDirectory()) target = path.join(target, "index.html");
    if (!fs.existsSync(target)) {
      failures.push(`${path.relative(root, file)} has missing local target ${ref}`);
      continue;
    }
    const hashIndex = ref.indexOf("#");
    if (hashIndex >= 0 && target.endsWith(".html")) {
      const id = ref.slice(hashIndex + 1);
      const targetHtml = fs.readFileSync(target, "utf8");
      if (id && !targetHtml.includes(`id="${id}"`)) {
        failures.push(`${path.relative(root, file)} links missing anchor #${id} in ${ref}`);
      }
    }
  }
}

if (failures.length) {
  console.error("site check failed:");
  for (const failure of failures) console.error(" - " + failure);
  process.exit(1);
}

console.log(
  `site check ok: ${assetRefs.length} app assets, ${jsFiles.length} JS bundle(s), static mode confirmed, ${legibilityPages.length} demo pages legible`
);
