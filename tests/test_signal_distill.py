"""Signal-distill contract tests: deterministic acceptance, fail-closed binding, fixture chain.

The fixture corpus under modules/signal-distill/fixtures/corpus carries two
fixture-marked papers. All model answers in these tests are hand-written cards
whose quotes are verbatim substrings of the fixture text, so acceptance can be
exercised without any network or provider key.
"""

import hashlib
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from research_agent import signal_distill
from research_agent.adapters.conference_fetcher import (
    ConferenceFetchError,
    TOPIC_QUERY,
    resolve_topic_profile,
)
from research_agent.host_model import HostModelPort, ModelTurnLedger, ModelTurnPending

FIXTURE_CORPUS = Path(__file__).resolve().parents[1] / "modules" / "signal-distill" / "fixtures" / "corpus"


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


SHA_A = _sha(FIXTURE_CORPUS / "arxiv-2601.99991.txt")
SHA_B = _sha(FIXTURE_CORPUS / "arxiv-2601.99992.txt")

CARD_A = {
    "source_arxiv_id": "2601.99991v1",
    "source_sha256": SHA_A,
    "concepts": [
        {"name": "behavioral diff analysis", "page": 1, "quote": "takes a code diff together with the touched"},
        {"name": "assertion delta recovery", "page": 1, "quote": "the assertion delta, and a confidence note"},
    ],
    "input": "a unified diff and the test files it touches",
    "output": "behavior change hypotheses with assertion deltas",
    "mechanism": "local static comparison of pre- and post-change diffs",
    "keywords_hit": ["diff"],
}

CARD_B = {
    "source_arxiv_id": "2601.99992v1",
    "source_sha256": SHA_B,
    "concepts": [
        {"name": "historical exemplar retrieval", "page": 1, "quote": "only exemplars merged before the"},
    ],
    "input": "the current pull-request diff and an exemplar store",
    "output": "k nearest exemplars with their review outcomes",
    "mechanism": "time-safe similarity retrieval over past review threads",
    "keywords_hit": ["retrieval"],
}


class _StubModel:
    """Returns canned answers in corpus order; records prompts."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.prompts = []

    def complete(self, messages, json_mode=True):
        self.prompts.append(messages[0]["content"])
        # extra papers get an empty card so acceptance flags them instead of crashing the stub
        return self.answers.pop(0) if self.answers else "{}"


class TopicProfileTest(unittest.TestCase):
    def test_default_profile_is_the_shipped_vocabulary(self):
        profile = resolve_topic_profile(None)
        self.assertEqual(profile["topic_query"], TOPIC_QUERY)
        self.assertTrue(profile["title_terms"])
        self.assertTrue(profile["topic_terms"])
        self.assertTrue(profile["strong_terms"])

    def test_custom_profile_overrides_only_given_keys(self):
        profile = resolve_topic_profile({"topic_query": 'abs:"test evolution"', "topic_terms": ["test"]})
        self.assertEqual(profile["topic_query"], 'abs:"test evolution"')
        self.assertEqual(profile["topic_terms"], ["test"])
        self.assertNotEqual(profile["title_terms"], ["test"])

    def test_unknown_key_is_rejected(self):
        with self.assertRaises(ConferenceFetchError):
            resolve_topic_profile({"venues": ["NeurIPS"]})

    def test_empty_term_list_is_rejected(self):
        with self.assertRaises(ConferenceFetchError):
            resolve_topic_profile({"title_terms": []})

    def test_non_mapping_is_rejected(self):
        with self.assertRaises(ConferenceFetchError):
            resolve_topic_profile(["agent"])


class CardAcceptanceTest(unittest.TestCase):
    def setUp(self):
        self.pages = [(FIXTURE_CORPUS / "arxiv-2601.99991.txt").read_text(encoding="utf-8")]
        self.meta = json.loads((FIXTURE_CORPUS / "arxiv-2601.99991.meta.json").read_text(encoding="utf-8"))

    def test_valid_card_is_accepted(self):
        entry, fatal, dropped = signal_distill._validate_card(
            json.loads(json.dumps(CARD_A)), self.meta, self.pages, SHA_A, 2026, ["diff"]
        )
        self.assertEqual(fatal, [])
        self.assertEqual(dropped, [])
        self.assertEqual(entry["source_type"], "paper")
        self.assertTrue(entry["fixture"])
        self.assertIn("#page=1", entry["evidence_ref"])
        self.assertEqual(len(entry["concepts"]), 2)

    def test_sha_mismatch_is_fatal(self):
        card = json.loads(json.dumps(CARD_A))
        card["source_sha256"] = "0" * 64
        entry, fatal, _dropped = signal_distill._validate_card(card, self.meta, self.pages, SHA_A, 2026, ["diff"])
        self.assertIsNone(entry)
        self.assertTrue(any("source_sha256" in reason for reason in fatal))

    def test_arxiv_mismatch_is_fatal(self):
        card = json.loads(json.dumps(CARD_A))
        card["source_arxiv_id"] = "9999.00000v1"
        entry, fatal, _dropped = signal_distill._validate_card(card, self.meta, self.pages, SHA_A, 2026, ["diff"])
        self.assertIsNone(entry)
        self.assertTrue(any("arxiv_id" in reason for reason in fatal))

    def test_quote_not_on_page_drops_only_that_concept(self):
        card = json.loads(json.dumps(CARD_A))
        card["concepts"][1]["quote"] = "this sentence is nowhere in the paper"
        entry, fatal, dropped = signal_distill._validate_card(card, self.meta, self.pages, SHA_A, 2026, ["diff"])
        self.assertEqual(fatal, [])
        self.assertEqual(len(entry["concepts"]), 1)
        self.assertEqual(len(dropped), 1)
        self.assertIn("quote not found", dropped[0])

    def test_page_out_of_range_drops_the_concept(self):
        card = json.loads(json.dumps(CARD_A))
        card["concepts"][0]["page"] = 9
        entry, fatal, dropped = signal_distill._validate_card(card, self.meta, self.pages, SHA_A, 2026, ["diff"])
        self.assertEqual(fatal, [])
        self.assertEqual(entry["concepts"], ["assertion delta recovery"])
        self.assertEqual(len(dropped), 1)

    def test_empty_required_field_is_fatal(self):
        card = json.loads(json.dumps(CARD_A))
        card["mechanism"] = "  "
        entry, fatal, _dropped = signal_distill._validate_card(card, self.meta, self.pages, SHA_A, 2026, ["diff"])
        self.assertIsNone(entry)
        self.assertTrue(any("mechanism" in reason for reason in fatal))

    def test_all_concepts_dropped_is_fatal(self):
        card = json.loads(json.dumps(CARD_A))
        card["concepts"] = [{"name": "ghost concept", "page": 3, "quote": "not in the paper"}]
        entry, fatal, _dropped = signal_distill._validate_card(card, self.meta, self.pages, SHA_A, 2026, ["diff"])
        self.assertIsNone(entry)
        self.assertTrue(any("evidence anchoring" in reason for reason in fatal))


class FailClosedBindingTest(unittest.TestCase):
    def test_no_binding_refuses_instead_of_templating(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing_store = Path(tmp) / "model_gateway.json"
            with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""}):
                with self.assertRaises(signal_distill.SignalDistillError) as ctx:
                    signal_distill._resolve_model(None, store_path=missing_store)
        self.assertIn("host-model", str(ctx.exception))

    def test_distill_requires_existing_corpus(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(signal_distill.SignalDistillError):
                signal_distill.distill_corpus(Path(tmp) / "missing", year=2026, keywords=["diff"], model=_StubModel([]))
            with self.assertRaises(signal_distill.SignalDistillError):
                signal_distill.distill_corpus(FIXTURE_CORPUS, year=2026, keywords=[], model=_StubModel([]))


class HostModelTurnFlowTest(unittest.TestCase):
    """No provider key: the port parks a turn, the host answers, the re-run replays it."""

    def _respond(self, ledger, card):
        pending = [item for item in ledger.list_turns() if item.get("status") == "pending"]
        self.assertTrue(pending, "expected a pending host-model turn")
        ledger.respond(str(pending[-1]["turn_id"]), json.dumps(card), host_label="test")

    def test_pending_then_replay_yields_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = ModelTurnLedger(Path(tmp) / "turns.json")
            port = HostModelPort(
                ledger,
                "host-default",
                module="signal-distill",
                purpose=signal_distill._PURPOSE,
                expects={"require_keys": ["source_arxiv_id", "source_sha256", "concepts", "input", "output", "mechanism"]},
            )
            output = Path(tmp) / "signal-ledger.json"
            with self.assertRaises(ModelTurnPending) as first:
                signal_distill.distill_corpus(
                    FIXTURE_CORPUS, year=2026, keywords=["diff", "retrieval"], output=output, model=port
                )
            self.assertTrue(str(first.exception.turn_id).startswith("MT-"))
            self.assertFalse(output.exists())

            self._respond(ledger, CARD_A)
            with self.assertRaises(ModelTurnPending):
                # first paper replays from the answered turn; the second parks a new one
                signal_distill.distill_corpus(
                    FIXTURE_CORPUS, year=2026, keywords=["diff", "retrieval"], output=output, model=port
                )
            self._respond(ledger, CARD_B)
            result = signal_distill.distill_corpus(
                FIXTURE_CORPUS, year=2026, keywords=["diff", "retrieval"], output=output, model=port
            )
            self.assertEqual(result["signal_count"], 2)
            self.assertEqual(result["paper_count"], 2)
            self.assertTrue(result["fixture_mode"])
            statuses = sorted(receipt["status"] for receipt in result["receipts"])
            self.assertEqual(statuses, ["extracted", "extracted"])


class FixtureChainTest(unittest.TestCase):
    def test_stub_model_chain_writes_valid_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "signal-ledger.json"
            stub = _StubModel([json.dumps(CARD_A), json.dumps(CARD_B)])
            result = signal_distill.distill_corpus(
                FIXTURE_CORPUS, year=2026, keywords=["diff", "retrieval"], output=output, model=stub
            )
            self.assertEqual(result["signal_count"], 2)
            self.assertTrue(output.is_file())
            stored = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(stored["schema_version"], signal_distill.LEDGER_SCHEMA)
            for signal in stored["signals"]:
                self.assertEqual(signal["source_type"], "paper")
                self.assertIn("#page=1", signal["evidence_ref"])
                self.assertTrue(signal["fixture"])
                self.assertTrue(signal["component"]["input"])
                self.assertTrue(signal["component"]["mechanism"])
            self.assertIn("fixture corpus", stored["boundary"])
            # prompts must carry the echoed identity guards
            self.assertIn("source_sha256", stub.prompts[0])
            self.assertIn("2601.99991v1", stub.prompts[0])

    def test_non_json_answer_is_flagged_not_fatal(self):
        with tempfile.TemporaryDirectory() as tmp:
            stub = _StubModel(["not json at all", json.dumps(CARD_B)])
            result = signal_distill.distill_corpus(
                FIXTURE_CORPUS, year=2026, keywords=["diff"], model=stub
            )
            self.assertEqual(result["signal_count"], 1)
            receipt = [item for item in result["receipts"] if item["source_id"] == "arxiv-2601.99991"][0]
            self.assertEqual(receipt["status"], "needs_review")
            self.assertIn("JSON", receipt["reason"])

    def test_meta_hash_mismatch_is_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / "corpus"
            corpus.mkdir()
            for name in ("arxiv-2601.99991.txt", "arxiv-2601.99991.meta.json"):
                source = FIXTURE_CORPUS / name
                target = corpus / name
                target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
            meta_path = corpus / "arxiv-2601.99991.meta.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["source_sha256"] = "1" * 64
            meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            stub = _StubModel([])
            result = signal_distill.distill_corpus(corpus, year=2026, keywords=["diff"], model=stub)
            self.assertEqual(result["signal_count"], 0)
            self.assertEqual(result["receipts"][0]["status"], "needs_review")
            self.assertEqual(stub.prompts, [], "a mismatched paper must not reach the model")


class LedgerValidationTest(unittest.TestCase):
    def test_load_ledger_rejects_unknown_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.json"
            path.write_text(json.dumps({"schema_version": "other-9.9", "signals": []}), encoding="utf-8")
            with self.assertRaises(signal_distill.SignalDistillError):
                signal_distill.load_ledger(path)

    def test_load_ledger_rejects_unknown_source_type(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.json"
            signal = dict(signal_distill.distill_corpus(
                FIXTURE_CORPUS, year=2026, keywords=["diff"], model=_StubModel([json.dumps(CARD_A)])
            )["signals"][0])
            signal["source_type"] = "blog"
            path.write_text(json.dumps({"schema_version": signal_distill.LEDGER_SCHEMA, "signals": [signal]}), encoding="utf-8")
            with self.assertRaises(signal_distill.SignalDistillError):
                signal_distill.load_ledger(path)


class SignalCliTest(unittest.TestCase):
    def test_signal_show_prints_summary_and_frontier_projection(self):
        from research_agent import cli

        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "signal-ledger.json"
            signal_distill.distill_corpus(
                FIXTURE_CORPUS, year=2026, keywords=["diff"], output=output, model=_StubModel([json.dumps(CARD_A)])
            )
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = cli.main(["signal", "show", "--ledger", str(output)])
            self.assertEqual(code, 0)
            summary = json.loads(buffer.getvalue())
            self.assertEqual(summary["signal_count"], 1)
            self.assertIn("behavioral diff analysis", summary["concepts"])

            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = cli.main(["signal", "show", "--ledger", str(output), "--emit-frontier-signals"])
            self.assertEqual(code, 0)
            projection = json.loads(buffer.getvalue())
            self.assertEqual(projection["year"], 2026)
            self.assertEqual(len(projection["signals"]), 1)


if __name__ == "__main__":
    unittest.main()
