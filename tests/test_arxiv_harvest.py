import tempfile
import unittest
from pathlib import Path

from research_agent.arxiv_harvest import HARVEST_SCHEMA, HarvestReceipt, harvest, write_receipt
from research_agent.contracts import (
    CoverageReceipt,
    LiteratureBrief,
    LiteratureResult,
    QueryPlan,
)


class _FakeFetcher:
    def __init__(self, hits=None, search_error=None, download_error=None):
        self.hits = hits or []
        self.search_error = search_error
        self.download_error = download_error
        self.search_calls = []
        self.download_calls = []

    def search(self, query, max_results=4):
        self.search_calls.append((query, max_results))
        if self.search_error:
            raise self.search_error
        # return the same hits for every expanded query; dedupe must collapse them
        return list(self.hits)

    def search_query(self, query, max_results=4, sort_by="submittedDate"):
        self.search_calls.append((query, max_results, sort_by))
        if self.search_error:
            raise self.search_error
        # honour hotspot-first ordering the same way the real client sorts
        rows = list(self.hits)
        return sorted(rows, key=lambda h: h.get("year") or 0, reverse=True)

    def download(self, result, target_dir):
        self.download_calls.append(result.get("arxiv_id"))
        if self.download_error:
            raise self.download_error
        pdf = Path(target_dir) / ("arxiv-%s.pdf" % result["arxiv_id"])
        pdf.write_bytes(b"%PDF-1.5\nfake\n")
        return {"pdf": str(pdf), "meta": str(pdf.with_suffix(".meta.json")),
                "sha256": "a" * 64, "bytes": 16}


def _fake_result(question):
    return LiteratureResult(
        run_id="RUN-TEST", module="literature", spec_version="0.17.0",
        status="ok",
        query_plan=QueryPlan(question=question, subqueries=[question], source_scope=["local"]),
        hits=[], spans=[],
        coverage=CoverageReceipt(
            queries=1, sources_found=2, sources_read=2, spans_extracted=4,
            gaps=[], warnings=[], source_scope=["local"]
        ),
        warnings=[], fixture_mode=False,
        brief=LiteratureBrief(
            coverage_score=1.0, saturation="saturated", target_sources=6,
            target_full_text=3, facets=[], source_briefs=[], sections=[],
            highlights=[], summary="fake", gaps=[]
        ),
    )


class HarvestTest(unittest.TestCase):
    def test_blocked_makes_zero_requests_and_cannot_be_confused_with_empty(self):
        fetcher = _FakeFetcher()
        with tempfile.TemporaryDirectory() as tmp:
            receipt = harvest("multi-agent agent", Path(tmp), allow_network=False, fetcher=fetcher)
        self.assertEqual(receipt.status, "blocked")
        self.assertEqual(fetcher.search_calls, [])
        self.assertEqual(fetcher.download_calls, [])
        payload = receipt.to_dict()
        self.assertFalse(payload["network_used"])
        self.assertTrue(payload["fixture_mode"] is False)
        self.assertEqual(payload["schema_version"], HARVEST_SCHEMA)
        self.assertTrue(any("allow_network=true" in e for e in payload["errors"]))

    def test_ok_chain_expands_dedupes_downloads_and_parses(self):
        hits = [
            {"arxiv_id": "2401.00001v1", "title": "A", "url": "u1", "pdf_url": "p1", "year": 2024},
            {"arxiv_id": "2401.00001v2", "title": "A dup", "url": "u1", "pdf_url": "p1", "year": 2024},
            {"arxiv_id": "2401.00002v1", "title": "B", "url": "u2", "pdf_url": "p2", "year": 2024},
        ]
        fetcher = _FakeFetcher(hits=hits)
        runner_calls = []
        progress = []

        def runner(corpus_dir, question, budget):
            runner_calls.append((corpus_dir, question, budget))
            return _fake_result(question)

        with tempfile.TemporaryDirectory() as tmp:
            receipt = harvest(
                "multi-agent LLM agent", Path(tmp), allow_network=True,
                max_sources=2, fetcher=fetcher, run_literature=runner,
                on_progress=lambda label, **fields: progress.append((label, fields)),
            )
            receipt_path = write_receipt(receipt, Path(tmp))
            self.assertTrue(receipt_path.is_file())
            self.assertTrue((Path(tmp) / "corpus").is_dir())
        self.assertEqual(receipt.status, "ok")
        self.assertEqual(receipt.to_dict()["candidate_count"], 2)  # deduped by canonical id
        self.assertTrue(all(c["clue_only"] and not c["span_eligible"] for c in receipt.candidates))
        self.assertGreater(len(fetcher.search_calls), 1)  # expansion used
        self.assertEqual(len(fetcher.download_calls), 2)
        self.assertEqual([fields["detail"] for label, fields in progress if label == "查询 arXiv"],
                         [call[0] for call in fetcher.search_calls])
        titles = [fields["detail"] for label, fields in progress if label == "下载论文"]
        self.assertEqual(titles, [item["title"] for item in receipt.downloaded])
        self.assertIn(("解析论文正文", {"inputs": titles}), progress)
        self.assertEqual(len(runner_calls), 1)
        self.assertEqual(runner_calls[0][0].name, "corpus")
        self.assertEqual(runner_calls[0][2], 2)
        payload = receipt.to_dict()
        self.assertTrue(payload["network_used"])
        self.assertEqual(payload["literature"]["status"], "ok")
        self.assertIn("No Claim/EA/gate", payload["boundary"])

    def test_followup_harvest_reuses_pdfs_and_deducts_existing_budget(self):
        def paper(number):
            return {"arxiv_id": "2401.%05dv1" % number, "title": "Paper %d" % number, "year": 2024}

        def runner(corpus_dir, question, budget):
            return _fake_result(question)

        with tempfile.TemporaryDirectory() as tmp:
            first_fetcher = _FakeFetcher(hits=[paper(1), paper(2)])
            first = harvest("scope", Path(tmp), allow_network=True, max_sources=2,
                            planned_routes=[{"query": "first route", "purpose": "first"}],
                            fetcher=first_fetcher, run_literature=runner)
            second_fetcher = _FakeFetcher(hits=[paper(2), paper(3)])
            second = harvest("scope", Path(tmp), allow_network=True, max_sources=3,
                             planned_routes=[{"query": "followup route", "purpose": "gap"}],
                             fetcher=second_fetcher, run_literature=runner,
                             previous_receipt=first.to_dict())
        self.assertEqual(first_fetcher.download_calls, ["2401.00001v1", "2401.00002v1"])
        self.assertEqual(second_fetcher.download_calls, ["2401.00003v1"])
        self.assertEqual([row["arxiv_id"] for row in second.downloaded],
                         ["2401.00001v1", "2401.00002v1", "2401.00003v1"])
        self.assertEqual(second.to_dict()["candidate_count"], 3)
        self.assertEqual(second.new_downloaded_count, 1)
        self.assertEqual(second.reused_existing_count, 2)

    def test_planned_routes_deduplicate_and_share_downloads_despite_one_failure(self):
        def paper(number):
            return {"arxiv_id": "2401.%05dv1" % number, "title": "Method %d" % number, "year": 2024}

        class RoutedFetcher(_FakeFetcher):
            def search_query(self, query, max_results=4, sort_by="relevance"):
                self.search_calls.append(query)
                if "unknown" in query:
                    raise OSError("temporary failure")
                return [paper(1), paper(2)] if "first" in query else [paper(1), paper(3)]

        fetcher = RoutedFetcher()
        with tempfile.TemporaryDirectory() as tmp:
            receipt = harvest(
                "test scope", Path(tmp), allow_network=True, max_sources=3,
                planned_routes=[{"query": query, "purpose": "distinct evidence"}
                                for query in ("first mechanism", "unknown route", "third mechanism")],
                fetcher=fetcher, run_literature=lambda corpus, question, n: _fake_result(question),
            )
            self.assertEqual(len(list((Path(tmp) / "corpus").glob("*.pdf"))), 3)
            self.assertEqual(len(set(fetcher.download_calls)), 3)
            self.assertEqual([row["status"] for row in receipt.query_plan], ["ok", "failed", "ok"])
            self.assertEqual({row["query_id"] for row in receipt.downloaded}, {"route-1", "route-3"})

    def test_hotspot_first_relevant_then_newest_get_the_download_budget(self):
        # raw feed order is deliberately oldest/relevant first, newest/off-topic last
        hits = [
            {"arxiv_id": "1301.00001v1", "title": "Multi-agent simulation 2013", "url": "u0",
             "pdf_url": "p0", "year": 2013, "published": "2013-01-01T00:00:00Z"},
            {"arxiv_id": "2501.00001v1", "title": "Multi-agent LLM discovery 2025", "url": "u1",
             "pdf_url": "p1", "year": 2025, "published": "2025-01-01T00:00:00Z"},
            {"arxiv_id": "2601.00009v1", "title": "Quantum sensor calibration 2026", "url": "ux",
             "pdf_url": "px", "year": 2026, "published": "2026-01-01T00:00:00Z"},
            {"arxiv_id": "2401.00001v1", "title": "Multi-agent systems 2024", "url": "u2",
             "pdf_url": "p2", "year": 2024, "published": "2024-01-01T00:00:00Z"},
        ]
        fetcher = _FakeFetcher(hits=hits)
        with tempfile.TemporaryDirectory() as tmp:
            receipt = harvest(
                "multi-agent discovery", Path(tmp), allow_network=True,
                max_sources=2, expand=False, fetcher=fetcher,
                run_literature=lambda cd, q, b: _fake_result(q),
            )
        # relevant papers first (newest among them), off-topic 2026 pushed last
        ids = [c["arxiv_id"] for c in receipt.candidates]
        self.assertEqual(ids, ["2501.00001v1", "2401.00001v1", "1301.00001v1", "2601.00009v1"])
        self.assertEqual(receipt.sort_by, "submittedDate")
        self.assertTrue(all(c["clue_only"] for c in receipt.candidates))
        # download budget=2 must go to the two newest RELEVANT papers,
        # never the off-topic 2026 one despite it being the newest overall
        self.assertEqual(fetcher.download_calls, ["2501.00001v1", "2401.00001v1"])
        self.assertTrue(all("published" in c for c in receipt.candidates))
        self.assertEqual(sorted(receipt.candidates[0]["matched_terms"]), ["discovery", "multi-agent"])
        self.assertEqual(receipt.candidates[-1]["matched_terms"], [])

    def test_verified_ccf_a_precedes_newer_unverified_paper_and_retains_fallback(self):
        hits = [
            {"arxiv_id": "2301.00001", "title": "Archive retrieval under fixed conditions",
             "pdf_url": "p1", "year": 2023, "doi": "10.1234/verified"},
            {"arxiv_id": "2601.00001", "title": "Archive retrieval at scale",
             "pdf_url": "p2", "year": 2026, "doi": "10.1234/unverified"},
            {"arxiv_id": "2601.00002", "title": "Unrelated sensor field",
             "pdf_url": "p3", "year": 2026, "doi": "10.1234/unrelated"},
        ]
        checked = []
        def verify(hit):
            checked.append(hit["doi"])
            return {"status": "verified_ccf_a" if hit["doi"].endswith("/verified") else "publication_unverified"}

        with tempfile.TemporaryDirectory() as tmp:
            receipt = harvest("archive retrieval", Path(tmp), allow_network=True,
                              max_sources=2, expand=False, fetcher=_FakeFetcher(hits=hits),
                              run_literature=lambda cd, q, b: _fake_result(q), publication_lookup=verify)
        self.assertEqual([row["arxiv_id"] for row in receipt.downloaded], ["2301.00001", "2601.00001"])
        self.assertEqual(receipt.downloaded[0]["publication"]["status"], "verified_ccf_a")
        self.assertNotIn("10.1234/unrelated", checked)
        self.assertTrue(receipt.candidates[0]["clue_only"])

    def test_expanded_generic_words_do_not_make_offtopic_papers_relevant(self):
        # Real-data regression: expanding "LLM" -> "large language model" adds
        # generic tokens; an off-topic paper whose abstract says "large model"
        # must NOT be ranked as relevant just because of those tokens.
        hits = [
            {"arxiv_id": "2601.00009v1", "title": "Axion Effects in Quantum Sensors",
             "url": "ux", "pdf_url": "px", "year": 2026,
             "abstract": "a large model of axion effects on quantum sensors"},
            {"arxiv_id": "2501.00001v1", "title": "Multi-agent LLM discovery",
             "url": "u1", "pdf_url": "p1", "year": 2025,
             "abstract": "we study multi-agent systems"},
        ]
        fetcher = _FakeFetcher(hits=hits)
        with tempfile.TemporaryDirectory() as tmp:
            receipt = harvest(
                "multi-agent LLM discovery", Path(tmp), allow_network=True,
                max_sources=1, expand=False, fetcher=fetcher,
                run_literature=lambda cd, q, b: _fake_result(q),
            )
        # "large"/"model" are NOT original-question terms -> off-topic stays off
        self.assertEqual(receipt.candidates[0]["arxiv_id"], "2501.00001v1")
        self.assertTrue(any(c["arxiv_id"] == "2601.00009v1" and not c["matched_terms"]
                            for c in receipt.candidates))
        self.assertNotIn("large", str(receipt.candidates))

    def test_topic_profile_builds_field_queries_and_gates_recall(self):
        # A WAF question must use the curated ti/abs + category query plan and
        # drop off-topic recall hits that fail the strict gate.
        primary = [{"arxiv_id": "2601.00001v1", "title": "Rethinking Web Application Firewalls",
                    "url": "u1", "pdf_url": "p1", "year": 2026,
                    "abstract": "we evaluate WAF detection and false positive rates"}]
        recall = [
            {"arxiv_id": "2601.00002v1", "title": "WAF rule replay benchmark",
             "url": "u2", "pdf_url": "p2", "year": 2026,
             "abstract": "a benchmark for web application firewall rules"},
            {"arxiv_id": "2601.00009v1", "title": "Axion Effects in Quantum Sensors",
             "url": "ux", "pdf_url": "px", "year": 2026,
             "abstract": "unrelated physics result"},
        ]

        class PlanFetcher(_FakeFetcher):
            def search_query(self, query, max_results=4, sort_by="submittedDate"):
                self.search_calls.append((query, max_results, sort_by))
                return primary if "ti:" in query else recall

        fetcher = PlanFetcher()
        with tempfile.TemporaryDirectory() as tmp:
            receipt = harvest(
                "WAF 规则回放与误报率测评", Path(tmp), allow_network=True,
                max_sources=1, expand=True, fetcher=fetcher,
                run_literature=lambda cd, q, b: _fake_result(q),
            )
        plan = receipt.to_dict()["query_plan"]
        self.assertEqual([row["query_id"] for row in plan], ["primary", "recall"])
        self.assertIn("ti:WAF", plan[0]["search_query"])
        self.assertIn("cat:cs.CR", plan[0]["search_query"])
        self.assertTrue(plan[1]["strict"])
        self.assertEqual(receipt.recall_rejected, 1)
        ids = [c["arxiv_id"] for c in receipt.candidates]
        self.assertEqual(ids, ["2601.00001v1", "2601.00002v1"])
        self.assertTrue(all(c["query_id"] in ("primary", "recall") for c in receipt.candidates))

    def test_no_download_returns_empty_not_spans(self):
        fetcher = _FakeFetcher(hits=[{
            "arxiv_id": "2401.00003v1", "title": "C", "url": "u3", "pdf_url": "p3", "year": 2024,
        }], download_error=RuntimeError("not a PDF"))
        with tempfile.TemporaryDirectory() as tmp:
            receipt = harvest("agent", Path(tmp), allow_network=True,
                              max_sources=1, expand=False, fetcher=fetcher)
        self.assertEqual(receipt.status, "empty")
        self.assertIsNone(receipt.literature)
        self.assertEqual(len(receipt.skipped), 1)
        self.assertIn("not a PDF", receipt.skipped[0]["reason"])

    def test_search_error_is_reported_and_does_not_fabricate(self):
        fetcher = _FakeFetcher(search_error=RuntimeError("rate limited"))
        with tempfile.TemporaryDirectory() as tmp:
            receipt = harvest("agent", Path(tmp), allow_network=True,
                              max_sources=1, expand=False, fetcher=fetcher)
        self.assertIn("empty", receipt.status)
        self.assertTrue(any("rate limited" in e for e in receipt.errors))
        self.assertEqual(receipt.downloaded, [])

    def test_receipt_serialization_has_no_secrets(self):
        receipt = HarvestReceipt(status="blocked", question="q")
        payload = receipt.to_dict()
        self.assertNotIn("api_key", str(payload).lower())
        self.assertNotIn("authorization", str(payload).lower())


if __name__ == "__main__":
    unittest.main()
