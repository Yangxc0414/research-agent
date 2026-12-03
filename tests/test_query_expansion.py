import unittest

from research_agent.query_expansion import (
    EXPANSION_SCHEMA,
    QueryExpansionError,
    expand_query,
    load_registry,
)


class QueryExpansionTest(unittest.TestCase):
    def test_empty_question_is_rejected(self):
        with self.assertRaises(QueryExpansionError):
            expand_query("   ")

    def test_unknown_topic_keeps_only_original(self):
        result = expand_query("knowledge graph reasoning unknown topic")
        self.assertEqual(result.variants, ["knowledge graph reasoning unknown topic"])
        self.assertEqual(result.applied, [])

    def test_expansion_replaces_terms_instead_of_appending(self):
        result = expand_query("multi-agent LLM agent scientific discovery")
        self.assertEqual(result.variants[0], "multi-agent LLM agent scientific discovery")
        self.assertGreater(len(result.variants), 1)
        for variant in result.variants[1:]:
            # a replacement variant must not merely be the base plus a suffix
            self.assertFalse(variant.startswith(result.original + " "))
        self.assertTrue(result.applied)
        for entry in result.applied:
            self.assertEqual(set(entry.keys()), {"variant", "replacements"})

    def test_chinese_question_gets_english_search_variant(self):
        result = expand_query("钙钛矿 界面钝化 稳定性")
        self.assertGreater(len(result.variants), 1)
        full = result.variants[1]
        self.assertIn("perovskite", full)
        self.assertIn("interface passivation", full)
        self.assertNotIn("perovskite solar cells钝化", full)

    def test_variants_are_bounded_and_unique(self):
        result = expand_query("multi-agent LLM agent scientific discovery evaluation review")
        self.assertLessEqual(len(result.variants), 4)
        self.assertEqual(len(result.variants), len(set(v.lower() for v in result.variants)))

    def test_max_variants_one_returns_original_only(self):
        result = expand_query("multi-agent LLM agent", max_variants=1)
        self.assertEqual(result.variants, ["multi-agent LLM agent"])

    def test_disable_expansion_via_single_variant(self):
        result = expand_query("multi-agent agent", max_variants=1)
        self.assertEqual(len(result.variants), 1)
        self.assertEqual(result.to_dict()["schema_version"], EXPANSION_SCHEMA)

    def test_registry_is_data(self):
        table = load_registry()
        self.assertIsInstance(table.get("groups"), list)
        self.assertTrue(all("terms" in g and "expand" in g for g in table["groups"]))

    def test_no_network_no_model_no_claim_fields(self):
        result = expand_query("self-improving agent evaluation")
        payload = result.to_dict()
        # payload keys are search-only; "claim" appears only in the boundary sentence
        self.assertEqual(
            set(payload.keys()),
            {"schema_version", "original", "variants", "applied", "boundary"},
        )
        self.assertIn("no network/model/Claim", payload["boundary"])


if __name__ == "__main__":
    unittest.main()
