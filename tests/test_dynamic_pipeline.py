import json
import tempfile
import unittest
from pathlib import Path

from research_agent.modules.experiment import ExperimentDesignAgent
from research_agent.pipeline import PipelineRequest, PipelineRunner, write_pipeline_artifacts
from research_agent.specs import SpecStore


class DynamicPipelineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = SpecStore()

    def _run(self, out: Path, method_id: str, **kwargs):
        return PipelineRunner(self.store, run_output_dir=out / "run").run(
            PipelineRequest(
                topic="钙钛矿 界面 钝化 稳定性",
                language="zh",
                method_id=method_id,
                dynamic_workflow=True,
                run_id=out.name,
                **kwargs,
            )
        )

    def test_confirmatory_recovers_evidence_then_stops_at_g1(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            result = self._run(out, "controlled-experiment")
            self.assertEqual(result.status, "needs_human")
            self.assertEqual(result.stopped_at, "G1")
            plan = result.modules["workflow_plan"]
            self.assertIn("retrieve_sources", {item["activity"] for item in plan["recovered"]})
            self.assertIn("synthesize_sources", {item["activity"] for item in plan["recovered"]})
            self.assertNotIn("design_study", result.modules["workflow_receipt"]["executed_order"])
            write_pipeline_artifacts(result, out)
            self.assertTrue((out / "workflow-plan.json").is_file())
            self.assertTrue((out / "workflow-events.ndjson").is_file())

    def test_task_cli_exposes_the_same_dynamic_workflow_contract(self):
        from research_agent import cli

        args = cli.build_parser().parse_args([
            "task", "run", "--goal", "dynamic workflow CLI test",
            "--method", "controlled-experiment", "--dynamic-workflow",
            "--workflow-state-file", "runtime_data/state.json",
            "--workflow-max-cycles", "2", "--workflow-max-workers", "2",
        ])
        request = cli._task_request(args)
        self.assertEqual(request.method_id, "controlled-experiment")
        self.assertTrue(request.dynamic_workflow)
        self.assertEqual(request.workflow_state_file, "runtime_data/state.json")
        self.assertEqual(request.workflow_max_cycles, 2)
        self.assertEqual(request.workflow_max_workers, 2)

    def test_task_agent_does_not_ignore_method_on_literature_route(self):
        from research_agent.task_agent import TaskAgent, TaskRequest

        request = TaskRequest(
            goal="钙钛矿 界面 钝化 稳定性", task_type="literature_review",
            method_id="systematic-literature-review", dynamic_workflow=True,
        )
        plan = TaskAgent().plan(request)
        self.assertEqual(plan.steps[0].kind, "workflow")
        with tempfile.TemporaryDirectory() as tmp:
            execution = TaskAgent().run(request, Path(tmp))
            self.assertTrue((Path(tmp) / "workflow-plan.json").is_file())
            self.assertEqual(execution.status, "needs_evidence")

    def test_unknown_method_fails_visible_in_dynamic_mode(self):
        from research_agent.pipeline import PipelineError

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(PipelineError):
                self._run(Path(tmp), "not-a-method")

    def test_resume_state_rejects_claim_without_current_evidence(self):
        from research_agent.pipeline import PipelineError

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / "state.json"
            state.write_text(json.dumps({
                "ports": {
                    "research_question": "Q",
                    "claim_record": {"claim_id": "CLM-X", "status": "supported", "evidence_refs": ["EA-X"]},
                },
                "facts": {"claim_signed": True},
            }, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(PipelineError):
                self._run(root / "dyn", "controlled-experiment", workflow_state_file=str(state))

    def test_exploratory_runs_design_and_retrieval_in_parallel_then_waits_g2(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self._run(Path(tmp), "repository-mining")
            self.assertEqual(result.stopped_at, "G2")
            groups = result.modules["workflow_receipt"]["parallel_groups"]
            self.assertTrue(any({"design_study", "retrieve_sources"} <= set(group) for group in groups))
            self.assertNotIn("collect_evidence", result.modules["workflow_receipt"]["executed_order"])

    def test_dynamic_idea_consumes_fresh_feedback_and_denies_stale_feedback(self):
        from research_agent.feedback import run_feedback
        from research_agent.waitpoints import record_delegation_events

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "project.json").write_text(
                json.dumps({"schema_version": "project-0.1", "name": "dynamic-feedback"}),
                encoding="utf-8",
            )
            study = project / "studies" / "STUDY-DYN"
            study.mkdir(parents=True)
            origin = study / "study-origin.json"
            origin.write_text(
                json.dumps({"falsification": "effect reverses under doubled seeds", "idea_id": "IDEA-01"}),
                encoding="utf-8",
            )
            run_feedback(project, loops=["t6b_falsification"])
            record_delegation_events(
                project,
                [{
                    "wake_id": "WK-dynamic", "waitpoint_id": "WP-dynamic",
                    "label": "iris training finished", "intent": "compare loss",
                    "fired_at": "2026-11-25T00:00:00+00:00",
                    "signals": [{"message": "loss 0.42"}],
                }],
                ["iris"],
            )
            fresh = PipelineRunner(
                self.store, run_output_dir=project / "runs" / "RUN-DYN-FRESH" / "run"
            ).run(PipelineRequest(
                topic="钙钛矿 界面 钝化 稳定性", language="zh", run_id="RUN-DYN-FRESH",
                method_id="controlled-experiment", dynamic_workflow=True,
            ))
            applied = fresh.modules["idea"].get("feedback_constraints_applied") or []
            self.assertTrue(applied)
            self.assertEqual(applied[0]["loop_id"], "t6b_falsification")
            self.assertTrue(any("delegation_event_consumed" in item for item in fresh.warnings))
            kinds = {event.get("kind") for event in fresh.events}
            self.assertIn("feedback_constraints", kinds)
            self.assertIn("delegation_events", kinds)
            ledger = json.loads((project / "delegation-events.json").read_text(encoding="utf-8"))
            self.assertTrue(ledger["events"][0]["acted_at"])

            origin.write_text(
                json.dumps({"falsification": "changed condition", "idea_id": "IDEA-01"}),
                encoding="utf-8",
            )
            stale = PipelineRunner(
                self.store, run_output_dir=project / "runs" / "RUN-DYN-STALE" / "run"
            ).run(PipelineRequest(
                topic="钙钛矿 界面 钝化 稳定性", language="zh", run_id="RUN-DYN-STALE",
                method_id="controlled-experiment", dynamic_workflow=True,
            ))
            self.assertEqual(stale.modules["idea"].get("feedback_constraints_applied"), [])
            self.assertTrue(any(
                item.startswith("feedback_constraint_stale_denied:") for item in stale.warnings
            ))

    def test_slr_finishes_synthesis_without_fabricating_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self._run(Path(tmp), "systematic-literature-review")
            self.assertEqual(result.modules["workflow_receipt"]["status"], "completed")
            self.assertEqual(result.status, "needs_evidence")
            executed = result.modules["workflow_receipt"]["executed_order"]
            self.assertIn("audit_manuscript", executed)
            self.assertNotIn("sign_claim", executed)
            self.assertNotIn("collect_evidence", executed)
            write_pipeline_artifacts(result, Path(tmp))
            from research_agent.process_orchestration import orchestration_conformance

            conformance = orchestration_conformance(Path(tmp))
            self.assertEqual(conformance["orchestration_mode"], "dynamic_workflow")
            self.assertTrue(conformance["supported"])

    def test_human_artifacts_resume_the_same_workflow_to_manuscript_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = self._run(root / "dyn1", "controlled-experiment", run_dataset="iris", run_seeds=1)
            candidate = first.modules["idea"]["candidates"][0]
            g1_path = root / "g1.json"
            g1_path.write_text(json.dumps({
                "status": "approved",
                "selected_idea_id": candidate["idea_id"],
                "human_reason": "selected H1 after review",
            }, ensure_ascii=False), encoding="utf-8")

            second = self._run(root / "dyn2", "controlled-experiment", run_dataset="iris", run_seeds=1, g1_decision_file=str(g1_path))
            self.assertEqual(second.stopped_at, "G2")
            frozen = ExperimentDesignAgent(self.store.load("experiment")).freeze_design(
                second.modules["experiment"], "single fixture dataset", "checked design", root / "protocol"
            )

            third = self._run(
                root / "dyn3", "controlled-experiment", run_dataset="iris", run_seeds=1,
                g1_decision_file=str(g1_path), protocol_file=frozen["path"],
            )
            self.assertEqual(third.stopped_at, "S5b")
            draft = third.modules["run"]["claim_draft_record"]
            ea_id = third.modules["run"]["evidence"]["artifact_id"]
            claim_path = root / "claim.json"
            claim_path.write_text(json.dumps({
                "claim_id": "CLM-DYN",
                "statement": draft["statement"],
                "scope": draft["scope"],
                "status": "supported",
                "human_reason": "checked capsule metrics",
                "evidence_refs": [ea_id],
            }, ensure_ascii=False), encoding="utf-8")
            state = third.modules["workflow_receipt"]["state"]
            state["ports"]["claim_record"] = json.loads(claim_path.read_text(encoding="utf-8"))
            state["facts"]["claim_signed"] = True
            state_path = root / "workflow-state.json"
            state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

            fourth = self._run(
                root / "dyn4", "controlled-experiment",
                workflow_state_file=str(state_path), g1_decision_file=str(g1_path),
                protocol_file=frozen["path"], claim_file=str(claim_path),
            )
            self.assertEqual(fourth.modules["workflow_receipt"]["status"], "completed")
            self.assertIn("audit_manuscript", fourth.modules["workflow_receipt"]["executed_order"])
            self.assertNotIn("collect_evidence", fourth.modules["workflow_receipt"]["executed_order"])
            primary = next(slot for slot in fourth.modules["paper"]["slots"] if slot["slot_id"] == "result.primary")
            self.assertEqual(primary["status"], "bound_claim")


if __name__ == "__main__":
    unittest.main()
