"""Experiment precedents: S4 designs anchor on what retrieved papers measured.

The designer used to see only corpus-order prose, so drafts read like generic
templates — a described metric instead of an identifier, a budget with no
number. The extractor must surface dataset/metric/protocol sentences with their
span refs, rank question-relevant matches first, and cap per kind.
"""

import unittest
from types import SimpleNamespace

from research_agent.experiment_precedent import (
    classify_span,
    extract_experiment_precedents,
    payload_view,
    precedent_topic_terms,
)


def _span(span_id, source_id, text):
    return SimpleNamespace(span_id=span_id, source_id=source_id, text=text)


INTRO = _span(
    "LOCAL-A-S01-01", "LOCAL-A",
    "Web applications remain the most targeted software systems on the internet today.",
)
METRIC = _span(
    "LOCAL-A-S12-04", "LOCAL-A",
    "We report F1, precision and recall; the false-positive rate is the primary metric "
    "for firewall deployments because analysts must replay every alerted rule.",
)
DATASET = _span(
    "LOCAL-B-S01-09", "LOCAL-B",
    "All experiments use the HTTP CSIC dataset with 62139 normal and 25065 anomalous "
    "requests, split 80/20 into train and test sets.",
)
PROTOCOL = _span(
    "LOCAL-B-S12-21", "LOCAL-B",
    "We compare against a static signature-matching baseline using 5-fold "
    "cross-validation with three random seeds per configuration.",
)


class ClassifyTest(unittest.TestCase):
    def test_each_kind_matches_its_sentence(self):
        self.assertEqual(classify_span(INTRO.text), [])
        self.assertEqual(classify_span(METRIC.text), ["metric"])
        self.assertEqual(classify_span(DATASET.text), ["dataset"])
        self.assertEqual(classify_span(PROTOCOL.text), ["protocol"])

    def test_short_or_empty_text_is_never_classified(self):
        self.assertEqual(classify_span(""), [])
        self.assertEqual(classify_span("too short"), [])


class ExtractTest(unittest.TestCase):
    def test_precedents_carry_refs_and_kinds(self):
        precedents = extract_experiment_precedents([INTRO, METRIC, DATASET, PROTOCOL])
        refs = {row["ref"] for row in precedents}
        self.assertNotIn(INTRO.span_id, refs)
        self.assertIn(METRIC.span_id, refs)
        kinds = {row["kind"] for row in precedents}
        self.assertTrue(kinds <= {"metric", "dataset", "protocol"})

    def test_topic_relevant_matches_rank_first(self):
        firewall_metric = _span(
            "LOCAL-C-S01-01", "LOCAL-C",
            "Accuracy alone is reported for the firewall replay evaluation.",
        )
        generic_metric = _span(
            "LOCAL-D-S01-01", "LOCAL-D",
            "Accuracy is reported for the image classification task.",
        )
        precedents = extract_experiment_precedents(
            [generic_metric, firewall_metric],
            topic_terms=["firewall", "replay"],
        )
        self.assertEqual(precedents[0]["ref"], firewall_metric.span_id)

    def test_per_kind_limit_keeps_the_matrix_balanced(self):
        spans = [
            _span(
                "LOCAL-E-S%02d-01" % index, "LOCAL-E",
                "Accuracy and F1 are reported for variant %d with a strong baseline comparison." % index,
            )
            for index in range(8)
        ]
        precedents = extract_experiment_precedents(spans, limit_per_kind=2, limit=10)
        metric_rows = [row for row in precedents if row["kind"] == "metric"]
        self.assertEqual(len(metric_rows), 2)

    def test_no_matches_returns_empty_list(self):
        self.assertEqual(extract_experiment_precedents([INTRO]), [])


class PayloadTest(unittest.TestCase):
    def test_payload_view_is_kind_ref_quote_only(self):
        view = payload_view([{"kind": "metric", "ref": "R1", "source_id": "S", "text": "t"}])
        self.assertEqual(view, [{"kind": "metric", "ref": "R1", "quote": "t"}])

    def test_topic_terms_drop_short_tokens(self):
        terms = precedent_topic_terms("WAF rule replay on the web, a study")
        self.assertNotIn("on", terms)
        self.assertNotIn("a", terms)


if __name__ == "__main__":
    unittest.main()
