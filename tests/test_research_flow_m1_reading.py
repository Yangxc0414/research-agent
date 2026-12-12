import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from research_agent.research_flow_m1 import build_paper_reading_notes, build_reading_plan


class FakeModel:
    def __init__(self, reply):
        self.reply = reply

    def complete(self, messages, json_mode=True):
        return json.dumps(self.reply)


class CountingModel:
    def __init__(self):
        self.calls = 0
        self.lock = threading.Lock()

    def complete(self, messages, json_mode=True):
        payload = json.loads(messages[-1]["content"])
        spans = payload.get("available_spans") or []
        candidates = []
        if spans:
            candidates = [{"statement": "S", "evidence_refs": [spans[0]["span_id"]],
                           "role": "supporting", "author_reported": True, "model_inferred": False}]
        with self.lock:
            self.calls += 1
        time.sleep(0.02)
        return json.dumps({"paper_id": payload["paper_id"], "research_question": "Q",
                           "problem_candidates": candidates, "counterevidence": []})


def paper(lengths):
    sections = []
    for index, length in enumerate(lengths):
        sections.append({"name": "Method" if index == 0 else "Section %d" % index,
                         "page": index + 1, "text": "x" * length})
    return {"source_id": "P1", "title": "Paper", "sections": sections}


class PaperReadingTest(unittest.TestCase):
    def test_full_context_and_identity_bound_retrieval(self):
        from research_agent.research_flow_m1 import document_reading_context, evidence_spans, resolve_paper_passages
        source = {"documents": [paper([30000, 1000])]}
        plan = build_reading_plan(source)[0]
        self.assertEqual(plan["reading_tier"], "full")
        doc = document_reading_context(source)[0]
        ref = evidence_spans([doc])[1]["span_id"]
        request = {"paper_id": "P1", "content_sha256": plan["content_sha256"], "span_ids": [ref]}
        self.assertEqual(resolve_paper_passages(doc, request)[0]["page"], 2)
        for mismatch in ({"paper_id": "P2"}, {"content_sha256": "old"}, {"span_ids": ["foreign"]}):
            with self.assertRaises(ValueError):
                resolve_paper_passages(doc, dict(request, **mismatch))

    def test_cross_paper_comparison_rejects_misattributed_evidence(self):
        from research_agent.research_flow_m1 import verified_comparisons
        spans = {"a": {"source_id": "A"}, "b": {"source_id": "B"}}
        row = {"finding": "difference", "comparability": "same task", "implication": "check split",
               "sources": [{"paper_id": "A", "span_id": "a", "role": "support"},
                           {"paper_id": "B", "span_id": "b", "role": "counter"}]}
        self.assertEqual(verified_comparisons([row], spans, {"A", "B"}), [row])
        self.assertEqual(verified_comparisons([row], spans, {"A"}), [])
        row["sources"][1]["span_id"] = "a"
        self.assertEqual(verified_comparisons([row], spans, {"A", "B"}), [])

    def test_technical_notes_have_separate_cache_and_use_selected_passage(self):
        class Reader(CountingModel):
            def complete(self, messages, json_mode=True):
                payload = json.loads(messages[-1]["content"])
                if payload["task"] == "m1_select_passages":
                    return json.dumps({"paper_id": payload["paper_id"],
                                       "content_sha256": payload["content_sha256"],
                                       "span_ids": [payload["catalog"][1]["span_id"]]})
                return super().complete(messages, json_mode)

        literature = {"documents": [paper([500, 80])]}
        plan = build_reading_plan(literature, per_paper_chars=100)
        reader = Reader()
        with tempfile.TemporaryDirectory() as tmp:
            for technical in (False, True, True):
                notes, _, trace = build_paper_reading_notes(
                    reader, literature, plan, Path("modules/research-flow/prompts"),
                    cache_dir=Path(tmp), technical=technical)
                self.assertEqual(notes[0]["read_sections"], [1])
                self.assertEqual(notes[0]["unread_sections"], [0])
            self.assertEqual(reader.calls, 2)
            self.assertTrue(trace[0]["cache_hit"])

    def test_long_paper_uses_structured_or_section_map_instead_of_omission(self):
        literature = {"documents": [paper([30000, 1000, 1000])]}
        plan = build_reading_plan(literature, per_paper_chars=5000)
        self.assertEqual(plan[0]["reading_tier"], "section_map")
        self.assertTrue(plan[0]["omitted_sections"])

    def test_reading_note_requires_resolvable_span_ids(self):
        literature = {"documents": [paper([100, 100])]}
        plan = build_reading_plan(literature)
        reply = {"paper_id": "P1", "research_question": "Q", "problem_candidates": [
            {"statement": "S", "evidence_refs": ["MISSING"], "role": "supporting",
             "author_reported": True, "model_inferred": False}]}
        notes, candidates, _ = build_paper_reading_notes(FakeModel(reply), literature, plan,
                                                          Path("modules/research-flow/prompts"))
        self.assertEqual(notes[0]["status"], "needs_input")
        self.assertEqual(candidates, [])
    def test_reading_cache_reuses_unchanged_paper_notes(self):
        literature = {"documents": [paper([100, 100])]}
        plan = build_reading_plan(literature)
        model = CountingModel()
        with tempfile.TemporaryDirectory() as tmp:
            first = build_paper_reading_notes(model, literature, plan, Path("modules/research-flow/prompts"),
                                              cache_dir=Path(tmp), max_workers=2)
            second = build_paper_reading_notes(model, literature, plan, Path("modules/research-flow/prompts"),
                                               cache_dir=Path(tmp), max_workers=2)
        self.assertEqual(model.calls, 1)
        self.assertEqual(first[0], second[0])
        self.assertTrue(second[2][0]["cache_hit"])

    def test_concurrent_reading_preserves_plan_order(self):
        documents = []
        for index in range(3):
            item = paper([100])
            item["source_id"] = "P%d" % (index + 1)
            documents.append(item)
        literature = {"documents": documents}
        plan = build_reading_plan(literature)
        model = CountingModel()
        notes, _, _ = build_paper_reading_notes(model, literature, plan, Path("modules/research-flow/prompts"),
                                                max_workers=3)
        self.assertEqual([row["paper_id"] for row in notes], ["P1", "P2", "P3"])
        self.assertEqual(model.calls, 3)


if __name__ == "__main__":
    unittest.main()
