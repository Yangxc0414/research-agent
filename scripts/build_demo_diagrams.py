"""Generate the current-system SVG projections used by the landing demo.

The diagrams are declarative presentation, not runtime artifacts. They express
execution semantics, not decorative boxes:

- method profiles select different activity paths over one reusable process model;
- solid dark edges are production/consumption dependencies;
- solid blue edges are read-only queries;
- solid red edges are implemented stops/default rejection;
- dashed teal edges are implemented feedback that changes the next action;
- dashed gray edges are roadmap;
- red bars are human gates, never flow edges.

Re-run after a mechanism changes:
    python scripts/build_demo_diagrams.py
"""

import re
from pathlib import Path
from html import escape

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "site" / "assets" / "diagrams"

STYLE = """
/* Legibility contract: every glyph is >= 14 design px, every label is centred
   on the box that owns it, and arrows start/end on box borders (see audit()). */
text{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;fill:#172033;dominant-baseline:central}
.title{font-size:26px;font-weight:800}.sub{font-size:15px;fill:#5b6472}.node{fill:#fff;stroke:#94a3b8;stroke-width:1.4}
.blue{fill:#eef2ff;stroke:#1d4ed8}.violet{fill:#f5f3ff;stroke:#7c3aed}
.teal{fill:#ecfdf5;stroke:#0f766e}.amber{fill:#fffbeb;stroke:#b45309}
.red{fill:#fef2f2;stroke:#b91c1c}.nt{font-size:20px;font-weight:700}.ns{font-size:15px;fill:#5b6472}
.edge{fill:none;stroke:#334155;stroke-width:2;marker-end:url(#arrow)}
.query{fill:none;stroke:#2563eb;stroke-width:2;marker-end:url(#arrow-blue)}
.reject{fill:none;stroke:#b91c1c;stroke-width:2.2;marker-end:url(#arrow-red)}
.feedback{fill:none;stroke:#0f766e;stroke-width:2.2;stroke-dasharray:7 5;marker-end:url(#arrow-ok)}
.road{fill:none;stroke:#94a3b8;stroke-width:2;stroke-dasharray:4 6;marker-end:url(#arrow-road)}
.elabel{font-size:14px;fill:#475569;font-weight:600}.flabel{font-size:14px;fill:#0f766e;font-weight:700}
.rlabel{font-size:14px;fill:#64748b;font-weight:700}.xlabel{font-size:14px;fill:#b91c1c;font-weight:700}
.qlabel{font-size:14px;fill:#2563eb;font-weight:700}.badge{font-size:13px;font-weight:800}
.ok{fill:#0f766e}.plan{fill:#64748b}.human{fill:#b91c1c}.gate{stroke:#b91c1c;stroke-width:4;stroke-linecap:round}.gate.auto{stroke:#0f766e}
.legend{font-size:14px;fill:#5b6472}.panel{fill:#f8fafc;stroke:#dbe3ee;stroke-width:1.2}
.lane{font-size:17px;font-weight:800;fill:#1d4ed8}.lane.explore{fill:#7c3aed}.lane.synth{fill:#0f766e}
"""


def defs():
    return """<defs>
<marker id="arrow" markerWidth="10" markerHeight="10" refX="8" refY="3" orient="auto"><path d="M0,0 L8,3 L0,6 Z" fill="#334155"/></marker>
<marker id="arrow-ok" markerWidth="10" markerHeight="10" refX="8" refY="3" orient="auto"><path d="M0,0 L8,3 L0,6 Z" fill="#0f766e"/></marker>
<marker id="arrow-road" markerWidth="10" markerHeight="10" refX="8" refY="3" orient="auto"><path d="M0,0 L8,3 L0,6 Z" fill="#94a3b8"/></marker>
<marker id="arrow-red" markerWidth="10" markerHeight="10" refX="8" refY="3" orient="auto"><path d="M0,0 L8,3 L0,6 Z" fill="#b91c1c"/></marker>
<marker id="arrow-blue" markerWidth="10" markerHeight="10" refX="8" refY="3" orient="auto"><path d="M0,0 L8,3 L0,6 Z" fill="#2563eb"/></marker>
</defs>"""


def svg(title, desc, width, height, body):
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" role="img" aria-labelledby="t d">'
            '<title id="t">%s</title><desc id="d">%s</desc><style>%s</style>%s%s</svg>' %
            (width, height, width, height, escape(title), escape(desc), STYLE, defs(), body))


FONT_FLOOR = 14.0
_BOXES = []


def _glyph_width(text, size):
    """Approximate rendered width: CJK ~1em, latin/digits ~0.56em."""
    return sum(size * (1.0 if ord(ch) > 0x2E80 else 0.56) for ch in str(text))


def fit_font(text, max_width, size, floor=FONT_FLOOR):
    """Largest size <= `size` that keeps `text` inside `max_width`, never below floor."""
    value = float(size)
    while value > floor and _glyph_width(text, value) > max_width:
        value -= 0.5
    return round(value, 1)


def _snap_point(px, py):
    """Project a point that landed inside a box onto its nearest border."""
    best = None
    for x, y, w, h in _BOXES:
        if x + 1 < px < x + w - 1 and y + 1 < py < y + h - 1:
            for distance, point in (
                (abs(px - x), (x, py)),
                (abs(px - (x + w)), (x + w, py)),
                (abs(py - y), (px, y)),
                (abs(py - (y + h)), (px, y + h)),
            ):
                if best is None or distance < best[0]:
                    best = (distance, point)
    return best[1] if best else (px, py)


def _fmt(value):
    """Whole coordinates stay integers so paths stay human-readable and stable."""
    return str(int(value)) if float(value).is_integer() else ("%g" % value)


def _path_points(d):
    """Track the current point through M/L/H/V commands of an SVG path."""
    points = []
    current = [0.0, 0.0]
    for command, args in re.findall(r"([MLHV])([^MLHV]*)", d):
        values = [float(n) for n in re.findall(r"-?[\d.]+", args)]
        if command in ("M", "L"):
            current = [values[0], values[1]]
        elif command == "H":
            current[0] = values[0]
        elif command == "V":
            current[1] = values[0]
        points.append((current[0], current[1]))
    return points


def _snap_path(d):
    """Snap the first and last point of an SVG path onto a box border."""
    points = _path_points(d)
    if not points:
        return d
    start = _snap_point(*points[0])
    d = re.sub(r"^M\s*-?[\d.]+[ ,]+-?[\d.]+",
               "M%s %s" % (_fmt(start[0]), _fmt(start[1])), d, count=1)
    last = re.search(r"([HVML])\s*(-?[\d.]+)(?:[ ,]+(-?[\d.]+))?\s*$", d)
    if last:
        end = _snap_point(*points[-1])
        command = last.group(1)
        if command == "H":
            tail = "H%s" % _fmt(end[0])
        elif command == "V":
            tail = "V%s" % _fmt(end[1])
        else:
            tail = "%s%s %s" % (command, _fmt(end[0]), _fmt(end[1]))
        d = d[:last.start()] + tail
    return d


def box(x, y, w, h, title, sub="", cls="node", gate=""):
    _BOXES.append((float(x), float(y), float(w), float(h)))
    cx = x + w / 2
    title_size = fit_font(title, w - 16, 20)
    if sub:
        sub_size = fit_font(sub, w - 16, 15)
        title_y, sub_y = y + h / 2 - 11, y + h / 2 + 11
    else:
        sub_size = 0
        title_y = y + h / 2
    parts = [
        '<rect x="%s" y="%s" width="%s" height="%s" rx="10" class="%s"/>' %
        (x, y, w, h, cls),
        '<text x="%s" y="%s" text-anchor="middle" dominant-baseline="central" font-size="%s" class="nt">%s</text>' %
        (cx, title_y, title_size, escape(title)),
    ]
    if sub:
        parts.append('<text x="%s" y="%s" text-anchor="middle" dominant-baseline="central" font-size="%s" class="ns">%s</text>' %
                     (cx, sub_y, sub_size, escape(sub)))
    if gate:
        gate_class = "gate auto" if gate in ("Q0", "Q1", "G3", "G4") else "gate"
        parts.append('<line x1="%s" y1="%s" x2="%s" y2="%s" class="%s"/>' %
                     (x + 10, y, x + w - 10, y, gate_class))
    return "".join(parts)


def badge(x, y, text, implemented=True):
    return '<text x="%s" y="%s" class="badge %s">%s</text>' % (
        x, y, "ok" if implemented else "plan", escape(text))


def edge(path, label="", lx=0, ly=0, kind="edge"):
    label_class = {
        "feedback": "flabel", "road": "rlabel", "reject": "xlabel", "query": "qlabel"
    }.get(kind, "elabel")
    snapped = _snap_path(path)
    label_svg = ""
    if label:
        size = fit_font(label, 300, 14)
        label_svg = ('<text x="%s" y="%s" class="%s" text-anchor="middle" '
                     'dominant-baseline="central" font-size="%s" '
                     'paint-order="stroke" stroke="#fff" stroke-width="4">%s</text>' %
                     (lx, ly, label_class, size, escape(label)))
    return '<path d="%s" class="%s"/>%s' % (snapped, kind, label_svg)


def audit_layout(name, body):
    """Static legibility audit: font floor, centred box text, arrow endpoints.

    Warnings are written next to each SVG so the layout contract stays checkable
    without rendering the figure in a browser.
    """
    warnings = []
    fonts = [float(value) for value in re.findall(r'font-size="([\d.]+)"', body)]
    too_small = sorted({value for value in fonts if value < FONT_FLOOR})
    if too_small:
        warnings.append("font-size below %.1f: %s" % (FONT_FLOOR, too_small))
    for match in re.finditer(r'<text ([^>]*)class="(nt|ns)"', body):
        attrs = match.group(1)
        if 'text-anchor="middle"' not in attrs or 'dominant-baseline="central"' not in attrs:
            warnings.append("box label not centred: %s" % match.group(0)[:80])
    for match in re.finditer(r'<path d="([^"]+)" class="(?:edge|query|reject|feedback|road)"', body):
        d = match.group(1)
        points = _path_points(d)
        if not points:
            continue
        for point in (points[0], points[-1]):
            px, py = point
            if not any(abs(px - x) < 2 and y - 2 <= py <= y + h + 2 or
                       abs(px - (x + w)) < 2 and y - 2 <= py <= y + h + 2 or
                       abs(py - y) < 2 and x - 2 <= px <= x + w + 2 or
                       abs(py - (y + h)) < 2 and x - 2 <= px <= x + w + 2
                       for x, y, w, h in _BOXES):
                warnings.append("arrow endpoint off box border: %s @ %s" % (d, point))
                break
        for p1, p2 in zip(points, points[1:]):
            x1, y1 = p1
            x2, y2 = p2
            for bx, by, bw, bh in _BOXES:
                if abs(x1 - x2) < 0.5:
                    crosses = (bx + 2 < x1 < bx + bw - 2 and
                               max(min(y1, y2), by + 2) < min(max(y1, y2), by + bh - 2))
                elif abs(y1 - y2) < 0.5:
                    crosses = (by + 2 < y1 < by + bh - 2 and
                               max(min(x1, x2), bx + 2) < min(max(x1, x2), bx + bw - 2))
                else:
                    crosses = False
                if crosses:
                    warnings.append("arrow segment crosses a box: %s through %s" % (d, (bx, by, bw, bh)))
                    break
    path = OUT / (name[:-4] + ".audit.txt")
    path.write_text(
        ("LAYOUT OK: %s — box labels centred, font >= %.1f, arrow endpoints on box borders\n"
         % (name, FONT_FLOOR)) if not warnings else
        "LAYOUT WARNINGS: %s\n%s\n" % (name, "\n".join(warnings)),
        encoding="utf-8",
    )
    return warnings


def legend(y):
    return ('<g class="legend">'
            '<line x1="30" y1="%d" x2="70" y2="%d" class="edge"/><text x="80" y="%d">前向 / 产出 / 消费</text>'
            '<line x1="250" y1="%d" x2="290" y2="%d" class="query"/><text x="300" y="%d">只读查询</text>'
            '<line x1="410" y1="%d" x2="450" y2="%d" class="reject"/><text x="460" y="%d">默认拒绝 / 停止</text>'
            '<line x1="620" y1="%d" x2="660" y2="%d" class="feedback"/><text x="670" y="%d">已接通反馈</text>'
            '<line x1="820" y1="%d" x2="860" y2="%d" class="road"/><text x="870" y="%d">roadmap</text>'
            '<line x1="1000" y1="%d" x2="1030" y2="%d" stroke="#b91c1c" stroke-width="4"/><text x="1035" y="%d">人工门</text>'
            '<line x1="1100" y1="%d" x2="1130" y2="%d" stroke="#0f766e" stroke-width="4"/><text x="1135" y="%d">自动门</text>'
            '</g>' % (y, y, y + 4, y, y, y + 4, y, y, y + 4, y, y, y + 4, y, y, y + 4, y, y, y + 4, y, y, y + 4))


def process_loop():
    b = [
        '<text x="30" y="30" class="title">① 一个过程模型，多种研究路径</text>',
        '<text x="30" y="52" class="sub">方法不复制一套固定流程；它选择活动组合、端口依赖、并行波次、循环与停止条件。</text>',
        box(30, 80, 220, 64, "研究 brief + 证据状态", "问题 / 数据 / 已有产物", "blue"),
        box(300, 80, 250, 64, "方法 profile", "确认式 / 探索式 / 综合式", "violet"),
        box(600, 80, 270, 64, "过程模型编译器", "活动 DAG · 缺口补救 · 有界循环", "violet"),
        box(920, 80, 250, 64, "工作流运行时", "并行波次 / 人工门停点", "teal"),
        edge("M250 112 H300"), edge("M550 112 H600"), edge("M870 112 H920"),
        '<rect x="30" y="170" width="1140" height="430" rx="12" class="panel"/>',
        '<text x="50" y="198" class="lane">验证式 · 受控 / 准实验 / 基准 / 迭代 ML</text>',
    ]
    confirmatory = [
        (50, "证据地图", "来源 / span", ""),
        (235, "假设 + 选择", "否证条件", "G1"),
        (420, "研究设计", "判别式协议", "G2"),
        (605, "执行 + EA", "过程 / 指纹", ""),
        (790, "Claim", "推论规则 + 人签", "S5b"),
        (975, "写作 / 闭包", "审计 / 外部 CLI", "G5"),
    ]
    for x, title, sub, gate in confirmatory:
        b.append(box(x, 220, 155, 64, title, sub, "teal" if title in ("执行 + EA", "Claim") else "node", gate))
    for x in (205, 390, 575, 760, 945):
        b.append(edge("M%s 252 H%s" % (x, x + 30)))
    b.append('<text x="50" y="332" class="lane explore">探索式 · 仓库挖掘 / 案例 / 调查 / 设计科学 / 行动研究</text>')
    exploratory = [
        (50, "研究问题", "范围 / 约束", ""),
        (235, "研究设计", "数据收集协议", "G2"),
        (420, "证据生产", "仓库 / 访谈 / 制品", ""),
        (605, "事后假设", "显式 post-hoc", ""),
        (790, "发现 / 判定", "方法特定推论", ""),
        (975, "写作", "探索性表达", ""),
    ]
    for x, title, sub, gate in exploratory:
        b.append(box(x, 354, 155, 64, title, sub, "violet" if title in ("证据生产", "事后假设") else "node", gate))
    for x in (205, 390, 575, 760, 945):
        b.append(edge("M%s 386 H%s" % (x, x + 30)))
    b.append('<text x="50" y="466" class="lane synth">综合式 · SLR / 文献综述</text>')
    synthesis = [
        (50, "检索协议", "数据库 / 日期", ""),
        (235, "来源语料", "全文 / 排除", "Q0"),
        (420, "综合矩阵", "主题 × 来源", ""),
        (605, "稿件草稿", "证据地图", ""),
        (790, "Claim / Closure", "当前通道不支持", ""),
    ]
    for x, title, sub, gate in synthesis:
        b.append(box(x, 488, 155, 64, title, sub, "red" if title == "Claim / Closure" else "teal", gate))
    for x in (205, 390, 575):
        b.append(edge("M%s 520 H%s" % (x, x + 30)))
    b.append(edge("M760 520 H790", kind="reject"))
    b += [
        '<text x="50" y="584" class="sub">同一活动可复用；差异在端口与约束。非统计方法缺少 Claim/Closure 通道时显式停，不伪造数值结论。</text>',
        '<rect x="30" y="610" width="1140" height="200" rx="12" class="panel"/>',
        '<text x="50" y="636" class="lane synth">反馈回指 · 3 环改变生成，2 环产生回执/提案；不自动跨人工门</text>',
    ]
    feedback_rows = [
        ("Claim 否证", "新假设", "T6b 携带已执行否证条件", "t6b_falsification"),
        ("写作评审", "候选修订", "verdict 降权 / 重写", "belief_revision"),
        ("证据状态", "第二视角", "同质化强制换轴", "homogeneity"),
        ("Closure stale", "证据复验", "锁导出并回指复验", "lineage_reverify"),
        ("运行事件", "方法 profile", "conformance 提案 · 默认拒绝自动重排", "orchestration_review"),
    ]
    for index, (source, target, detail, loop_id) in enumerate(feedback_rows):
        y = 650 + index * 30
        b.append(box(50, y, 180, 28, source, "", "node"))
        b.append(edge("M230 %d H300" % (y + 14), kind="feedback"))
        b.append(box(300, y, 180, 28, target, "", "node"))
        b.append('<text x="510" y="%d" class="elabel">%s</text>' % (y + 16, escape(detail)))
        b.append(badge(950, y + 16, loop_id))
    b += [
        legend(830),
        '<text x="30" y="864" class="sub">动态路径已执行；经典 pipeline 保留兼容。方法推荐、检查与 conformance 是 advisory，G1/G2/S5b/G5 仍由人签。</text>',
    ]
    return svg(
        "一个过程模型，多种研究路径",
        "方法 profile 选择确认式、探索式或综合式活动路径；工作流运行时按证据状态编译 DAG，五条反馈在独立面板中回指目标活动，人工门保持稳定。",
        1200, 880, "".join(b),
    )


def memory_admission():
    b = [
        '<text x="30" y="30" class="title">② 类型化记忆与学习证据准入</text>',
        '<text x="30" y="52" class="sub">准入、投影、注入是三件事；严格策略拒绝与 stale 阻断已实现，默认 store_all 保持现状。</text>',
        box(30, 120, 200, 68, "新经验 / 修复", "run / review / failure", "blue"),
        box(300, 105, 280, 98, "MemoryWritePort", "四策略：全存 / 全不存 / 重放后存 / 独立验证后存", "teal"),
        box(660, 120, 240, 68, "类型化记忆图谱", "12 类节点 · 9 类关系", "violet"),
        box(970, 120, 200, 68, "预算化记忆包", "只读投影", "blue"),
        edge("M230 154 H300", "候选经验", 265, 144),
        edge("M580 154 H660", "准入通过", 620, 144),
        edge("M900 154 H970", "投影", 935, 144),
        box(300, 270, 280, 70, "拒绝 / 不写入", "严格策略未过 · 保留负结果", "red"),
        edge("M440 203 V270", "未过准入", 455, 242, "reject"),
        box(970, 270, 200, 70, "stale / 拒绝注入", "来源哈希过期", "red"),
        edge("M1070 188 V270", "读时校验", 1090, 232, "reject"),
        box(660, 270, 240, 70, "S2 / S4 消费", "显式 --memory-pack", "teal"),
        edge("M1000 188 V240 H930 V305 H900", "校验通过 · 显式注入", 850, 240, "query"),
        '<rect x="30" y="385" width="1140" height="92" rx="12" class="panel"/>',
        '<text x="50" y="412" class="lane">当前真实边界</text>',
        '<text x="50" y="438" class="sub">已实现：准入策略、来源哈希、记忆图谱、pack 投影与过期检查。未测：跨任务收益与默认注入策略；其余存储写入收敛仍 roadmap。</text>',
        '<text x="50" y="460" class="sub">因此图上只画「已接通的机制」，不画「记忆一定让研究更好」。</text>',
        legend(520),
    ]
    return svg(
        "类型化记忆与学习证据准入",
        "新经验经准入策略写入图谱并投影为记忆包；未过准入默认拒绝，哈希过期拒绝注入；S2/S4 只有显式开启 memory-pack 才消费。",
        1200, 550, "".join(b),
    )


def delegation_loop():
    b = [
        '<text x="30" y="30" class="title">③ 科研持续委托闭环</text>',
        '<text x="30" y="52" class="sub">授权约束执行；撤销是硬停止。已实现的是多轮单次委托，不是常驻自主科研。</text>',
        box(30, 80, 420, 62, "研究目标与授权范围", "scope / 数据集 / seeds / 有效期 / 次数", "violet"),
        box(900, 80, 270, 62, "目标撤销 / 失效", "立即停止 · 不续跑", "red"),
        edge("M450 111 H900", "越界 / 撤销", 675, 101, "reject"),
    ]
    nodes = [
        (30, 210, "01 识别触发", "waitpoint 事件"),
        (250, 210, "02 相关性检查", "程序快层 · 默认拒绝"),
        (470, 210, "03 委托候选上下文", "链式召回 / 记忆"),
        (690, 210, "04 方案与审批准备", "证据 / 收益 / 风险"),
        (910, 210, "05 获批后执行", "autopilot 单次委托"),
        (910, 360, "06 核验结果", "回执 / 哈希核验"),
        (690, 360, "07 更新并继续", "事件账本 / 标 acted"),
    ]
    for x, y, title, sub in nodes:
        b.append(box(x, y, 190, 66, title, sub, "teal" if title.startswith(("05", "06", "07")) else "blue"))
    for x1, x2 in ((220, 250), (440, 470), (660, 690)):
        b.append(edge("M%s 243 H%s" % (x1, x2)))
    b.append(edge("M880 243 H910", "policy 允许", 895, 200))
    b.append(edge("M1005 276 V360"))
    b.append(edge("M910 393 H880"))
    b.append(edge("M690 393 H620 V300 H125 V276", "目标未达成 → 下一次 run 再检查", 405, 312, "feedback"))
    b.append(badge(290, 342, "waitpoints 0.2.0 · 事件仅作数据"))
    b.append(edge("M240 142 V190 H1005 V210", "授权范围约束", 620, 182))
    b.append(box(250, 360, 330, 66, "常驻触发器 / 守护进程", "自动定时与静默执行", "node"))
    b.append(edge("M415 360 V320 H10 V243 H30", "常驻循环", 120, 330, "road"))
    b.append(badge(270, 452, "roadmap · 无常驻进程", False))
    b.append(legend(510))
    b.append('<text x="30" y="560" class="sub">当前是「多轮单次委托 + 显式事件账本」；下一次 run 消费相关事件。不是常驻自主科研循环。</text>')
    return svg(
        "科研持续委托闭环",
        "授权范围约束执行，撤销立即停止；waitpoint 相关性检查、事件账本和下一次 run 消费已接通，常驻触发器仍为 roadmap。",
        1200, 590, "".join(b),
    )


def execution_routing():
    b = [
        '<text x="30" y="30" class="title">④ 执行面与路由：真实三面，不画虚构进程池</text>',
        '<text x="30" y="52" class="sub">只读查询不是反馈；慢层语义过滤、统一端口分派和外部监督仍为 roadmap。</text>',
        box(30, 110, 160, 62, "触发事件", "CI / waitpoint / 评审", "node"),
        box(230, 110, 170, 62, "快层程序过滤", "scope / 默认拒绝", "blue"),
        box(650, 110, 190, 62, "协调 / 路由", "不执行 · 不分派池", "blue"),
        edge("M190 141 H230"), edge("M400 141 H650", "当前路径", 525, 131),
        box(440, 225, 170, 62, "慢层语义过滤", "模型判候选 · roadmap", "node"),
        badge(440, 212, "roadmap · 未实现", False),
        # The slow-layer → port-dispatch roadmap link is carried by the badge
        # above the node; drawing it as an edge would necessarily cut through
        # the three real receipt edges entering the human gate.
        box(910, 95, 260, 92, "ExecPort 注册表", "inprocess / bridge / host_agent", "teal"),
        edge("M840 141 H910", "登记 / 查询", 875, 131, "query"),
        box(910, 245, 260, 78, "路由经端口分派", "统一 dispatch / 新执行面接入", "node"),
        edge("M1040 187 V245", "尚未实现", 1060, 222, "road"),
        badge(930, 350, "roadmap · 现有 dispatch 不变", False),
        box(120, 300, 210, 76, "inprocess", "平台 Python 3.8 · 确定性本地计算", "teal"),
        box(410, 300, 210, 76, "bridge", "Harness² Python 3.12 独立桥进程", "teal"),
        box(700, 300, 210, 76, "host_agent", "Qoder / Claude / Codex / Zcode", "teal"),
        edge("M700 172 V195 H225 V300", "现有直接调用", 485, 186),
        edge("M745 172 V210 H640 V338 H620"),
        edge("M790 172 V270 H805 V300"),
        box(120, 445, 790, 66, "独立外部监督", "监控实质进展 / 目标偏离（不是进程存活）", "amber"),
        edge("M300 445 V376", "未实现", 320, 426, "road"),
        box(950, 445, 220, 66, "人", "门禁 / 验收 / 采纳", "red", "G1/G2/S5b/G5"),
        edge("M330 350 H370 V430 H1060 V445", "结果 / 回执", 880, 422),
        edge("M620 350 H650 V415 H1080 V445"),
        edge("M910 350 H930 V400 H1100 V445"),
        legend(555),
    ]
    return svg(
        "执行面与路由架构",
        "事件经快层程序过滤到协调器；ExecPort 登记三个真实执行面，登记查询是只读依赖；慢层语义过滤、统一端口分派和外部监督仍为 roadmap，人只在门禁和验收交互。",
        1200, 590, "".join(b),
    )


def two_loops():
    b = [
        '<text x="30" y="30" class="title">⑤ 两条循环：可信执行已落地，能力增益未证明</text>',
        '<text x="30" y="52" class="sub">内层回答“这次结论是否可信”；外层回答“方法改动是否让下一次研究更好”。</text>',
        '<rect x="30" y="80" width="1140" height="235" rx="12" class="panel"/>',
        '<text x="50" y="108" class="lane">内层 · 统计 / 实证方法</text>',
        box(50, 135, 170, 64, "冻结协议", "G2", "node", "G2"),
        box(270, 135, 170, 64, "RunCapsule/EA", "过程 / 指纹", "teal"),
        box(490, 135, 170, 64, "推论检查", "method support", "violet"),
        box(710, 135, 170, 64, "人签 Claim", "S5b", "node", "S5b"),
        box(930, 135, 210, 64, "Closure / Lineage", "G5 · stale 传播", "teal", "G5"),
        edge("M220 167 H270"), edge("M440 167 H490"), edge("M660 167 H710"), edge("M880 167 H930"),
        edge("M1035 199 V230 H355 V199", "上游变更 → 复验", 720, 222, "feedback"),
        box(490, 245, 410, 52, "SLR / 案例 / 调查等", "有活动 DAG；缺专用 Claim/Closure 通道时 needs_evidence", "red"),
        '<rect x="30" y="345" width="1140" height="235" rx="12" class="panel"/>',
        '<text x="50" y="373" class="lane explore">外层 · 受治理自改进控制面</text>',
        box(50, 400, 170, 64, "判定与来源产物", "总线只读 · 环直接观察", "blue"),
        box(270, 400, 170, 64, "Feedback 提案", "typed constraint", "violet"),
        box(490, 400, 170, 64, "默认拒绝门", "不自动改方法", "red"),
        box(710, 400, 170, 64, "人采纳 / 拒绝", "reason + scope", "node", "HUMAN"),
        box(930, 400, 210, 64, "版本 / 回滚点", "候选 / 租约", "teal"),
        edge("M220 432 H270"), edge("M440 432 H490"), edge("M660 432 H710"), edge("M880 432 H930"),
        box(710, 510, 210, 52, "held-out 研究任务", "跨任务增益 · roadmap"),
        edge("M575 464 V536 H710", kind="road"),
        edge("M815 510 V464", kind="road"),
        badge(930, 548, "roadmap · 跨任务收益未证明", False),
        legend(610),
        '<text x="30" y="644" class="sub">机制接通 ≠ 效果提升。当前能证明判定被消费、失效会传播、候选受人控；不能证明研究质量已经提高。</text>',
    ]
    return svg(
        "两条循环：可信执行已落地，能力增益未证明",
        "内层统计方法具有 RunCapsule/EA/人签 Claim/Closure 路径，非统计方法显式缺少闭合通道；外层判定总线、反馈提案、默认拒绝、人采纳和回滚点已实现，但 held-out 能力增益仍为 roadmap。",
        1200, 670, "".join(b),
    )


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    builders = {
        "01-process-loop.svg": process_loop,
        "02-memory-admission.svg": memory_admission,
        "03-delegation-loop.svg": delegation_loop,
        "04-execution-routing.svg": execution_routing,
        "05-two-loops.svg": two_loops,
    }
    for name, builder in builders.items():
        del _BOXES[:]  # each diagram owns an independent box registry
        body = builder()
        warnings = audit_layout(name, body)
        (OUT / name).write_text(body + "\n", encoding="utf-8")
        print("wrote", (OUT / name).relative_to(ROOT),
              "OK" if not warnings else "%d warnings" % len(warnings))


if __name__ == "__main__":
    main()
