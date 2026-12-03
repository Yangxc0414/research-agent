/* 阶段×方法 动态编排工作台 — read-only projection of method-plans.json.
   One render pass per state change; CSS drives edge animation (no rAF loop to leak). */
(function () {
  "use strict";
  var DATA = null;
  var REVIEW_DATA = null;
  var state = { method: "", compare: "", gran: "element", speed: 1, sources: 1,
                showInv: true, showGhost: true, showWhy: false, sel: null,
                brief: "", minScore: 3, autoApply: true, showSignals: true, evidenceState: "question_only" };
  var CANON = ["问题", "假设", "方案", "证据", "判定", "图表", "写作", "闭包", "经验"];
  var DEFAULT_BRIEF = "分析开源仓库的提交历史与缺陷修复是否更常触碰测试";
  var STAGE_LABEL = { literature: "文献检索", idea: "假设收敛", experiment: "设计冻结",
                      run: "复现执行", figure: "结果图", paper: "写作槽位", closure: "闭环检查",
                      composition: "问题框定" };
  var SLOT_LABEL = { S0: "问题框定", S1: "文献检索", S1b: "综合矩阵", "S2-S3": "假设收敛",
                     S4: "设计冻结", S5: "复现执行", S5b: "证据判定", S6: "结果图",
                     "S8-S12": "写作槽位", "S13-S16": "闭环检查" };
  var $ = function (id) { return document.getElementById(id); };
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function svgEl(tag, attrs, text) {
    var n = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (var k in attrs) n.setAttribute(k, attrs[k]);
    if (text != null) n.textContent = text;
    return n;
  }
  function method(id) { return (DATA.methods || []).filter(function (m) { return m.id === id; })[0]; }
  function cur() { return method(state.method) || DATA.methods[0]; }
  function manualMethod(id) {
    state.method = id;
    state.autoApply = false;
    $("auto-apply").checked = false;
    state.sel = null;
    $("method").value = id;
    renderAll();
  }

  function layout(ids, perRow) {
    var pos = {}, W = 1080, nodeW = 190, nodeH = 66, gapX = (W - 40 - perRow * nodeW) / (perRow - 1);
    ids.forEach(function (id, i) {
      var row = Math.floor(i / perRow), col = i % perRow;
      var inRow = Math.min(perRow, ids.length - row * perRow);
      var rowW = inRow * nodeW + (inRow - 1) * gapX;
      var x0 = (W - rowW) / 2;
      pos[id] = { x: x0 + col * (nodeW + gapX), y: 40 + row * 150, w: nodeW, h: nodeH };
    });
    return pos;
  }

  function renderKpis() {
    var m = cur(), p = m.plan, e = p.epistemics;
    var covered = p.contracts.filter(function (c) { return c.covered; });
    var gates = covered.filter(function (c) { return c.gate; }).length;
    var items = [
      [covered.length, "覆盖要素", "该方法实际要跑的研究活动数；其余要素被方法论跳过，不是漏掉。"],
      [p.edges.length, "证据依赖边", "每条边=一个要素产出被另一个消费；顺序由它拓扑推导，不是拍脑袋。"],
      [e.min_independent_sources, "独立来源下限", "推论规则要求的最少独立证据来源；低于它结论签不了字（三角互证）。"],
      [gates, "治理门", "人签/自动门数量；门是不变层，方法不能改写。"]
    ];
    $("kpis").innerHTML = items.map(function (it) {
      return '<div class="kpi"><b>' + it[0] + '</b><span>' + it[1] + '</span><span class="why">' + esc(it[2]) + "</span></div>";
    }).join("");
  }

  function nodeIds() {
    var p = cur().plan;
    if (state.gran === "stage") {
      var seen = {}, ids = [];
      p.contracts.forEach(function (c) { if (c.covered && !seen[c.stage]) { seen[c.stage] = 1; ids.push(c.stage); } });
      return ids;
    }
    // Covered elements physically follow the derived order. Ghost elements are
    // appended afterwards; a badge alone must never be asked to explain order.
    return state.showGhost ? p.order.concat(CANON.filter(function (id) { return p.order.indexOf(id) < 0; })) : p.order;
  }
  function elemToStage() {
    var map = {};
    cur().plan.contracts.forEach(function (c) { map[c.element] = c.stage; });
    return map;
  }

  function renderGraph() {
    var m = cur(), p = m.plan, svg = $("graph");
    svg.innerHTML = "";
    var defs = svgEl("defs", {});
    var grad = svgEl("linearGradient", { id: "edgegrad", x1: "0", y1: "0", x2: "1", y2: "0" });
    grad.appendChild(svgEl("stop", { offset: "0", "stop-color": "#22d3ee" }));
    grad.appendChild(svgEl("stop", { offset: "1", "stop-color": "#e879f9" }));
    var arrow = svgEl("marker", { id: "depArrow", markerWidth: 9, markerHeight: 9, refX: 8, refY: 3, orient: "auto" });
    arrow.appendChild(svgEl("path", { d: "M0,0 L8,3 L0,6 Z", fill: "#22d3ee" }));
    defs.appendChild(arrow); defs.appendChild(grad); svg.appendChild(defs);

    var ids = nodeIds();
    var perRow = ids.length > 5 ? 5 : ids.length || 1;
    var pos = layout(ids, perRow);
    var e2s = elemToStage();
    var coveredElems = {}; p.contracts.forEach(function (c) { if (c.covered) coveredElems[c.element] = c; });
    var orderIdx = {}; p.order.forEach(function (e, i) { orderIdx[e] = i + 1; });

    // edges
    var edges = p.edges;
    if (state.gran === "element") {
      // Ghosts explain coverage, not dataflow. Drawing edges to skipped elements
      // creates crossing lines that imply dependencies the method does not use.
      edges = edges.filter(function (e) { return coveredElems[e.from] && coveredElems[e.to]; });
    } else {
      var seen = {}, mapped = [];
      edges.forEach(function (e) {
        var a = e2s[e.from], b = e2s[e.to];
        if (a && b && a !== b && !seen[a + ">" + b]) { seen[a + ">" + b] = 1; mapped.push({ from: a, to: b, port: e.port, why: e.why }); }
      });
      edges = mapped;
    }
    var outgoing = {}, incoming = {};
    edges.forEach(function (e) { outgoing[e.from] = (outgoing[e.from] || 0) + 1; incoming[e.to] = (incoming[e.to] || 0) + 1; });
    var outSeen = {}, inSeen = {};
    edges.forEach(function (e, edgeIndex) {
      var a = pos[e.from], b = pos[e.to];
      if (!a || !b) return;
      var outNo = outSeen[e.from] || 0, inNo = inSeen[e.to] || 0;
      outSeen[e.from] = outNo + 1; inSeen[e.to] = inNo + 1;
      var outRatio = (outNo + 1) / (outgoing[e.from] + 2);
      var inRatio = (inNo + 1) / (incoming[e.to] + 2);
      var sameRow = Math.abs(a.y - b.y) < 10;
      var d;
      if (sameRow && b.x > a.x) {
        var x1 = a.x + a.w, x2 = b.x;
        var skipped = Object.keys(pos).some(function (id) {
          var n = pos[id];
          return Math.abs(n.y - a.y) < 10 && n.x > x1 && n.x + n.w < x2;
        });
        if (skipped) {
          var skipLane = a.y + a.h + 22 + (edgeIndex % 4) * 10;
          d = "M" + (a.x + a.w * outRatio) + " " + (a.y + a.h) + " V" + skipLane +
              " H" + (b.x + b.w * inRatio) + " V" + (b.y + b.h);
        } else {
          var y1 = a.y + a.h * outRatio, y2 = b.y + b.h * inRatio;
          var midX = (x1 + x2) / 2 + ((edgeIndex % 3) - 1) * 8;
          d = "M" + x1 + " " + y1 + " H" + midX + " V" + y2 + " H" + x2;
        }
      } else if (sameRow) {
        var leftX = Math.max(4, Math.min(a.x, b.x) - 18 - (edgeIndex % 3) * 8);
        var rightX = Math.min(1112, Math.max(a.x + a.w, b.x + b.w) + 18 + (edgeIndex % 3) * 8);
        var laneY = a.y + a.h + 24 + (edgeIndex % 3) * 10;
        d = "M" + a.x + " " + (a.y + a.h * outRatio) + " H" + leftX + " V" + laneY + " H" + rightX + " V" + (b.y + b.h * inRatio) + " H" + (b.x + b.w);
      } else if (b.y > a.y) {
        var startX = a.x + a.w * outRatio, endX = b.x + b.w * inRatio;
        var lane = a.y + a.h + 22 + (edgeIndex % 4) * 10;
        d = "M" + startX + " " + (a.y + a.h) + " V" + lane + " H" + endX + " V" + b.y;
      } else {
        var startY = a.y + a.h * outRatio, endY = b.y + b.h * inRatio;
        var outerX = Math.min(1112, Math.max(a.x + a.w, b.x + b.w) + 20 + (edgeIndex % 3) * 10);
        d = "M" + (a.x + a.w) + " " + startY + " H" + outerX + " V" + endY + " H" + (b.x + b.w);
      }
      var path = svgEl("path", { d: d, "class": "edge", "marker-end": "url(#depArrow)" });
      var bothCovered = state.gran === "stage" ? true : (coveredElems[e.from] && coveredElems[e.to]);
      if (!bothCovered) path.setAttribute("class", "edge dim");
      svg.appendChild(path);
      if (state.showWhy && e.why) {
        var labelX = sameRow ? (a.x + a.w + b.x) / 2 : (a.x + a.w / 2 + b.x + b.w / 2) / 2;
        var labelY = sameRow ? a.y - 8 : (a.y + a.h + b.y) / 2;
        svg.appendChild(svgEl("text", { x: labelX, y: labelY, "class": "portlabel", "text-anchor": "middle" }, e.port));
      }
    });

    // nodes
    ids.forEach(function (id) {
      var P = pos[id];
      var contract = state.gran === "stage"
        ? p.contracts.filter(function (c) { return c.stage === id && c.covered; })[0]
        : coveredElems[id];
      var isHuman = contract && contract.human;
      var g = svgEl("g", { "class": "node" + (contract ? " covered" : " ghost") + (isHuman ? " human" : "") + (state.sel === id ? " sel" : ""), tabindex: 0 });
      g.appendChild(svgEl("rect", { "class": "box", x: P.x, y: P.y, width: P.w, height: P.h, rx: 12 }));
      var label = state.gran === "stage" ? (SLOT_LABEL[id] || id) : id;
      g.appendChild(svgEl("text", { x: P.x + P.w / 2, y: P.y + 28, "text-anchor": "middle" }, label));
      var sub = state.gran === "stage" ? id : (contract ? contract.stage : "跳过");
      g.appendChild(svgEl("text", { x: P.x + P.w / 2, y: P.y + 48, "class": "sub", "text-anchor": "middle" }, sub));
      var ord = state.gran === "stage" ? (p.contracts.filter(function (c) { return c.covered; }).findIndex(function (c) { return c.stage === id; }) + 1) : orderIdx[id];
      if (contract && ord) {
        g.appendChild(svgEl("circle", { "class": "ordbg", cx: P.x + P.w - 20, cy: P.y - 12, r: 11 }));
        g.appendChild(svgEl("text", { "class": "ord", x: P.x + P.w - 20, y: P.y - 8, "text-anchor": "middle" }, ord));
      }
      if (contract && contract.gate) {
        g.appendChild(svgEl("rect", { "class": "gatechip", x: P.x + 8, y: P.y - 24, width: 40, height: 16, rx: 5 }));
        g.appendChild(svgEl("text", { "class": "gatetext", x: P.x + 28, y: P.y - 13, "text-anchor": "middle" }, contract.gate));
      }
      g.addEventListener("click", function () { state.sel = id; renderGraph(); renderDrawer(); renderRuntimeContext(); });
      svg.appendChild(g);
    });
    var rows = Math.ceil(ids.length / perRow);
    svg.setAttribute("viewBox", "0 0 1120 " + (40 + rows * 150 + 20));
  }

  function renderInvariant() {
    $("invariant").style.display = state.showInv ? "" : "none";
    var inv = cur().plan.invariant;
    $("inv-gates").innerHTML = inv.human_gates.map(function (g) { return "<span>" + g + "</span>"; }).join("");
    var ports = [];
    (DATA.elements || []).forEach(function (e) { (e.outputs || []).forEach(function (o) { if (o.produces && ports.indexOf(o.produces) < 0) ports.push(o.produces); }); });
    $("inv-ports").innerHTML = ports.map(function (p) { return "<span>" + esc(p) + "</span>"; }).join("");
  }

  function renderDrawer() {
    var d = $("drawer");
    if (!state.sel) { d.className = "drawer"; d.innerHTML = ""; return; }
    var p = cur().plan;
    var c = state.gran === "stage"
      ? p.contracts.filter(function (x) { return x.stage === state.sel && x.covered; })[0]
      : p.contracts.filter(function (x) { return x.element === state.sel; })[0];
    if (!c) { d.className = "drawer"; return; }
    d.className = "drawer on";
    var why = (c.order_why || []).map(function (w) {
      return '<li>' + esc(w.constraint) + '<div class="cite">↳ ' + esc(w.citation) + "</div></li>";
    }).join("") || "<li>该要素无额外顺序约束（结构依赖见边）。</li>";
    d.innerHTML =
      "<h4>" + esc(state.sel) + ' <span class="tag cyan">' + esc(c.stage) + "</span>" +
      (c.gate ? ' <span class="tag amber">门 ' + esc(c.gate) + "</span>" : "") +
      (c.human ? ' <span class="tag red">人签</span>' : ' <span class="tag green">agent 可执行</span>') + "</h4>" +
      '<div class="grid">' +
      '<div class="dcard"><b>REQUIRES / 输入端口</b><p>' + (c.requires.length ? c.requires.map(esc).join("、") : "（起点，无上游）") + "</p></div>" +
      '<div class="dcard"><b>PRODUCES / 输出端口</b><p>' + c.produces.map(esc).join("、") + "</p></div>" +
      '<div class="dcard"><b>ROLE / 执行者</b><p>' + esc(c.role || c.executor || (c.human ? "human" : "agent")) + "</p></div>" +
      '<div class="dcard"><b>TASKS / 阶段任务</b><p>' + esc(c.tasks || "—") + "</p></div>" +
      '<div class="dcard"><b>CHECKS / 方法论检查</b><ul>' + (c.checks.length ? c.checks.map(function (x) { return "<li>" + esc(x) + "</li>"; }).join("") : "<li>—</li>") + "</ul></div>" +
      '<div class="dcard"><b>ORDER WHY / 顺序出处</b><ul>' + why + "</ul></div>" +
      "</div>" +
      (c.not_applicable_reason ? '<p class="whyline">跳过原因：' + esc(c.not_applicable_reason) + "</p>" : "");
  }

  function renderRuntimeContext() {
    var m = cur(), p = m.plan;
    var covered = p.contracts.filter(function (c) { return c.covered; });
    var selected = state.sel
      ? covered.filter(function (c) { return state.gran === "stage" ? c.stage === state.sel : c.element === state.sel; })[0]
      : covered[0];
    var host = $("runtime-context");
    if (!selected || !selected.execution_context) {
      host.innerHTML = "<h4>运行时方法约束</h4><p>该方法没有可预览的覆盖阶段。</p>";
      return;
    }
    var x = selected.execution_context;
    var ec = m.efficacy_contract || {};
    var efficacy = ec.inference_rule
      ? '<details class="method-efficacy"><summary>方法效力契约 · ' + esc(ec.purpose || "advisory") + '</summary><div class="ctx-grid">' +
        '<div class="dcard"><b>EVIDENCE / 证据与单位</b><p>' + esc(ec.canonical_evidence_form || "—") + '</p><p>' + esc(ec.independence_key || "—") + '</p></div>' +
        '<div class="dcard"><b>LICENSES / 可支持的结论</b><p>' + esc((ec.licenses || []).join("、") || "—") + '</p><p>' + esc(ec.scope_reason || "—") + '</p></div>' +
        '<div class="dcard"><b>PROVENANCE / 来源要求</b><p>' + esc((ec.required_provenance || []).join("、") || "—") + '</p><p>' + esc(Object.keys(ec.conditional_provenance || {}).join("、") || "无条件附加要求") + '</p></div>' +
        '<div class="dcard"><b>FLIP / 翻转与出口</b><p>' + esc((ec.flip_test || {}).condition || "—") + '</p><p>terminal: ' + esc(ec.terminal_mode || "—") + '</p></div>' +
        '</div><p>契约只做 advisory 许可检查；缺证据、独立单位或 provenance 时拒答，不创建 Claim。</p></details>'
      : "";
    host.innerHTML =
      "<h4>运行时方法约束 · " + esc(x.stage) + " / " + esc(x.role || "agent") + "</h4>" +
      "<p><b>任务：</b>" + esc(x.task || "—") + "</p>" +
      "<p><b>上下文 SHA-256：</b><code>" + esc(x.context_sha256) + "</code></p>" +
      efficacy +
      '<div class="ctx-grid">' +
      '<div class="dcard"><b>INFERENCE / 推论</b><p>' + esc(x.inference_rule || "—") + "</p></div>" +
      '<div class="dcard"><b>STOP / 停止规则</b><p>' + esc((x.iteration_rule || {}).detail || "—") + "</p></div>" +
      '<div class="dcard"><b>CANNOT SUPPORT / 不能支持</b><p>' + esc((x.cannot_support || []).join("；") || "—") + "</p></div>" +
      '<div class="dcard"><b>CONSTRAINTS / 方法论约束</b><ul>' + ((x.constraints || []).map(function (c) {
        return "<li>" + esc(c.constraint || c.id || JSON.stringify(c)) + "</li>";
      }).join("") || "<li>—</li>") + "</ul></div></div>" +
      '<div class="ctx-files"><span>method-context.json</span><span>method-check.json</span><span>method-support.json</span><span>method-stage-receipts.json</span></div>' +
      "<p>这里预览的是注册表生成的执行上下文，不冒充某次 run 的回执。真实运行会保存上述文件；检查和支撑判定均为 advisory，不改 Claim 或人工门。</p>";
  }

  function renderDynamicWorkflow() {
    var plans = cur().workflow_plans || {};
    var plan = plans[state.evidenceState];
    var host = $("dynamic-workflow");
    if (!plan) { host.innerHTML = "<h4>动态工作流</h4><p>该状态没有过程模型投影。</p>"; return; }
    var labels = {}, reused = {};
    plan.nodes.forEach(function (node) { labels[node.activity_id] = node.label; });
    (plan.reused || []).forEach(function (id) { reused[id] = true; });
    var waves = plan.waves.map(function (wave, index) {
      var parallel = wave.length > 1;
      return '<div class="wf-wave' + (parallel ? " is-parallel" : "") + '"><b>W' + (index + 1) + (parallel ? " · 并行" : "") + "</b>" +
        wave.map(function (id) {
          return '<span class="' + (reused[id] ? "is-reused" : "") + '">' + esc(labels[id] || id) + (reused[id] ? " · 复用" : "") + "</span>";
        }).join("") + "</div>";
    }).join("");
    var recovered = (plan.recovered || []).map(function (item) {
      return "<li>" + esc(item.activity) + " ← " + esc(item.reason) + "</li>";
    }).join("") || "<li>无补活动</li>";
    host.innerHTML = "<h4>证据状态 → 动态工作流 · " + esc(plan.composition) + "</h4>" +
      "<p>这里是由过程模型编译的<b>计划预览</b>，不是真实 run 回执。改变证据状态会改变补活动、复用、并行波次与停止条件。</p><p>plan_sha256: <code>" + esc(plan.plan_sha256 || "—") + "</code></p>" + waves +
      '<div class="ctx-grid"><div class="dcard"><b>RECOVERY / 缺口补救</b><ul>' + recovered + "</ul></div>" +
      '<div class="dcard"><b>PARALLEL / 并行波次</b><p>' + (plan.parallel_groups || []).length + " 组</p></div>" +
      '<div class="dcard"><b>UNSUPPORTED / 不支持端口</b><p>' + (plan.unsupported || []).length + " 个</p></div></div>" +
      "<p>标记为「复用」的活动直接消费已有端口，不重复执行；仍未注册的活动不会成功，人工门未批准或预算/循环上限耗尽会停。Claim/Closure 保持外部稳定层。</p>";
  }

  function renderCompare() {
    var sec = $("compare-sec"), cp = $("compare");
    if (state.compare === state.method) state.compare = "";
    cp.value = state.compare;
    [...cp.options].forEach(function (option) { option.disabled = option.value === state.method; });
    if (!state.compare) { sec.hidden = true; return; }
    sec.hidden = false;
    var a = cur(), b = method(state.compare);
    function col(m) {
      var p = m.plan;
      return '<div class="cmp"><h5><span class="tag magenta">' + esc(m.name_zh) + '</span><span class="tag cyan">' + esc(p.epistemics.inference_rule) + "</span></h5><ol>" +
        CANON.map(function (e) {
          var cov = p.order.indexOf(e) >= 0;
          return '<li class="' + (cov ? "" : "skip") + '">' + e + (cov ? "（" + (p.order.indexOf(e) + 1) + "）" : "·跳过") + "</li>";
        }).join("") + "</ol></div>";
    }
    $("compare-grid").innerHTML = col(a) + col(b);
    var ea = a.plan.epistemics, eb = b.plan.epistemics;
    var differences = [];
    if (ea.evidence_form.id !== eb.evidence_form.id) differences.push("证据形态");
    if (ea.inference_rule !== eb.inference_rule) differences.push("推论规则");
    if (a.plan.order.join(">") !== b.plan.order.join(">")) differences.push("覆盖与顺序");
    $("diffnote").innerHTML = "<b>本质差异：</b>" + esc(a.name_zh) + " 用「" + esc(ea.evidence_form.label) + "」按 <b>" + esc(ea.inference_rule) + "</b> 推论（≥" + ea.min_independent_sources + " 独立来源）；" +
      esc(b.name_zh) + " 用「" + esc(eb.evidence_form.label) + "」按 <b>" + esc(eb.inference_rule) + "</b>（≥" + eb.min_independent_sources + "）。" +
      (differences.length ? differences.join("、") + "不同 → 流程约束不同，而非模板不同。" : "当前证据形态、推论规则与覆盖顺序相同；差异主要体现在任务字段、检查项和报告要求。");
  }

  function renderExplain() {
    var e = cur().plan.epistemics;
    $("explain").innerHTML =
      '<div class="ex"><b>证据</b><p>只认「' + esc(e.evidence_form.label) + '」；摘要仅作线索。</p></div>' +
      '<div class="ex"><b>推论</b><p>' + esc(e.rule_detail) + '。</p></div>' +
      '<div class="ex"><b>顺序</b><p>端口依赖 + 方法论 citation，可导出复核。</p></div>' +
      '<div class="ex"><b>不变层</b><p>门与端口固定；方法只改覆盖与顺序。</p></div>';
  }

  function renderTags() {
    var e = cur().plan.epistemics;
    $("tag-rule").textContent = "推论 " + e.inference_rule;
    $("tag-form").textContent = e.evidence_form.label || e.evidence_form.id;
    $("canvas-title").textContent = cur().name_zh + " · " + (state.gran === "stage" ? "阶段序" : "要素序");
    $("method-out").textContent = cur().name_en || "";
  }

  function runCommands() {
    var id = cur().id;
    var topic = state.brief.trim() || "你的研究问题";
    var cli = 'python -m research_agent pipeline run --topic ' + JSON.stringify(topic) + ' --method ' + id + ' --language zh --dynamic-workflow';
    var plan = 'python -m research_agent workflow plan --brief ' + JSON.stringify(topic) + ' --method ' + id;
    var mcp = JSON.stringify({ tool: "research_run", arguments: { goal: topic, source: "real", method: id, flow_mode: "review", dynamic_workflow: true } }, null, 2);
    return { cli: cli, plan: plan, mcp: mcp };
  }
  function renderRunCmd() { var commands = runCommands(); $("run-cmd").textContent = "# 只读编译工作流：\n" + commands.plan + "\n\n# 动态执行：\n" + commands.cli + "\n\n# 或经 MCP（外部 agent）：\n" + commands.mcp; }
  function copyText(t) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(t).then(function () { return true; }).catch(function () { return false; });
    }
    var ta = document.createElement("textarea"); ta.value = t; document.body.appendChild(ta);
    ta.select(); var copied = false;
    try { copied = document.execCommand("copy"); } catch (e) {}
    ta.remove(); return Promise.resolve(copied);
  }

  // Mirror of method_registry.recommend_methods: registry selection_signals
  // (phrase+weight, substring match). Same data, same ranking as the backend.
  function scoreMethods(brief) {
    var lowered = String(brief || "").toLowerCase();
    var scored = [];
    DATA.methods.forEach(function (m) {
      var matched = [], score = 0;
      (m.selection_signals || []).forEach(function (s) {
        var p = String(s.phrase || "").toLowerCase();
        if (p && lowered.indexOf(p) >= 0) { score += parseInt(s.weight || 0, 10); matched.push(s.phrase); }
      });
      if (score) scored.push({ id: m.id, name_zh: m.name_zh, score: score, matched: matched });
    });
    scored.sort(function (a, b) { return (b.score - a.score) || (a.id < b.id ? -1 : 1); });
    var cands = scored.slice(0, 3);
    var status = (!cands.length || cands[0].score < state.minScore) ? "insufficient"
      : (cands.length > 1 && cands[0].score === cands[1].score) ? "ambiguous" : "ok";
    return { status: status, candidates: cands, proposed: status === "ok" ? cands[0].id : null };
  }

  function renderAdapt(apply) {
    var rec = scoreMethods(state.brief);
    var st = $("adapt-status");
    st.textContent = rec.status === "ok" ? "ok · 推荐 " + (method(rec.proposed) || {}).name_zh
      : rec.status === "ambiguous" ? "ambiguous · 并列不猜" : "insufficient · 信号不足不猜";
    st.className = "tag " + (rec.status === "ok" ? "green" : rec.status === "ambiguous" ? "amber" : "magenta");
    var html = rec.candidates.map(function (c) {
      var sig = state.showSignals
        ? '<div class="sig">' + c.matched.map(function (s) { return "<span>" + esc(s) + "</span>"; }).join("") + "</div>"
        : "";
      return '<div class="cand' + (c.id === state.method ? " on" : "") + '" data-m="' + c.id + '"><b>' + esc(c.name_zh) +
        '<span class="sc">匹配=' + c.score + "</span></b>" + sig + "</div>";
    }).join("");
    $("cands").innerHTML = html || '<div class="cand"><span class="none">没有匹配信号：不强行套用固定流程。请补充研究内容或手动选择方法。</span></div>';
    $("cands").querySelectorAll(".cand[data-m]").forEach(function (el) {
      el.onclick = function () { manualMethod(el.dataset.m); };
    });
    if (apply && state.autoApply && rec.proposed && rec.proposed !== state.method) {
      state.method = rec.proposed; $("method").value = rec.proposed; state.sel = null;
      renderAll();
    }
  }

  function loadReview() {
    return fetch("../data/orchestration-review.json", { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) {
        REVIEW_DATA = d;
        var report = d.report;
        var box = $("review-card");
        if (!report) { box.textContent = "没有本地方法绑定 run；不伪造自检结果。"; return; }
        var status = report.supported ? "supported · 一致" : "not_supported · 需改进";
        box.innerHTML =
          '<div class="meta"><span class="tag ' + (report.supported ? "green" : "magenta") + '">' + status + "</span>" +
          '<span class="tag cyan">' + esc(report.method) + "</span><span class=\"tag amber\">" + esc(d.source) + "</span></div>" +
          "<b>声明序（方法推导）</b><div class=\"orderline\">" + (report.declared_order || []).map(function (s) { return '<span class="stage">' + esc(s) + "</span>"; }).join("") + "</div>" +
          "<b>执行序（真实事件）</b><div class=\"orderline\">" + (report.executed_order || []).map(function (s) { return '<span class="stage ' + ((report.declared_order || []).indexOf(s) < 0 ? "bad" : "") + '">' + esc(s) + "</span>"; }).join("") + "</div>" +
          "<ul class=\"blockers\">" + (report.blockers || []).map(function (b) { return "<li>" + esc(b) + "</li>"; }).join("") + "</ul>" +
          '<div class="next"><b>下一步提案（默认拒绝自动改写）</b><br>' + esc(report.next_action || "—") + "</div>";
      })
      .catch(function (err) { $("review-card").textContent = "无法读取自检报告：" + err.message; });
  }

  function renderAll() {
    document.documentElement.style.setProperty("--speed", state.speed);
    renderTags(); renderKpis(); renderGraph(); renderInvariant(); renderDrawer(); renderRuntimeContext(); renderDynamicWorkflow(); renderCompare(); renderExplain(); renderRunCmd(); renderAdapt();
  }

  function download(name, mime, content) {
    var blob = new Blob([content], { type: mime });
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = name;
    document.body.appendChild(a); a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 200);
  }

  function bind() {
    var ms = $("method"), cp = $("compare");
    DATA.methods.forEach(function (m) {
      ms.add(new Option(m.name_zh + " · " + m.name_en, m.id));
      cp.add(new Option(m.name_zh, m.id));
    });
    ms.value = state.method; cp.value = state.compare;
    $("evidence-state").value = state.evidenceState;
    $("evidence-state").onchange = function (event) { state.evidenceState = event.target.value; renderDynamicWorkflow(); };
    ms.onchange = function () { manualMethod(ms.value); };
    cp.onchange = function () { state.compare = cp.value; renderCompare(); };
    $("gran").querySelectorAll("button").forEach(function (b) {
      b.onclick = function () {
        state.gran = b.dataset.g; state.sel = null;
        $("gran").querySelectorAll("button").forEach(function (x) { x.classList.toggle("on", x === b); });
        renderAll();
      };
    });
    $("speed").oninput = function (e) { state.speed = +e.target.value; $("speed-out").textContent = state.speed + "×"; document.documentElement.style.setProperty("--speed", state.speed); };
    $("sources").oninput = function (e) {
      state.sources = +e.target.value; $("sources-out").textContent = state.sources;
      // highlight whether the method's rule meets the chosen triangulation bar
      var need = cur().plan.epistemics.min_independent_sources;
      $("sources-out").textContent = state.sources + (state.sources > need ? "（高于方法下限" + need + "）" : "");
      renderKpis();
    };
    $("show-inv").onchange = function (e) { state.showInv = e.target.checked; renderInvariant(); };
    $("show-ghost").onchange = function (e) { state.showGhost = e.target.checked; state.sel = null; renderGraph(); };
    $("show-why").onchange = function (e) { state.showWhy = e.target.checked; renderGraph(); };
    $("rand").onclick = function () {
      var pick = DATA.methods[Math.floor(Math.random() * DATA.methods.length)];
      manualMethod(pick.id);
    };
    $("reset").onclick = function () {
      state = { method: DATA.methods[0].id, compare: "", gran: "element", speed: 1, sources: 1, showInv: true, showGhost: true, showWhy: false, sel: null,
                brief: DEFAULT_BRIEF, minScore: 3, autoApply: true, showSignals: true, evidenceState: "question_only" };
      ms.value = state.method; cp.value = ""; $("evidence-state").value = state.evidenceState; $("speed").value = 1; $("speed-out").textContent = "1×";
      $("sources").value = 1; $("sources-out").textContent = "";
      $("show-inv").checked = true; $("show-ghost").checked = true; $("show-why").checked = false;
      $("brief").value = DEFAULT_BRIEF; $("minscore").value = 3; $("minscore-out").textContent = "3";
      $("auto-apply").checked = true; $("show-signals").checked = true;
      $("gran").querySelectorAll("button").forEach(function (x) { x.classList.toggle("on", x.dataset.g === "element"); });
      renderAll();
    };
    $("exp-json").onclick = function () { download(cur().id + "-plan.json", "application/json", JSON.stringify(cur().plan, null, 2)); };
    $("exp-svg").onclick = function () {
      var clone = $("graph").cloneNode(true);
      clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
      var style = document.createElementNS("http://www.w3.org/2000/svg", "style");
      style.textContent = ".edge{fill:none;stroke:#22d3ee;stroke-width:2.2}.edge.dim{opacity:.25}.node rect.box{fill:#16233a;stroke:#22304a;stroke-width:1.4}.node.covered rect.box{stroke:#22d3ee;fill:rgba(34,211,238,.07)}.node.human rect.box{stroke:#f87171}.node text{fill:#e6edf7;font-size:14px;font-weight:700}.node text.sub{fill:#93a9c0;font-size:10px}.node .ord{fill:#0b1220;font-size:11px}.node circle.ordbg{fill:#22d3ee}.node.human circle.ordbg{fill:#f87171}.portlabel{fill:#5c7186;font-size:9.5px}.gatechip{fill:rgba(248,113,113,.12);stroke:#f87171}.gatetext{fill:#f87171;font-size:10px}";
      clone.insertBefore(style, clone.firstChild);
      download(cur().id + "-orchestration.svg", "image/svg+xml", new XMLSerializer().serializeToString(clone));
    };
    $("copy-cli").onclick = function () { copyText(runCommands().cli).then(function (ok) { flash(this, ok); }.bind(this)); };
    $("copy-mcp").onclick = function () { copyText(runCommands().mcp).then(function (ok) { flash(this, ok); }.bind(this)); };
    var briefTimer = null;
    $("brief").oninput = function (e) {
      state.brief = e.target.value;
      clearTimeout(briefTimer); briefTimer = setTimeout(function () { renderAdapt(true); }, 120);
    };
    $("minscore").oninput = function (e) { state.minScore = +e.target.value; $("minscore-out").textContent = state.minScore; renderAdapt(); };
    $("auto-apply").onchange = function (e) { state.autoApply = e.target.checked; renderAdapt(e.target.checked); };
    $("show-signals").onchange = function (e) { state.showSignals = e.target.checked; renderAdapt(); };
    $("recommend").onclick = function () { state.brief = $("brief").value; renderAdapt(true); };
    $("review-refresh").onclick = function () { loadReview(); };
    $("review-copy").onclick = function () {
      if (REVIEW_DATA && REVIEW_DATA.report) {
        copyText("编排自改进提案（" + REVIEW_DATA.report.method + "）：\n" +
          (REVIEW_DATA.report.blockers || []).join("\n") + "\n下一步：" + REVIEW_DATA.report.next_action)
          .then(function (ok) { flash(this, ok); }.bind(this));
      } else {
        flash(this, false, "无可复制报告");
      }
    };
  }
  function flash(btn, ok, emptyText) {
    var old = btn.textContent; btn.textContent = ok ? "已复制 ✓" : (emptyText || "复制失败");
    setTimeout(function () { btn.textContent = old; }, 900);
  }

  function reveal() {
    var io = new IntersectionObserver(function (es) { es.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); } }); }, { threshold: 0.1 });
    document.querySelectorAll(".reveal").forEach(function (n) { io.observe(n); });
  }

  fetch("../data/method-plans.json").then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then(function (d) {
      DATA = d; state.method = d.methods[0].id; state.brief = $("brief").value || DEFAULT_BRIEF;
      bind(); renderAll(); reveal(); loadReview();
    })
    .catch(function (err) {
      $("graph").innerHTML = '<text x="40" y="60" fill="#f87171" font-size="14">无法加载 method-plans.json：' + esc(err.message) + "。请先运行 python scripts/export_method_plans.py</text>";
    });
})();