import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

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
check(landing.includes('id="six-stage-flow"'), "missing six-stage contract preview");
check(landing.includes('href="#six-stage-flow"'), "missing six-stage navigation");
const flowStages = [...landing.matchAll(/data-stage="(M[1-6])"/g)].map(match => match[1]);
check(flowStages.join(",") === "M1,M2,M3,M4,M5,M6", "six-stage contract order or uniqueness changed");
const stageControls = [...landing.matchAll(/data-stage-select="(M[1-6])"/g)].map(match => match[1]);
check(stageControls.join(",") === flowStages.join(","), "stage navigation does not match cards");
for (const asset of ["research-demo.css", "research-demo.js"]) {
  check(landing.includes("./assets/" + asset), "landing missing " + asset);
  check(fs.existsSync(path.join(root, "assets", asset)), "missing " + asset);
}
for (const id of flowStages) {
  check(landing.includes('id="ra-stage-' + id + '"') && landing.includes('aria-controls="ra-stage-' + id + '"'), "stage target mismatch: " + id);
}

// Exercise the real static explorer with a small DOM-shaped fixture, without a browser or network.
function element(dataset = {}) {
  return {
    dataset, listeners: {}, attrs: {}, hidden: false, open: false, disabled: false,
    addEventListener(name, callback) { this.listeners[name] = callback; },
    setAttribute(name, value) { this.attrs[name] = value; },
    focus() { this.focused = true; },
    querySelector() { return {}; },
    click() { if (!this.disabled) this.listeners.click?.(); }
  };
}
if (fs.existsSync(path.join(root, "assets/research-demo.js"))) {
  const cards = flowStages.map(stage => element({ stage }));
  const buttons = flowStages.map(stageSelect => element({ stageSelect }));
  const prev = element(), next = element(), counter = element(), nav = element();
  const controls = { "[data-stage-prev]": prev, "[data-stage-next]": next,
    "[data-stage-counter]": counter, ".ra-stage-nav": nav };
  let enhanced = false;
  const shell = {
    querySelectorAll(selector) { return selector.startsWith(".six-stage-card") ? cards : buttons; },
    querySelector(selector) { return controls[selector]; },
    classList: { add(name) { enhanced = name === "is-enhanced"; } }
  };
  try {
    vm.runInNewContext(read("assets/research-demo.js"), { document: { querySelector: () => shell } });
    function expectStage(index) {
      check(cards.every((card, i) => card.hidden === (i !== index) && card.open === (i === index)), "stage visibility mismatch at " + index);
      check(buttons.every((button, i) => button.attrs["aria-pressed"] === String(i === index)), "stage selection mismatch at " + index);
      check(prev.disabled === (index === 0) && next.disabled === (index === cards.length - 1), "stage bounds mismatch");
      check(counter.textContent === "阶段 " + (index + 1) + " / " + cards.length, "stage counter mismatch");
    }
    check(enhanced, "stage explorer did not initialize");
    expectStage(0);
    next.click(); expectStage(1);
    buttons[5].click(); expectStage(5);
    prev.click(); expectStage(4);
    nav.listeners.keydown({ target: buttons[4], key: "Home", preventDefault() {} }); expectStage(0);
    nav.listeners.keydown({ target: buttons[0], key: "End", preventDefault() {} }); expectStage(5);
  } catch (error) { failures.push("stage explorer error: " + error.message); }
}

for (const contract of ["Research Judgment", "Main RQ Draft", "Scope Contract", "Contrast Contract", "claim_scope", "filled_unpublished"]) {
  check(landing.includes(contract), "six-stage contract preview missing " + contract);
}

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
  ["demo/index.html", "demo"],
  ["demo/frontier/index.html", "demo"],
  ["demo/run/index.html", "demo"],
  ["demo/run-frontier/index.html", "demo"],
  ["demo/ese-ms-03/index.html", "demo"]
];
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

if (failures.length) {
  console.error("site check failed:");
  for (const failure of failures) console.error(" - " + failure);
  process.exit(1);
}

console.log(
  `site check ok: ${assetRefs.length} app assets, ${jsFiles.length} JS bundle(s), static mode confirmed, ${legibilityPages.length} demo pages legible`
);
