"""Generate demo/index.html from a real run: inputs -> stage outputs -> audit.

The old demo page was a 500 KB simulated console that looked like a workbench but was not
the workbench. This script replaces it with a small, generated walkthrough of one real run:
what went in, what each stage produced, what the gates said, and what is still missing.

Run it after a real pipeline run; the generated page is committed and copied to site/demo by
scripts/build-site.mjs.
"""

import argparse
import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _read(path):
    target = Path(path)
    if not target.is_file():
        return {}
    try:
        return json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _pipeline_run(run_dir):
    base = Path(run_dir)
    demo = _read(base / "demo.json")
    literature = _read(base / "literature.json")
    ideas = _read(base / "idea.json")
    design = _read(base / "experiment.json")
    paper = _read(base / "paper.json")
    return demo, literature, ideas, design, paper


def _project_tail(project_run_dir, review_dir):
    review = _read(Path(review_dir) / "manuscript-review.json")
    audit = _read(Path(review_dir) / "final-audit.json") or _read(Path(project_run_dir) / "manuscript-audit.json")
    return review, audit


def build(run_dir, project_run_dir, review_dir):
    demo, literature, ideas, design, paper = _pipeline_run(run_dir)
    review, audit = _project_tail(project_run_dir, review_dir)
    modules = demo.get("modules") or {}
    stages = []
    for key, label in (
        ("literature", "S1 文献 / 全证据"),
        ("synthesis", "S1b 跨来源综合"),
        ("idea", "S2-S3 假设"),
        ("experiment", "S4 设计与协议"),
        ("run", "S5 复现执行"),
        ("claim", "S5b 证据判定"),
        ("figure", "S6 示意图"),
        ("result_figure", "S7 结果图"),
        ("paper", "S8-S12 稿件"),
    ):
        value = modules.get(key) or {}
        stages.append({
            "key": key,
            "label": label,
            "status": str(value.get("status") or "not_run"),
            "warnings": len(value.get("warnings") or []),
        })
    gates = demo.get("gates") or []
    candidates = (ideas.get("candidates") or [])[:8]
    sources = literature.get("hits") or []
    spans = literature.get("spans") or []
    full_text_sources = {
        source["source_id"]: source.get("title") or source["source_id"]
        for source in sources if source.get("source_id") and source.get("full_text") and not source.get("fixture")
    }
    span_locations = {
        span["span_id"]: (full_text_sources[span["source_id"]], span.get("page"))
        for span in spans if span.get("span_id") and span.get("source_id") in full_text_sources and not span.get("fixture")
    }
    audit = audit or {}
    review = review or {}
    accepted = None
    for iteration in review.get("iterations") or []:
        if isinstance(iteration, dict) and "accepted" in iteration:
            accepted = bool(iteration.get("accepted"))
    return {
        "run_id": str(demo.get("run_id") or Path(run_dir).name),
        "question": str(demo.get("topic") or ""),
        "fixture_mode": bool(demo.get("fixture_mode")),
        "stages": stages,
        "gates": gates,
        "sources": len(sources),
        "full_text_count": sum(bool(source.get("full_text")) for source in sources),
        "spans": len(spans),
        "candidates": [
            {
                "title": str(item.get("title") or ""),
                "lens": str(item.get("lens") or ""),
                "refs": len(item.get("evidence_refs") or []),
                "id": str(item.get("idea_id") or ""),
                "hypothesis": str(item.get("hypothesis") or ""),
                "falsification": str(item.get("falsification") or ""),
                "locations": [(ref, span_locations.get(ref)) for ref in item.get("evidence_refs") or []],
            }
            for item in candidates
        ],
        "design": {
            "status": str(design.get("status") or ""),
            "metric": str(design.get("primary_metric") or ""),
            "warnings": len(design.get("warnings") or []),
        },
        "paper": {
            "status": str(paper.get("status") or ""),
            "writer_mode": str(paper.get("writer_mode") or ""),
            "sections": len(paper.get("sections") or []),
        },
        "review": {
            "status": str(review.get("status") or "not_run"),
            "rounds": review.get("rounds_completed"),
            "accepted": accepted,
        },
        "audit": {
            "status": str(audit.get("status") or "not_run"),
            "citations": audit.get("citation_count"),
            "han": audit.get("han_character_count"),
            "submission_ready": audit.get("submission_ready"),
        },
    }


def render_frontier(data, rows, gate_text, prefix):
    escape = html.escape
    real = not data["fixture_mode"]
    candidates = data["candidates"]
    lens_labels = {"mechanism": "机制", "boundary": "适用范围", "measurement": "测量方式"}
    gates = {gate.get("gate"): gate.get("status") for gate in data["gates"]}
    choose = gates.get("G1") == "needs_human"
    freeze = gates.get("G2") == "needs_human"
    stages = {stage["key"]: stage["status"] for stage in data["stages"]}
    decision = "待人工选择假设" if choose else "待人工冻结协议" if freeze else "查看门禁回执"
    if choose:
        next_step = "先核对最接近的已有工作与可用数据，再由研究者在 G1 决定验证哪条假设。"
    elif freeze:
        next_step = "研究者核对设计、数据、指标与停止规则，在 G2 冻结研究协议。"
    else:
        next_step = "研究者可查看回执，核对当前运行记录的下一步。"
    run_status = "S5 实验未执行。" if stages["run"] == "not_run" else "实验状态见阶段回执。"
    run_id = escape(data["run_id"])
    candidate_cards = []
    for candidate in candidates:
        references = []
        for ref, location in candidate["locations"]:
            if location is None:
                references.append(f'<li><code>{escape(ref)}</code> · 未定位到可展示的全文片段</li>')
                continue
            title, page = location
            locator = f"第 {escape(str(page))} 页 · " if page is not None else ""
            references.append(f'<li>{escape(title)}<small>{locator}<code>{escape(ref)}</code></small></li>')
        references_html = (
            '<ul class="replay-refs">' + "".join(references) + "</ul>"
            if references else "<p>本候选未记录引用。</p>"
        )
        candidate_id = escape(candidate["id"])
        lens = escape(lens_labels.get(candidate["lens"], candidate["lens"]))
        title = escape(candidate["title"])
        hypothesis = escape(candidate["hypothesis"] or "未记录")
        falsification = escape(candidate["falsification"] or "未记录")
        candidate_cards.append(f"""
        <details class="replay-candidate">
          <summary>
            <span class="replay-candidate-label"><code>{candidate_id}</code><span>{lens}</span></span>
            <span lang="en" class="replay-candidate-title">{title}</span>
          </summary>
          <div class="replay-candidate-body">
            <dl>
              <dt>待检验的假设</dt><dd lang="en">{hypothesis}</dd>
              <dt>什么观察会推翻它</dt><dd lang="en">{falsification}</dd>
            </dl>
            <h3>本次运行关联的文献位置</h3>
            {references_html}
          </div>
        </details>""")
    cards_html = "".join(candidate_cards) or "<p>本次运行未记录候选。</p>"
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{data['sources']} 篇语料的候选回放 · Research Agent</title>
<meta name="description" content="查看 ESE 研究输入、候选的证伪条件、引用定位和人工停点。" />
<link rel="stylesheet" href="{prefix}assets/subpage.css" />
<link rel="stylesheet" href="{prefix}assets/demo-legibility.css" />
<link rel="stylesheet" href="./replay.css" />
</head>
<body class="frontier-replay">
<a class="replay-skip" href="#content">跳到研究回放</a>
<div class="sp-top">
  <a class="sp-home" href="{prefix}">← 返回主页</a>
  <span class="sp-chip">{'真实运行静态快照' if real else '固定样本回放'} · 只读</span>
  <nav class="sp-sib" aria-label="项目导航">
    <a href="{prefix}demo/frontier/" aria-current="page">{data['sources']} 篇语料</a>
    <a href="{prefix}method/">动态编排</a>
    <a href="{prefix}app/">工作台</a>
  </nav>
</div>
<main id="content" class="replay" data-dl-page="demo" data-demo-run="{run_id}" data-replay-fixture="{str(data['fixture_mode']).lower()}">
  <header class="replay-hero">
    <div>
      <h1>从文献走到待验证的假设</h1>
      <p class="replay-question" lang="en">{escape(data['question'] or '未记录')}</p>
      <dl class="replay-counts">
        <div><dt>全文来源</dt><dd>{data['full_text_count']}</dd></div>
        <div><dt>可定位片段</dt><dd>{data['spans']:,}</dd></div>
        <div><dt>候选假设</dt><dd>{len(candidates)}</dd></div>
      </dl>
    </div>
    <aside class="replay-decision" aria-label="当前研究停点">
      <h2>{decision}</h2>
      <p>{next_step}</p>
      <p>{run_status}</p>
      <a href="#candidates">查看候选与证伪条件 ↓</a>
    </aside>
  </header>
  <section id="candidates" aria-labelledby="candidates-heading">
    <header class="replay-section-head">
      <h2 id="candidates-heading">候选假设</h2>
      <p>按生成顺序呈现。引用位置用于人工核查，主张的支持关系与新颖性仍需分别审查。</p>
    </header>
{cards_html}
  </section>
  <section aria-label="本次运行记录" class="replay-records">
    <details class="replay-record">
      <summary>查看阶段与门禁回执</summary>
      <p class="replay-run-id">运行 <code>{run_id}</code> · fixture_mode: {str(data['fixture_mode']).lower()}</p>
      <p>{gate_text or '未记录门禁'}</p>
      <div class="replay-table">
        <table>
          <thead><tr><th scope="col">阶段</th><th scope="col">原始状态</th><th scope="col">警告数</th></tr></thead>
          <tbody>{rows}</tbody>
        </table>
      </div>
      <p>设计指标 <span lang="en">{escape(data['design']['metric'] or '未记录')}</span></p>
    </details>
    <div data-dl-guide-slot></div>
    <div class="replay-footer">
      <a href="../run-frontier/">同次运行的完整来龙去脉 →</a>
      <a href="../">返回主版本回放</a>
      <a href="{prefix}index.html#ese-run">主页的实证运行</a>
    </div>
  </section>
</main>
<script src="{prefix}assets/demo-legibility.js"></script>
</body>
</html>
"""


def render(data, footer_links, prefix="../", frontier=False):
    def show(value, missing="未运行"):
        return missing if value is None or value == "" else str(value)
    rows = "".join(
        '<tr><td>{0}</td><td>{1}</td><td>{2}</td></tr>'.format(
            html.escape(item["label"]), html.escape(item["status"]), item["warnings"]
        )
        for item in data["stages"]
    )
    gate_text = " · ".join("{0}={1}".format(html.escape(g.get("gate", "")), html.escape(g.get("status", ""))) for g in data["gates"])
    if frontier:
        return render_frontier(data, rows, gate_text, prefix)
    candidate_rows = "".join(
        '<tr><td>{0}</td><td>{1}</td><td>{2}</td></tr>'.format(
            html.escape(item["title"]), html.escape(item["lens"]), item["refs"]
        )
        for item in data["candidates"]
    )
    return """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>研究运行回放 · {sources} 篇 · 输入 → 输出（真实运行） · Research Agent</title>
<meta name="description" content="一次真实 ESE 运行的输入与阶段产物：文献、候选、设计、稿件、评审与审计；不是工作台，不含 SIM 控制台。" />
<link rel="stylesheet" href="{prefix}assets/subpage.css" />
<link rel="stylesheet" href="{prefix}assets/demo-legibility.css" />
<style>
body{{margin:0;padding:0 24px 32px;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;line-height:1.7;color:#1f2937;background:#f8fafc}}
main{{max-width:980px;margin:30px auto;background:#fff;border:1px solid #e5e9f0;border-radius:14px;padding:28px}}
h1{{font-size:24px;margin:0 0 4px}}h2{{font-size:16px;margin:26px 0 8px;color:#111827}}
.meta{{color:#5b6472;font-size:13px}}
table{{width:100%;border-collapse:collapse;font-size:13px;margin:8px 0}}
td,th{{border-bottom:1px solid #e5e9f0;padding:6px 8px;text-align:left;vertical-align:top}}
th{{color:#5b6472;font-weight:600}}
.badge{{display:inline-block;font-size:12px;padding:1px 8px;border-radius:999px;background:#eef2ff;color:#2563eb;margin-right:6px}}
.boundary{{background:#fffbeb;border:1px solid #fde68a;border-radius:10px;padding:10px 14px;font-size:13px}}
a{{color:#2563eb}}
@media (max-width:720px){{body{{padding:0 10px 12px}}main{{margin:16px auto;padding:16px}}table{{display:block;overflow-x:auto}}td,th{{min-width:100px}}code{{overflow-wrap:anywhere}}}}
</style>
</head>
<body>
<div class="sp-top"><a class="sp-home" href="{prefix}">← 返回主页</a><span class="sp-chip">真实运行静态快照 · 只读</span><nav class="sp-sib"><a href="{prefix}demo/">运行</a><a href="{prefix}innovation/">创新</a><a href="{prefix}method/">动态编排</a><a href="{prefix}app/">工作台</a><a href="{prefix}qoder/">接入</a><a href="{prefix}rsi/">自进化</a></nav></div>
<main data-dl-page="demo" data-demo-run="{run_id}">
  <span class="badge">REAL RUN · 非 SIM</span>
  <h1>研究运行回放：{sources} 篇 → 产物</h1>
  <p class="meta">run: {run_id} · fixture_mode: {fixture_mode} · 静态只读回放。</p>
  <p><a href="{prefix}demo/autoresearch/">查看 AutoResearch 四空间选题演练 →</a></p>

  <h2>1. 输入</h2>
  <p>研究问题：{question}</p>
  <p>文献语料：{sources} 篇全文来源、{spans} 个 span（pdf 解析，摘要不进入证据）。</p>

  <h2>2. 阶段 → 产物</h2>
  <table><thead><tr><th>阶段</th><th>状态</th><th>warning 数</th></tr></thead><tbody>{rows}</tbody></table>
  <p>门禁：{gate_text}</p>

  <h2>3. S2-S3 候选（前 {candidate_count} 条）</h2>
  <table><thead><tr><th>候选</th><th>lens</th><th>证据引用数</th></tr></thead><tbody>{candidate_rows}</tbody></table>

  <h2>4. S4 设计</h2>
  <p>状态：{design_status} · primary_metric：{design_metric} · warnings：{design_warnings}</p>

  <h2>5. S8-S12 输出</h2>
  <p>稿件：{paper_status} · writer_mode：{paper_writer} · sections：{paper_sections}</p>
  <p>手稿评审：{review_status} · rounds：{review_rounds} · 末轮修订（是否接受）：{review_accepted}（接受修订 ≠ 评审通过）</p>
  <p>成稿审计：{audit_status} · citations：{audit_citations} · 汉字：{audit_han} · submission_ready：{audit_submission}</p>

  <h2>6. 边界</h2>
  <p class="boundary">静态快照，非在线执行；G1/G2 待签，G3/G5 blocked，无 Claim/EA/签名。accepted≠评审通过，ready_for_human_review≠可投稿。</p>
  <p>{footer_links}</p>
</main>
<script src="{prefix}assets/demo-legibility.js"></script>
</body>
</html>
""".format(
        run_id=html.escape(data["run_id"]),
        prefix=prefix,
        fixture_mode=str(data["fixture_mode"]).lower(),
        question=html.escape(data["question"]),
        sources=data["sources"],
        spans=data["spans"],
        rows=rows,
        gate_text=gate_text,
        candidate_count=len(data["candidates"]),
        candidate_rows=candidate_rows,
        design_status=html.escape(data["design"]["status"]),
        design_metric=html.escape(data["design"]["metric"][:180]),
        design_warnings=data["design"]["warnings"],
        paper_status=html.escape(data["paper"]["status"]),
        paper_writer=html.escape(data["paper"]["writer_mode"]),
        paper_sections=data["paper"]["sections"],
        review_status=html.escape(data["review"]["status"]),
        review_rounds=html.escape(show(data["review"]["rounds"])),
        review_accepted=html.escape(show(data["review"]["accepted"], "未记录")),
        audit_status=html.escape(data["audit"]["status"]),
        audit_citations=html.escape(show(data["audit"]["citations"])),
        audit_han=html.escape(show(data["audit"]["han"])),
        audit_submission=html.escape(show(data["audit"]["submission_ready"], "False")),
        footer_links=footer_links,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description="generate demo/index.html from a real run")
    parser.add_argument("--run-dir", default="runtime_data/ese-fullrun-20261118")
    parser.add_argument("--project-run-dir", default="runtime_data/ese-fullrun-project/runs/RUN-ESE-01")
    parser.add_argument("--review-dir", default="runtime_data/ese-fullrun-project/manuscript-review")
    parser.add_argument("--out", default="demo/index.html")
    args = parser.parse_args(argv)
    data = build(args.run_dir, args.project_run_dir, args.review_dir)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.parent.name == "demo":
        footer_links = (
            '<a href="../">← 返回首页</a> · <a href="../index.html#ese-run">最近一次真实运行面板</a> · '
            '<a href="run/">主版本来龙去脉 →</a> · <a href="run-frontier/">24 篇版本来龙去脉 →</a> · '
            '<a href="frontier/">24 篇前沿语料 / 6 候选回放 →</a> · 设计记录：design/111、design/117'
        )
    else:
        footer_links = (
            '<a href="../../">← 返回首页</a> · <a href="../../index.html#ese-run">最近一次真实运行面板</a> · '
            '<a href="../run/">主版本来龙去脉 →</a> · <a href="../run-frontier/">24 篇版本来龙去脉 →</a> · '
            '<a href="../">主版本回放 →</a> · 设计记录：design/111、design/117'
        )
    prefix = "../" if out.parent.name == "demo" else "../../"
    out.write_text(render(data, footer_links, prefix, frontier=out.parent.name == "frontier"), encoding="utf-8")
    print("demo page: {0} (run {1}, {2} candidates, {3} sources)".format(
        out, data["run_id"], len(data["candidates"]), data["sources"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
