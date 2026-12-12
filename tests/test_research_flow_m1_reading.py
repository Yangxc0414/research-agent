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
