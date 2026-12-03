import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "apps" / "web" / "src"
COMP = (WEB / "components" / "FlowDemo.tsx").read_text(encoding="utf-8")
PANEL = (WEB / "components" / "ContextPanel.tsx").read_text(encoding="utf-8")
TYPES = (WEB / "domain" / "types.ts").read_text(encoding="utf-8")
STORE = (WEB / "state" / "workspaceStore.ts").read_text(encoding="utf-8")


class FlowDemoTest(unittest.TestCase):
    def test_registered_as_default_tab(self):
        self.assertIn('"ese" | "flow"', TYPES)
        self.assertIn('{ id: "flow", label: "演示流程" }', PANEL)
        self.assertIn('tab === "flow" && <FlowDemo key={task.id} selectedMethodId={runtimeMethod}', PANEL)
        self.assertIn('contextTab: "flow"', STORE)

    def test_demo_never_writes_or_fakes_a_signature(self):
        self.assertIn("useState", COMP)
        self.assertIn("不代签", COMP)
        self.assertIn("不执行实验", COMP)
        self.assertIn("no fixed nine-stage fallback", COMP)
        self.assertNotIn("previewDemoClaim", COMP)
        self.assertNotIn("signClaim", COMP)
        self.assertNotIn("signature.json", COMP)

    def test_human_gates_remain_visible_on_session_stages(self):
        self.assertIn("const GATE_FOR_STAGE", COMP)
        self.assertIn('"S2–S3": "G1"', COMP)
        self.assertIn("S4: \"G2\"", COMP)
        self.assertIn("S5b: \"S5b\"", COMP)
        self.assertIn('"S13–S16": "G5"', COMP)
        self.assertIn("{gate ? <span className=\"flow-stage-gate\">{gate}</span> : null}", COMP)

    def test_stage_list_is_derived_not_a_fixed_nine_stage_template(self):
        self.assertIn("buildMethodFlow", COMP)
        self.assertIn("demoStagePlan(currentMessages)", COMP)
        self.assertIn("methodForTask(selectedTask, registry)", COMP)
        self.assertNotIn("const STAGES =", COMP)

    def test_method_required_and_session_path_are_distinct(self):
        self.assertIn("METHOD REQUIRED", COMP)
        self.assertIn("SESSION PATH", COMP)
        self.assertIn("ADVISORY · 不改门禁", COMP)
        self.assertNotIn("已签 · DEMO", COMP)

    def test_progress_comes_from_real_session_tags_and_player_state(self):
        self.assertIn("${sessionStageIds.length} 个会话阶段", COMP)
        self.assertIn("{stageTurns.length} 条", COMP)
        self.assertIn("playerStageId === stageId", COMP)
        self.assertIn("actions.focusStage(stageId)", COMP)


if __name__ == "__main__":
    unittest.main()
