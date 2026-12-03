"""Current demo invariants: current-state SVGs, honest replay data, method-first flow.

These checks target concrete defects found in the 2026-11-24 audit: stale inline
figures, a dashed dependency edge that contradicted the global feedback legend,
a generic fixed-flow fallback, and generated replay pages that misreported real
artifacts (0 sources, writing-pack ok when absent, missing S5/S5b/S7 stages).
"""

import json
import re
import subprocess
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DemoCurrentStateTest(unittest.TestCase):
    def test_landing_uses_four_generated_current_state_svgs(self):
        landing = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
        gallery = landing.split('<div class="flow-gallery panel">', 1)[1].split('<div class="gate-map">', 1)[0]
        self.assertNotIn("<svg", gallery)
        self.assertEqual(len(re.findall(r'<img src="\./assets/diagrams/', gallery)), 4)
        self.assertIn("灰色虚线 · roadmap", landing)
        self.assertIn("红杠 · 人工门（不是流线）", landing)

    def test_every_diagram_has_shared_line_grammar_and_status_labels(self):
        for name in (
            "01-process-loop.svg", "02-memory-admission.svg",
            "03-delegation-loop.svg", "04-execution-routing.svg",
        ):
            root = ET.parse(ROOT / "site" / "assets" / "diagrams" / name).getroot()
            self.assertGreater(int(root.attrib.get("width", "0")), 0)
            self.assertGreater(int(root.attrib.get("height", "0")), 0)
            style = "".join(root.itertext())
            self.assertIn(".edge", style)
            self.assertIn(".feedback", style)
            self.assertIn(".road", style)
            self.assertIn(".gate", style)
            self.assertIn(".blue{", style)
        loop = (ROOT / "site" / "assets" / "diagrams" / "01-process-loop.svg").read_text(encoding="utf-8")
        for label in ("t6b_falsification", "belief_revision", "homogeneity", "lineage_reverify", "orchestration_review"):
            self.assertIn(label, loop)
        routing = (ROOT / "site" / "assets" / "diagrams" / "04-execution-routing.svg").read_text(encoding="utf-8")
        self.assertIn("inprocess", routing)
        self.assertIn("bridge", routing)
        self.assertIn("host_agent", routing)
        self.assertIn("尚未实现", routing)

    def test_method_page_dependency_edges_are_solid_not_feedback(self):
        css = (ROOT / "site" / "method" / "styles.css").read_text(encoding="utf-8")
        edge_rule = re.search(r"\.edge\{([^}]+)\}", css).group(1)
        self.assertNotIn("stroke-dasharray", edge_rule)
        self.assertIn("@media(max-width:980px){.layout{grid-template-columns:minmax(0,1fr)}}", css)
        page = (ROOT / "site" / "method" / "index.html").read_text(encoding="utf-8")
        self.assertIn("实线 · 证据依赖边（前向，不是反馈）", page)

    def test_flow_demo_requires_method_and_has_no_fixed_template(self):
        flow = (ROOT / "apps" / "web" / "src" / "components" / "FlowDemo.tsx").read_text(encoding="utf-8")
        self.assertIn("flow-method-select", flow)
        self.assertIn("effectiveMethod", flow)
        self.assertNotIn("const STAGES", flow)
        self.assertNotIn("模拟人签", flow)
        self.assertNotIn("SIGN_STEP", flow)

    def test_chain_pages_report_real_sources_and_missing_stages(self):
        for relative in ("demo/run/index.html", "demo/run-frontier/index.html"):
            page = (ROOT / relative).read_text(encoding="utf-8")
            self.assertNotIn("(0 sources)", page)
            self.assertNotRegex(page, r"test \(0 sources\)")
            self.assertIn("S5 复现执行", page)
            self.assertIn("S5b 证据判定", page)
            self.assertIn("S7 结果图", page)
            self.assertIn("not_run", page)
            self.assertIn("@media (max-width:720px)", page)
        main = (ROOT / "demo" / "run" / "index.html").read_text(encoding="utf-8")
        self.assertIn("8 sources", main)
        self.assertIn("writing-pack.json</code></td><td>ok", main)
        frontier = (ROOT / "demo" / "run-frontier" / "index.html").read_text(encoding="utf-8")
        self.assertIn("24 sources", frontier)
        self.assertIn("6 条", frontier)
        self.assertIn("前 10/24", frontier)

    def test_ese_page_exposes_adjusted_effect_degenerate_strata_and_human_fields(self):
        page = (ROOT / "demo" / "ese-ms-03" / "index.html").read_text(encoding="utf-8")
        self.assertIn("0.0681", page)
        self.assertIn("Mantel–Haenszel", page)
        self.assertIn("退化 · 不参与调整", page)
        self.assertIn("仅 22 例", page)
        self.assertIn('--statement "&lt;由人定稿的结论', page)
        self.assertIn('--human-reason "&lt;由人填写的签署理由&gt;"', page)
        self.assertIn("EA 已封装", page)
        self.assertIn("Claim（人签断言）", page)
        self.assertIn("Signature（人签）", page)
        self.assertNotIn("no Claim/EA/signature", page)
        self.assertIn("@media (max-width:720px)", page)

    def test_replay_summary_distinguishes_snapshot_from_online_execution(self):
        page = (ROOT / "demo" / "index.html").read_text(encoding="utf-8")
        self.assertIn("真实运行静态快照", page)
        self.assertIn("静态快照，非在线执行", page)
        self.assertIn("末轮修订", page)
        self.assertIn("S5 复现执行", page)
        self.assertIn("S5b 证据判定", page)
        self.assertIn("S7 结果图", page)


class DiagramSemanticsTest(unittest.TestCase):
    def test_main_diagram_shows_method_specific_paths_not_one_fixed_chain(self):
        svg = (ROOT / "site" / "assets" / "diagrams" / "01-process-loop.svg").read_text(encoding="utf-8")
        for label in ("验证式", "探索式", "综合式", "事后假设", "Claim / Closure", "工作流运行时"):
            self.assertIn(label, svg)
        self.assertNotIn("按方法执行", svg)
        self.assertIn("活动 DAG", svg)

    def test_default_rejection_and_read_only_queries_are_not_misclassified(self):
        memory = (ROOT / "site" / "assets" / "diagrams" / "02-memory-admission.svg").read_text(encoding="utf-8")
        self.assertIn('class="reject"', memory)
        self.assertIn("未过准入", memory)
        self.assertIn("默认 store_all 保持现状", memory)
        routing = (ROOT / "site" / "assets" / "diagrams" / "04-execution-routing.svg").read_text(encoding="utf-8")
        self.assertIn('class="query"', routing)
        self.assertNotIn('class="feedback"/><text x="875" y="131"', routing)
        self.assertIn("慢层语义过滤", routing)
        self.assertIn("未实现", routing)

    def test_box_text_is_centered_and_uses_legible_type(self):
        ns = {"svg": "http://www.w3.org/2000/svg"}
        node_classes = {"node", "blue", "violet", "teal", "amber", "red"}
        for name in (
            "01-process-loop.svg", "02-memory-admission.svg",
            "03-delegation-loop.svg", "04-execution-routing.svg",
            "05-two-loops.svg",
        ):
            root = ET.parse(ROOT / "site" / "assets" / "diagrams" / name).getroot()
            style = "".join(root.itertext())
            self.assertIn(".nt{font-size:20px", style)
            self.assertIn(".ns{font-size:15px", style)
            self.assertIn("dominant-baseline:central", style)
            children = list(root)
            for index, rect in enumerate(children):
                if rect.tag != "{http://www.w3.org/2000/svg}rect":
                    continue
                if not set(rect.attrib.get("class", "").split()) & node_classes:
                    continue
                left = float(rect.attrib["x"])
                top = float(rect.attrib["y"])
                width = float(rect.attrib["width"])
                height = float(rect.attrib["height"])
                title = children[index + 1]
                self.assertEqual(title.attrib.get("class"), "nt")
                self.assertEqual(float(title.attrib["x"]), left + width / 2)
                self.assertEqual(title.attrib.get("text-anchor"), "middle")
                self.assertEqual(title.attrib.get("dominant-baseline"), "central")
                self.assertGreaterEqual(float(title.attrib.get("font-size", "0")), 14)
                if index + 2 < len(children) and children[index + 2].attrib.get("class") == "ns":
                    sub = children[index + 2]
                    self.assertEqual(float(sub.attrib["x"]), left + width / 2)
                    self.assertEqual(sub.attrib.get("text-anchor"), "middle")
                    self.assertEqual(float(title.attrib["y"]), top + height / 2 - 11)
                    self.assertEqual(float(sub.attrib["y"]), top + height / 2 + 11)
                else:
                    self.assertEqual(float(title.attrib["y"]), top + height / 2)

    def test_diagram_edges_do_not_cross_nodes_or_end_in_empty_space(self):
        names = (
            "01-process-loop.svg", "02-memory-admission.svg",
            "03-delegation-loop.svg", "04-execution-routing.svg",
            "05-two-loops.svg",
        )
        node_classes = {"node", "blue", "violet", "teal", "amber", "red"}
        edge_classes = {"edge", "query", "reject", "feedback", "road"}
        ns = {"svg": "http://www.w3.org/2000/svg"}
        for name in names:
            root = ET.parse(ROOT / "site" / "assets" / "diagrams" / name).getroot()
            nodes = []
            for rect in root.findall(".//svg:rect", ns):
                classes = set(rect.attrib.get("class", "").split())
                if classes & node_classes:
                    left = float(rect.attrib["x"])
                    top = float(rect.attrib["y"])
                    nodes.append((left, top, left + float(rect.attrib["width"]), top + float(rect.attrib["height"])))
            for path in root.findall(".//svg:path", ns):
                classes = set(path.attrib.get("class", "").split())
                if not classes & edge_classes:
                    continue
                data = path.attrib["d"]
                tokens = re.findall(r"[MHV]|-?\d+(?:\.\d+)?", data)
                self.assertEqual(tokens[0], "M", (name, data))
                x, y = map(float, tokens[1:3])
                start = (x, y)
                segments = []
                index = 3
                while index < len(tokens):
                    command = tokens[index]
                    if command == "H":
                        next_x = float(tokens[index + 1])
                        segments.append(((x, y), (next_x, y)))
                        x = next_x
                        index += 2
                    elif command == "V":
                        next_y = float(tokens[index + 1])
                        segments.append(((x, y), (x, next_y)))
                        y = next_y
                        index += 2
                    else:
                        self.fail("unsupported diagram path: %s" % data)
                end = (x, y)
                for point in (start, end):
                    attached = any(
                        (left <= point[0] <= right and point[1] in (top, bottom)) or
                        (top <= point[1] <= bottom and point[0] in (left, right))
                        for left, top, right, bottom in nodes
                    )
                    self.assertTrue(attached, (name, data, point))
                for (x1, y1), (x2, y2) in segments:
                    for left, top, right, bottom in nodes:
                        crosses = (
                            top < y1 < bottom and y1 == y2 and max(min(x1, x2), left) < min(max(x1, x2), right)
                        ) or (
                            left < x1 < right and x1 == x2 and max(min(y1, y2), top) < min(max(y1, y2), bottom)
                        )
                        self.assertFalse(crosses, (name, data, (left, top, right, bottom)))

    def test_control_transitions_use_the_matching_edge_kind(self):
        process = (ROOT / "site" / "assets" / "diagrams" / "01-process-loop.svg").read_text(encoding="utf-8")
        self.assertIn('<path d="M760 520 H790" class="reject"/>', process)
        memory = (ROOT / "site" / "assets" / "diagrams" / "02-memory-admission.svg").read_text(encoding="utf-8")
        self.assertIn('<path d="M1000 188 V240 H930 V305 H900" class="query"/>', memory)
        self.assertNotIn('<path d="M970 305 H900"', memory)
        delegation = (ROOT / "site" / "assets" / "diagrams" / "03-delegation-loop.svg").read_text(encoding="utf-8")
        self.assertIn('<path d="M240 142 V190 H1005 V210" class="edge"/>', delegation)
        routing = (ROOT / "site" / "assets" / "diagrams" / "04-execution-routing.svg").read_text(encoding="utf-8")
        for start in ("M330 350", "M620 350", "M910 350"):
            self.assertIn('<path d="%s' % start, routing)
            self.assertRegex(routing, r'<path d="%s[^"]+" class="edge"/>' % re.escape(start))
        self.assertIn('class="gate auto"', process)
        self.assertIn("3 环改变生成，2 环产生回执/提案", process)
        self.assertIn("严格策略未过", memory)
        self.assertIn("事件仅作数据", delegation)
        loops = (ROOT / "site" / "assets" / "diagrams" / "05-two-loops.svg").read_text(encoding="utf-8")
        self.assertIn("held-out 研究任务", loops)
        self.assertIn('<path d="M575 464 V536 H710" class="road"/>', loops)

    def test_diagram_edges_do_not_cross_or_overlap_each_other(self):
        edge_classes = {"edge", "query", "reject", "feedback", "road"}
        ns = {"svg": "http://www.w3.org/2000/svg"}
        for name in (
            "01-process-loop.svg", "02-memory-admission.svg",
            "03-delegation-loop.svg", "04-execution-routing.svg",
            "05-two-loops.svg",
        ):
            root = ET.parse(ROOT / "site" / "assets" / "diagrams" / name).getroot()
            paths = []
            for path in root.findall(".//svg:path", ns):
                if not set(path.attrib.get("class", "").split()) & edge_classes:
                    continue
                tokens = re.findall(r"[MHV]|-?\d+(?:\.\d+)?", path.attrib["d"])
                x, y = map(float, tokens[1:3])
                segments = []
                index = 3
                while index < len(tokens):
                    command = tokens[index]
                    if command == "H":
                        next_x = float(tokens[index + 1])
                        segments.append(((x, y), (next_x, y)))
                        x = next_x
                        index += 2
                    elif command == "V":
                        next_y = float(tokens[index + 1])
                        segments.append(((x, y), (x, next_y)))
                        y = next_y
                        index += 2
                    else:
                        self.fail("unsupported diagram path: %s" % path.attrib["d"])
                paths.append((path.attrib["d"], segments))
            for first_index, (first_path, first_segments) in enumerate(paths):
                for second_path, second_segments in paths[first_index + 1:]:
                    for (x1, y1), (x2, y2) in first_segments:
                        for (x3, y3), (x4, y4) in second_segments:
                            first_horizontal = y1 == y2
                            second_horizontal = y3 == y4
                            if first_horizontal and second_horizontal and y1 == y3:
                                overlap = min(max(x1, x2), max(x3, x4)) - max(min(x1, x2), min(x3, x4))
                                self.assertLessEqual(overlap, 0, (name, first_path, second_path))
                            elif not first_horizontal and not second_horizontal and x1 == x3:
                                overlap = min(max(y1, y2), max(y3, y4)) - max(min(y1, y2), min(y3, y4))
                                self.assertLessEqual(overlap, 0, (name, first_path, second_path))
                            elif first_horizontal and not second_horizontal:
                                self.assertFalse(
                                    min(x1, x2) <= x3 <= max(x1, x2) and min(y3, y4) <= y1 <= max(y3, y4),
                                    (name, first_path, second_path),
                                )
                            elif not first_horizontal and second_horizontal:
                                self.assertFalse(
                                    min(x3, x4) <= x1 <= max(x3, x4) and min(y1, y2) <= y3 <= max(y1, y2),
                                    (name, first_path, second_path),
                                )

    def test_homepage_explains_task_fit_and_two_distinct_loops(self):
        page = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="task-fit"', page)
        self.assertIn("缺协议冻结、筛选台账和专用闭合通道", page)
        self.assertIn("./assets/diagrams/05-two-loops.svg", page)
        self.assertNotIn("assets/ese/double-loop.png", page)
        self.assertNotIn("不在图① 的七阶段投影内", page)
        self.assertIn("活动可编排", page)
        positions = [page.index("./assets/diagrams/0%d-" % number) for number in range(1, 6)]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("同一系统，五个互补投影", page)
        self.assertEqual(page.count(">查看原图</a>"), 5)
        self.assertEqual(page.count('class="figure-notes"'), 5)
        self.assertEqual(page.count('class="strategy-details"'), 2)
        self.assertIn("G3 为确定性稿件契约检查", page)
        self.assertNotIn("G1/G2/G3/G5 仍人签", page)
        self.assertNotIn("事件经两级过滤到协调路由", page)
        self.assertNotIn("0 外部 API · 0 效果数字", page)
        innovation = (ROOT / "site" / "innovation" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("0</b> 外部效果数字", innovation)
        self.assertNotIn("当前没有真实检索、run/EA、用户研究", innovation)


class DemoShellConsistencyTest(unittest.TestCase):
    def test_every_static_subpage_uses_one_navigation_shell(self):
        pages = [
            "agent/index.html", "docs/index.html", "method/index.html", "demo/index.html",
            "demo/frontier/index.html", "demo/run/index.html", "demo/run-frontier/index.html",
            "demo/ese-ms-03/index.html", "innovation/index.html", "rsi/index.html",
            "qoder/index.html", "models/index.html", "live/index.html",
        ]
        for relative in pages:
            html = (ROOT / "site" / relative).read_text(encoding="utf-8")
            self.assertIn('class="sp-top"', html, relative)
            self.assertIn("demo-legibility.js", html, relative)
        script = (ROOT / "site" / "assets" / "demo-legibility.js").read_text(encoding="utf-8")
        self.assertIn("mountSharedNavigation", script)
        self.assertIn('make("details", "dl-guide")', script)
        self.assertIn('["method/", "方法编排"]', script)
        self.assertIn('aria-current", "page"', script)

    def test_generated_replays_load_shared_chrome_and_valid_home_links(self):
        for relative in ("demo/index.html", "demo/frontier/index.html", "demo/run/index.html", "demo/run-frontier/index.html"):
            html = (ROOT / relative).read_text(encoding="utf-8")
            self.assertIn("assets/subpage.css", html, relative)
        frontier = (ROOT / "demo" / "frontier" / "index.html").read_text(encoding="utf-8")
        self.assertIn('href="../../index.html#ese-run"', frontier)
        landing = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('href="./demo/#console"', landing)
        self.assertIn("查看真实运行回放", landing)

    def test_site_check_validates_local_files_and_anchors(self):
        checker = (ROOT / "scripts" / "check-site.mjs").read_text(encoding="utf-8")
        self.assertIn("missing local target", checker)
        self.assertIn("missing anchor", checker)
        self.assertIn("demo-shell.css", checker)


class StaticTruthfulnessTest(unittest.TestCase):
    def test_method_page_has_unique_ids_and_canonical_human_gates(self):
        page = (ROOT / "site" / "method" / "index.html").read_text(encoding="utf-8")
        ids = re.findall(r'\sid="([^"]+)"', page)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn('id="compare-grid"', page)
        plans = json.loads((ROOT / "site" / "data" / "method-plans.json").read_text(encoding="utf-8"))
        self.assertEqual(plans["methods"][0]["plan"]["invariant"]["human_gates"], ["G1", "G2", "S5b", "G5"])

    def test_rsi_readout_is_derived_and_components_are_deduplicated(self):
        page = (ROOT / "site" / "rsi" / "index.html").read_text(encoding="utf-8")
        self.assertIn("harness2-interface-readout", page)
        self.assertIn("data/harness2.json", page)
        self.assertIn("adoptedComponentCount", page)
        self.assertNotIn("R=48/48", page)
        self.assertNotIn("feedback 0.6.0", page)
        self.assertNotIn("exec-port 0.1.0", page)

    def test_qoder_marks_unimplemented_entry_points_and_current_acts(self):
        page = (ROOT / "site" / "qoder" / "index.html").read_text(encoding="utf-8")
        self.assertIn("POST /api/research/tools/{tool_name}", page)
        self.assertNotIn("两级过滤 + MCP 调用", page)
        self.assertIn("七幕创新", page)
        self.assertIn("消息监听仍为 roadmap", page)
        self.assertIn("常驻监听未实现", page)
        self.assertNotIn("0.29.7", page)

    def test_innovation_story_matches_the_runtime_boundary(self):
        page = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
        self.assertIn("可信判定驱动的科研运行时", page)
        self.assertIn("3/5", page)
        self.assertIn("阶段×方法推导序仍为 advisory", page)
        self.assertIn("S1 span → Claim 的直接血缘仍 roadmap", page)
        self.assertIn("MaintenanceTask", page)
        self.assertIn("输入哈希/依赖顺序/人工复核标记", page)
        self.assertNotIn("append-only 判定账本", page)
        self.assertNotIn("4/4 环接入下一步动作", page)
        architecture = (ROOT / "ARCHITECTURE.md").read_text(encoding="utf-8")
        self.assertIn("创新主线：可信判定驱动的科研运行时", architecture)
        self.assertIn("当前成立的是“证据—判定—行动”内环", architecture)
        self.assertIn("架构审计结论与未授权修改边界", architecture)
        self.assertIn("已强制 HMAC 与 source_roots 校验", architecture)
        self.assertIn("不能声称所有证据路径都已 fail-closed", architecture)

    def test_release_readme_uses_the_same_five_current_diagrams(self):
        readme = (ROOT / "Wellspring-Agent" / "README.md").read_text(encoding="utf-8")
        for number in range(1, 6):
            self.assertIn("figures/0%d-" % number, readme)
        self.assertNotIn("下面四张图", readme)
        self.assertNotIn("事件经两级过滤到协调路由", readme)
        self.assertIn("needs_evidence", readme)
        builder = (ROOT / "scripts" / "build_release.py").read_text(encoding="utf-8")
        self.assertIn('"figures/05-two-loops.png"', builder)

    def test_landing_versions_and_test_count_match_recorded_sources(self):
        page = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("1695", page)
        self.assertIn("feedback 0.7.1", page)
        self.assertIn("exec-port 0.2.0", page)
        verdict = json.loads((ROOT / "runtime_data" / "test-verdict.json").read_text(encoding="utf-8"))
        self.assertIn('data-site-stat="tests">%s' % verdict["tests_run"], page)


class MethodRuntimeDemoTest(unittest.TestCase):
    def test_method_page_explains_real_context_and_receipt_boundary(self):
        page = (ROOT / "site" / "method" / "index.html").read_text(encoding="utf-8")
        script_path = ROOT / "site" / "method" / "app.js"
        script = script_path.read_text(encoding="utf-8")
        subprocess.run(["node", "--check", str(script_path)], check=True, capture_output=True)
        self.assertIn('id="runtime-context"', page)
        self.assertIn("SHA-256 执行上下文", page)
        self.assertIn("method-stage-receipts.json", script)
        self.assertIn("不冒充某次 run 的回执", script)
        self.assertIn("advisory", script)

    def test_method_page_exposes_evidence_state_dynamic_workflow(self):
        page = (ROOT / "site" / "method" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "site" / "method" / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="evidence-state"', page)
        self.assertIn('id="dynamic-workflow"', page)
        self.assertIn("renderDynamicWorkflow", script)
        self.assertIn("is-reused", script)
        self.assertIn("plan.reused", script)
        self.assertIn("graph-scroll", page)
        self.assertIn("计划预览", script)
        data = json.loads((ROOT / "site" / "data" / "method-plans.json").read_text(encoding="utf-8"))
        self.assertEqual(data["schema"], "ese-method-plans-0.4")
        self.assertIn("efficacy_contract", data["methods"][0])
        self.assertIn("independence_key", data["methods"][0]["efficacy_contract"])
        self.assertIn("required_provenance", data["methods"][0]["efficacy_contract"])
        self.assertIn("method-efficacy", script)
        self.assertIn("function renderAdapt(apply)", script)
        self.assertNotIn("if (state.autoApply &&", script)
        self.assertIn("renderAdapt(true)", script)
        self.assertIn("function manualMethod(id)", script)
        self.assertIn("manualMethod(ms.value)", script)
        self.assertIn("效力契约独立预览", page)
        self.assertIn("workflow_plans", data["methods"][0])
        self.assertIn("question_only", data["methods"][0]["workflow_plans"])


class AutoResearchDemoTest(unittest.TestCase):
    def test_candidate_decisions_and_rq_map_are_visible_by_default(self):
        page = (ROOT / "demo" / "autoresearch" / "index.html").read_text(encoding="utf-8")
        css = (ROOT / "demo" / "autoresearch" / "walkthrough.css").read_text(encoding="utf-8")
        self.assertIn('class="sp-top"', page)
        self.assertIn('data-dl-page="autoresearch"', page)
        for status in ("is-keep", "is-reject", "is-needs"):
            self.assertIn(status, page)
        self.assertIn("RQ1", page)
        self.assertIn("RQ2", page)
        self.assertIn("RQ3", page)
        self.assertIn("缺独立标注", page)
        self.assertIn("打开工作台", page)
        self.assertIn("position: sticky", css)
        self.assertIn("top: 5.6rem", css)

    def test_method_compare_does_claim_false_differences(self):
        script = (ROOT / "site" / "method" / "app.js").read_text(encoding="utf-8")
        self.assertIn("option.disabled = option.value === state.method", script)
        self.assertIn("differences.join", script)
        self.assertIn("当前证据形态、推论规则与覆盖顺序相同", script)
        self.assertNotIn("证据形态与推论规则不同 → 覆盖与顺序不同", script)
        self.assertIn("return { cli: cli, plan: plan, mcp: mcp }", script)
        self.assertIn("JSON.stringify(topic)", script)
        page = (ROOT / "site" / "method" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="sources" min="1" max="4" step="1" value="1" disabled', page)
        self.assertIn("刷新缓存报告", page)

    def test_rsi_adopted_copy_comes_from_story(self):
        page = (ROOT / "site" / "rsi" / "index.html").read_text(encoding="utf-8")
        self.assertIn("first.lesson || first.notes", page)
        self.assertIn("story.generated_at", page)
        self.assertNotIn("scripts/coverage.py</code>", page)


if __name__ == "__main__":
    unittest.main()
