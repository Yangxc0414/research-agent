import io
import json
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from research_agent import cli
from research_agent.workflow_orchestration import (
    EvidenceState,
    StageResult,
    WorkflowError,
    WorkflowNode,
    WorkflowPlan,
    compile_workflow,
    execute_workflow,
    load_process_model,
)


class ProcessModelTest(unittest.TestCase):
    def setUp(self):
        self.model = load_process_model()
        self.registry_path = Path(__file__).resolve().parents[1] / "modules" / "method-registry" / "registry.json"
        self.registry = json.loads(self.registry_path.read_text(encoding="utf-8"))

    def test_confirmatory_recovers_missing_evidence_and_human_gates(self):
        state = EvidenceState(ports={"research_question": "Does X improve Y?"})
        plan = compile_workflow(
            "controlled-experiment", state, process_model=self.model,
            registry=self.registry, max_cycles=3,
        )
        ids = {node.activity_id for node in plan.nodes}
        self.assertTrue({"retrieve_sources", "synthesize_sources", "frame_hypothesis", "select_hypothesis"} <= ids)
        self.assertTrue(plan.recovered)
        hypothesis = next(node for node in plan.nodes if node.activity_id == "frame_hypothesis")
        self.assertIn("evidence_map", hypothesis.requires)
        self.assertIn("select_hypothesis", [node.activity_id for node in plan.nodes if node.human and node.gate == "G1"])

    def test_exploratory_design_and_retrieval_form_parallel_wave(self):
        state = EvidenceState(ports={"research_question": "How do repositories evolve?"})
        plan = compile_workflow(
            "repository-mining", state, process_model=self.model,
            registry=self.registry, max_cycles=3,
        )
        first_wave = set(plan.waves[0])
        self.assertIn("design_study", first_wave)
        self.assertIn("retrieve_sources", first_wave)
        self.assertTrue(any(set(group) == {"design_study", "retrieve_sources"} for group in plan.parallel_groups))
        hypothesis = next((node for node in plan.nodes if node.activity_id == "frame_hypothesis"), None)
        if hypothesis:
            self.assertIn("run_evidence", hypothesis.requires)
            self.assertTrue(hypothesis.facts.get("post_hoc_hypothesis"))

    def test_slr_uses_synthesis_without_fabricating_empirical_claim(self):
        state = EvidenceState(ports={"research_question": "What is known about X?"})
        plan = compile_workflow(
            "systematic-literature-review", state, process_model=self.model,
            registry=self.registry,
        )
        ids = {node.activity_id for node in plan.nodes}
        self.assertIn("draft_manuscript", ids)
        self.assertNotIn("collect_evidence", ids)
        self.assertNotIn("sign_claim", ids)
        manuscript = next(node for node in plan.nodes if node.activity_id == "draft_manuscript")
        self.assertEqual(manuscript.requires, ["evidence_map"])

    def test_unbound_process_still_leaves_closure_external(self):
        plan = compile_workflow("unbound", EvidenceState(ports={"research_question": "Q"}), process_model=self.model, registry=self.registry)
        ids = {node.activity_id for node in plan.nodes}
        self.assertNotIn("close_export", ids)
        self.assertNotIn("learn_feedback", ids)

    def test_existing_outputs_are_reused(self):
        state = EvidenceState(
            ports={"research_question": "Q", "source_corpus": {"hits": ["S-1"]}},
            facts={"coverage_saturated": True},
        )
        plan = compile_workflow("repository-mining", state, process_model=self.model, registry=self.registry)
        self.assertIn("retrieve_sources", plan.reused)

    def test_human_gate_is_never_reused_from_existing_ports(self):
        state = EvidenceState(ports={"research_question": "Q", "selected_hypothesis": {"idea_id": "H1"}})
        plan = compile_workflow("controlled-experiment", state, process_model=self.model, registry=self.registry)
        gate = next(node for node in plan.nodes if node.human and node.gate == "G1")
        self.assertNotIn(gate.activity_id, plan.reused)

    def test_cli_plan_compiles_without_executing_handlers(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = cli.main([
                "workflow", "plan", "--brief", "Does X improve Y?",
                "--method", "controlled-experiment", "--max-cycles", "2",
            ])
        self.assertEqual(code, 0)
        payload = json.loads(buffer.getvalue())
        self.assertEqual(payload["method"], "controlled-experiment")
        self.assertTrue(payload["recovered"])
        self.assertTrue(payload["waves"])

    def test_invalid_process_model_is_rejected(self):
        payload = json.loads(json.dumps(self.model))
        payload["activities"][1]["produces"] = ["research_question"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "process.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaises(WorkflowError):
                load_process_model(path)


class WorkflowExecutorTest(unittest.TestCase):
    def _node(self, activity_id, produces, requires=None, gate="", human=False, loop=None):
        return WorkflowNode(
            activity_id=activity_id,
            stage="S1",
            label=activity_id,
            requires=list(requires or []),
            produces=list(produces),
            human=human,
            gate=gate,
            loop=loop,
            validation="",
        )

    def _plan(self, nodes, state=None, max_cycles=3):
        from research_agent.workflow_orchestration import _topological_waves

        by_id = {node.activity_id: node for node in nodes}
        producers = {port: node.activity_id for node in nodes for port in node.produces}
        for node in nodes:
            node.dependencies = sorted({producers[port] for port in node.requires if port in producers and producers[port] != node.activity_id})
        waves = _topological_waves(nodes)
        return WorkflowPlan(
            method_id="test",
            composition="test",
            profile={},
            nodes=nodes,
            waves=waves,
            parallel_groups=[wave for wave in waves if len(wave) > 1],
            reused=[],
            recovered=[],
            unsupported=[],
            max_cycles=max_cycles,
            initial_state=state or EvidenceState(),
        )

    def test_independent_handlers_really_run_in_parallel(self):
        nodes = [self._node("a", ["A"]), self._node("b", ["B"])]
        thread_ids = {}
        lock = threading.Lock()

        def handler(name):
            def run(_context):
                with lock:
                    thread_ids[name] = threading.get_ident()
                time.sleep(0.03)
                return StageResult(outputs={name: name})
            return run

        receipt = execute_workflow(self._plan(nodes), {"a": handler("A"), "b": handler("B")}, max_workers=2)
        self.assertEqual(receipt.status, "completed")
        self.assertEqual(len(receipt.plan.to_dict()["plan_sha256"]), 64)
        complete = next(event for event in receipt.events if event["kind"] == "stage_complete")
        self.assertEqual(len(complete["output_sha256"]["A"]), 64)
        self.assertEqual(len(set(thread_ids.values())), 2)
        self.assertEqual(receipt.parallel_groups, [["a", "b"]])

    def test_coverage_loop_is_bounded_and_stops_on_saturation(self):
        node = self._node("retrieve", ["corpus"], loop={"kind": "coverage", "max_cycles": 3})
        calls = []

        def handler(_context):
            calls.append(len(calls) + 1)
            return StageResult(
                outputs={"corpus": {"attempt": len(calls)}},
                facts={"coverage_saturated": len(calls) >= 2},
            )

        receipt = execute_workflow(
            self._plan([node], EvidenceState(facts={"budget_remaining": 3})),
            {"retrieve": handler},
        )
        self.assertEqual(receipt.status, "completed")
        self.assertEqual(len(calls), 2)
        self.assertEqual(sum(1 for event in receipt.events if event["kind"] == "stage_repeat"), 1)

    def test_human_gate_blocks_downstream_but_not_independent_work(self):
        nodes = [
            self._node("frame", ["candidates"]),
            self._node("select", ["selected"], ["candidates"], gate="G1", human=True),
            self._node("design", ["design"], ["selected"]),
            self._node("figure", ["figure"]),
        ]
        receipt = execute_workflow(
            self._plan(nodes),
            {
                "frame": lambda _ctx: StageResult(outputs={"candidates": ["H1"]}),
                "figure": lambda _ctx: StageResult(outputs={"figure": "FIG"}),
            },
        )
        self.assertEqual(receipt.status, "needs_human")
        self.assertIn("figure", receipt.completed)
        self.assertNotIn("design", receipt.completed)
        self.assertIn("select", receipt.blocked)

    def test_external_plan_cannot_reuse_a_human_gate(self):
        node = self._node("select", ["selected"], gate="G1", human=True)
        plan = self._plan([node], EvidenceState(ports={"selected": {"idea_id": "H1"}}))
        plan.reused = ["select"]
        receipt = execute_workflow(plan, {})
        self.assertEqual(receipt.status, "needs_human")
        self.assertNotIn("select", receipt.completed)
        self.assertIn("select", receipt.blocked)

    def test_automatic_q0_failure_blocks_downstream(self):
        nodes = [
            self._node("retrieve", ["corpus"], gate="Q0"),
            self._node("synthesize", ["matrix"], ["corpus"]),
        ]
        receipt = execute_workflow(
            self._plan(nodes),
            {
                "retrieve": lambda _ctx: StageResult(outputs={"corpus": {"sources": 1}}, facts={"q0_status": "blocked"}),
                "synthesize": lambda _ctx: StageResult(outputs={"matrix": {"themes": []}}),
            },
        )
        self.assertEqual(receipt.status, "blocked")
        self.assertEqual(receipt.stop_reason, "q0_blocked")
        self.assertNotIn("synthesize", receipt.completed)

    def test_invalid_outputs_fail_closed(self):
        nodes = [self._node("a", ["A"]), self._node("b", ["B"], ["A"])]
        receipt = execute_workflow(
            self._plan(nodes),
            {"a": lambda _ctx: StageResult(outputs={}), "b": lambda _ctx: StageResult(outputs={"B": "b"})},
        )
        self.assertEqual(receipt.status, "blocked")
        self.assertEqual(receipt.stop_reason, "handler_failed")
        self.assertNotIn("b", receipt.completed)

    def test_invalid_activity_retries_only_within_declared_limit(self):
        node = self._node("collect", ["evidence"], loop={"kind": "retry_on_invalid", "max_cycles": 2})
        calls = []

        def handler(_context):
            calls.append(1)
            if len(calls) == 1:
                return StageResult(valid=False, errors=["temporary execution failure"])
            return StageResult(outputs={"evidence": {"status": "completed"}})

        receipt = execute_workflow(self._plan([node]), {"collect": handler})
        self.assertEqual(receipt.status, "completed")
        self.assertEqual(len(calls), 2)

    def test_budget_exhaustion_stops_repeated_work(self):
        node = self._node("retrieve", ["corpus"], loop={"kind": "coverage", "max_cycles": 3})
        receipt = execute_workflow(
            self._plan([node], EvidenceState(facts={"budget_remaining": 1})),
            {"retrieve": lambda _ctx: StageResult(outputs={"corpus": {"sources": 1}}, facts={"coverage_saturated": False})},
        )
        self.assertEqual(receipt.status, "exhausted")
        self.assertEqual(receipt.stop_reason, "budget_exhausted")


if __name__ == "__main__":
    unittest.main()
