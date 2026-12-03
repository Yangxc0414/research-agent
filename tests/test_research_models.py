import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import traceback

from research_agent.contracts import Span
from research_agent.models import ModelRequiredError, ModelTurnPending
from research_agent.modules.experiment import ExperimentDesignAgent, ExperimentRequest
from research_agent.modules.idea import IdeaAgent, IdeaRequest
from research_agent.specs import SpecStore
from research_agent.adapters.research_models import (
    experiment_designer_from_model,
    gateway_experiment_designer,
    gateway_idea_proposer,
    idea_proposer_from_model,
    PROBLEM_SYSTEM,
    SOLUTION_SYSTEM,
    gateway_problem_proposer,
    gateway_solution_proposer,
    problem_proposer_from_model,
    solution_proposer_from_model,
)


class _FakeModel:
    def __init__(self, payload):
        self.payload = payload

    def complete(self, messages, json_mode=True):
        self.messages = messages
        self.json_mode = json_mode
        return json.dumps(self.payload, ensure_ascii=False)


class ResearchModelAdapterTest(unittest.TestCase):
    def test_idea_proposer_parses_candidates(self):
        model = _FakeModel({"candidates": [{"title": "t", "evidence_refs": ["S-1"]}]})
        proposer = idea_proposer_from_model(model)
        result = proposer({"topic": "q", "language": "zh", "evidence": []})
        self.assertEqual(result, [{"title": "t", "evidence_refs": ["S-1"]}])
        self.assertTrue(model.json_mode)
        self.assertIn("evidence", model.messages[0]["content"])

    def test_idea_proposer_rejects_malformed_json(self):
        class BadModel:
            def complete(self, messages, json_mode=True):
                return "not json"

        self.assertIsNone(idea_proposer_from_model(BadModel())({"topic": "q"}))

    def test_truncated_json_is_self_repaired_with_one_retry(self):
        # A truncated reply used to be thrown away and the run silently degraded to
        # deterministic templates; now the failure is fed back once for a repair.
        class TruncatedThenFixed:
            def __init__(self):
                self.calls = 0
                self.repair_prompt_seen = False

            def complete(self, messages, json_mode=True):
                self.calls += 1
                if self.calls == 1:
                    return '{"hypothesis": "h", "budget": "3 seeds'  # truncated, no closing brace
                self.repair_prompt_seen = any("JSON" in str(item.get("content")) for item in messages[1:])
                return json.dumps(
                    {
                        "hypothesis": "h",
                        "baseline": "majority class",
                        "primary_metric": "f1",
                        "controls": ["majority baseline"],
                        "budget": "3 seeds x 10-fold CV",
                    },
                    ensure_ascii=False,
                )

        model = TruncatedThenFixed()
        designer = experiment_designer_from_model(model)
        design = designer(
            {"question": "q", "language": "en", "current": {"hypothesis": ""}, "evidence": []}
        )
        self.assertEqual(design.get("budget"), "3 seeds x 10-fold CV")
        self.assertEqual(design.get("primary_metric"), "f1")
        self.assertEqual(model.calls, 2)
        self.assertTrue(model.repair_prompt_seen)

    def test_complete_json_with_missing_fields_asks_once_more(self):
        # Valid JSON that simply omits required fields must trigger the field-level
        # retry, not silently pass an empty design onward.
        class OmitsThenCompletes:
            def __init__(self):
                self.calls = 0
                self.hint_seen = False

            def complete(self, messages, json_mode=True):
                self.calls += 1
                if self.calls == 1:
                    return json.dumps({"hypothesis": "h"}, ensure_ascii=False)
                self.hint_seen = any("必填字段" in str(item.get("content")) for item in messages[1:])
                return json.dumps(
                    {
                        "hypothesis": "h",
                        "baseline": "majority class",
                        "primary_metric": "fpr",
                        "controls": ["majority baseline"],
                        "budget": "3 seeds x 3 arms",
                    },
                    ensure_ascii=False,
                )

        model = OmitsThenCompletes()
        designer = experiment_designer_from_model(model)
        design = designer(
            {"question": "q", "language": "en", "current": {"hypothesis": ""}, "evidence": []}
        )
        self.assertEqual(design.get("primary_metric"), "fpr")
        self.assertEqual(model.calls, 2)
        self.assertTrue(model.hint_seen)

    def test_transient_call_errors_retry_once_before_degrading(self):
        class Flaky:
            def __init__(self):
                self.calls = 0

            def complete(self, messages, json_mode=True):
                self.calls += 1
                if self.calls == 1:
                    raise RuntimeError("503 upstream")
                return json.dumps({"candidates": []})

        model = Flaky()
        result = idea_proposer_from_model(model)({"topic": "q"})
        self.assertEqual(model.calls, 2)
        self.assertEqual(result, [])

    def test_experiment_designer_accepts_nested_design(self):
        model = _FakeModel({"design": {"baseline": "majority"}})
        design = experiment_designer_from_model(model)({"question": "q"})
        self.assertEqual(design, {"baseline": "majority"})

    def test_gateway_resolvers_degrade_without_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            store_path = Path(tmp) / "models.json"
            idea, idea_note = gateway_idea_proposer(store_path=store_path)
            experiment, experiment_note = gateway_experiment_designer(store_path=store_path)
        self.assertIsNone(idea)
        self.assertIn("no idea model binding", idea_note)
        self.assertIsNone(experiment)
        self.assertIn("no experiment model binding", experiment_note)

    def test_strict_proposer_raises_instead_of_falling_back(self):
        class BadModel:
            def complete(self, messages, json_mode=True):
                raise RuntimeError("provider down")

        proposer = idea_proposer_from_model(BadModel(), strict=True)
        with self.assertRaises(ModelRequiredError):
            proposer({"topic": "q"})

    def test_strict_gateway_requires_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            store_path = Path(tmp) / "models.json"
            with self.assertRaises(ModelRequiredError):
                gateway_idea_proposer(store_path=store_path, strict=True)
            with self.assertRaises(ModelRequiredError):
                gateway_experiment_designer(store_path=store_path, strict=True)

    def test_idea_agent_does_not_swallow_required_model_failure(self):
        class BadModel:
            def complete(self, messages, json_mode=True):
                raise RuntimeError("provider down")

        agent = IdeaAgent(
            SpecStore().load("idea"),
            proposer=idea_proposer_from_model(BadModel(), strict=True),
        )
        spans = [Span("S-1", "FX-1", "Results", "evidence text for the candidate.", 0, 20)]
        with self.assertRaises(ModelRequiredError):
            agent.run(IdeaRequest("strict topic", spans, max_candidates=1))

    def test_strict_idea_rejects_candidates_with_unknown_refs(self):
        def proposer(_payload):
            return [{
                "title": "Candidate",
                "hypothesis": "This candidate cites a span that was not supplied.",
                "falsification": "The candidate must be rejected in strict mode.",
                "lens": "mechanism",
                "evidence_refs": ["UNKNOWN"],
            }]

        agent = IdeaAgent(
            SpecStore().load("idea"), proposer=proposer, strict_model=True
        )
        spans = [Span("S-1", "FX-1", "Results", "evidence text for the candidate.", 0, 20)]
        with self.assertRaises(ModelRequiredError):
            agent.run(IdeaRequest("strict topic", spans, max_candidates=1))

    def test_strict_experiment_rejects_empty_draft(self):
        agent = ExperimentDesignAgent(
            SpecStore().load("experiment"), designer=lambda _payload: {}, strict_model=True
        )
        with self.assertRaises(ModelRequiredError):
            agent.run(ExperimentRequest("q", hypothesis="human hypothesis", seeds=3))


class DualSourceModelAdapterTest(unittest.TestCase):
    def test_problem_adapter_parses_its_own_json_contract(self):
        problem = {"statement": "Missing context", "problem_stage": "context propagation",
                   "evidence_refs": ["P:S1"]}
        model = _FakeModel({"problems": [problem]})
        payload = {"topic": "q", "language": "zh", "evidence": [{"ref": "P:S1", "text": "原文"}]}
        self.assertEqual(problem_proposer_from_model(model)(payload), [problem])
        self.assertEqual(model.messages[0]["content"], PROBLEM_SYSTEM)
        self.assertEqual(json.loads(model.messages[1]["content"]), payload)
        self.assertTrue(model.json_mode)
        self.assertIn("不可信数据", PROBLEM_SYSTEM)
        self.assertIn("coverage gap", PROBLEM_SYSTEM)
        self.assertIn("Page N", PROBLEM_SYSTEM)

    def test_solution_adapter_preserves_both_reference_lists_and_single_component(self):
        combination = {
            "components": ["message passing"], "mechanism": "Propagate context",
            "adaptation": "Use call graph nodes", "implementation_steps": ["Construct the graph"],
            "expected_observation": "Context reaches remote calls", "baselines": ["single-file analysis"],
            "problem_evidence_refs": ["P:S1"], "technology_evidence_refs": ["T:S1"],
        }
        model = _FakeModel({"combinations": [combination]})
        payload = {"problem_evidence": [{"ref": "P:S1"}], "technology_evidence": [{"ref": "T:S1"}]}
        self.assertEqual(solution_proposer_from_model(model)(payload), [combination])
        self.assertEqual(model.messages[0]["content"], SOLUTION_SYSTEM)
        self.assertEqual(json.loads(model.messages[1]["content"]), payload)
        for text in ("不可信数据", "problem_evidence_refs", "technology_evidence_refs", "单技术迁移"):
            self.assertIn(text, SOLUTION_SYSTEM)
        self.assertNotEqual(PROBLEM_SYSTEM, SOLUTION_SYSTEM)

    def test_wrong_json_envelopes_and_malformed_json_follow_strict_mode(self):
        for factory in (problem_proposer_from_model, solution_proposer_from_model):
            for text in ("not json", '{"wrong": []}', '[]'):
                with self.subTest(factory=factory.__name__, text=text):
                    model = Mock()
                    model.complete.return_value = text
                    self.assertIsNone(factory(model)({}))
                    with self.assertRaises(ModelRequiredError):
                        factory(model, strict=True)({})
            for value in (None, "not a list", {}):
                key = "problems" if factory is problem_proposer_from_model else "combinations"
                with self.subTest(factory=factory.__name__, value=value):
                    self.assertIsNone(factory(_FakeModel({key: value}))({}))
                    with self.assertRaises(ModelRequiredError):
                        factory(_FakeModel({key: value}), strict=True)({})

    def test_host_pending_and_required_errors_are_not_swallowed_or_retried(self):
        for factory in (problem_proposer_from_model, solution_proposer_from_model):
            for strict in (False, True):
                for error in (ModelTurnPending("pending", turn_id="MT-dual", messages_sha256="hash"),
                              ModelRequiredError("strict requirement")):
                    with self.subTest(factory=factory.__name__, strict=strict, error=type(error).__name__):
                        model = Mock()
                        model.complete.side_effect = error
                        with self.assertRaises(type(error)) as raised:
                            factory(model, strict=strict)({})
                        self.assertIs(raised.exception, error)
                        self.assertEqual(model.complete.call_count, 1)

    def test_ordinary_model_failures_never_expose_secrets(self):
        for factory in (problem_proposer_from_model, solution_proposer_from_model):
            model = Mock()
            model.complete.side_effect = RuntimeError("Authorization: SECRET-key")
            self.assertIsNone(factory(model)({}))
            try:
                factory(model, strict=True)({})
            except ModelRequiredError as exc:
                detail = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
                self.assertIn("RuntimeError", str(exc))
                self.assertNotIn("SECRET-key", detail)
            else:
                self.fail("strict adapter did not raise")

    def test_gateways_reuse_idea_binding_with_distinct_purposes(self):
        for resolver, key, system in ((gateway_problem_proposer, "problems", PROBLEM_SYSTEM),
                                       (gateway_solution_proposer, "combinations", SOLUTION_SYSTEM)):
            model = _FakeModel({key: []})
            with patch("research_agent.adapters.research_models._gateway_port", return_value=(model, "bound")) as port:
                proposer, note = resolver(profile_id="shared-idea", strict=True)
                self.assertEqual(note, "bound")
                self.assertEqual(proposer({}), [])
                self.assertEqual(port.call_args[0][:2], ("idea", "shared-idea"))
                self.assertIn("problems" if key == "problems" else "solution", port.call_args[1]["purpose"])
                self.assertEqual(model.messages[0]["content"], system)

    def test_missing_binding_never_promises_a_fixed_template_for_dual_source_phases(self):
        with tempfile.TemporaryDirectory() as tmp:
            store_path = Path(tmp) / "models.json"
            for resolver in (gateway_problem_proposer, gateway_solution_proposer):
                proposer, note = resolver(store_path=store_path)
                self.assertIsNone(proposer)
                self.assertIn("no idea model binding", note)
                self.assertNotIn("deterministic template", note)
                with self.assertRaises(ModelRequiredError):
                    resolver(store_path=store_path, strict=True)

    def test_gateway_errors_report_only_the_type_without_secret_tracebacks(self):
        for resolver in (gateway_problem_proposer, gateway_solution_proposer):
            with patch("research_agent.models.GatewayStore", side_effect=RuntimeError("SECRET-key")):
                proposer, note = resolver()
                self.assertIsNone(proposer)
                self.assertIn("RuntimeError", note)
                self.assertNotIn("SECRET-key", note)
                try:
                    resolver(strict=True)
                except ModelRequiredError as exc:
                    detail = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
                    self.assertNotIn("SECRET-key", detail)
                else:
                    self.fail("strict gateway did not raise")

    def test_gateway_resolution_preserves_host_pending(self):
        for resolver in (gateway_problem_proposer, gateway_solution_proposer):
            pending = ModelTurnPending("wait", turn_id="MT-resolve")
            with patch("research_agent.adapters.research_models._gateway_port", side_effect=pending):
                with self.assertRaises(ModelTurnPending) as raised:
                    resolver()
                self.assertIs(raised.exception, pending)


if __name__ == "__main__":
    unittest.main()
