"""M5 multi-agent split: outline storyline/artifact plan, independent reviewer, profiles and templates."""

import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from tests.test_research_flow_writing import CONFIG, HARNESS, PROBLEM, SOLUTION, FakePaperModel, artifacts, matrix

from research_agent.models import GatewayStore, ModelGateway, SessionKeyStore
from research_agent.research_flow import ResearchFlowService
from research_agent.research_flow_paper_inputs import load_reference_cards
from research_agent.research_flow_writing import (
    _artifact_plan,
    _paper_policy,
    _profile_reference_cards,
    _template_id,
    build_experiment_plan,
    generate_preexperiment_paper,
    reference_distribution,
)

FACTS = {"code_sha256": HARNESS["code_sha256"], "entry_paths": []}
ICML = {"profile_id": "icml_10p_en", "language": "en", "target_pages": 10}


class OutlineModel(FakePaperModel):
    """Writer whose outline also returns a storyline and an artifact plan."""

    def __init__(self, outline_extra, **kwargs):
        super().__init__(**kwargs)
        self.outline_extra = outline_extra

    def complete(self, messages, json_mode=True):
        payload = json.loads(messages[-1]["content"])
        if payload["task"] == "paper_outline":
            self.payloads.append(payload)
            reply = {"sections": {"method": "Explain the verified experiment entry."}, "code_reads": []}
            reply.update(self.outline_extra)
            return json.dumps(reply)
        return super().complete(messages, json_mode)


class SupplyModel(FakePaperModel):
    def __init__(self, provider_id, model_name, **kwargs):
        super().__init__(**kwargs)
        self.provider_id = provider_id
        self.model_name = model_name
        self.model_id = "%s:%s" % (provider_id, model_name)
        self.systems = []

    def complete(self, messages, json_mode=True):
        self.systems.append(messages[0]["content"])
        return super().complete(messages, json_mode)


def plan_for(rq):
    return build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)


def paper(model, layout=None, **kwargs):
    rq = matrix()
    return generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan_for(rq),
                                        layout=layout or {"language": "en", "target_pages": 6},
                                        model=model, method_facts=FACTS, **kwargs)


class ProfileTemplateTest(unittest.TestCase):
    def test_icml_profile_uses_two_column_template_and_denser_pages(self):
        _, _, draft = artifacts(layout=ICML)
        self.assertEqual(draft["latex_template"], "twocol-review")
        self.assertEqual(draft["layout"]["budget_policy"]["units_per_page"], 600)
        self.assertIn(r"\documentclass[10pt,twocolumn,letterpaper]{article}", draft["latex"])
        self.assertNotIn("acmart", draft["latex"])
        self.assertTrue(draft["audit"]["ok"])

    def test_other_profiles_keep_the_policy_template(self):
        _, _, draft = artifacts(layout={"profile_id": "meeting_8p", "language": "en", "target_pages": 8})
        self.assertEqual(draft["latex_template"], "acm-sigconf-review")
        self.assertEqual(draft["layout"]["budget_policy"]["units_per_page"], 500)

    def test_existing_draft_keeps_its_template(self):
        policy = _paper_policy()
        layout = {"profile_id": "icml_10p_en"}
        self.assertEqual(_template_id(policy, layout, {"latex_template": "acm-sigconf-review"}), "acm-sigconf-review")
        self.assertEqual(_template_id(policy, layout), "twocol-review")
        self.assertEqual(_template_id(policy, {"profile_id": "unknown"}), policy["latex_template"])


class ReferenceCardTest(unittest.TestCase):
    CARDS = [
        {"id": "a", "field": "ai", "sections": [
            {"role": "introduction", "length_pages": 1.0}, {"role": "method", "length_pages": 3.0}]},
        {"id": "b", "field": "ai", "sections": [
            {"role": "introduction", "length_pages": 2.0}, {"role": "method", "length_pages": 2.0}]},
        {"id": "c", "field": "se", "sections": [{"name": "Untagged", "length_pages": 4.0}]},
    ]

    def test_distribution_uses_median_share_of_role_tagged_cards(self):
        result = reference_distribution(self.CARDS)
        self.assertEqual(result["card_ids"], ["a", "b"])
        self.assertEqual(result["median_share"]["introduction"], 0.375)
        self.assertEqual(result["median_share"]["method"], 0.625)
        self.assertEqual(result["median_share"]["discussion"], 0)

    def test_distribution_is_absent_without_roles(self):
        self.assertIsNone(reference_distribution([self.CARDS[2]]))
        self.assertIsNone(reference_distribution([]))

    def test_profile_filters_cards_by_field(self):
        policy = _paper_policy()
        kept = _profile_reference_cards(self.CARDS + [{"id": "d"}], policy, {"profile_id": "icml_10p_en"})
        self.assertEqual([card["id"] for card in kept], ["a", "b", "d"])
        kept = _profile_reference_cards(self.CARDS, policy, {"profile_id": "meeting_8p"})
        self.assertEqual(len(kept), 3)

    def test_catalog_validates_role_and_field(self):
        card = {"id": "x", "title": "T", "source": "s", "version": "v", "template": "t",
                "body_pages": [1, 9], "appendix_pages": None, "artifacts": [],
                "sections": [{"name": "Method", "purpose": "p", "pages": [3, 5], "length_pages": 2.0, "role": "method"}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cards.json"
            path.write_text(json.dumps([dict(card, field="ai")]), encoding="utf-8")
            self.assertEqual(load_reference_cards(path)[0]["field"], "ai")
            bad = dict(card, sections=[dict(card["sections"][0], role="approach")])
            path.write_text(json.dumps([bad]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "role"):
                load_reference_cards(path)
            path.write_text(json.dumps([dict(card, field=" ")]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "field"):
                load_reference_cards(path)

    def test_shipped_catalog_still_loads(self):
        self.assertTrue(all(card.get("field") for card in load_reference_cards()))


class OutlinePlanTest(unittest.TestCase):
    def test_artifact_plan_keeps_only_registered_artifacts(self):
        plan = _artifact_plan({"artifact_plan": [
            {"artifact": "FIG-METHOD", "section": "method", "width": "double", "purpose": "overview"},
            {"artifact": "FIG-METHOD", "section": "method", "width": "single"},
            {"artifact": "TABLE-RQ9", "section": "experiments"},
            {"artifact": "TABLE-RQ1", "section": "nowhere"},
            {"artifact": "TABLE-RQ1", "section": "experiments", "width": "huge"},
            "junk",
        ]}, ["RQ1"])
        self.assertEqual(plan, [
            {"artifact": "FIG-METHOD", "section": "method", "width": "double", "purpose": "overview"},
            {"artifact": "TABLE-RQ1", "section": "experiments", "width": "single", "purpose": ""},
        ])

    def test_storyline_reaches_every_section_and_is_saved(self):
        rq = matrix()
        table_id = "TABLE-" + rq["default_selected_ids"][0]
        model = OutlineModel({"storyline": "Archives make failures inspectable.",
                              "artifact_plan": [{"artifact": "FIG-METHOD", "section": "method", "width": "single"},
                                                {"artifact": table_id, "section": "experiments", "width": "double"}]})
        draft = paper(model)
        sections = [item for item in model.payloads if item.get("task") == "paper_section"]
        self.assertEqual(len(sections), 7)
        self.assertTrue(all(item["storyline"] == "Archives make failures inspectable." for item in sections))
        self.assertEqual(draft["writing_inputs"]["storyline"], "Archives make failures inspectable.")
        self.assertEqual([row["artifact"] for row in draft["artifact_plan"]], ["FIG-METHOD", table_id])

    def test_rewrite_reuses_storyline_without_new_outline(self):
        first = paper(OutlineModel({"storyline": "Keep this line."}))
        model = FakePaperModel()
        second = paper(model, previous_paper=first, rewrite_sections=["introduction"])
        self.assertFalse(any(item.get("task") == "paper_outline" for item in model.payloads))
        rewritten = [item for item in model.payloads if item.get("task") == "paper_section"]
        self.assertEqual(rewritten[0]["storyline"], "Keep this line.")
        self.assertEqual(second["writing_inputs"]["storyline"], "Keep this line.")

    def test_outline_without_new_fields_still_works(self):
        draft = paper(FakePaperModel())
        self.assertNotIn("storyline", draft["writing_inputs"])
        self.assertNotIn("artifact_plan", draft)


class ReviewerTest(unittest.TestCase):
    def test_distinct_reviewer_runs_the_audit_and_is_recorded_independent(self):
        writer = SupplyModel("deepseek", "writer-model")
        reviewer = SupplyModel("glm", "review-model")
        draft = paper(writer, review_model=reviewer)
        self.assertFalse(any(item["task"].startswith("audit_") for item in writer.payloads))
        self.assertEqual([item["task"] for item in reviewer.payloads], ["audit_preexperiment"])
        supply = draft["audit"]["review_supply"]
        self.assertTrue(supply["independent"])
        self.assertEqual(supply["reviewer"], {"provider_id": "glm", "model": "review-model"})
        self.assertFalse(any("independent review" in item for item in draft["audit"]["limitations"]))

    def test_calls_are_metered_per_agent(self):
        def edit(payload, reply):
            if payload["section_id"] == "method" and "repair" not in payload:
                reply["text"] = "Measured accuracy is 0.93 [REF-01]."
        draft = paper(SupplyModel("deepseek", "w", edit=edit), review_model=SupplyModel("glm", "r"))
        calls = draft["audit"]["agent_calls"]
        self.assertEqual(calls["outline"]["calls"], 1)
        self.assertEqual(calls["writer"]["tasks"]["paper_section"], 8)
        self.assertEqual(calls["writer"]["repairs"], 1)
        self.assertEqual(calls["reviewer"]["calls"], 1)
        self.assertGreater(calls["writer"]["input_chars"], calls["writer"]["output_chars"])

    def test_same_supply_or_no_reviewer_is_not_independent(self):
        writer = SupplyModel("deepseek", "same")
        draft = paper(writer, review_model=SupplyModel("deepseek", "same"))
        self.assertFalse(draft["audit"]["review_supply"]["independent"])
        draft = paper(SupplyModel("deepseek", "same"))
        self.assertFalse(draft["audit"]["review_supply"]["independent"])
        self.assertTrue(any("not an independent review" in item for item in draft["audit"]["limitations"]))
        self.assertTrue(draft["audit"]["ok"])


class ReviewerBindingTest(unittest.TestCase):
    def test_review_model_comes_only_from_an_explicit_usable_judge_binding(self):
        store, keys = GatewayStore(), SessionKeyStore()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            service = ResearchFlowService(root / "project", source_root=root, gateway=ModelGateway(store, keys))
            with unittest.mock.patch.dict("os.environ", {"DEEPSEEK_API_KEY": "", "ZHIPU_API_KEY": ""}):
                keys.set("deepseek", "fixture-default")
                self.assertIsNone(service._bound_model("judge", "M5 review"))
                store.set_binding("judge", "glm-flash")
                self.assertIsNone(service._bound_model("judge", "M5 review"))
                keys.set("zhipu", "fixture-relay")
                self.assertEqual(service._bound_model("judge", "M5 review").profile_id, "glm-flash")


class TopicGuidanceTest(unittest.TestCase):
    def test_topic_guidance_is_appended_to_the_section_prompt(self):
        writer = SupplyModel("deepseek", "writer-model")
        paper(writer)
        section_prompts = [system for system in writer.systems if "Write the requested section" in system]
        self.assertTrue(section_prompts)
        self.assertTrue(all("Topic-specific guidance:" in system and "conformal risk control" in system
                            for system in section_prompts))


if __name__ == "__main__":
    unittest.main()
