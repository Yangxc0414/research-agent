import copy
import json
import os
import sys
import tempfile
import unittest
from concurrent.futures import Future
from pathlib import Path
from unittest import mock

from research_agent.canonical import canonical_sha256
from research_agent.models import GatewayStore, ModelGateway, ModelRequiredError, ModelTurnPending, SessionKeyStore
from research_agent.research_flow import ResearchFlowConflict, ResearchFlowError, ResearchFlowService, _quote_spans, _source_context, _review_design
from research_agent.research_flow_execution import execute_prepared
from research_agent.research_flow_reading import model_input_budget
from research_agent.storage import sha256_file, write_json_atomic
from tests.test_research_flow_writing import FakePaperModel, FakeRQModel, literature


class InlineExecutor:
    def submit(self, function, *args):
        future = Future()
        try:
            future.set_result(function(*args))
        except BaseException as exc:
            future.set_exception(exc)
        return future


class ManualExecutor:
    """Deferred executor: submitted jobs stay pending until a test runs them by hand."""

    def __init__(self):
        self.pending = []

    def submit(self, function, *args):
        future = Future()
        self.pending.append((future, function, args))
        return future

    def run(self, index=0):
        future, function, args = self.pending.pop(index)
        try:
            future.set_result(function(*args))
        except BaseException as exc:
            future.set_exception(exc)
        return future

    def shutdown(self):
        pass


class FlowModel:
    def __init__(self):
        self.rq = FakeRQModel()
        self.paper = FakePaperModel()
        self.tasks = []
        self.force_radar_supplement = False
        self.radar_ref_suffix = ""
        self.omit_screening_once = False

    def complete(self, messages, json_mode=True):
        payload = json.loads(messages[-1]["content"])
        self.tasks.append(payload)
        if payload.get("task") == "m1_screening_repair":
            return json.dumps({"screening": [
                {"ref": ref, "decision": "include", "reason": "This paper directly evaluates the selected domain."}
                for ref in payload["readable_refs"]
            ]})
        if payload.get("task") == "m1_validate":
            return json.dumps({"ok": True, "issues": [], "warnings": [], "summary": "M1 candidate passed"})
        if payload.get("task") == "m1_repair":
            return json.dumps(payload["candidate"])
        if payload.get("task") == "radar_search_plan":
            reuse_ids = [row["id"] for row in payload["local_indexes"][:1]]
            supplement = not reuse_ids or self.force_radar_supplement
            return json.dumps({"reuse_ids": reuse_ids, "query": "budgeted candidate reranking" if supplement else "",
                               "needs_supplement": supplement, "gap": "benchmark conditions" if supplement else ""})
        if payload.get("task") == "m1_repository_reading":
            reads = payload.get("last_reads", [])
            if not reads:
                requests = [{"op": "list", "path": "."}]
            elif reads[0].get("op") == "list":
                requests = [{"op": "read", "path": "tokenizer.rs", "start_line": 2, "end_line": 2},
                            {"op": "read", "path": "../secrets.json", "start_line": 1, "end_line": 2}]
            elif reads[0].get("op") == "read":
                paper = payload["paper_index"][0]
                offset = paper["sections"][1]["offset"]
                requests = [{"op": "paper", "ref": paper["ref"], "start": offset, "end": paper["characters"]}]
            else:
                requests = []
            return json.dumps({"notes": "Inspect the paper and the code in both directions.", "requests": requests})
        if payload.get("task") == "m1_research_judgment":
            spans = payload.get("evidence_spans") or []
            span = spans[0] if spans else {"span_id": "M1-fallback"}
            span_id = span.get("span_id") or str(span.get("ref", "M1-fallback"))[2:]
            return json.dumps({"phenomenon": "Repeated retrieval failures can remain overconfident.",
                               "context": "Repeated-failure trajectories.", "evidence": [{"span_id": span_id, "role": "supporting"}],
                               "alternative_explanations": [{"explanation": "History adds decision information.", "design_implication": "Keep history."},
                                                             {"explanation": "Extra retrieval budget explains gains.", "design_implication": "Match budget."}],
                               "decision_affected": "Whether to store failure history.",
                               "minimum_distinguishing_observation": "Matched-budget comparison with and without history."})
        if payload.get("task") == "m2_main_rq_draft":
            return json.dumps({"main_rq_draft": "Does failure history add decision information beyond score margin?",
                               "mechanism_hypothesis": "History disambiguates repeated failures.",
                               "strongest_simple_alternative": "Margin-only gate with the same expansion budget.",
                               "transfer_assumptions": ["Failure history is available at decision time."],
                               "failure_conditions": ["Missing evidence cannot be recovered."],
                               "expected_contribution": "Identify when history is worth its cost.",
                               "disconfirming_result": "Matched-budget margin-only gate performs equally well."})
        if payload.get("task") == "m2_scope_contract":
            return json.dumps({"domain": "agent memory", "subproblem": "retrieval failure recovery",
                               "included": ["confidence gating", "failure history"], "excluded": ["memory consolidation"],
                               "domain_challenge": "Decide when additional retrieval is worth its token cost.",
                               "expected_contribution": "Boundary conditions for recovery.", "non_goals": ["No production claim."]})
        if payload.get("task") == "m3_contrast_contract":
            return json.dumps({"actual_differences": ["Only one method reads failure history."],
                               "held_constant": ["Retriever, corpus, initial traces and budget cap."],
                               "decision_time_inputs": ["candidate scores", "failure history"],
                               "evaluation_only_inputs": ["gold evidence labels"],
                               "supported_claims": ["Compare complete configurations."],
                               "unsupported_claims": ["No component attribution beyond the toggled input."],
                               "mock_limitations": ["Mock results validate workflow only."], "file_refs": []})
        if payload.get("task") == "rq_candidate_pool":
            paper = payload["papers"][0]
            ref = paper["evidence_refs"][0]
            candidates = []
            for index, kind in enumerate(("mechanism", "evaluation", "tension"), 1):
                candidates.append({"candidate_id": "RQC-%02d" % index, "question": "Research question %d?" % index,
                                   "candidate_type": kind, "research_gap": "A testable gap.",
                                   "h1_link": {"problem_id": payload["problem"]["problem_id"], "stage_id": payload["problem"]["stage_id"],
                                               "relation_id": payload["problem"].get("relation_id", ""), "coverage": "direct"},
                                   "evidence_for": [{"paper_id": paper["paper_id"], "evidence_ref": ref, "role": "supporting"}],
                                   "evidence_against": [], "source_diversity": {"independent_source_count": 1, "single_source_risk": True},
                                   "novelty_status": "unverified", "expected_contribution": "Clarify the mechanism.",
                                   "falsifier": "No difference under matched conditions.",
                                   "feasibility": {"data": "available", "method": "available", "compute": "low"}})
            return json.dumps({"candidates": candidates})
        if payload.get("task") == "rq_candidate_judge":
            screenings = [{"candidate_id": row["candidate_id"], "status": "accept",
                           "scores": {"evidence_strength": 4, "h1_relevance": 5, "novelty": 3, "testability": 4, "feasibility": 4, "consequence": 4, "specificity": 4},
                           "reasons": ["Grounded and testable."], "required_changes": []} for row in payload["candidates"]]
            return json.dumps({"screenings": screenings})
        if payload.get("task") == "m4_question_override_review":
            if "one year" in payload.get("revised_question", "").lower() and "longitudinal" not in json.dumps(payload.get("design", {})).lower():
                return json.dumps({"revision_level": "research_target", "ok": False,
                                   "issues": ["No one-year longitudinal observation exists."],
                                   "summary": "The current design cannot answer the new time horizon."})
            return json.dumps({"revision_level": "wording", "ok": True, "issues": [],
                               "summary": "Only wording changed."})
        if payload.get("task") == "rq_set_review":
            return json.dumps({"coherent": True, "affects_main_claim": False, "allowed_scope": "main_claim", "needs_topup": False, "missing_comparison": "",
                               "merge_candidate_ids": [], "summary": "The selected set is coherent."})
        if payload.get("task") in ("rq_matrix", "audit_rq_matrix", "rq_designs", "design_rq_experiments", "rq_designs_for_brief", "audit_rq_designs_for_brief"):
            return self.rq.complete(messages, json_mode=json_mode)
        if payload.get("task") == "m6_interpretation_audit":
            return json.dumps({"status": "complete", "rqs": [{"rq_id": row["rq_id"], "status": "supported",
                "claim_revision_needed": False, "reason": "The registered observation is met.",
                "safe_statement": "The result supports the registered claim within the tested scope."}
                for row in payload["rq_designs"]], "summary": "All RQs are supported within scope."})
        if payload.get("task") in ("paper_outline", "paper_section", "audit_preexperiment"):
            return self.paper.complete(messages, json_mode=json_mode)
        if payload.get("task") == "m1_paper_reading":
            spans = payload.get("available_spans") or []
            candidates = []
            if spans:
                candidates = [{"statement": "The paper reports a setting-specific retrieval failure.",
                    "evidence_refs": [spans[0]["span_id"]], "role": "supporting",
                    "author_reported": True, "model_inferred": False}]
            return json.dumps({"paper_id": payload["paper_id"], "research_question": "How does the method behave?",
                "setting": {"task": "fixture", "dataset": "toy", "conditions": ["default"]},
                "method": {"pipeline": ["retrieve"], "key_components": ["archive"], "baselines": ["baseline"]},
                "evaluation": {"metrics": ["utility"], "main_findings": ["Matched comparison."], "reported_limitations": ["Sparse coverage."]},
                "threats_to_validity": ["Single setting."], "problem_candidates": candidates,
                "counterevidence": [], "unread_sections": payload.get("unread_sections", []),
                "screening": [], "coverage_gap": {"missing": "", "query": ""},
                "problem_map": {"domain": "", "directions": [], "problems": [], "pipeline_stages": [],
                                "intervention_stages": [], "interventions": []}})
        if "problem_evidence" in payload:
            return json.dumps({"combinations": [{
                "components": ["archive"], "mechanism": "Use the supported archive representation.",
                "expected_observation": "Compare under the selected evaluation conditions.",
                "baselines": ["baseline"], "adaptation": "Keep the target input contract unchanged.",
                "implementation_steps": ["Implement the archive path", "Validate the baseline and ablation configuration"],
                "simple_alternative": "Use the existing retriever without stored representations.",
                "transfer_assumptions": ["Stored representations remain relevant to target queries."],
                "complexity_cost": "Requires a representation store and index maintenance.",
                "failure_conditions": ["Stored representations are stale or irrelevant."],
                "blocking_gaps": [],
                "target_domain_evidence_refs": [payload["problem_evidence"][0]["ref"]],
                "problem_evidence_refs": [payload["problem_evidence"][0]["ref"]],
                "technology_evidence_refs": [payload["technology_evidence"][0]["ref"]],
            }]})
        context = payload["contexts"][0]
        quote = {"ref": context["ref"], "quote": context["text"]}
        if "problem_stage" in payload:
            return json.dumps({"components": [{"name": "archive", "input": "queries", "output": "representations",
                                                "mechanism": "Reuse stored representations",
                                                "prerequisites": "A reusable representation is available.",
                                                "change_point": "Candidate retrieval.",
                                                "required_data": "Queries and known relevant records.",
                                                "minimum_validation": "Compare recall on matched queries.",
                                                "source_claim": "The source reports reusable representations for retrieval.",
                                                "transfer_hypothesis": "Stored representations can reduce repeated retrieval work.",
                                                "required_assumptions": ["The target queries match the stored representation space."],
                                                "minimum_transfer_test": "Compare matched-query recall with and without stored representations.",
                                                "transfer_failure_conditions": ["The query distribution shifts away from stored representations."],
                                                "quotes": [quote]}]})
        span = payload["available_spans"][0]
        evidence = [{"span_id": span["span_id"], "role": "supporting",
                     "rationale": "This span directly describes the archive retrieval setting."}]
        stage_card = {"purpose": "Rank candidate records", "inputs": ["candidate records"],
                      "outputs": ["ranked records"], "constraints": ["fixed budget"]}
        result = {"problem_map": {
            "domain": payload["domain"],
            "directions": [{"id": "DIR-01", "title": "Archive retrieval", "summary": "Archive retrieval failures.",
                            "problem_ids": ["PROB-01"], "evidence": evidence, "confidence": "medium"}],
            "problems": [{"id": "PROB-01", "direction_id": "DIR-01",
                          "statement": "Which archive retrieval conditions explain failures?", "evidence": evidence,
                          "research_need": "Identify conditions that break archive retrieval.",
                          "minimum_validation": "Compare retrieval conditions on matched queries.", "confidence": "medium"}],
            "pipeline_stages": [{"id": "PIPE-01", "label": "retrieval", "description": "Rank candidate records.",
                                 "inputs": ["candidate records"], "outputs": ["ranked records"],
                                 "evidence": evidence, "status": "paper_implemented"}],
            "intervention_stages": [{"id": "STG-01", "label": "retrieval",
                                     "domain_description": "Rank candidate records in the archive system.",
                                     "cross_domain_function": stage_card["purpose"],
                                     "inputs": stage_card["inputs"], "outputs": stage_card["outputs"],
                                     "constraints": stage_card["constraints"],
                                     "pipeline_stage_ids": ["PIPE-01"], "evidence": evidence,
                                     "status": "inferred_intervention"}],
            "interventions": [{"id": "REL-01", "problem_id": "PROB-01", "stage_id": "STG-01",
                               "intervention_reason": "Retrieval is the stage where the failure appears.",
                               "expected_observation": "Different retrieval conditions explain different failures.",
                               "selection_evidence": evidence, "basis": "model_inferred"}],
        }, "repository_matches": []}
        result["screening"] = [
            {"ref": row["ref"], "decision": "include", "reason": "This paper evaluates the selected domain."}
            for row in payload["contexts"] if row["kind"] == "literature"
        ]
        result["coverage_gap"] = {"missing": "", "query": ""}
        if payload.get("repository_files"):
            file = payload["repository_files"][0]
            result["repository_matches"] = [{"paper_ref": context["ref"], "path": file["path"],
                                             "detail": "Repository exposes the entry point.",
                                             "quote": file["text"].splitlines()[0]}]
        if self.omit_screening_once:
            result.pop("screening", None)
            self.omit_screening_once = False
        return json.dumps(result)


class ResearchFlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.project = self.root / "research-project"
        self.repo = self.root / "input-repository"
        self.repo.mkdir()
        self.model = FlowModel()
        store_patch = mock.patch.dict(os.environ, {"RESEARCH_AGENT_MODEL_STORE": str(self.root / "model_gateway.json")})
        store_patch.start()
        self.addCleanup(store_patch.stop)
        self.service = ResearchFlowService(self.project, source_root=self.root, executor=InlineExecutor(),
                                           asset_executor=InlineExecutor())
        self.model_patch = mock.patch.object(self.service, "_model", return_value=self.model)
        self.source_patch = mock.patch.object(self.service, "_retrieve", side_effect=lambda *args: copy.deepcopy(literature()))
        self.model_patch.start()
        self.source_patch.start()
        self.addCleanup(self.model_patch.stop)
        self.addCleanup(self.source_patch.stop)
        pdf_patch = mock.patch("research_agent.research_flow_latex.compile_working_latex",
                               return_value=b"%PDF-1.4\nfixture")
        pdf_patch.start()
        self.addCleanup(pdf_patch.stop)
        self.harness = {
            "validation_command": [sys.executable, "validate.py", "{output_dir}"],
            "experiment_command": [sys.executable, "experiment.py", "{output_dir}", "{experiment_plan}"],
            "validation_outputs": ["validation.json"], "result_file": "metrics.json",
            "methods": ["baseline", "archive", "no-archive"], "datasets": ["user-corpus"],
            "conditions": ["default", "stress", "low_budget", "high_budget", "sparse-query"],
            "metrics": [{"id": "utility", "unit": "points"}, {"id": "cost", "unit": "seconds"}],
        }
        write_json_atomic(self.repo / "harness-template.json", self.harness)
        self._script("engine.py", """import json, pathlib, sys
request = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8'))
assert request['solution']['components'] == ['archive']
pathlib.Path('harness.json').write_text(pathlib.Path('harness-template.json').read_text(encoding='utf-8'), encoding='utf-8')
""")
        self._script("validate.py", """import json, pathlib, sys
out = pathlib.Path(sys.argv[1])
values = [float(value) for value in pathlib.Path('data.txt').read_text().split()]
assert sum(values) == -3
(out / 'validation.json').write_text(json.dumps({'ok': True, 'baseline': True, 'archive': True}), encoding='utf-8')
""")
        self._script("experiment.py", """import json, pathlib, sys
out = pathlib.Path(sys.argv[1])
plan = json.loads(pathlib.Path(sys.argv[2]).read_text(encoding='utf-8'))
values = [float(value) for value in pathlib.Path('data.txt').read_text().split()]
rows = []
for cell in plan['cells']:
    for seed in plan['seeds']:
        row = {key:cell[key] for key in ('rq_id','method','dataset','condition','metric','unit')}
        row.update(seed=seed, value=sum(values) + (0.5 if cell['method']=='archive' else 0) - (1 if cell['condition']!='default' else 0))
        rows.append(row)
(out / 'metrics.json').write_text(json.dumps({'rows': rows}), encoding='utf-8')
""")
        self._script("data.txt", "-1 -2\n")

    def tearDown(self):
        self.service.shutdown()
        self.tmp.cleanup()

    def _script(self, name, text):
        with (self.repo / name).open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)

    def create(self):
        return self.service.create({"domain": "Archive retrieval", "source": "fixture", "technology_source": "fixture"})

    def act(self, state, action, payload=None):
        return self.service.action(state["session_id"], action, state["revision"], payload or {})

    @staticmethod
    def artifact(state, name):
        return next(stage["artifact"] for stage in state["stages"] if stage["id"] == name)

    def through_plan(self):
        state = self.create()
        frame = self.artifact(state, "problem")["frame"]
        state = self.act(state, "select_problem", {"problem_id": frame["problem_space"]["problems"][0]["id"],
                                                   "problem_stage": "retrieval", "repository_path": "input-repository"})
        self.assertEqual(state["current_stage"], "radar")
        candidate = self.artifact(state, "radar")["technical_combinations"][0]
        return self.act(state, "select_plan", {"proposal_id": candidate["proposal_id"],
                    "execution": {"backend": "command", "command": [sys.executable, "engine.py", "{task_file}"],
                                  "python": sys.executable, "timeout_seconds": 10}})

    def execute_stage(self, state, purpose):
        stage = "method" if purpose == "validation" else "results"
        plan = self.artifact(state, stage)["execution_plan"]
        self.assertEqual(plan["status"], "prepared", plan)
        result = execute_prepared(self.project, state["session_id"], purpose, plan["plan_sha256"], allow_execute=True)
        self.assertTrue(result["verified"], result)
        return self.act(state, "ingest_execution", {"purpose": purpose})

    def through_rqs(self):
        state = self.execute_stage(self.through_plan(), "validation")
        self.assertEqual(state["current_stage"], "experiment")
        return state

    def test_h4_question_override_blocks_then_allows_revised_design(self):
        state = self.through_rqs()
        artifact = self.artifact(state, "experiment")
        selected = artifact["matrix"]["default_selected_ids"]
        config = dict(artifact["plan_config"], seeds=[1, 2], budget_seconds=10,
                      rq_questions={selected[0]: "Does the method improve long-term memory retention after one year?"})
        state = self.act(state, "confirm_rqs", {"selected_ids": selected, "config": config})
        self.assertEqual(state["stages"][3]["status"], "needs_input")
        self.assertIn("longitudinal", state["stages"][3]["error"].lower())
        design = copy.deepcopy(artifact["matrix"]["dimensions"][0]["design"])
        design["rationale"] = "The revised design includes a longitudinal observation arm."
        config["rq_designs"] = [dict(design, rq_id=selected[0])]
        state = self.act(state, "confirm_rqs", {"selected_ids": selected, "config": config})
        self.assertEqual(state["current_stage"], "paper")

    def test_h4_consumes_cached_negative_set_review_for_same_ids(self):
        state = self.through_rqs()
        artifact = self.artifact(state, "experiment")
        internal = self.service._load(state["session_id"])
        stored = self.service._artifact(internal, "experiment")
        selected = artifact["matrix"]["default_selected_ids"]
        design_hash = canonical_sha256([{"rq_id": row["id"], "design": _review_design(row["design"])}
                                        for row in artifact["matrix"]["dimensions"] if row["id"] in selected])
        stored["rq_lab"]["set_review"].update({"coherent": False, "affects_main_claim": True,
            "allowed_scope": "none", "missing_comparison": "The matched simple-baseline control is missing.",
            "summary": "The set cannot exclude the extra-retrieval explanation.",
            "reviewed_design_sha256": design_hash})
        self.service._save_stage(internal, "experiment", stored)
        self.service._commit(internal, "test cached negative set review")
        state = self.service.get(state["session_id"])
        config = dict(artifact["plan_config"], seeds=[1, 2], budget_seconds=10)
        state = self.act(state, "confirm_rqs", {"selected_ids": artifact["matrix"]["default_selected_ids"], "config": config})
        self.assertEqual(state["stages"][3]["status"], "needs_input")
        self.assertIn("matched simple-baseline", state["stages"][3]["error"])

    def test_h4_narrowed_scope_reaches_m5_writing(self):
        state = self.through_rqs()
        artifact = self.artifact(state, "experiment")
        selected = artifact["matrix"]["default_selected_ids"]
        design_hash = canonical_sha256([{"rq_id": row["id"], "design": _review_design(row["design"])}
                                        for row in artifact["matrix"]["dimensions"] if row["id"] in selected])
        internal = self.service._load(state["session_id"])
        stored = self.service._artifact(internal, "experiment")
        stored["rq_lab"]["set_review"].update({"coherent": False, "affects_main_claim": False,
            "allowed_scope": "narrowed", "missing_comparison": "No matched history-only control exists.",
            "summary": "Only complete-strategy differences can be claimed.", "reviewed_design_sha256": design_hash})
        self.service._save_stage(internal, "experiment", stored)
        self.service._commit(internal, "test narrowed scope")
        state = self.service.get(state["session_id"])
        config = dict(artifact["plan_config"], seeds=[1, 2], budget_seconds=10)
        state = self.act(state, "confirm_rqs", {"selected_ids": selected, "config": config})
        self.assertEqual(state["current_stage"], "paper")
        payloads = [payload for payload in self.model.paper.payloads if payload.get("task") in
                    ("paper_outline", "paper_section", "audit_preexperiment")]
        self.assertTrue(payloads)
        self.assertTrue(all(payload.get("claim_scope", {}).get("missing_comparison") ==
                            "No matched history-only control exists." for payload in payloads))

    def test_h4_rerereviews_when_design_changes_without_question_change(self):
        state = self.through_rqs()
        artifact = self.artifact(state, "experiment")
        selected = artifact["matrix"]["default_selected_ids"]
        revised = copy.deepcopy(artifact["matrix"]["dimensions"][0]["design"])
        revised["rationale"] = "Drop the matched history-only control and compare complete strategies only."
        config = dict(artifact["plan_config"], seeds=[1, 2], budget_seconds=10,
                      rq_designs=[dict(revised, rq_id=selected[0])])
        original = self.model.complete
        def reviewed(messages, json_mode=True):
            payload = json.loads(messages[-1]["content"])
            if payload.get("task") == "rq_set_review":
                return json.dumps({"coherent": False, "affects_main_claim": True, "allowed_scope": "none",
                    "needs_topup": False, "missing_comparison": "The matched history-only control was removed.",
                    "merge_candidate_ids": [], "summary": "The main mechanism cannot be isolated."})
            return original(messages, json_mode=json_mode)
        with mock.patch.object(self.model, "complete", side_effect=reviewed):
            state = self.act(state, "confirm_rqs", {"selected_ids": selected, "config": config})
        self.assertEqual(state["stages"][3]["status"], "needs_input")
        self.assertIn("matched history-only control", state["stages"][3]["error"])

    def test_h4_rejects_invalid_final_inputs_before_model_review(self):
        state = self.through_rqs()
        artifact = self.artifact(state, "experiment")
        selected = artifact["matrix"]["default_selected_ids"]
        invalid = [
            {"selected_ids": ["UNKNOWN"], "config": dict(artifact["plan_config"], seeds=[1, 2], budget_seconds=10)},
            {"selected_ids": selected, "config": "not-an-object"},
            {"selected_ids": selected, "config": dict(artifact["plan_config"], seeds=[1, 2], budget_seconds=10,
                                                          rq_designs=[{"rq_id": "UNKNOWN"}])},
        ]
        for payload in invalid:
            with self.subTest(payload=payload), self.assertRaises(ResearchFlowError):
                self.service.action(state["session_id"], "confirm_rqs", state["revision"], payload)

    def test_method_setup_can_follow_plan_selection_without_repository_or_commands(self):
        state = self.create()
        frame = self.artifact(state, "problem")["frame"]
        state = self.act(state, "select_problem", {"problem_id": frame["problem_space"]["problems"][0]["id"],
                                                   "problem_stage": "retrieval"})
        plan_id = self.artifact(state, "radar")["technical_combinations"][0]["proposal_id"]
        state = self.act(state, "select_plan", {"proposal_id": plan_id})
        self.assertEqual(self.artifact(state, "method")["execution_plan"]["status"], "needs_input")
        self.assertEqual(state["stages"][2]["status"], "needs_input")
        execution = {"backend": "command", "command": [sys.executable, "engine.py", "{task_file}"],
                     "python": sys.executable, "timeout_seconds": 10}
        revised = self.act(state, "retry", {"repository_path": "input-repository", "execution": execution})
        self.assertEqual(self.artifact(revised, "method")["execution_plan"]["status"], "prepared")
        self.assertEqual(revised["decisions"]["plan"], state["decisions"]["plan"])

        defaults = dict(execution, timeout_seconds=35)
        write_json_atomic(self.service.executor_settings_path, defaults)
        first = self.act(revised, "retry", {"repository_path": "input-repository"})
        plan_path = self.project / self.artifact(first, "method")["execution_plan"]["plan_path"]
        write_json_atomic(self.service.executor_settings_path, dict(defaults, timeout_seconds=1200))
        self.assertEqual(json.loads(plan_path.read_text(encoding="utf-8"))["timeout_seconds"], 35)
        self.assertEqual(self.service.get(first["session_id"])["config"]["execution"], defaults)
        second = self.act(first, "retry", {})
        for state, budget in ((first, 35), (second, 1200)):
            prepared = self.artifact(state, "method")["execution_plan"]
            self.assertEqual(prepared["timeout_seconds"], budget)
            self.assertEqual(prepared["broker_command"]["timeout_sec"], budget + 60)

    def test_radar_uses_stage_card_and_reuses_confirmed_index_before_searching(self):
        prior = self.through_plan()
        state = self.create()
        frame = self.artifact(state, "problem")["frame"]
        card = frame["problem_space"]["problems"][0]
        with mock.patch.object(self.service, "_retrieve", side_effect=AssertionError("already covered by local index")):
            state = self.act(state, "select_problem", {"problem_id": card["id"], "problem_stage": "STG-01"})
        self.assertEqual(state["stages"][1]["status"], "ready")
        artifact = self.artifact(state, "radar")
        self.assertEqual(artifact["stage_card"]["inputs"], ["candidate records"])
        self.assertEqual(artifact["stage_card"]["label"], "retrieval")
        self.assertEqual(artifact["retrieval_target"]["function_goal"], "Rank candidate records")
        self.assertEqual(artifact["retrieval_trace"]["stage_sha256"], state["decisions"]["problem"]["stage_card"]["sha256"])
        self.assertEqual(artifact["retrieval_trace"]["reused"][0]["run_id"], prior["session_id"])
        self.assertIsNone(artifact["retrieval_trace"]["supplement"])
        prompt = next(item for item in reversed(self.model.tasks) if item.get("task") == "radar_search_plan")
        self.assertNotIn("domain", prompt)
        self.assertEqual(prompt["stage_card"]["outputs"], ["ranked records"])

    def test_radar_preserves_long_mechanism_with_verified_quote(self):
        state = self.create()
        choice = self.artifact(state, "problem")["frame"]["problem_space"]["problems"][0]
        mechanism = "Reuse stored representations to support retrieval. " * 12
        complete = self.model.complete

        def with_long_mechanism(messages, json_mode=True):
            reply = json.loads(complete(messages, json_mode=json_mode))
            if "components" in reply:
                reply["components"][0]["mechanism"] = mechanism
                unsupported = copy.deepcopy(reply["components"][0])
                unsupported["quotes"][0]["quote"] = "A quotation absent from the downloaded text."
                reply["components"].insert(0, unsupported)
            return json.dumps(reply)

        with mock.patch.object(self.model, "complete", side_effect=with_long_mechanism):
            state = self.act(state, "select_problem", {"problem_id": choice["id"], "problem_stage": "retrieval"})

        self.assertEqual(state["stages"][1]["status"], "ready")
        cards = self.artifact(state, "radar")["stage_index"]
        self.assertEqual(len(cards), 1)
        self.assertIn("技术引文校验失败", [event["label"] for event in state["stages"][1]["activity"][-1]["events"]])
        card = cards[0]
        self.assertEqual(card["mechanism"], mechanism)
        self.assertTrue(card["evidence_refs"])
        self.assertEqual(card["change_point"], "Candidate retrieval.")
        self.assertEqual(card["minimum_validation"], "Compare recall on matched queries.")
        self.assertEqual(self.artifact(state, "radar")["baseline_repository_clues"], [])

    def test_radar_activity_visible_during_model_call_and_after_retry(self):
        state = self.create()
        choice = self.artifact(state, "problem")["frame"]["problem_space"]["problems"][0]
        session_id = state["session_id"]
        observed = []
        original_complete = self.model.complete
        def fail_call(messages, json_mode=True):
            payload = json.loads(messages[-1]["content"])
            if payload.get("task") == "m1_research_judgment":
                return original_complete(messages, json_mode=json_mode)
            live = self.service.get(session_id)["stages"][1]["activity"][-1]
            observed.append(live["events"][-1])
            raise ValueError("simulated model error")
        with mock.patch.object(self.model, "complete", side_effect=fail_call):
            state = self.act(state, "select_problem", {"problem_id": choice["id"], "problem_stage": "retrieval"})
        self.assertEqual(observed[0]["label"], "判断技术索引是否需要补查")
        self.assertNotIn("reply", observed[0])
        self.assertEqual(state["stages"][1]["activity"][0]["status"], "needs_model")
        state = self.act(state, "retry")
        history = self.service.get(session_id)["stages"][1]["activity"]
        self.assertEqual([item["attempt"] for item in history], [1, 2])
        self.assertIn("model call failed: ValueError", history[0]["error"])
        self.assertEqual(history[-1]["status"], "completed")
        replies = [event["reply"] for event in history[-1]["events"] if "reply" in event]
        self.assertTrue(any("needs_supplement" in text for text in replies))
        self.assertTrue(any("combinations" in text for text in replies))

    def test_radar_supplements_reused_index_with_available_cross_domain_source(self):
        prior = self.through_plan()
        self.model.force_radar_supplement = True
        state = self.create()
        frame = self.artifact(state, "problem")["frame"]
        with mock.patch.object(self.service, "_retrieve", return_value=literature()) as retrieve:
            state = self.act(state, "select_problem", {
                "problem_id": frame["problem_space"]["problems"][0]["id"], "problem_stage": "retrieval",
            })
        retrieve.assert_called_once()
        self.assertEqual(retrieve.call_args.args[1:3], ("technology", "budgeted candidate reranking"))
        artifact = self.artifact(state, "radar")
        self.assertEqual(artifact["retrieval_trace"]["reused"][0]["run_id"], prior["session_id"])
        self.assertEqual(artifact["retrieval_trace"]["supplement"], "fixture")
        self.assertTrue(artifact["technical_combinations"])

    def through_paper(self):
        state = self.through_rqs()
        artifact = self.artifact(state, "experiment")
        config = dict(artifact["plan_config"], seeds=[1, 2], budget_seconds=10)
        state = self.act(state, "confirm_rqs", {"selected_ids": artifact["matrix"]["default_selected_ids"],
                                               "config": config, "layout": {"language": "en", "target_pages": 6, "profile_id": "meeting_6p"}})
        self.assertEqual(state["current_stage"], "paper")
        return state

    def legacy_paper_state(self):
        from research_agent import research_flow_writing as writing
        from research_agent.research_flow_latex import render_working_latex

        state = self.through_paper()
        loaded = self.service._load(state["session_id"])
        paper = self.service._artifact(loaded, "paper")
        paper["asset_rendering"].pop("float_layout", None)
        if not paper["asset_rendering"]:
            paper.pop("asset_rendering")
        paper["markdown"] = writing._render(paper)
        paper["latex"] = render_working_latex(paper)
        paper = writing._seal(paper, "paper_sha256")
        loaded["artifacts"] = [item for item in loaded["artifacts"] if item["stage"] != "paper"]
        self.service._save_stage(loaded, "paper", paper)
        self.service._commit(loaded, "test.legacy_paper")
        return self.service.get(state["session_id"])

    def test_paper_uses_reference_cards_only_in_outline_and_delivers_without_artwork_calls(self):
        with mock.patch("research_agent.figure_dsh.compose") as draw, \
             mock.patch("research_agent.paper_tables.request_tables") as table:
            state = self.through_paper()
        draw.assert_not_called()
        table.assert_not_called()
        paper = self.artifact(state, "paper")
        payloads = [item for item in self.model.tasks if "reference_paper_structures" in item]
        self.assertEqual([item["task"] for item in payloads], ["paper_outline"])
        self.assertEqual(paper["reference_structure_ids"],
                         [card["id"] for card in payloads[0]["reference_paper_structures"]])
        self.assertIn(r"\begin{tikzpicture}", paper["latex"])
        self.assertIn("xxx", paper["latex"])
        self.assertNotIn("display_tables", paper)
        self.assertTrue(all(slot["status"] == "pending_evidence" for slot in paper["slots"]))

    def _asset_local_env(self):
        """Local DSH capability fixtures: patch, catalog with previews, and a dsh stub on PATH."""
        patch_path = self.root / "dsh.patch.yml"
        patch_path.touch()
        catalog_path = self.root / "catalog.json"
        write_json_atomic(catalog_path, [
            {"id": name, "category": "实验表格", "title": name, "note": "Compare methods",
             "source": name, "preview": name + ".png"} for name in ("convnext", "heads")
        ])
        for name in ("convnext", "heads"):
            (self.root / (name + ".png")).touch()
        bin_dir = self.root / "bin"
        bin_dir.mkdir(exist_ok=True)
        stub = bin_dir / "dsh"
        stub.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        stub.chmod(0o755)
        environment = {"RESEARCH_M5_DSH_PATCH": str(patch_path),
                       "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", "")}
        return patch_path, catalog_path, environment

    def test_m5_dsh_selects_a_table_reference_and_m6_reuses_the_layout_and_slots(self):
        patch_path, catalog_path, environment = self._asset_local_env()

        def dsh_reply(prompt, directory, patch_file, label, timeout):
            self.assertEqual(patch_file, patch_path)
            self.assertIn("convnext", prompt)
            self.assertIn("heads", prompt)
            self.assertIn("read_image", prompt)
            self.assertNotIn("{{RESULT:", prompt)
            rq = json.loads(prompt.split("not the reply format.\n", 1)[1].split("\n\n", 1)[0])["allowed_caption_keys"][0]
            images = sorted(directory.glob("*.png"))
            self.assertEqual(len(images), 2)
            write_json_atomic(directory / (label + ".json"), {
                "reference": {"id": "heads", "borrow": "Adjacent comparison rows"},
                "design": {"captions": {rq: "Paired method comparison"}},
            })
            return [images[1].name]

        previews = [{"type": "text", "text": "reference"},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,cG5n"}}]
        with mock.patch.dict(os.environ, environment), \
             mock.patch("research_agent.artwork_assets.DEFAULT_CATALOG", catalog_path), \
             mock.patch("research_agent.figure_dsh.DEFAULT_CATALOG", catalog_path), \
             mock.patch("research_agent.artwork_assets.ArtworkLibrary.previews", return_value=previews), \
             mock.patch("research_agent.figure_dsh._run_dsh", side_effect=dsh_reply) as dsh:
            state = self.through_paper()
            paper = self.artifact(state, "paper")
            # Design/197 §4.4: the first draft never spends a DSH call; both entry buttons exist.
            dsh.assert_not_called()
            self.assertNotIn("table_design", paper)
            state = self.act(state, "optimize_paper_tables", {"paper_sha256": paper["paper_sha256"]})
            self.assertEqual(state["paper_asset_jobs"]["table"]["status"], "succeeded")
            self.assertEqual(state["paper_asset_jobs"]["figure"], None)
            optimized = self.artifact(state, "paper")
            self.assertEqual(optimized["table_design"]["references"][0]["id"], "heads")
            self.assertIn(r"\caption{Paired method comparison}", optimized["latex"])
            self.assertEqual(optimized["markdown"].count("{{RESULT:"), len(optimized["slots"]))
            self.assertEqual(optimized["asset_rendering"]["styled_tables"], "v1")
            self.assertEqual(state["stages"][4]["attempt"], 2)
            self.assertEqual(state["status"], "waiting")
            dsh.assert_called_once()
            state = self.act(state, "revise", {"from_stage": "paper", "sections": ["introduction"]})
            revised = self.artifact(state, "paper")
            self.assertEqual(revised["table_design"], optimized["table_design"])
            self.assertEqual(revised["asset_rendering"], optimized["asset_rendering"])
            self.assertNotIn("asset_revision", revised)
            state = self.act(state, "confirm_paper", {"paper_sha256": revised["paper_sha256"]})
            state = self.execute_stage(state, "confirmatory")
            filled = self.artifact(state, "results")["paper"]
        self.assertEqual(filled["table_design"], optimized["table_design"])
        self.assertEqual({slot["cell_id"]: slot["slot_id"] for slot in filled["slots"]},
                         {slot["cell_id"]: slot["slot_id"] for slot in optimized["slots"]})
        self.assertIn(r"\caption{Paired method comparison}", filled["latex"])
        self.assertTrue(all(slot["status"] == "filled" for slot in filled["slots"]))
        self.assertNotIn("{{RESULT:", filled["markdown"])
        self.assertIn("Paired method comparison", filled["markdown"])

    # ------------------------------------------------ artwork asset jobs (design/197 §9.1)

    FIGURE_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200">'
                  '<rect width="400" height="200" fill="white"/><text x="12" y="40">GM-03 pipeline</text></svg>')

    def _figure_compose(self, status="ready", issues=None, svg=None):
        from research_agent import figure_dsh

        svg = svg or self.FIGURE_SVG
        issues = issues if issues is not None else ([] if status == "ready" else ["crowded middle panel"])

        def compose(method_path, output_dir, patch_path, catalog_path=None, timeout=900,
                    kind="method", run_path=None, paper_width_mm=183, progress_path=None):
            output = Path(output_dir)
            output.mkdir(parents=True, exist_ok=True)
            svg_path = output / "method.svg"
            svg_path.write_text(svg, encoding="utf-8")
            (output / "method.scene.json").write_text("{}", encoding="utf-8")
            (output / "asset-selection.json").write_text('{"ids": ["layout-1"]}', encoding="utf-8")
            (output / "review.json").write_text(json.dumps({"accepted": status == "ready", "issues": issues}),
                                                encoding="utf-8")
            final = output / "final"
            final.mkdir(exist_ok=True)
            manifest_path = final / "method.manifest.json"
            write_json_atomic(manifest_path, {"status": status, "review_issues": issues,
                                              "asset_ids": ["layout-1"], "files": {"svg": str(svg_path)},
                                              "svg_sha256": sha256_file(svg_path)})
            if progress_path:
                figure_dsh._write_progress(progress_path, "export")
            return {"status": status, "issues": issues, "files": {"svg": str(svg_path)},
                    "asset_ids": ["layout-1"], "manifest": str(manifest_path)}
        return compose

    def _asset_env(self):
        patch_path, catalog_path, environment = self._asset_local_env()
        return mock.patch.dict(os.environ, environment), \
            mock.patch("research_agent.figure_dsh.DEFAULT_CATALOG", catalog_path), \
            mock.patch("research_agent.artwork_assets.DEFAULT_CATALOG", catalog_path)
    def _manual_service(self):
        manual = ManualExecutor()
        service = ResearchFlowService(self.project, source_root=self.root,
                                      executor=InlineExecutor(), asset_executor=manual)
        return service, manual

    def test_optimize_paper_figure_ready_merges_only_figure_fields(self):
        env, figure_cat, art_cat = self._asset_env()
        with env, figure_cat, art_cat, mock.patch("research_agent.figure_dsh.compose",
                                      side_effect=self._figure_compose()):
            state = self.through_paper()
            base = self.artifact(state, "paper")
            self.assertEqual(state["paper_asset_jobs"], {"figure": None, "table": None})
            state = self.act(state, "optimize_paper_figure", {"paper_sha256": base["paper_sha256"]})
            job = state["paper_asset_jobs"]["figure"]
            merged = self.artifact(state, "paper")
            self.assertEqual(job["status"], "succeeded")
            self.assertEqual(job["result_paper_sha256"], merged["paper_sha256"])
            self.assertEqual(state["stages"][4]["status"], "awaiting_confirmation")
            self.assertEqual(state["stages"][4]["attempt"], 2)
            self.assertEqual(state["status"], "waiting")
            figure = next(item for item in merged["figures"] if item["figure_id"] == "FIG-METHOD")
            self.assertTrue(figure["publication_asset"])
            self.assertEqual(figure["drawing_status"], "ready")
            self.assertEqual(figure["svg"], self.FIGURE_SVG)
            self.assertEqual(figure["components"],
                             next(item for item in base["figures"] if item["figure_id"] == "FIG-METHOD")["components"])
            self.assertIn(r"\includegraphics", merged["latex"])
            self.assertNotIn(r"\begin{tikzpicture}", merged["latex"])
            for field in ("sections", "references", "slots", "tables", "answerability_tables",
                          "writing_inputs", "layout", "latex_template", "experiment_plan_sha256",
                          "contributions", "comparison_rows", "result_notes", "experiment_settings"):
                self.assertEqual(merged[field], base[field], field)
            self.assertEqual([item for item in merged["figures"] if item["kind"] != "schematic"],
                             [item for item in base["figures"] if item["kind"] != "schematic"])
            self.assertEqual(merged["audit"]["agent_calls"], base["audit"]["agent_calls"])
            self.assertTrue(merged["audit"]["checks"]["method_figure_from_workflow"])
            self.assertEqual(merged["asset_revision"]["kind"], "figure")
            self.assertEqual(merged["asset_revision"]["job_base_paper_sha256"], base["paper_sha256"])
            for artifact_id in job["candidate_artifact_ids"]:
                self.service.artifact_path(state["session_id"], artifact_id)
            state = self.act(state, "confirm_paper", {"paper_sha256": merged["paper_sha256"]})
            self.assertEqual(state["decisions"]["paper"]["paper_sha256"], merged["paper_sha256"])

    def test_optimize_paper_figure_needs_review_keeps_paper_and_candidates(self):
        env, figure_cat, art_cat = self._asset_env()
        with env, figure_cat, art_cat, mock.patch("research_agent.figure_dsh.compose",
                                      side_effect=self._figure_compose(status="needs_review")):
            state = self.through_paper()
            base = self.artifact(state, "paper")
            state = self.act(state, "optimize_paper_figure", {"paper_sha256": base["paper_sha256"]})
            job = state["paper_asset_jobs"]["figure"]
            self.assertEqual(job["status"], "needs_review")
            self.assertIn("crowded middle panel", job["error"])
            self.assertTrue(job["candidate_artifact_ids"])
            self.assertEqual(self.artifact(state, "paper")["paper_sha256"], base["paper_sha256"])
            self.assertEqual(state["stages"][4]["attempt"], 1)
            self.assertEqual(state["stages"][4]["status"], "awaiting_confirmation")
            state = self.act(state, "confirm_paper", {"paper_sha256": base["paper_sha256"]})
            self.assertEqual(state["current_stage"], "results")

    def test_optimize_paper_figure_failure_sanitizes_paths_and_keeps_paper(self):
        env, figure_cat, art_cat = self._asset_env()

        def boom(method_path, output_dir, *args, **kwargs):
            raise RuntimeError("DSH draw-0 failed; see %s" % (Path(output_dir) / "draw-0.jsonl"))

        with env, figure_cat, art_cat, mock.patch("research_agent.figure_dsh.compose", side_effect=boom):
            state = self.through_paper()
            base = self.artifact(state, "paper")
            state = self.act(state, "optimize_paper_figure", {"paper_sha256": base["paper_sha256"]})
            job = state["paper_asset_jobs"]["figure"]
            self.assertEqual(job["status"], "failed")
            self.assertNotIn(str(self.root), job["error"])
            self.assertNotIn(str(self.project), job["error"])
            self.assertIn("draw-0.jsonl", job["error"])
            self.assertEqual(self.artifact(state, "paper")["paper_sha256"], base["paper_sha256"])
            self.assertEqual(state["stages"][4]["attempt"], 1)
            self.assertEqual(state["status"], "waiting")
            self.assertTrue(any(item.endswith("job-error.json") for item in job["candidate_artifact_ids"]))
            for artifact_id in job["candidate_artifact_ids"]:
                self.service.artifact_path(state["session_id"], artifact_id)

    def test_asset_entry_conditions_and_capability_errors(self):
        state = self.through_rqs()
        with self.assertRaises(ResearchFlowError) as caught:
            self.act(state, "optimize_paper_figure", {"paper_sha256": "x" * 64})
        self.assertIn("只有当前论文阶段", str(caught.exception))
        state = self.through_paper()
        paper = self.artifact(state, "paper")
        with self.assertRaises(ResearchFlowConflict):
            self.act(state, "optimize_paper_figure", {"paper_sha256": "0" * 64})
        with self.assertRaises(ResearchFlowError) as caught:
            self.act(state, "optimize_paper_figure", {"paper_sha256": paper["paper_sha256"]})
        self.assertIn("缺少本地能力", str(caught.exception))
        self.assertIn("DSH 补丁", str(caught.exception))
        with self.assertRaises(ResearchFlowError) as caught:
            self.act(state, "optimize_paper_tables", {"paper_sha256": paper["paper_sha256"], "resume": "yes"})
        self.assertIn("resume", str(caught.exception))
        # An unoptimized draft still confirms H5 without any asset job.
        state = self.act(state, "confirm_paper", {"paper_sha256": paper["paper_sha256"]})
        self.assertEqual(state["current_stage"], "results")

    def test_asset_gates_progress_and_parallel_completion_orders(self):
        for first in (0, 1):  # 0: figure finishes first, 1: table finishes first
            service, manual = self._manual_service()
            env, figure_cat, art_cat = self._asset_env()
            try:
                with env, figure_cat, art_cat, \
                     mock.patch("research_agent.figure_dsh.compose", side_effect=self._figure_compose()), \
                     mock.patch("research_agent.artwork_assets.ArtworkLibrary.previews", return_value=[
                         {"type": "text", "text": "reference"},
                         {"type": "image_url", "image_url": {"url": "data:image/png;base64,cG5n"}}]), \
                     mock.patch("research_agent.figure_dsh._run_dsh", side_effect=self._table_dsh_reply()):
                    state = self.through_paper()
                    session_id, base = state["session_id"], self.artifact(state, "paper")
                    running = service.action(session_id, "optimize_paper_figure", state["revision"],
                                             {"paper_sha256": base["paper_sha256"]})
                    self.assertEqual(running["paper_asset_jobs"]["figure"]["status"], "running")
                    self.assertEqual(running["status"], "running")
                    self.assertEqual(running["stages"][4]["status"], "awaiting_confirmation")
                    self.assertEqual(running["paper_asset_jobs"]["figure"].get("job_token", "hidden"), "hidden")
                    with self.assertRaises(ResearchFlowConflict):
                        service.action(session_id, "optimize_paper_figure", running["revision"],
                                       {"paper_sha256": base["paper_sha256"]})
                    with self.assertRaises(ResearchFlowConflict):
                        service.action(session_id, "confirm_paper", running["revision"],
                                       {"paper_sha256": base["paper_sha256"]})
                    with self.assertRaises(ResearchFlowConflict):
                        service.action(session_id, "revise", running["revision"], {"from_stage": "paper"})
                    with self.assertRaises(ResearchFlowConflict):
                        service.action(session_id, "retry", running["revision"], {})
                    running = service.action(session_id, "optimize_paper_tables", running["revision"],
                                             {"paper_sha256": base["paper_sha256"]})
                    self.assertEqual(running["paper_asset_jobs"]["table"]["status"], "running")
                    # Job-directory progress is visible read-only and never bumps the revision.
                    figure_job = running["paper_asset_jobs"]["figure"]
                    progress_path = self.project / "runs" / session_id / "stages" / "paper" / "jobs" / \
                        figure_job["job_id"] / "progress.json"
                    progress_path.parent.mkdir(parents=True, exist_ok=True)
                    write_json_atomic(progress_path, {"phase": "review-1", "at": "2026-12-10T00:00:00Z"})
                    viewed = service.get(session_id)
                    self.assertEqual(viewed["paper_asset_jobs"]["figure"]["progress"], "review-1")
                    self.assertEqual(viewed["revision"], running["revision"])
                    manual.run(index=first)
                    manual.run(index=0)
                    final = service.get(session_id)
                    self.assertEqual(final["paper_asset_jobs"]["figure"]["status"], "succeeded")
                    self.assertEqual(final["paper_asset_jobs"]["table"]["status"], "succeeded")
                    self.assertEqual(final["status"], "waiting")
                    self.assertEqual(final["stages"][4]["status"], "awaiting_confirmation")
                    paper = final["stages"][4]["artifact"]
                    self.assertTrue(next(f for f in paper["figures"] if f["figure_id"] == "FIG-METHOD")["publication_asset"])
                    self.assertEqual(paper["asset_rendering"]["styled_tables"], "v1")
                    self.assertTrue(paper["display_tables"])
                    self.assertEqual(paper["markdown"].count("{{RESULT:"), len(paper["slots"]))
                    revision = paper["asset_revision"]
                    self.assertEqual(revision["job_base_paper_sha256"], base["paper_sha256"])
                    self.assertNotEqual(revision["parent_paper_sha256"], base["paper_sha256"])
                    if first == 0:
                        state = self.act(service.get(session_id), "confirm_paper",
                                         {"paper_sha256": paper["paper_sha256"]})
                        state = self.execute_stage(state, "confirmatory")
                        filled = self.artifact(state, "results")["paper"]
                        self.assertTrue(next(f for f in filled["figures"]
                                             if f["figure_id"] == "FIG-METHOD")["publication_asset"])
                        self.assertEqual(filled["asset_rendering"]["styled_tables"], "v1")
                        self.assertNotIn("{{RESULT:", filled["markdown"])
            finally:
                service.shutdown()

    def _table_dsh_reply(self):
        def reply(prompt, directory, patch_file, label, timeout):
            rq = json.loads(prompt.split("not the reply format.\n", 1)[1].split("\n\n", 1)[0])["allowed_caption_keys"][0]
            images = sorted(Path(directory).glob("*.png"))
            write_json_atomic(Path(directory) / (label + ".json"), {
                "reference": {"id": "heads", "borrow": "Adjacent comparison rows"},
                "design": {"captions": {rq: "Paired method comparison"}},
            })
            return [images[-1].name]
        return reply

    def test_sequential_asset_orders_keep_both_assets(self):
        env, figure_cat, art_cat = self._asset_env()
        with env, figure_cat, art_cat, \
             mock.patch("research_agent.figure_dsh.compose", side_effect=self._figure_compose()), \
             mock.patch("research_agent.artwork_assets.ArtworkLibrary.previews", return_value=[
                 {"type": "text", "text": "reference"},
                 {"type": "image_url", "image_url": {"url": "data:image/png;base64,cG5n"}}]), \
             mock.patch("research_agent.figure_dsh._run_dsh", side_effect=self._table_dsh_reply()):
            for order in (("optimize_paper_figure", "optimize_paper_tables"),
                          ("optimize_paper_tables", "optimize_paper_figure")):
                state = self.through_paper()
                for index, action in enumerate(order):
                    paper = self.artifact(state, "paper")
                    state = self.act(state, action, {"paper_sha256": paper["paper_sha256"]})
                    self.assertEqual(state["stages"][4]["attempt"], index + 2)
                paper = self.artifact(state, "paper")
                self.assertTrue(next(f for f in paper["figures"] if f["figure_id"] == "FIG-METHOD")["publication_asset"])
                self.assertEqual(paper["asset_rendering"]["styled_tables"], "v1")
                self.assertEqual(paper["asset_revision"]["kind"], "table" if order[0] == "optimize_paper_figure" else "figure")
                self.assertEqual(paper["asset_revision"]["parent_paper_sha256"],
                                 paper["asset_revision"]["job_base_paper_sha256"])

    def test_interrupted_asset_job_reported_waiting_and_abandoned_on_confirm(self):
        service, manual = self._manual_service()
        env, figure_cat, art_cat = self._asset_env()
        try:
            with env, figure_cat, art_cat, mock.patch("research_agent.figure_dsh.compose", side_effect=self._figure_compose()):
                state = self.through_paper()
                session_id, base = state["session_id"], self.artifact(state, "paper")
                service.action(session_id, "optimize_paper_figure", state["revision"],
                               {"paper_sha256": base["paper_sha256"]})
                fresh = ResearchFlowService(self.project, source_root=self.root,
                                            executor=InlineExecutor(), asset_executor=InlineExecutor())
                viewed = fresh.get(session_id)
                self.assertTrue(viewed["paper_asset_jobs"]["figure"]["interrupted"])
                self.assertEqual(viewed["status"], "waiting")
                self.assertEqual(viewed["stages"][4]["status"], "awaiting_confirmation")
                self.assertEqual(viewed["stages"][4]["artifact"]["paper_sha256"], base["paper_sha256"])
                confirmed = fresh.action(viewed["session_id"], "confirm_paper", viewed["revision"],
                                         {"paper_sha256": base["paper_sha256"]})
                self.assertEqual(confirmed["paper_asset_jobs"]["figure"]["status"], "abandoned")
                self.assertEqual(confirmed["current_stage"], "results")
        finally:
            service.shutdown()

    def test_interrupted_asset_job_resume_and_restart_rules(self):
        env, figure_cat, art_cat = self._asset_env()

        def compose_recorder(calls):
            def compose(method_path, output_dir, *args, **kwargs):
                calls.append(Path(output_dir))
                return self._figure_compose()(method_path, output_dir, *args, **kwargs)
            return compose

        with env, figure_cat, art_cat:
            # Without resume: a fresh service starts a new job and marks the old one abandoned.
            service, manual = self._manual_service()
            try:
                state = self.through_paper()
                session_id, base = state["session_id"], self.artifact(state, "paper")
                service.action(session_id, "optimize_paper_figure", state["revision"],
                               {"paper_sha256": base["paper_sha256"]})
                interrupted_id = service.get(session_id)["paper_asset_jobs"]["figure"]["job_id"]
                manual.pending.clear()
                calls = []
                fresh = ResearchFlowService(self.project, source_root=self.root,
                                            executor=InlineExecutor(), asset_executor=InlineExecutor())
                with mock.patch("research_agent.figure_dsh.compose", side_effect=compose_recorder(calls)):
                    viewed = fresh.get(session_id)
                    restarted = fresh.action(session_id, "optimize_paper_figure", viewed["revision"],
                                             {"paper_sha256": base["paper_sha256"]})
                self.assertEqual(restarted["paper_asset_jobs"]["figure"]["status"], "succeeded")
                new_id = restarted["paper_asset_jobs"]["figure"]["job_id"]
                self.assertNotEqual(new_id, interrupted_id)
                self.assertEqual(fresh._load(session_id)["paper_asset_jobs"]["figure"]["status"], "succeeded")
            finally:
                service.shutdown()

            # With resume=true: the same job directory is reused (scene continuity for compose).
            service, manual = self._manual_service()
            try:
                state = self.through_paper()
                session_id, base = state["session_id"], self.artifact(state, "paper")
                service.action(session_id, "optimize_paper_figure", state["revision"],
                               {"paper_sha256": base["paper_sha256"]})
                resumed_id = service.get(session_id)["paper_asset_jobs"]["figure"]["job_id"]
                manual.pending.clear()
                job_root = self.project / "runs" / session_id / "stages" / "paper" / "jobs" / resumed_id
                (job_root / "figure").mkdir(parents=True, exist_ok=True)
                (job_root / "figure" / "method.scene.json").write_text("{}", encoding="utf-8")
                (job_root / "figure" / "asset-selection.json").write_text('{"ids": []}', encoding="utf-8")
                calls = []
                fresh = ResearchFlowService(self.project, source_root=self.root,
                                            executor=InlineExecutor(), asset_executor=InlineExecutor())
                with mock.patch("research_agent.figure_dsh.compose", side_effect=compose_recorder(calls)):
                    viewed = fresh.get(session_id)
                    resumed = fresh.action(session_id, "optimize_paper_figure", viewed["revision"],
                                           {"paper_sha256": base["paper_sha256"], "resume": True})
                self.assertEqual(resumed["paper_asset_jobs"]["figure"]["job_id"], resumed_id)
                self.assertEqual(resumed["paper_asset_jobs"]["figure"]["status"], "succeeded")
                self.assertEqual([path.name for path in calls], ["figure"])
                self.assertEqual(calls[0], job_root / "figure")
                self.assertEqual(resumed["stages"][4]["artifact"]["figures"][0]["drawing_status"], "ready")
            finally:
                service.shutdown()

    @mock.patch("research_agent.research_flow_execution.REPLAY_DATASET", "user-corpus")
    def test_results_retry_prepares_replay_data_only_and_preserves_h5(self):
        state = self.through_paper()
        paper = self.artifact(state, "paper")
        state = self.act(state, "confirm_paper", {"paper_sha256": paper["paper_sha256"]})
        self.assertEqual(state["stages"][5]["status"], "needs_input")
        plan = self.artifact(state, "results")["execution_plan"]
        directory = self.project / plan["paths"]["workspace"] / "data"
        invalid = self.act(state, "retry", {"data_directory": str(directory)})
        blocked = self.artifact(invalid, "results")["execution_plan"]
        self.assertIn("工作副本之外", blocked["data_input"]["error"])
        directory = self.root / "offline"
        directory.mkdir()
        for name in blocked["data_input"]["required_files"]:
            (directory / name).write_text("fixture", encoding="utf-8")
        ready = self.act(invalid, "retry", {"data_directory": str(directory)})
        prepared = self.artifact(ready, "results")["execution_plan"]
        self.assertEqual(prepared["status"], "prepared")
        self.assertEqual(prepared["data_input"]["directory"], str(directory))
        self.assertEqual(ready["decisions"], state["decisions"])
        self.assertEqual(self.artifact(ready, "paper"), paper)
        self.assertFalse((self.project / prepared["paths"]["receipt"]).exists())

    def test_reopen_paper_preserves_draft_and_rebinds_next_plan_after_relayout(self):
        state = self.legacy_paper_state()
        paper = self.artifact(state, "paper")
        with self.assertRaises(ResearchFlowError):
            self.act(state, "reopen_paper")
        confirmed = self.act(state, "confirm_paper", {"paper_sha256": paper["paper_sha256"]})
        plan = self.artifact(confirmed, "results")["execution_plan"]
        base = self.service._root(state["session_id"]) / "execution" / "confirmatory"
        with mock.patch.object(self.service, "_start", side_effect=AssertionError("unexpected generation")):
            reopened = self.act(confirmed, "reopen_paper")
        self.assertEqual(reopened["current_stage"], "paper")
        self.assertEqual(reopened["stages"][4]["status"], "awaiting_confirmation")
        self.assertEqual(reopened["stages"][4]["attempt"], state["stages"][4]["attempt"])
        self.assertEqual(self.artifact(reopened, "paper"), paper)
        self.assertEqual(reopened["decisions"], state["decisions"])
        self.assertIsNone(self.artifact(reopened, "results"))
        self.assertEqual(reopened["stages"][5]["status"], "pending")
        self.assertFalse((base / "active-plan.json").exists())
        self.assertTrue((base / plan["attempt_id"] / "plan.json").is_file())
        revised = self.act(reopened, "relayout_paper", {"paper_sha256": paper["paper_sha256"]})
        new_paper = self.artifact(revised, "paper")
        self.assertEqual(revised["stages"][4]["attempt"], state["stages"][4]["attempt"] + 1)
        next_state = self.act(revised, "confirm_paper", {"paper_sha256": new_paper["paper_sha256"]})
        next_plan = self.artifact(next_state, "results")["execution_plan"]
        self.assertNotEqual(next_plan["attempt_id"], plan["attempt_id"])
        saved = json.loads((base / next_plan["attempt_id"] / "plan.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["bindings"]["paper_sha256"], new_paper["paper_sha256"])

    def test_reopen_paper_accepts_failed_but_not_running_or_successful_execution(self):
        state = self.through_paper()
        state = self.act(state, "confirm_paper", {"paper_sha256": self.artifact(state, "paper")["paper_sha256"]})
        plan = self.artifact(state, "results")["execution_plan"]
        attempt = self.service._root(state["session_id"]) / "execution" / "confirmatory" / plan["attempt_id"]
        write_json_atomic(attempt / "started.json", {})
        with self.assertRaisesRegex(ResearchFlowError, "等待执行结束"):
            self.act(state, "reopen_paper")
        write_json_atomic(attempt / "receipt.json", {"status": "verified", "verified": True})
        with self.assertRaisesRegex(ResearchFlowError, "核对回执"):
            self.act(state, "reopen_paper")
        write_json_atomic(attempt / "receipt.json", {"status": "failed", "verified": False})
        reopened = self.act(state, "reopen_paper")
        self.assertTrue((attempt / "receipt.json").is_file())
        self.assertEqual(reopened["current_stage"], "paper")

    def test_relayout_paper_upgrades_legacy_draft_without_touching_research_fields(self):
        state = self.legacy_paper_state()
        paper = self.artifact(state, "paper")
        old_hash = paper["paper_sha256"]
        old_jobs = copy.deepcopy(state["paper_asset_jobs"])
        state = self.act(state, "relayout_paper", {"paper_sha256": old_hash})
        merged = self.artifact(state, "paper")
        self.assertEqual(merged["asset_rendering"]["float_layout"], "v1")
        self.assertTrue(merged["audit"]["relayout"])
        self.assertNotEqual(merged["paper_sha256"], old_hash)
        self.assertEqual(state["stages"][4]["attempt"], 2)
        self.assertEqual(state["paper_asset_jobs"], old_jobs)
        for field in ("sections", "slots", "tables", "answerability_tables", "display_tables",
                      "figures", "layout", "experiment_settings", "rq_details"):
            self.assertEqual(merged.get(field), paper.get(field), field)
        self.assertEqual(merged["markdown"].count("{{RESULT:"), len(merged["slots"]))
        root = self.service._root(state["session_id"])
        for name in ("pre-experiment-paper.md", "pre-experiment-paper.tex", "pre-experiment-paper.pdf"):
            self.assertTrue((root / "stages" / "paper" / "2" / name).is_file(), name)

    def test_relayout_paper_rejects_stale_hash_and_any_active_asset_job(self):
        state = self.legacy_paper_state()
        paper = self.artifact(state, "paper")
        with self.assertRaises(ResearchFlowConflict):
            self.act(state, "relayout_paper", {"paper_sha256": "0" * 64})
        session_id = state["session_id"]
        for kind in ("figure", "table"):
            with self.subTest(kind=kind):
                future = Future()
                self.service._asset_futures[(session_id, kind)] = future
                try:
                    with self.assertRaises(ResearchFlowConflict):
                        self.act(state, "relayout_paper", {"paper_sha256": paper["paper_sha256"]})
                finally:
                    future.cancel()
                    self.service._asset_futures.pop((session_id, kind), None)
        self.assertEqual(self.service.get(session_id)["stages"][4]["artifact"]["paper_sha256"],
                         paper["paper_sha256"])

    def test_resolve_asset_target_rejects_same_kind_links_and_drifted_reads(self):
        from research_agent import research_flow_writing as writing
        from research_agent.paper_tables import build_tables

        state = self.through_paper()
        session_id = state["session_id"]
        root = self.service._root(session_id)
        loaded = self.service._load(session_id)
        plan = self.service._read_ref(loaded, loaded["input_refs"]["experiment_plan"])
        paper = self.artifact(state, "paper")
        design = {"labels": {}, "captions": {}, "layouts": {}}
        tables = build_tables(plan, paper["slots"], design, paper["layout"]["language"])

        def save(candidate):
            name = "artifact-%s.json" % candidate["paper_sha256"][:8]
            path = root / "stages" / "paper" / "tests" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            write_json_atomic(path, candidate)
            return {"stage": "paper", "name": name, "path": path.relative_to(root).as_posix()}

        base = paper
        figure_paper = writing.apply_method_figure(
            base, svg=self.FIGURE_SVG, manifest_sha256="1" * 64, asset_ids=[],
            asset_revision={"kind": "figure", "parent_paper_sha256": base["paper_sha256"]})
        table_on_base = writing.apply_table_design(
            base, design, tables,
            asset_revision={"kind": "table", "parent_paper_sha256": base["paper_sha256"]})
        table_on_figure = writing.apply_table_design(
            figure_paper, design, tables,
            asset_revision={"kind": "table", "parent_paper_sha256": figure_paper["paper_sha256"]})
        fabricated = {"session_id": session_id,
                      "artifacts": [save(base), save(figure_paper), save(table_on_base), save(table_on_figure)]}
        self.assertIsNotNone(self.service._resolve_asset_target(
            fabricated, "figure", base["paper_sha256"], base))
        # A figure job may stack over one table-only revision of its base...
        stacked = self.service._resolve_asset_target(
            fabricated, "figure", base["paper_sha256"], table_on_base)
        self.assertEqual(stacked["paper_sha256"], table_on_base["paper_sha256"])
        # ...but a same-kind link in the chain makes the candidate stale (design/197 §5.4).
        self.assertIsNone(self.service._resolve_asset_target(
            fabricated, "figure", base["paper_sha256"], table_on_figure))
        self.assertIsNone(self.service._resolve_asset_target(
            fabricated, "table", figure_paper["paper_sha256"], table_on_figure))
        drifted = copy.deepcopy(table_on_base)
        drifted["sections"][0]["text"] += " rewritten"
        self.assertIsNone(self.service._resolve_asset_target(
            fabricated, "table", base["paper_sha256"], drifted))
        orphan = writing.apply_table_design(
            base, design, tables, asset_revision={"kind": "table", "parent_paper_sha256": "9" * 64})
        self.assertIsNone(self.service._resolve_asset_target(
            fabricated, "table", base["paper_sha256"], orphan))


    def test_figure_timeout_is_configurable_and_failed_scene_can_resume(self):
        env, figure_cat, art_cat = self._asset_env()
        calls = []

        def draw_then_timeout(method_path, output_dir, *args, timeout=900, **kwargs):
            calls.append((Path(output_dir), timeout))
            if len(calls) == 1:
                # A draw that finished the scene but the DSH process then timed out.
                output = Path(output_dir)
                output.mkdir(parents=True, exist_ok=True)
                (output / "method.scene.json").write_text('{"schema_version": "astradraw-scene-v1", "objects": []}',
                                                          encoding="utf-8")
                (output / "asset-selection.json").write_text('{"ids": []}', encoding="utf-8")
                raise RuntimeError("DSH draw-0 exceeded 1234 seconds; see draw-0.jsonl")
            return self._figure_compose()(method_path, output_dir, *args, timeout=timeout, **kwargs)

        with env, figure_cat, art_cat:
            with mock.patch.dict(os.environ, {"RESEARCH_M5_FIGURE_TIMEOUT": "1234"}), \
                 mock.patch("research_agent.figure_dsh.compose", side_effect=draw_then_timeout):
                state = self.through_paper()
                paper = self.artifact(state, "paper")
                state = self.act(state, "optimize_paper_figure", {"paper_sha256": paper["paper_sha256"]})
                job = state["paper_asset_jobs"]["figure"]
                self.assertEqual(job["status"], "failed")
                self.assertIn("draw-0.jsonl", job["error"])
                self.assertEqual(self.artifact(state, "paper")["paper_sha256"], paper["paper_sha256"])
                failed_id = job["job_id"]
                # resume=true reuses the failed job's directory, so the finished scene survives
                self.assertTrue((self.project / "runs" / state["session_id"] / "stages" / "paper" / "jobs"
                                 / failed_id / "figure" / "method.scene.json").is_file())
                state = self.act(state, "optimize_paper_figure",
                                 {"paper_sha256": paper["paper_sha256"], "resume": True})
                resumed = state["paper_asset_jobs"]["figure"]
                self.assertEqual(resumed["status"], "succeeded")
                self.assertEqual(resumed["job_id"], failed_id)
            self.assertEqual(calls[0][0], calls[1][0])
            self.assertEqual(calls[0][1], 1234)
            self.assertEqual(calls[1][1], 1234)
            self.assertIn(r"\includegraphics", self.artifact(state, "paper")["latex"])
            # The default budget doubles 900 without an override.
            seen = []

            def default_compose(method_path, output_dir, *args, timeout=900, **kwargs):
                seen.append(timeout)
                return self._figure_compose()(method_path, output_dir, *args, timeout=timeout, **kwargs)

            with mock.patch("research_agent.figure_dsh.compose", side_effect=default_compose) as spy:
                state = self.act(state, "optimize_paper_figure",
                                 {"paper_sha256": self.artifact(state, "paper")["paper_sha256"]})
                self.assertEqual(state["paper_asset_jobs"]["figure"]["status"], "succeeded")
                spy.assert_called_once()
                self.assertEqual(seen, [1800])

    def test_insert_paper_figure_installs_needs_review_candidate_without_redrawing(self):
        env, figure_cat, art_cat = self._asset_env()
        with env, figure_cat, art_cat, \
             mock.patch("research_agent.figure_dsh.compose",
                        side_effect=self._figure_compose(status="needs_review")) as compose:
            state = self.through_paper()
            base = self.artifact(state, "paper")
            state = self.act(state, "optimize_paper_figure", {"paper_sha256": base["paper_sha256"]})
            job = state["paper_asset_jobs"]["figure"]
            self.assertEqual(job["status"], "needs_review")
            self.assertTrue(job["candidate_artifact_ids"])
            self.assertEqual(self.artifact(state, "paper")["paper_sha256"], base["paper_sha256"])
            compose.assert_called_once()
            job_root = self.project / "runs" / state["session_id"] / "stages" / "paper" / "jobs" / job["job_id"]
            saved_inputs = json.loads((job_root / "inputs.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_inputs["base_paper_sha256"], base["paper_sha256"])
            # Design/197 v3: manual insertion is the human confirmation a needs_review candidate
            # was waiting for; it installs the exported SVG without starting a new DSH round.
            state = self.act(state, "insert_paper_figure",
                             {"paper_sha256": base["paper_sha256"], "job_id": job["job_id"]})
            compose.assert_called_once()
        merged = self.artifact(state, "paper")
        figure = next(item for item in merged["figures"] if item["figure_id"] == "FIG-METHOD")
        self.assertTrue(figure["publication_asset"])
        self.assertFalse(figure["review_passed"])
        self.assertIn("crowded middle panel", figure["review_issues"])
        self.assertEqual(merged["asset_revision"]["kind"], "figure")
        self.assertEqual(merged["asset_revision"]["parent_paper_sha256"], base["paper_sha256"])
        self.assertEqual(merged["asset_revision"]["job_base_paper_sha256"], base["paper_sha256"])
        self.assertTrue(merged["asset_revision"]["manual_insert"])
        self.assertIn(r"\includegraphics", merged["latex"])
        self.assertEqual(state["stages"][4]["attempt"], 2)
        self.assertEqual(state["stages"][4]["status"], "awaiting_confirmation")
        job = state["paper_asset_jobs"]["figure"]
        self.assertEqual(job["status"], "succeeded")
        self.assertTrue(job["manual_insert"])
        self.assertEqual(job["job_id"], merged["asset_revision"]["job_id"])
        self.assertEqual(job["result_paper_sha256"], merged["paper_sha256"])
        state = self.act(state, "confirm_paper", {"paper_sha256": merged["paper_sha256"]})
        self.assertEqual(state["current_stage"], "results")

    def test_insert_paper_figure_history_path_and_guards(self):
        env, figure_cat, art_cat = self._asset_env()

        def boom(method_path, output_dir, *args, **kwargs):
            raise RuntimeError("DSH draw-0 failed; see %s" % (Path(output_dir) / "draw-0.jsonl"))

        with env, figure_cat, art_cat:
            state = self.through_paper()
            base = self.artifact(state, "paper")
            with mock.patch("research_agent.figure_dsh.compose",
                            side_effect=self._figure_compose(status="needs_review")):
                state = self.act(state, "optimize_paper_figure", {"paper_sha256": base["paper_sha256"]})
            historic = state["paper_asset_jobs"]["figure"]
            job_root = self.project / "runs" / state["session_id"] / "stages" / "paper" / "jobs" / historic["job_id"]
            manifest = json.loads((job_root / "figure" / "final" / "method.manifest.json").read_text(encoding="utf-8"))
            svg_path = Path(manifest["files"]["svg"])
            original_svg = svg_path.read_text(encoding="utf-8")
            original_inputs = json.loads((job_root / "inputs.json").read_text(encoding="utf-8"))
            # A later failed same-kind job replaced the entry; insertion still reaches the
            # historic candidate by job_id (the picker path, design/197 v3).
            with mock.patch("research_agent.figure_dsh.compose", side_effect=boom):
                state = self.act(state, "optimize_paper_figure", {"paper_sha256": base["paper_sha256"]})
            self.assertEqual(state["paper_asset_jobs"]["figure"]["status"], "failed")
            with self.assertRaises(ResearchFlowError) as caught:
                self.act(state, "insert_paper_figure", {"paper_sha256": base["paper_sha256"],
                                                          "job_id": "asset-nonexistent"})
            self.assertIn("最终产物", str(caught.exception))
            svg_path.write_text(original_svg + "<rect/>", encoding="utf-8")
            with self.assertRaises(ResearchFlowError) as caught:
                self.act(state, "insert_paper_figure", {"paper_sha256": base["paper_sha256"],
                                                          "job_id": historic["job_id"]})
            self.assertIn("哈希不一致", str(caught.exception))
            svg_path.write_text(original_svg, encoding="utf-8")
            (job_root / "inputs.json").write_text(
                json.dumps(dict(original_inputs, method_section="changed")), encoding="utf-8")
            with self.assertRaises(ResearchFlowError) as caught:
                self.act(state, "insert_paper_figure", {"paper_sha256": base["paper_sha256"],
                                                          "job_id": historic["job_id"]})
            self.assertIn("方法节", str(caught.exception))
            (job_root / "inputs.json").write_text(json.dumps(original_inputs), encoding="utf-8")
            with mock.patch("research_agent.figure_dsh.compose") as spy:
                state = self.act(state, "insert_paper_figure",
                                 {"paper_sha256": base["paper_sha256"], "job_id": historic["job_id"]})
                spy.assert_not_called()
            merged = self.artifact(state, "paper")
            self.assertTrue(next(item for item in merged["figures"]
                                 if item["figure_id"] == "FIG-METHOD")["publication_asset"])
            self.assertEqual(merged["asset_revision"]["job_id"], historic["job_id"])
            self.assertEqual(state["paper_asset_jobs"]["figure"]["status"], "succeeded")
            self.assertEqual(state["stages"][4]["attempt"], 2)
            self.assertEqual(state["status"], "waiting")
            # A running same-kind job blocks insertion until it finishes; then the new
            # candidate can also be installed (manual swap between candidates is allowed).
            service, manual = self._manual_service()
            try:
                fresh = service.get(state["session_id"])
                running = service.action(fresh["session_id"], "optimize_paper_figure", fresh["revision"],
                                         {"paper_sha256": merged["paper_sha256"]})
                self.assertEqual(running["paper_asset_jobs"]["figure"]["status"], "running")
                with self.assertRaises(ResearchFlowConflict):
                    service.action(running["session_id"], "insert_paper_figure", running["revision"],
                                    {"paper_sha256": merged["paper_sha256"], "job_id": historic["job_id"]})
                with mock.patch("research_agent.figure_dsh.compose",
                                side_effect=self._figure_compose(status="needs_review")):
                    manual.run(index=0)
                after = service.get(state["session_id"])
                self.assertEqual(after["paper_asset_jobs"]["figure"]["status"], "needs_review")
                after = service.action(after["session_id"], "insert_paper_figure", after["revision"],
                                       {"paper_sha256": self.artifact(after, "paper")["paper_sha256"],
                                        "job_id": after["paper_asset_jobs"]["figure"]["job_id"]})
                self.assertEqual(after["paper_asset_jobs"]["figure"]["status"], "succeeded")
                self.assertTrue(after["paper_asset_jobs"]["figure"]["manual_insert"])
                self.assertEqual(after["stages"][4]["attempt"], 3)
            finally:
                service.shutdown()

    def test_m5_dsh_failure_keeps_default_tables_and_does_not_block(self):
        with mock.patch.dict(os.environ, {"RESEARCH_M5_DSH_PATCH": str(self.root / "missing.patch.yml")}):
            state = self.through_paper()
        paper = self.artifact(state, "paper")
        self.assertNotIn("display_tables", paper)
        self.assertTrue(paper["tables"])
        self.assertTrue(paper["audit"]["ok"])

    def test_m5_audit_receives_upstream_research_contracts(self):
        state = self.through_paper()
        audits = [item for item in self.model.tasks if item.get("task") == "audit_preexperiment"]
        self.assertEqual(len(audits), 1)
        payload = audits[0]
        self.assertTrue(payload["problem"]["research_judgment"])
        self.assertTrue(payload["problem"]["main_rq_draft"])
        self.assertTrue(payload["solution"]["scope_contract"])
        self.assertTrue(payload["solution"]["contrast_contract"])
        self.assertTrue(payload["claim_scope"])

    def test_paper_audit_failure_keeps_draft_and_blocks_confirmation(self):
        state = self.through_rqs()
        state = self.service._load(state["session_id"])
        state["generation_token"] = "test-paper-audit-token"
        self.service._commit(state, "test.paper_audit")
        snapshot = copy.deepcopy(state)
        with mock.patch.object(self.service, "_generate", return_value=({"audit": {"ok": False}, "status": "needs_input"}, {})):
            self.service._work(snapshot, "paper")
        saved = self.service.get(state["session_id"])
        self.assertEqual(saved["stages"][4]["status"], "needs_input")
        self.assertIsNotNone(saved["stages"][4].get("artifact"))
        self.assertIn("草稿已保留", saved["stages"][4]["error"])

    def test_model_required_error_detail_is_preserved(self):
        state = self.through_paper()
        state = self.service._load(state["session_id"])
        state["generation_token"] = "test-model-error-token"
        self.service._commit(state, "test.model_error")
        with mock.patch.object(self.service, "_generate", side_effect=ModelRequiredError("model reply is not a JSON object")):
            self.service._work(copy.deepcopy(state), "paper")
        saved = self.service.get(state["session_id"])
        self.assertEqual(saved["stages"][4]["status"], "needs_model")
        self.assertEqual(saved["stages"][4]["error"], "model reply is not a JSON object")

    def test_paper_revise_can_rewrite_only_selected_sections(self):
        state = self.through_paper()
        before = self.artifact(state, "paper")
        self.model.paper.payloads = []
        state = self.act(state, "revise", {"from_stage": "paper", "sections": ["introduction"],
                                           "feedback": "Rewrite only the introduction.", "human_reason": "定点修订引言。"})
        after = self.artifact(state, "paper")
        drafted = [payload["section_id"] for payload in self.model.paper.payloads if payload.get("task") == "paper_section"]
        self.assertEqual(drafted, ["introduction"])
        self.assertEqual(after["sections"][1]["text"], before["sections"][1]["text"])

    def test_retrieval_budgets_use_separate_defaults_and_keep_legacy_value(self):
        state = self.create()
        self.assertEqual(state["config"]["max_sources"], 32)
        self.assertEqual(state["config"]["technology_max_sources"], 24)
        self.assertEqual(state["config"]["layout"]["target_pages"], 8)
        self.assertEqual(state["config"]["layout"]["profile_id"], "meeting_8p")

        payload = {"domain": "Archive retrieval", "source": "fixture", "max_sources": 4}
        legacy = self.service.create(payload)["config"]
        self.assertEqual((legacy["max_sources"], legacy["technology_max_sources"]), (4, 4))

        separate = self.service.create(dict(payload, max_sources=32, technology_max_sources=18))["config"]
        self.assertEqual((separate["max_sources"], separate["technology_max_sources"]), (32, 18))

    def test_m2_arxiv_passes_distinct_routes_under_one_budget(self):
        from research_agent.arxiv_harvest import HarvestReceipt

        state = self.create()
        self.source_patch.stop()
        state["config"].update(technology_source="arxiv", allow_network=True, technology_max_sources=18)
        state["stages"][1]["attempt"] = 2
        routes = [
            {"query": "fixed effects regression", "purpose": "Estimate a pooled effect"},
            {"query": "interrupted time series", "purpose": "Estimate effects over time"},
        ]
        response = {"routes": routes + [{"query": "Fixed Effects Regression", "purpose": "Duplicate"}]}
        target = self.project / "runs" / state["session_id"] / "inputs" / "technology" / "attempt-2"
        (target / "corpus").mkdir(parents=True)
        (target / "corpus" / "paper.txt").write_text("Complete methods.", encoding="utf-8")
        receipt = HarvestReceipt(status="ok", question=routes[0]["query"], literature=literature())
        full_paper = {"source_id": "P-1", "sections": [{"name": "Methods", "text": "Complete methods."}]}
        with mock.patch.object(self.model, "complete", return_value=json.dumps(response)):
            with mock.patch("research_agent.arxiv_harvest.harvest", return_value=receipt) as harvest:
                with mock.patch.object(self.service, "_full_documents", return_value=[full_paper]) as read_full:
                    result = self.service._retrieve(state, "technology", "statistical methods", self.model)
                read_full.assert_called_once()
                harvest.assert_called_once()
                self.assertEqual(harvest.call_args.kwargs["planned_routes"], routes)
                self.assertEqual(harvest.call_args.kwargs["max_sources"], 18)
                self.assertEqual(harvest.call_args.kwargs["max_results_per_query"], 50)
        self.assertEqual(result["documents"], [full_paper])
        self.assertEqual(result["local_corpus"], "inputs/technology/attempt-2/corpus")
        self.assertTrue((target / "harvest-receipt.json").is_file())

    def test_m2_arxiv_accepts_established_long_method_query(self):
        from research_agent.arxiv_harvest import HarvestReceipt

        state = self.create()
        self.source_patch.stop()
        state["config"].update(technology_source="arxiv", allow_network=True, technology_max_sources=18)
        state["stages"][1]["attempt"] = 2
        target = self.project / "runs" / state["session_id"] / "inputs" / "technology" / "attempt-2"
        (target / "corpus").mkdir(parents=True)
        (target / "corpus" / "paper.txt").write_text("Complete methods.", encoding="utf-8")
        query = "false positive rate upper confidence bound binomial proportion clopper pearson distribution shift"
        routes = [{"query": query, "purpose": "Estimate bounded false-positive risk"}]
        receipt = HarvestReceipt(status="ok", question=query, literature=literature(),
                                 query_plan=[{"query": query, "hits": 4, "status": "ok"}])
        with mock.patch.object(self.model, "complete", return_value=json.dumps({"routes": routes})) as complete:
            with mock.patch("research_agent.arxiv_harvest.harvest", return_value=receipt) as harvest:
                with mock.patch.object(self.service, "_full_documents", return_value=[]):
                    self.service._retrieve(state, "technology", "statistical methods", self.model)
        self.assertEqual(complete.call_count, 1)
        harvest.assert_called_once()
        self.assertEqual(harvest.call_args.kwargs["planned_routes"], routes)

    def test_m2_arxiv_adapts_zero_hit_routes(self):
        from research_agent.arxiv_harvest import HarvestReceipt

        state = self.create()
        self.source_patch.stop()
        state["config"].update(technology_source="arxiv", allow_network=True, technology_max_sources=18)
        state["stages"][1]["attempt"] = 2
        target = self.project / "runs" / state["session_id"] / "inputs" / "technology" / "attempt-2"
        (target / "corpus").mkdir(parents=True)
        (target / "corpus" / "paper.txt").write_text("Complete methods.", encoding="utf-8")
        initial_routes = [{"query": "rare method name evaluation", "purpose": "Specific method"},
                          {"query": "risk control", "purpose": "Broader mechanism"}]
        repaired_routes = [{"query": "conformal risk control", "purpose": "Bounded risk control"},
                           {"query": "sequential testing", "purpose": "Alternative mechanism"}]
        initial = HarvestReceipt(status="ok", question=initial_routes[0]["query"], literature=literature(),
                                 query_plan=[{"query": initial_routes[0]["query"], "hits": 0, "status": "ok"},
                                             {"query": initial_routes[1]["query"], "hits": 5, "status": "ok"}])
        final = HarvestReceipt(status="ok", question=repaired_routes[0]["query"], literature=literature(),
                               candidates=[{"title": "New conformal paper", "arxiv_id": "arXiv:2601.00001"}],
                               query_plan=[{"query": repaired_routes[0]["query"], "hits": 8, "status": "ok"},
                                           {"query": repaired_routes[1]["query"], "hits": 6, "status": "ok"}])
        with mock.patch.object(self.model, "complete", side_effect=[json.dumps({"routes": initial_routes}),
                                                                      json.dumps({"routes": repaired_routes})]) as complete:
            with mock.patch("research_agent.arxiv_harvest.harvest", side_effect=[initial, final]) as harvest:
                with mock.patch.object(self.service, "_full_documents", return_value=[]):
                    result = self.service._retrieve(state, "technology", "statistical methods", self.model)
        self.assertEqual(complete.call_count, 2)
        self.assertEqual(harvest.call_count, 2)
        self.assertEqual(harvest.call_args.kwargs["planned_routes"], repaired_routes)
        self.assertEqual(result["retrieval_adaptation"]["reasons"], ["zero_hit_routes", "model_gap_audit"])
        self.assertEqual(result["retrieval_adaptation"]["new_candidate_titles"], ["New conformal paper"])
        self.assertTrue((target / "harvest-receipt-initial.json").is_file())

    def test_m2_arxiv_adapts_partial_search_failures(self):
        from research_agent.arxiv_harvest import HarvestReceipt

        state = self.create()
        self.source_patch.stop()
        state["config"].update(technology_source="arxiv", allow_network=True, technology_max_sources=18)
        state["stages"][1]["attempt"] = 2
        target = self.project / "runs" / state["session_id"] / "inputs" / "technology" / "attempt-2"
        (target / "corpus").mkdir(parents=True)
        (target / "corpus" / "paper.txt").write_text("Complete methods.", encoding="utf-8")
        initial_routes = [{"query": "narrow query", "purpose": "Narrow"}, {"query": "stable retrieval", "purpose": "Stable"}]
        repaired_routes = [{"query": "broad query reformulation", "purpose": "Broad"}, {"query": "stable retrieval", "purpose": "Stable"}]
        initial = HarvestReceipt(status="ok", question=initial_routes[0]["query"], literature=literature(),
                                 candidates=[{"title": "Existing paper", "arxiv_id": "arXiv:2601.00001"}],
                                 query_plan=[{"query": initial_routes[0]["query"], "hits": 0, "status": "failed"},
                                             {"query": initial_routes[1]["query"], "hits": 5, "status": "ok"}],
                                 errors=["search failed for 'route-1': HTTP 429"])
        final = HarvestReceipt(status="ok", question=repaired_routes[0]["query"], literature=literature(),
                               candidates=[{"title": "Existing paper", "arxiv_id": "arXiv:2601.00001"},
                                           {"title": "New paper", "arxiv_id": "arXiv:2601.00002"}],
                               query_plan=[{"query": repaired_routes[0]["query"], "hits": 8, "status": "ok"},
                                           {"query": repaired_routes[1]["query"], "hits": 5, "status": "ok"}])
        with mock.patch.object(self.model, "complete", side_effect=[json.dumps({"routes": initial_routes}),
                                                                      json.dumps({"needs_followup": True, "reason": "broaden failed route", "routes": repaired_routes})]):
            with mock.patch("research_agent.arxiv_harvest.harvest", side_effect=[initial, final]) as harvest:
                with mock.patch.object(self.service, "_full_documents", return_value=[]):
                    result = self.service._retrieve(state, "technology", "statistical methods", self.model)
        self.assertEqual(harvest.call_count, 2)
        self.assertIn("partial_search_failure", result["retrieval_adaptation"]["reasons"])
        self.assertEqual(result["retrieval_adaptation"]["final_candidate_count"], 2)

    def test_m2_arxiv_adapts_homogeneous_routes(self):
        from research_agent.arxiv_harvest import HarvestReceipt

        state = self.create()
        self.source_patch.stop()
        state["config"].update(technology_source="arxiv", allow_network=True, technology_max_sources=18)
        state["stages"][1]["attempt"] = 2
        target = self.project / "runs" / state["session_id"] / "inputs" / "technology" / "attempt-2"
        (target / "corpus").mkdir(parents=True)
        (target / "corpus" / "paper.txt").write_text("Complete methods.", encoding="utf-8")
        initial_routes = [{"query": "conformal risk control calibration", "purpose": "Calibration"},
                          {"query": "conformal risk control inference", "purpose": "Inference"}]
        repaired_routes = [{"query": "sequential testing", "purpose": "Alternative mechanism"},
                           {"query": "distribution free calibration", "purpose": "Alternative evaluation"}]
        initial = HarvestReceipt(status="ok", question=initial_routes[0]["query"], literature=literature(),
                                 candidates=[{"query_id": "route-1", "title": "Conformal calibration"},
                                             {"query_id": "route-2", "title": "Conformal inference"}],
                                 query_plan=[{"query": row["query"], "hits": 5, "status": "ok"} for row in initial_routes])
        final = HarvestReceipt(status="ok", question=repaired_routes[0]["query"], literature=literature(),
                               query_plan=[{"query": row["query"], "hits": 5, "status": "ok"} for row in repaired_routes])
        with mock.patch.object(self.model, "complete", side_effect=[json.dumps({"routes": initial_routes}),
                                                                      json.dumps({"needs_followup": True, "reason": "Both routes return the same mechanism family.", "routes": repaired_routes})]):
            with mock.patch("research_agent.arxiv_harvest.harvest", side_effect=[initial, final]) as harvest:
                with mock.patch.object(self.service, "_full_documents", return_value=[]):
                    result = self.service._retrieve(state, "technology", "statistical methods", self.model)
        self.assertEqual(harvest.call_count, 2)
        self.assertEqual(result["retrieval_adaptation"]["reasons"], ["model_gap_audit"])
        self.assertEqual(harvest.call_args.kwargs["planned_routes"], repaired_routes)

    def test_m2_arxiv_model_can_reject_lexical_followup(self):
        from research_agent.arxiv_harvest import HarvestReceipt

        state = self.create()
        self.source_patch.stop()
        state["config"].update(technology_source="arxiv", allow_network=True, technology_max_sources=18)
        state["stages"][1]["attempt"] = 2
        target = self.project / "runs" / state["session_id"] / "inputs" / "technology" / "attempt-2"
        (target / "corpus").mkdir(parents=True)
        (target / "corpus" / "paper.txt").write_text("Complete methods.", encoding="utf-8")
        routes = [{"query": "conformal risk control calibration", "purpose": "Calibration"},
                  {"query": "conformal risk control inference", "purpose": "Inference"}]
        receipt = HarvestReceipt(status="ok", question=routes[0]["query"], literature=literature(),
                                 candidates=[{"query_id": "route-1", "title": "Distribution-free calibration"},
                                             {"query_id": "route-2", "title": "Sequential inference"}],
                                 query_plan=[{"query": row["query"], "hits": 5, "status": "ok"} for row in routes])
        with mock.patch.object(self.model, "complete", side_effect=[json.dumps({"routes": routes}),
                                                                      json.dumps({"needs_followup": False, "reason": "The hit papers cover distinct mechanisms.", "routes": routes})]):
            with mock.patch("research_agent.arxiv_harvest.harvest", return_value=receipt) as harvest:
                with mock.patch.object(self.service, "_full_documents", return_value=[]):
                    result = self.service._retrieve(state, "technology", "statistical methods", self.model)
        self.assertEqual(harvest.call_count, 1)
        self.assertFalse(result["retrieval_adaptation"]["needs_followup"])

    def test_m2_arxiv_reviews_actual_titles_for_high_yield_distinct_routes(self):
        from research_agent.arxiv_harvest import HarvestReceipt

        state = self.create()
        self.source_patch.stop()
        state["config"].update(technology_source="arxiv", allow_network=True, technology_max_sources=18)
        state["stages"][1]["attempt"] = 2
        target = self.project / "runs" / state["session_id"] / "inputs" / "technology" / "attempt-2"
        (target / "corpus").mkdir(parents=True)
        (target / "corpus" / "paper.txt").write_text("Complete methods.", encoding="utf-8")
        routes = [{"query": "conformal risk control", "purpose": "Calibration"},
                  {"query": "sequential testing", "purpose": "Inference"}]
        candidates = [{"query_id": "route-%d" % (index % 2 + 1), "title": "Paper %d" % index} for index in range(10)]
        receipt = HarvestReceipt(status="ok", question=routes[0]["query"], literature=literature(), candidates=candidates,
                                 query_plan=[{"query": row["query"], "hits": 5, "status": "ok"} for row in routes])
        with mock.patch.object(self.model, "complete", return_value=json.dumps({"routes": routes})) as complete:
            with mock.patch("research_agent.arxiv_harvest.harvest", return_value=receipt) as harvest:
                with mock.patch.object(self.service, "_full_documents", return_value=[]):
                    self.service._retrieve(state, "technology", "statistical methods", self.model)
        self.assertEqual(complete.call_count, 2)
        self.assertIn("Paper 9", complete.call_args.args[0][-1]["content"])
        self.assertEqual(harvest.call_count, 1)

    def test_paper_reuses_verified_workspace_scan_and_detects_later_file_edit(self):
        from research_agent import research_flow_execution as execution
        from research_agent.research_flow_paper_inputs import method_writing_material

        session = self.through_rqs()
        state = self.service._load(session["session_id"])
        verified_workspace = {}
        with mock.patch.object(execution, "_tree", wraps=execution._tree) as scan:
            receipt = self.service._fresh_method(state, verified_workspace=verified_workspace)
            facts, read_code = method_writing_material(receipt, verified_workspace)
            workspace = verified_workspace["root"]
            workspace_calls = [call for call in scan.call_args_list if call.args[0] == workspace]
            self.assertEqual(len(workspace_calls), 1)
        self.assertEqual(facts["code_sha256"], receipt["code_sha256"])
        self.assertNotIn("snapshot", receipt)

        request = [{"path": "experiment.py", "start_line": 1, "end_line": 5}]
        excerpts, warnings = read_code(request)
        self.assertTrue(excerpts)
        self.assertFalse(warnings)
        with (workspace / "experiment.py").open("a", encoding="utf-8") as out:
            out.write("\n# Edited after workspace verification.\n")
        excerpts, warnings = read_code(request)
        self.assertFalse(excerpts)
        self.assertTrue(warnings)

    def test_all_six_tasks_run_in_order_without_claim_signatures(self):
        state = self.through_paper()
        paper = self.artifact(state, "paper")
        self.assertEqual(paper["phase"], "pre_experiment")
        self.assertEqual(paper["layout"]["profile_id"], "meeting_6p")
        self.assertIn("{{RESULT:", paper["markdown"])
        writing = paper["writing_inputs"]
        self.assertTrue(writing["technology_reference_ids"])
        self.assertEqual(writing["code_excerpts"][0]["path"], "experiment.py")
        self.assertNotIn("text", writing["code_excerpts"][0])
        method_prompt = next(item for item in self.model.paper.payloads if item.get("section_id") == "method")
        self.assertIn("plan", method_prompt["code_excerpts"][0]["text"])
        self.assertEqual(method_prompt["outline"], writing["outline"]["method"])
        self.assertFalse((self.project / "runs" / state["session_id"] / "execution" / "confirmatory").exists())
        state = self.act(state, "confirm_paper", {"paper_sha256": paper["paper_sha256"], "human_reason": "已核对占位稿与实验安排"})
        self.assertEqual(state["current_stage"], "results")
        state = self.execute_stage(state, "confirmatory")
        self.assertEqual(state["status"], "completed")
        self.assertEqual([call.args[0] for call in self.service._model.call_args_list],
                         ["literature", "literature", "idea", "idea", "idea", "experiment", "experiment", "experiment", "experiment", "paper", "experiment"])
        self.assertTrue(all(stage["status"] == "completed" for stage in state["stages"]))
        filled = self.artifact(state, "results")["paper"]
        self.assertEqual(filled["status"], "filled_unpublished")
        self.assertFalse(filled["submission_ready"])
        self.assertNotIn("{{RESULT:", filled["markdown"])
        self.assertTrue(all(slot["value"] < 0 for slot in filled["slots"]))
        self.assertEqual(set(state["decisions"]), {"domain", "problem", "plan", "rq", "paper"})
        self.assertEqual(state["decisions"]["domain"]["checkpoint"], "H0")
        self.assertEqual(state["decisions"]["problem"]["checkpoint"], "H1")
        self.assertEqual(state["decisions"]["problem"]["human_reason"], "")
        self.assertEqual(state["decisions"]["plan"]["checkpoint"], "H2")
        self.assertEqual(state["decisions"]["plan"]["source"], "plan_selection")
        self.assertEqual(state["decisions"]["rq"]["checkpoint"], "H4")
        self.assertEqual(state["decisions"]["paper"]["checkpoint"], "H5")
        self.assertEqual(state["decisions"]["paper"]["human_reason"], "已核对占位稿与实验安排")
        self.assertTrue(state["decisions"]["plan"]["harness_receipt_sha256"])
        self.assertTrue(state["decisions"]["paper"]["result_receipt_sha256"])
        self.assertIn(state["decisions"]["problem"]["research_judgment"]["sha256"], state["decisions"]["problem"]["dependency_sha256"])
        self.assertIn(state["decisions"]["plan"]["main_rq_draft"]["sha256"], state["decisions"]["plan"]["dependency_sha256"])
        self.assertIn(state["decisions"]["plan"]["scope_contract"]["sha256"], state["decisions"]["plan"]["dependency_sha256"])
        internal_state = self.service._load(state["session_id"])
        confirmed_plan = self.service._read_ref(internal_state, internal_state["input_refs"]["experiment_plan"])
        self.assertIn(confirmed_plan["claim_scope"]["sha256"], state["decisions"]["rq"]["dependency_sha256"])
        self.assertEqual(self.artifact(state, "paper")["claim_scope"], confirmed_plan["claim_scope"])
        self.assertEqual(list(self.project.rglob("claim.json")), [])
        self.assertEqual(list(self.project.rglob("signature.json")), [])
        self.assertTrue(any(item["name"] == "working-paper.md" for item in state["artifacts"]))
        self.assertTrue(any(item["name"] == "pre-experiment-paper.tex" for item in state["artifacts"]))
        self.assertTrue(any(item["name"] == "working-paper.tex" for item in state["artifacts"]))
        self.assertTrue(any(item["name"] == "pre-experiment-paper.pdf" for item in state["artifacts"]))
        self.assertTrue(any(item["name"] == "working-paper.pdf" for item in state["artifacts"]))
        self.assertTrue(any(item["kind"] == "image" for item in state["artifacts"]))

    def test_failed_pdf_compile_preserves_source_and_records_failure(self):
        from research_agent.research_flow_latex import LatexCompileError

        with mock.patch("research_agent.research_flow_latex.compile_working_latex",
                        side_effect=LatexCompileError("missing dependency")):
            state = self.through_paper()
        names = {item["name"]: item for item in state["artifacts"]}
        self.assertIn("pre-experiment-paper.tex", names)
        self.assertNotIn("pre-experiment-paper.pdf", names)
        record = names["pre-experiment-paper-compile.json"]
        path = self.service.artifact_path(state["session_id"], record["id"])
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["status"], "compile_failed")

    def test_domain_confirmation_rejects_unapproved_network_and_fixture_mixing(self):
        for payload in ({"domain": "Archive", "source": "arxiv", "allow_network": False},
                        {"domain": "Archive", "source": "fixture", "technology_source": "real"},
                        {"domain": "X", "source": "fixture"}):
            with self.subTest(payload=payload), self.assertRaises(ResearchFlowError):
                self.service.create(payload)
        self.assertFalse((self.project / "project.json").exists())

    def test_model_unavailable_stops_before_retrieval_and_can_resume(self):
        with mock.patch.object(self.service, "_model", side_effect=ModelRequiredError("missing")), mock.patch.object(self.service, "_retrieve") as retrieve:
            state = self.create()
            self.assertEqual(state["stages"][0]["status"], "needs_model")
            retrieve.assert_not_called()
        state = self.act(state, "retry")
        self.assertEqual(state["stages"][0]["status"], "awaiting_confirmation")

    def test_stage_models_honor_bindings_and_only_default_if_unbound(self):
        store, keys = GatewayStore(), SessionKeyStore()
        store.set_binding("literature", "glm-flash")
        keys.set("zhipu", "fixture-relay")
        service = ResearchFlowService(self.project, source_root=self.root, gateway=ModelGateway(store, keys),
                                      executor=InlineExecutor())
        with mock.patch.dict("os.environ", {"DEEPSEEK_API_KEY": "", "ZHIPU_API_KEY": ""}):
            self.assertEqual(service._model("literature", "M1").request_timeout, 600)
            self.assertEqual(service._model("literature", "M1").profile_id, "glm-flash")
            with self.assertRaisesRegex(ModelRequiredError, "尚未绑定"):
                service._model("idea", "M2")
            keys.set("deepseek", "fixture-default")
            for module in ("idea", "experiment", "paper"):
                self.assertEqual(service._model(module, "unbound").profile_id, "deepseek")
                store.set_binding(module, "glm-flash")
                self.assertEqual(service._model(module, "bound").profile_id, "glm-flash")
            keys.clear("zhipu")
            with self.assertRaisesRegex(ModelRequiredError, "glm-flash"):
                service._model("literature", "unavailable bound model")

    def test_host_pending_preserves_task_boundary(self):
        with mock.patch.object(self.service, "_model", side_effect=ModelTurnPending("waiting", "MT-TEST", "a" * 64)):
            state = self.create()
        self.assertEqual(state["pending_turn"]["turn_id"], "MT-TEST")
        self.assertEqual(state["current_stage"], "problem")
        self.assertIsNone(state["stages"][0]["artifact"])

    def test_revision_and_stage_checks_refuse_skipping_paper_confirmation(self):
        state = self.create()
        with self.assertRaises(ResearchFlowConflict):
            self.service.action(state["session_id"], "retry", state["revision"] - 1, {})
        with self.assertRaises(ResearchFlowError):
            self.act(state, "confirm_paper", {"paper_sha256": "a" * 64})
        with self.assertRaises(ResearchFlowError):
            self.act(state, "ingest_execution", {"purpose": "confirmatory"})
        self.assertEqual(self.service.get(state["session_id"])["current_stage"], "problem")

    def test_revising_upstream_invalidates_dependents_without_deleting_history(self):
        state = self.through_plan()
        previous = list(state["artifacts"])
        state = self.act(state, "revise", {"from_stage": "problem", "domain": "Archive reliability"})
        self.assertEqual(state["domain"], "Archive reliability")
        self.assertEqual(state["decisions"]["domain"]["checkpoint"], "H0")
        self.assertEqual(state["decisions"]["domain"]["object_id"], "Archive reliability")
        self.assertNotIn("problem", state["decisions"])
        self.assertTrue(all(stage["status"] == "pending" for stage in state["stages"][1:]))
        for item in previous:
            self.assertTrue(self.service.artifact_path(state["session_id"], item["id"]).is_file())

    def test_revising_method_clears_its_previous_verification(self):
        state = self.through_rqs()
        self.assertTrue(state["decisions"]["plan"]["harness_receipt_sha256"])
        revised = self.act(state, "revise", {"from_stage": "method"})
        self.assertEqual(revised["current_stage"], "method")
        self.assertEqual(revised["decisions"]["plan"]["proposal_id"], state["decisions"]["plan"]["proposal_id"])
        self.assertNotIn("harness_receipt_sha256", revised["decisions"]["plan"])
        self.assertIsNone(self.artifact(revised, "experiment"))

    def test_rq_revision_can_reuse_matrix_without_regenerating_m4(self):
        self.assertTrue(self.service.capabilities()["rq_matrix_reuse"])
        state = self.through_paper()
        experiment = self.artifact(state, "experiment")
        matrix_sha256 = experiment["matrix"]["matrix_sha256"]
        previous_plan_id = next(item["id"] for item in state["artifacts"] if item["name"] == "experiment-plan.json")
        previous_plan_path = self.service.artifact_path(state["session_id"], previous_plan_id)
        attempt = next(stage["attempt"] for stage in state["stages"] if stage["id"] == "experiment")
        with mock.patch.object(self.service, "_generate", wraps=self.service._generate) as generate:
            revised = self.act(state, "revise", {"from_stage": "experiment", "reuse_matrix": True})
        generate.assert_not_called()
        self.assertEqual(revised["current_stage"], "experiment")
        experiment_stage = next(stage for stage in revised["stages"] if stage["id"] == "experiment")
        self.assertEqual(experiment_stage["status"], "awaiting_confirmation")
        self.assertEqual(experiment_stage["attempt"], attempt + 1)
        self.assertEqual(experiment_stage["artifact"]["matrix"]["matrix_sha256"], matrix_sha256)
        self.assertNotIn("rq", revised["decisions"])
        self.assertNotIn("paper", revised["decisions"])
        with self.assertRaisesRegex(ResearchFlowError, "只有从论文或结果阶段返回 RQ"):
            self.act(revised, "revise", {"from_stage": "experiment", "reuse_matrix": True})
        confirmed = self.act(revised, "confirm_rqs", {
            "selected_ids": experiment["matrix"]["default_selected_ids"], "config": experiment["plan_config"],
            "layout": {"language": "en", "target_pages": 6, "profile_id": "meeting_6p"}})
        self.assertEqual(confirmed["current_stage"], "paper")
        self.assertEqual(self.artifact(confirmed, "experiment")["matrix"]["matrix_sha256"], matrix_sha256)
        self.assertIn("rq", confirmed["decisions"])
        new_plan_id = next(item["id"] for item in reversed(confirmed["artifacts"]) if item["name"] == "experiment-plan.json")
        self.assertNotEqual(new_plan_id, previous_plan_id)
        self.assertTrue(previous_plan_path.is_file())
        self.assertTrue(self.service.artifact_path(confirmed["session_id"], new_plan_id).is_file())

    def test_incomplete_rq_plan_stays_at_the_review_checkpoint(self):
        state = self.through_rqs()
        artifact = self.artifact(state, "experiment")
        diagnostic = next(row for row in artifact["matrix"]["dimensions"] if row["kind"] == "diagnostic")
        override = dict(diagnostic["design"], rq_id=diagnostic["id"], conditions=["default"])
        config = dict(artifact["plan_config"], rq_designs=[override])
        with self.assertRaisesRegex(ResearchFlowError, "实验设计仍有缺口"):
            self.act(state, "confirm_rqs", {"selected_ids": artifact["matrix"]["default_selected_ids"], "config": config})
        current = self.service.get(state["session_id"])
        self.assertEqual(current["revision"], state["revision"])
        self.assertEqual(current["current_stage"], "experiment")
        self.assertNotIn("rq", current["decisions"])

    def test_paper_layout_can_be_revised_without_reconfirming_rqs(self):
        state = self.through_paper()
        with self.assertRaisesRegex(ValueError, "at least 3"):
            self.act(state, "revise", {"from_stage": "paper", "layout": {"target_pages": 2}})
        unchanged = self.service.get(state["session_id"])
        self.assertEqual(unchanged["revision"], state["revision"])
        self.assertEqual(self.artifact(unchanged, "paper"), self.artifact(state, "paper"))

        revised = self.act(state, "revise", {"from_stage": "paper", "layout": {"target_pages": 7}})
        paper = self.artifact(revised, "paper")
        self.assertEqual(paper["layout"]["target_pages"], 7)
        self.assertEqual(paper["layout"]["profile_id"], "meeting_6p")
        self.assertEqual(revised["decisions"]["rq"], state["decisions"]["rq"])
        self.assertNotIn("paper", revised["decisions"])

    def test_ingest_preserves_the_prepared_artifact_and_rejects_duplicates(self):
        state = self.through_plan()
        previous = list(state["artifacts"])
        state = self.execute_stage(state, "validation")
        for item in previous:
            self.assertTrue(self.service.artifact_path(state["session_id"], item["id"]).is_file())
        with self.assertRaises(ResearchFlowError):
            self.act(state, "ingest_execution", {"purpose": "validation"})

    def test_artifact_mutation_is_not_an_approval_and_paths_stay_inside(self):
        state = self.create()
        item = next(row for row in state["artifacts"] if row["name"].startswith("artifact-"))
        path = self.service.artifact_path(state["session_id"], item["id"])
        path.write_text("{}", encoding="utf-8")
        frame = state["stages"][0]["artifact"]["frame"]
        with self.assertRaises(ResearchFlowError):
            self.act(state, "select_problem", {"problem_id": frame["problem_space"]["problems"][0]["id"], "problem_stage": "retrieval"})
        with self.assertRaises((ResearchFlowError, ValueError)):
            self.service.get("../outside")
        with self.assertRaises(FileNotFoundError):
            self.service.artifact_path(state["session_id"], "../../project.json")

    def test_long_context_prioritizes_named_experimental_sections_not_gap_keywords(self):
        lit = {"hits": [{"source_id": "P1", "full_text": True}], "documents": [{"source_id": "P1", "sections": [
            {"name": "Introduction", "text": "x" * 200000},
            {"name": "Discussion", "text": "An observed boundary remains unresolved under the tested conditions."},
        ]}]}
        context, _coverage = _source_context(lit)
        self.assertEqual(context[0]["section"], "Discussion")

    def test_m1_feeds_one_whole_paper_and_uses_paper_to_select_repo_files(self):
        introduction = "First, we define the archive retrieval setting."
        discussion = "The performance boundary remains open."
        literature_input = {"hits": [{"source_id": "P1", "title": "Archive", "full_text": True}],
                            "documents": [{"source_id": "P1", "sections": [
                                {"name": "Introduction", "page": 1, "text": introduction},
                                {"name": "Discussion", "page": 4, "text": discussion},
                            ]}]}
        self._script("secrets.json", '{"secret":"test-only"}')
        self._script("tokenizer.rs", "// File header.\nconst ARCHIVE_MODE: bool = true;\n")
        with mock.patch.object(self.service, "_retrieve", return_value=literature_input):
            state = self.service.create({"domain": "Archive retrieval", "reading_repository_path": "input-repository"})
        self.assertEqual(state["stages"][0]["status"], "awaiting_confirmation")
        read_tasks = [task for task in self.model.tasks if task.get("task") == "m1_repository_reading"]
        initial_read, directory, read_result, paper_read_result = read_tasks
        extraction = next(task for task in self.model.tasks if task.get("task") == "m1_problem_space")
        paper = extraction["contexts"][0]
        self.assertEqual(paper["text"], introduction + "\n\n" + discussion)
        self.assertEqual(len(extraction["contexts"]), 1)
        self.assertTrue(paper["complete_text"])
        self.assertEqual(paper["sections"][1]["page"], 4)
        self.assertEqual(initial_read["papers"], extraction["contexts"])
        self.assertIn("tokenizer.rs", directory["last_reads"][0]["entries"])
        self.assertNotIn("secrets.json", directory["last_reads"][0]["entries"])
        self.assertEqual(read_result["last_reads"][1]["status"], "unavailable")
        self.assertEqual(paper_read_result["last_reads"][0]["text"], discussion)
        self.assertNotIn("papers", paper_read_result)
        reading = self.artifact(state, "problem")["repository_reading"]
        self.assertEqual(reading["matches"][0]["path"], "tokenizer.rs")
        self.assertEqual(reading["matches"][0]["line"], 2)

    def test_m1_whole_paper_budget_skips_oversized_paper_and_keeps_page_locations(self):
        note = "This finding only applies to a fixed query budget."
        literature_input = {"documents": [
            {"source_id": "LARGE", "sections": [{"name": "Methods", "text": "x" * 200}]},
            {"source_id": "SMALL", "sections": [{"name": "Methods", "page": 1, "text": "Retrieval setup."},
                                               {"name": "Discussion", "page": 7, "text": note}]},
        ]}
        with mock.patch("research_agent.research_flow.MAX_CONTEXT_CHARS", 100):
            context, coverage = _source_context(literature_input, whole_papers=True)
        self.assertEqual(coverage["omitted_refs"], ["LARGE-FULL"])
        self.assertEqual(context[0]["source_id"], "SMALL")
        self.assertEqual(_quote_spans([{"ref": "SMALL-FULL", "quote": note}], context, "MODEL-")[0]["page"], 7)

    def test_m1_whole_paper_budget_uses_runtime_profile(self):
        model = mock.Mock(profile_id="configured-deepseek")
        profile = model.gateway.store.profile.return_value
        profile.context_window, profile.max_tokens = 1048576, 32768
        literature_input = {"documents": [{"source_id": "P1", "sections": [
            {"name": "Methods", "text": "x" * 210000}
        ]}]}
        context, coverage = _source_context(literature_input, whole_papers=True, byte_budget=model_input_budget(model))
        model.gateway.store.profile.assert_called_once_with("configured-deepseek")
        self.assertEqual(len(context[0]["text"]), 210000)
        self.assertEqual(coverage["omitted_refs"], [])

    def test_m1_whole_paper_budget_converts_tokens_to_conservative_bytes(self):
        model = mock.Mock(profile_id="step5")
        profile = model.gateway.store.profile.return_value
        profile.context_window, profile.max_tokens = 1048576, 65536
        budget = model_input_budget(model)
        self.assertEqual(budget, (1048576 - 65536 - 32768) * 3)
        literature_input = {"documents": [
            {"source_id": "P%d" % index, "sections": [{"name": "Methods", "text": "x" * 100000}]}
            for index in range(16)
        ]}
        context, coverage = _source_context(literature_input, whole_papers=True, byte_budget=budget)
        self.assertEqual(len(context), 16)
        self.assertEqual(coverage["omitted_refs"], [])

        profile.context_window, profile.max_tokens = 8192, 4096
        small_budget = model_input_budget(model)
        context, coverage = _source_context(literature_input, whole_papers=True, byte_budget=small_budget)
        self.assertEqual(context, [])
        self.assertEqual(len(coverage["omitted_refs"]), 16)

    def test_quote_spans_matches_pdf_line_break_hyphenation_and_keeps_original_span(self):
        original = "The model can trans-\nlate programs and avoid comprehen-\nsive semantic errors."
        context = [{"ref": "P1-FULL", "source_id": "P1", "text": original,
                    "sections": [{"section": "Discussion", "page": 5, "offset": 0}],
                    "kind": "literature"}]
        quotes = [
            {"ref": "P1-FULL", "quote": "The model can translate programs"},
            {"ref": "P1-FULL", "quote": "avoid comprehensive semantic errors"},
            {"ref": "P1-FULL", "quote": "trans-late programs"},
        ]
        spans = _quote_spans(quotes, context, "MODEL-")
        self.assertEqual(spans[0]["text"], "The model can trans-\nlate programs")
        self.assertEqual(spans[1]["text"], "avoid comprehen-\nsive semantic errors")
        self.assertEqual(spans[2]["text"], "trans-\nlate programs")
        for span in spans:
            self.assertEqual(span["page"], 5)
            self.assertEqual(context[0]["text"][span["text_start"]:][:len(span["text"])], span["text"])

    def test_m1_repairs_only_missing_screening_without_losing_problem_map(self):
        self.model.omit_screening_once = True
        state = self.create()
        tasks = [task.get("task") for task in self.model.tasks]
        self.assertIn("m1_screening_repair", tasks)
        self.assertLess(tasks.index("m1_screening_repair"), tasks.index("m1_validate"))
        artifact = self.artifact(state, "problem")
        self.assertTrue(artifact["frame"]["problem_map"]["interventions"])
        self.assertTrue(artifact["corpus_screening"]["papers"])

    def test_m1_normalizes_relation_basis_from_stage_status(self):
        original = self.model.complete

        def wrong_basis(messages, json_mode=True):
            reply = json.loads(original(messages, json_mode=json_mode))
            payload = json.loads(messages[-1]["content"])
            if payload.get("task") == "m1_problem_space":
                reply["problem_map"]["interventions"][0]["basis"] = "paper_reported"
            return json.dumps(reply)

        with mock.patch.object(self.model, "complete", side_effect=wrong_basis):
            state = self.create()
        artifact = self.artifact(state, "problem")
        self.assertEqual(artifact["frame"]["problem_map"]["interventions"][0]["basis"], "model_inferred")
        self.assertEqual(artifact["frame"]["reading_coverage"]["m1_basis_corrections"], 1)

    def test_m1_keeps_screening_report_when_no_papers_are_in_scope(self):
        complete = self.model.complete

        def exclude_adjacent_papers(messages, json_mode=True):
            payload = json.loads(messages[-1]["content"])
            if payload.get("task") == "m1_validate":
                return json.dumps({"ok": True, "issues": [], "warnings": [], "summary": "screening only"})
            reply = json.loads(complete(messages, json_mode=json_mode))
            for row in reply["screening"]:
                row.update(decision="exclude", reason="Adjacent domain only.")
            reply["problem_map"] = {"domain": reply["problem_map"]["domain"], "directions": [], "problems": [],
                                    "pipeline_stages": [], "intervention_stages": [], "interventions": []}
            reply["coverage_gap"] = {"missing": "Direct evidence", "query": "domain evaluation"}
            return json.dumps(reply)

        with mock.patch.object(self.model, "complete", side_effect=exclude_adjacent_papers):
            state = self.create()
        self.assertEqual(state["stages"][0]["status"], "needs_input")
        artifact = self.artifact(state, "problem")
        self.assertTrue(artifact["corpus_screening"]["papers"])
        self.assertEqual(artifact["literature_summary"]["source_count"], 0)
        self.assertEqual(artifact["frame"]["problem_space"]["problems"], [])

    def test_m1_preserves_grounded_problems_and_span_locations(self):
        original = "The test selection policy\nmisses some review-time changes."
        literature = {"hits": [{"source_id": "P1", "title": "Review", "full_text": True}],
                      "documents": [{"source_id": "P1", "sections": [
                          {"name": "Methods", "page": 2, "text": "The study examines review history."},
                          {"name": "Discussion", "page": 5, "text": original},
                      ]}]}
        literature["hits"].append({"source_id": "P2", "title": "Adjacent field", "full_text": True})
        literature["documents"].append({"source_id": "P2", "sections": [
            {"name": "Methods", "page": 1, "text": "This paper only mentions the target domain as background."},
        ]})
        captured = {}

        def candidate_reply(messages, json_mode=True):
            payload = json.loads(messages[-1]["content"])
            if payload.get("task") == "m1_validate":
                return json.dumps({"ok": True, "issues": [], "warnings": [], "summary": "identity checked by program"})
            captured["spans"] = payload["available_spans"]
            p1 = next(row for row in captured["spans"] if row["ref"] == "P1-FULL" and row["page"] == 5)
            p2 = next(row for row in captured["spans"] if row["ref"] == "P2-FULL")
            card = {"problem_stage": "test selection",
                    "stage_card": {"purpose": "Select relevant tests", "inputs": ["code changes"],
                                   "outputs": ["test subset"], "constraints": ["review budget"]}}
            problems = [
                dict(card, statement="Which review changes are missed?", evidence=[
                    {"span_id": p1["span_id"], "role": "supporting", "rationale": "Direct limitation evidence."}]),
                dict(card, statement="Unknown evidence source", evidence=[
                    {"span_id": "M1-unknown", "role": "supporting", "rationale": "Invalid source."}]),
                dict(card, statement="Out-of-domain evidence", evidence=[
                    {"span_id": p2["span_id"], "role": "supporting", "rationale": "Excluded paper."}]),
            ]
            return json.dumps({"problems": problems, "screening": [
                {"ref": "P1-FULL", "decision": "include", "reason": "Direct review evidence"},
                {"ref": "P2-FULL", "decision": "exclude", "reason": "Mentioned only as background"},
            ], "coverage_gap": {"missing": "Industrial review studies", "query": "industrial test selection"},
                "repository_matches": []})

        with mock.patch.object(self.service, "_retrieve", return_value=literature):
            with mock.patch.object(self.model, "complete", side_effect=candidate_reply):
                state = self.create()
        artifact = self.artifact(state, "problem")
        screen = artifact["corpus_screening"]
        self.assertEqual([row["decision"] for row in screen["papers"]], ["include", "exclude"])
        self.assertEqual(screen["papers"][0]["pages"], [2, 5])
        self.assertEqual(screen["coverage_gap"]["query"], "industrial test selection")
        self.assertEqual(artifact["literature_summary"]["source_count"], 1)
        self.assertEqual(state["stages"][0]["status"], "awaiting_confirmation", state["stages"][0]["error"])
        frame = artifact["frame"]
        self.assertEqual([row["statement"] for row in frame["problem_space"]["problems"]],
                         ["Which review changes are missed?"])
        self.assertEqual(frame["reading_coverage"]["rejected_problem_citations"], 2)
        span = artifact["frame"]["problem_evidence"][0]
        self.assertEqual((span["text"], span["page"]), (original, 5))
        self.assertTrue(artifact["validation"]["ok"])
        self.assertIn("problem_model_trace", self.service._load(state["session_id"])["input_refs"])
        state = self.act(state, "select_problem", {"problem_id": frame["problem_space"]["problems"][0]["id"],
                                                   "problem_stage": "test selection"})
        self.assertEqual(state["decisions"]["problem"]["problem_stage"], "test selection")
        self.assertNotIn("problem_map_sha256", state["decisions"]["problem"])
        plan = next(item for item in reversed(self.model.tasks) if item.get("task") == "radar_search_plan")
        self.assertNotIn("retrieval_target", plan)

    def test_m1_keeps_grounded_cards_with_model_advice_and_extra_fields(self):
        original = self.model.complete

        def reviewed(messages, json_mode=True):
            payload = json.loads(messages[-1]["content"])
            task = payload.get("task")
            if task == "m1_validate":
                return json.dumps({"ok": False, "issues": [{"path": "problems[0]", "severity": "warning",
                                   "reason": "Check whether the evidence is sufficient."}], "warnings": []})
            if task == "m1_repair":
                return json.dumps(payload["candidate"])
            reply = json.loads(original(messages, json_mode=json_mode))
            if task == "m1_problem_space":
                reply["problem_map"]["problems"][0]["editorial_note"] = "Refresh the wording."
                evidence = reply["problem_map"]["problems"][0]["evidence"]
                evidence.append({"span_id": "unknown", "role": "supporting", "rationale": "Unresolved."})
            return json.dumps(reply)

        with mock.patch.object(self.model, "complete", side_effect=reviewed):
            state = self.create()
        artifact = self.artifact(state, "problem")
        self.assertEqual(state["stages"][0]["status"], "awaiting_confirmation")
        self.assertFalse(artifact["validation"]["ok"])
        self.assertEqual(len(artifact["frame"]["problem_space"]["problems"]), 1)
        self.assertEqual(len(artifact["frame"]["problem_space"]["problems"][0]["evidence"]), 1)

    def test_m1_validation_error_blocks_h1(self):
        original = self.model.complete

        def reviewed(messages, json_mode=True):
            payload = json.loads(messages[-1]["content"])
            if payload.get("task") == "m1_validate":
                return json.dumps({"ok": False, "issues": [{"path": "problem_map.problems[0]", "severity": "error",
                                   "reason": "Evidence span does not support the claim."}], "warnings": []})
            if payload.get("task") == "m1_repair":
                return json.dumps(payload["candidate"])
            return original(messages, json_mode=json_mode)

        with mock.patch.object(self.model, "complete", side_effect=reviewed):
            state = self.create()
        self.assertEqual(state["stages"][0]["status"], "needs_input")
        self.assertIn("error", state["stages"][0]["error"].lower())
        problem_id = self.artifact(state, "problem")["frame"]["problem_space"]["problems"][0]["id"]
        with self.assertRaisesRegex(ResearchFlowError, "M1 证据校验未通过"):
            self.act(state, "select_problem", {"problem_id": problem_id, "problem_stage": "retrieval"})

    def test_m1_model_review_outage_keeps_generated_candidates(self):
        original = self.model.complete

        def unavailable_review(messages, json_mode=True):
            payload = json.loads(messages[-1]["content"])
            if payload.get("task") == "m1_validate":
                raise RuntimeError("Model temporarily unavailable.")
            return original(messages, json_mode=json_mode)

        with mock.patch.object(self.model, "complete", side_effect=unavailable_review):
            state = self.create()
        artifact = self.artifact(state, "problem")
        self.assertEqual(state["stages"][0]["status"], "awaiting_confirmation")
        self.assertEqual(artifact["validation"]["status"], "review_incomplete")
        self.assertTrue(artifact["frame"]["problem_space"]["problems"])

    def test_m1_llm_validator_repairs_once_and_saves_report(self):
        literature = {"hits": [{"source_id": "P1", "title": "Review", "full_text": True}],
                      "documents": [{"source_id": "P1", "sections": [
                          {"name": "Discussion", "page": 5, "text": "The test selection policy misses some review-time changes."},
                      ]}]}
        calls = []

        def repair_reply(messages, json_mode=True):
            payload = json.loads(messages[-1]["content"])
            calls.append(payload.get("task"))
            if payload.get("task") == "m1_validate":
                if len([item for item in calls if item == "m1_validate"]) == 1:
                    return json.dumps({"ok": False, "issues": [{
                        "path": "problem_map.intervention_stages[0].cross_domain_function", "severity": "error",
                        "reason": "cross_domain_function must be a string", "suggested_fix": "merge the function list"}],
                        "warnings": [], "summary": "one schema error"})
                return json.dumps({"ok": True, "issues": [], "warnings": [], "summary": "repaired"})
            if payload.get("task") == "m1_repair":
                candidate = payload["candidate"]
                candidate["problem_map"]["intervention_stages"][0]["cross_domain_function"] = "Select relevant tests"
                return json.dumps(candidate)
            span = payload["available_spans"][0]
            evidence = [{"span_id": span["span_id"], "role": "supporting", "rationale": "Direct evidence."}]
            problem_map = {
                "domain": payload["domain"],
                "directions": [{"id": "DIR-01", "title": "Review", "summary": "Review gaps.",
                                "problem_ids": ["PROB-01"], "evidence": evidence}],
                "problems": [{"id": "PROB-01", "direction_id": "DIR-01",
                              "statement": "Which review changes are missed?", "evidence": evidence}],
                "pipeline_stages": [{"id": "PIPE-01", "label": "review", "description": "Review changes.",
                                     "inputs": ["changes"], "outputs": ["tests"], "evidence": evidence,
                                     "status": "paper_implemented"}],
                "intervention_stages": [{"id": "STG-01", "label": "test selection",
                                         "domain_description": "Select review tests.",
                                         "cross_domain_function": ["Select relevant tests"],
                                         "inputs": ["code changes"], "outputs": ["test subset"],
                                         "constraints": ["review budget"], "pipeline_stage_ids": ["PIPE-01"],
                                         "evidence": evidence, "status": "inferred_intervention"}],
                "interventions": [{"id": "REL-01", "problem_id": "PROB-01", "stage_id": "STG-01",
                                   "intervention_reason": "Test selection is the relevant stage.",
                                   "expected_observation": "Relevant tests are selected.", "selection_evidence": evidence}],
            }
            return json.dumps({"problem_map": problem_map, "screening": [
                {"ref": "P1-FULL", "decision": "include", "reason": "Direct review evidence"}],
                "coverage_gap": {"missing": "", "query": ""}, "repository_matches": []})

        with mock.patch.object(self.service, "_retrieve", return_value=literature):
            with mock.patch.object(self.model, "complete", side_effect=repair_reply):
                state = self.create()
        self.assertEqual(calls, ["m1_paper_reading", "m1_problem_space", "m1_validate", "m1_repair", "m1_validate"])
        artifact = self.artifact(state, "problem")
        self.assertEqual(state["stages"][0]["status"], "awaiting_confirmation")
        self.assertTrue(artifact["validation"]["ok"])
        self.assertEqual(artifact["frame"]["problem_space"]["problems"][0]["stage_card"]["purpose"], "Select relevant tests")
        trace = self.service._load(state["session_id"])["input_refs"]["problem_model_trace"]
        self.assertIsNotNone(self.service._read_ref(self.service._load(state["session_id"]), trace)["repair_response"])


    def test_m1_problem_map_h1_binds_relation_and_map_hash(self):
        state = self.create()
        artifact = self.artifact(state, "problem")
        problem_map = artifact["frame"]["problem_map"]
        self.assertEqual(problem_map["directions"][0]["deduplicated_source_count"], 1)
        state = self.act(state, "select_problem", {"problem_id": "PROB-01", "stage_id": "STG-01"})
        decision = state["decisions"]["problem"]
        self.assertEqual(decision["problem_map_sha256"], problem_map["sha256"])
        self.assertEqual(decision["relation_id"], "REL-01")
        self.assertEqual(decision["intervention_reason"], "Retrieval is the stage where the failure appears.")
        self.assertEqual(decision["expected_observation"], "Different retrieval conditions explain different failures.")
        self.assertTrue(decision["selection_evidence_refs"])
        plan = next(item for item in reversed(self.model.tasks) if item.get("task") == "radar_search_plan")
        self.assertEqual(plan["retrieval_target"]["function_goal"], "Rank candidate records")
        self.assertNotIn("label", plan["retrieval_target"])
        self.assertEqual(plan["stage_card"]["label"], "functional intervention")
        proposal = next(item for item in reversed(self.model.tasks) if "adaptation_context" in item)
        self.assertEqual(proposal["adaptation_context"]["intervention_reason"], decision["intervention_reason"])
        self.assertEqual(proposal["adaptation_context"]["pipeline_stages"][0]["label"], "retrieval")
        self.assertTrue(proposal["adaptation_context"]["selection_evidence"][0]["text"])

    def test_m1_same_problem_two_stages_changes_m2_retrieval_target(self):
        original = self.model.complete

        def two_stage_reply(messages, json_mode=True):
            payload = json.loads(messages[-1]["content"])
            if payload.get("task") == "m1_validate":
                return json.dumps({"ok": True, "issues": [], "warnings": [], "summary": "two stages"})
            if payload.get("task") != "m1_problem_space":
                return original(messages, json_mode=json_mode)
            span = payload["available_spans"][0]
            evidence = [{"span_id": span["span_id"], "role": "supporting", "rationale": "Direct evidence."}]
            problem_map = {
                "domain": payload["domain"],
                "directions": [{"id": "DIR-01", "title": "Evaluation", "summary": "Evaluation gaps.",
                                "problem_ids": ["PROB-01"], "evidence": evidence}],
                "problems": [{"id": "PROB-01", "direction_id": "DIR-01",
                              "statement": "Which evaluation setting reveals concentrated errors?", "evidence": evidence}],
                "pipeline_stages": [{"id": "PIPE-01", "label": "evaluation", "description": "Evaluate candidates.",
                                     "inputs": ["records"], "outputs": ["metrics"], "evidence": evidence,
                                     "status": "paper_implemented"}],
                "intervention_stages": [
                    {"id": "STG-A", "label": "holdout design", "domain_description": "Construct independent holdout samples.",
                     "cross_domain_function": "Construct holdout samples that expose distribution shift",
                     "inputs": ["candidate records"], "outputs": ["independent holdout"],
                     "constraints": ["freeze before evaluation"], "pipeline_stage_ids": ["PIPE-01"],
                     "evidence": evidence, "status": "inferred_intervention"},
                    {"id": "STG-B", "label": "offline replay evaluation", "domain_description": "Report group errors on fixed records.",
                     "cross_domain_function": "Diagnose group errors hidden by aggregate metrics",
                     "inputs": ["fixed decision records"], "outputs": ["group error report"],
                     "constraints": ["groups fixed in advance"], "pipeline_stage_ids": ["PIPE-01"],
                     "evidence": evidence, "status": "inferred_intervention"},
                ],
                "interventions": [
                    {"id": "REL-A", "problem_id": "PROB-01", "stage_id": "STG-A",
                     "intervention_reason": "Test whether independent samples reproduce the effect.",
                     "expected_observation": "The effect remains in a later time period.", "selection_evidence": evidence},
                    {"id": "REL-B", "problem_id": "PROB-01", "stage_id": "STG-B",
                     "intervention_reason": "Test whether group reporting exposes hidden errors.",
                     "expected_observation": "A high-error group becomes visible.", "selection_evidence": evidence},
                ],
            }
            return json.dumps({"problem_map": problem_map, "screening": [
                {"ref": row["ref"], "decision": "include", "reason": "Direct evidence"}
                for row in payload["contexts"] if row["kind"] == "literature"],
                "coverage_gap": {"missing": "", "query": ""}, "repository_matches": []})

        with mock.patch.object(self.model, "complete", side_effect=two_stage_reply):
            first = self.create()
            first = self.act(first, "select_problem", {"problem_id": "PROB-01", "stage_id": "STG-A"})
            second = self.create()
            second = self.act(second, "select_problem", {"problem_id": "PROB-01", "stage_id": "STG-B"})
        plans = [item for item in self.model.tasks if item.get("task") == "radar_search_plan"]
        self.assertEqual({item["retrieval_target"]["function_goal"] for item in plans[-2:]}, {
            "Construct holdout samples that expose distribution shift",
            "Diagnose group errors hidden by aggregate metrics",
        })
        self.assertEqual(first["decisions"]["problem"]["relation_id"], "REL-A")
        self.assertEqual(second["decisions"]["problem"]["relation_id"], "REL-B")

    def test_m1_shared_stage_keeps_problem_specific_relationship(self):
        original = self.model.complete

        def shared_stage_reply(messages, json_mode=True):
            payload = json.loads(messages[-1]["content"])
            if payload.get("task") == "m1_validate":
                return json.dumps({"ok": True, "issues": [], "warnings": [], "summary": "shared stage"})
            if payload.get("task") != "m1_problem_space":
                return original(messages, json_mode=json_mode)
            spans = payload["available_spans"]
            first = [{"span_id": spans[0]["span_id"], "role": "supporting", "rationale": "First problem evidence."}]
            second = [{"span_id": spans[-1]["span_id"], "role": "limitation", "rationale": "Second problem evidence."}]
            problem_map = {
                "domain": payload["domain"],
                "directions": [{"id": "DIR-01", "title": "Evaluation", "summary": "Evaluation gaps.",
                                "problem_ids": ["PROB-A", "PROB-B"], "evidence": first + second}],
                "problems": [
                    {"id": "PROB-A", "direction_id": "DIR-01", "statement": "Are errors concentrated in a group?", "evidence": first},
                    {"id": "PROB-B", "direction_id": "DIR-01", "statement": "Are errors stable over time?", "evidence": second},
                ],
                "pipeline_stages": [{"id": "PIPE-01", "label": "replay", "description": "Replay fixed records.",
                                     "inputs": ["records"], "outputs": ["metrics"], "evidence": first + second,
                                     "status": "paper_implemented"}],
                "intervention_stages": [{"id": "STG-01", "label": "offline replay",
                                         "domain_description": "Replay fixed decision records.",
                                         "cross_domain_function": "Report group and temporal error patterns",
                                         "inputs": ["fixed records"], "outputs": ["error report"],
                                         "constraints": ["fixed groups"], "pipeline_stage_ids": ["PIPE-01"],
                                         "evidence": first + second, "status": "inferred_intervention"}],
                "interventions": [
                    {"id": "REL-A", "problem_id": "PROB-A", "stage_id": "STG-01",
                     "intervention_reason": "Group reporting may expose concentrated false positives.",
                     "expected_observation": "A high-error group appears.", "selection_evidence": first},
                    {"id": "REL-B", "problem_id": "PROB-B", "stage_id": "STG-01",
                     "intervention_reason": "Replay across periods may expose instability.",
                     "expected_observation": "Error rates change across periods.", "selection_evidence": second},
                ],
            }
            return json.dumps({"problem_map": problem_map, "screening": [
                {"ref": row["ref"], "decision": "include", "reason": "Direct evidence"}
                for row in payload["contexts"] if row["kind"] == "literature"],
                "coverage_gap": {"missing": "", "query": ""}, "repository_matches": []})

        with mock.patch.object(self.model, "complete", side_effect=shared_stage_reply):
            first = self.create()
            first = self.act(first, "select_problem", {"problem_id": "PROB-A", "stage_id": "STG-01"})
            second = self.create()
            second = self.act(second, "select_problem", {"problem_id": "PROB-B", "stage_id": "STG-01"})
        self.assertEqual(first["decisions"]["problem"]["intervention_reason"],
                         "Group reporting may expose concentrated false positives.")
        self.assertEqual(second["decisions"]["problem"]["intervention_reason"],
                         "Replay across periods may expose instability.")
        self.assertNotEqual(first["decisions"]["problem"]["selection_evidence_refs"],
                            second["decisions"]["problem"]["selection_evidence_refs"])


    def test_m1_problem_map_keeps_more_than_five_routes_selectable(self):
        original = self.model.complete

        def many_problems_reply(messages, json_mode=True):
            payload = json.loads(messages[-1]["content"])
            if payload.get("task") == "m1_validate":
                return json.dumps({"ok": True, "issues": [], "warnings": [], "summary": "many routes"})
            if payload.get("task") != "m1_problem_space":
                return original(messages, json_mode=json_mode)
            span = payload["available_spans"][0]
            evidence = [{"span_id": span["span_id"], "role": "supporting", "rationale": "Direct evidence."}]
            problem_ids = ["PROB-%02d" % index for index in range(1, 7)]
            problem_map = {
                "domain": payload["domain"],
                "directions": [{"id": "DIR-01", "title": "Evaluation", "summary": "Many evaluation gaps.",
                                "problem_ids": problem_ids, "evidence": evidence}],
                "problems": [{"id": identifier, "direction_id": "DIR-01", "statement": "Problem " + identifier,
                              "evidence": evidence} for identifier in problem_ids],
                "pipeline_stages": [{"id": "PIPE-01", "label": "evaluation", "description": "Evaluate candidates.",
                                     "inputs": ["records"], "outputs": ["metrics"], "evidence": evidence,
                                     "status": "paper_implemented"}],
                "intervention_stages": [{"id": "STG-01", "label": "offline evaluation",
                                         "domain_description": "Evaluate fixed records.",
                                         "cross_domain_function": "Report errors on fixed records",
                                         "inputs": ["records"], "outputs": ["error report"],
                                         "constraints": [], "pipeline_stage_ids": ["PIPE-01"],
                                         "evidence": evidence, "status": "inferred_intervention"}],
                "interventions": [{"id": "REL-" + identifier, "problem_id": identifier, "stage_id": "STG-01",
                                   "intervention_reason": "Evaluation addresses " + identifier,
                                   "expected_observation": "Errors become visible.", "selection_evidence": evidence}
                                  for identifier in problem_ids],
            }
            return json.dumps({"problem_map": problem_map, "screening": [
                {"ref": row["ref"], "decision": "include", "reason": "Direct evidence"}
                for row in payload["contexts"] if row["kind"] == "literature"],
                "coverage_gap": {"missing": "", "query": ""}, "repository_matches": []})

        with mock.patch.object(self.model, "complete", side_effect=many_problems_reply):
            state = self.create()
            artifact = self.artifact(state, "problem")
            self.assertEqual(len(artifact["frame"]["problem_space"]["problems"]), 6)
            state = self.act(state, "select_problem", {"problem_id": "PROB-06", "stage_id": "STG-01"})
        self.assertEqual(state["decisions"]["problem"]["problem_id"], "PROB-06")
        self.assertEqual(state["stages"][1]["status"], "ready")


    def test_m1_resolver_keeps_valid_duplicate_after_invalid_first(self):
        from research_agent.research_flow_m1 import evidence_spans, resolve_problem_map

        context = [{"ref": "P1-FULL", "source_id": "P1", "text": "A sufficiently long evidence passage for resolver testing.",
                    "sections": [{"section": "Discussion", "page": 5, "offset": 0}], "kind": "literature"}]
        span = evidence_spans(context)[0]
        valid = [{"span_id": span["span_id"], "role": "supporting", "rationale": "Valid evidence."}]
        invalid = [{"span_id": "M1-missing", "role": "supporting", "rationale": "Invalid evidence."}]
        problem_map = {
            "domain": "Test domain",
            "directions": [{"id": "DIR-01", "title": "Direction", "summary": "Summary",
                            "problem_ids": ["PROB-01"], "evidence": valid}],
            "problems": [
                {"id": "PROB-01", "direction_id": "DIR-01", "statement": "Invalid first", "evidence": invalid},
                {"id": "PROB-01", "direction_id": "DIR-01", "statement": "Valid second", "evidence": valid},
            ],
            "pipeline_stages": [{"id": "PIPE-01", "label": "Evaluation", "description": "Evaluate records.",
                                 "inputs": ["records"], "outputs": ["metrics"], "evidence": valid,
                                 "status": "paper_implemented"}],
            "intervention_stages": [
                {"id": "STG-01", "label": "Offline evaluation", "domain_description": "Evaluate fixed records.",
                 "cross_domain_function": "Report group errors", "inputs": "records, labels", "outputs": "report",
                 "constraints": "fixed groups", "pipeline_stage_ids": ["PIPE-01"], "evidence": valid,
                 "status": "inferred_intervention"},
                {"id": "STG-BAD", "label": "Malformed", "domain_description": "Bad stage.",
                 "cross_domain_function": "Bad function", "inputs": ["records"], "outputs": ["report"],
                 "constraints": [], "pipeline_stage_ids": [{}], "evidence": valid,
                 "status": "inferred_intervention"},
            ],
            "interventions": [
                {"id": "REL-BAD", "problem_id": "PROB-01", "stage_id": "STG-01",
                 "intervention_reason": "Invalid first", "expected_observation": "Nothing.", "selection_evidence": invalid},
                {"id": "REL-GOOD", "problem_id": "PROB-01", "stage_id": "STG-01",
                 "intervention_reason": "Valid second", "expected_observation": "Errors appear.", "selection_evidence": valid},
            ],
        }
        resolved, selected, stats = resolve_problem_map({"problem_map": problem_map},
                                                        {span["span_id"]: span}, {"P1-FULL"})
        self.assertEqual(len(resolved["problems"]), 1)
        self.assertEqual(resolved["problems"][0]["statement"], "Valid second")
        self.assertEqual(len(resolved["intervention_stages"]), 1)
        self.assertEqual(resolved["intervention_stages"][0]["inputs"], ["records", "labels"])
        self.assertEqual(resolved["intervention_stages"][0]["outputs"], ["report"])
        self.assertEqual(resolved["intervention_stages"][0]["constraints"], ["fixed groups"])
        self.assertEqual(len(resolved["interventions"]), 1)
        self.assertEqual(resolved["interventions"][0]["id"], "REL-GOOD")
        self.assertEqual(len(selected), 1)
        self.assertEqual(stats["relationship_errors"], 1)

    def test_m1_map_without_selectable_relation_stays_needs_input(self):
        original = self.model.complete

        def no_relation_reply(messages, json_mode=True):
            payload = json.loads(messages[-1]["content"])
            if payload.get("task") == "m1_validate":
                return json.dumps({"ok": True, "issues": [], "warnings": [], "summary": "no relation"})
            if payload.get("task") != "m1_problem_space":
                return original(messages, json_mode=json_mode)
            reply = json.loads(original(messages, json_mode=json_mode))
            reply["problem_map"]["interventions"] = []
            return json.dumps(reply)

        with mock.patch.object(self.model, "complete", side_effect=no_relation_reply):
            state = self.create()
        self.assertEqual(state["stages"][0]["status"], "needs_input")
        self.assertTrue(self.artifact(state, "problem")["frame"]["problem_map"]["problems"])


if __name__ == "__main__":
    unittest.main()
