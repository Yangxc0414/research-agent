import json
import shutil
import tempfile
import unittest
from pathlib import Path

from research_agent.article_export import (
    build_artifact_index_appendix,
    build_provenance_appendix,
    export_article,
    export_for_job,
    parse_markdown_blocks,
)
from research_agent.modules.paper import (
    ARTICLE_TARGET_PAGES,
    article_page_estimate,
    count_article_words,
)


class MarkdownBlocksTest(unittest.TestCase):
    def test_parses_headings_paragraphs_bullets_and_tables(self):
        markdown = "\n".join([
            "# Title",
            "",
            "## Abstract",
            "",
            "A paragraph with **bold** text.",
            "",
            "## Related Work",
            "",
            "| Work | Difference |",
            "| --- | --- |",
            "| A | differs |",
            "",
            "- first point",
            "- second point",
            "",
            "> a quoted note",
        ])
        kinds = [block["kind"] for block in parse_markdown_blocks(markdown)]
        self.assertEqual(kinds[0], "title")
        self.assertIn("h1", kinds)
        self.assertIn("para", kinds)
        self.assertIn("table", kinds)
        self.assertIn("bullets", kinds)
        self.assertIn("quote", kinds)
        paragraph = next(block for block in parse_markdown_blocks(markdown) if block["kind"] == "para")
        self.assertEqual(paragraph["text"], "A paragraph with bold text.")

    def test_repeated_citation_markers_are_collapsed(self):
        blocks = parse_markdown_blocks("A sentence cites the same source [1][1][1] three times.")
        self.assertEqual(blocks[0]["text"], "A sentence cites the same source [1] three times.")


class PageCalibrationTest(unittest.TestCase):
    class _Section:
        def __init__(self, text):
            self.text = text

    def test_english_words_and_pages(self):
        draft = [self._Section("word " * 880)]
        self.assertEqual(count_article_words(draft, "en"), 880)
        self.assertEqual(article_page_estimate(880, "en"), 2.0)

    def test_chinese_counts_characters(self):
        draft = [self._Section("科研证据" * 300)]
        self.assertEqual(count_article_words(draft, "zh"), 1200)
        self.assertEqual(article_page_estimate(1200, "zh"), 1.0)

    def test_target_is_six_pages(self):
        self.assertEqual(ARTICLE_TARGET_PAGES, 6)


class ExportTest(unittest.TestCase):
    def test_exports_docx_and_reports_word_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            draft = Path(tmp) / "manuscript.md"
            draft.write_text(
                "\n".join([
                    "# Test article",
                    "",
                    "## Abstract",
                    "",
                    "One paragraph of abstract text with enough words to count.",
                    "",
                    "## Introduction",
                    "",
                    "- a bullet",
                    "",
                    "| A | B |",
                    "| --- | --- |",
                    "| 1 | 2 |",
                ]),
                encoding="utf-8",
            )
            result = export_article(draft, Path(tmp) / "out", formats=("docx",), target_pages=6)
            self.assertTrue(Path(result["docx"]).is_file())
            self.assertGreater(result["word_count"], 5)
            self.assertIsNone(result["pages"])
            self.assertTrue(Path(result["docx"]).stat().st_size > 1000)

    @unittest.skipUnless(shutil.which("soffice") or shutil.which("libreoffice"), "LibreOffice not installed")
    def test_pdf_page_count_matches_export_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            draft = Path(tmp) / "manuscript.md"
            body = " ".join(["evidence"] * 400)
            draft.write_text("# T\n\n## Abstract\n\n%s\n" % body, encoding="utf-8")
            result = export_article(draft, Path(tmp) / "out", formats=("docx", "pdf"), target_pages=6)
            self.assertTrue(Path(result["pdf"]).is_file())
            self.assertIsNotNone(result["pages"])
            self.assertGreaterEqual(result["pages"], 1)
            self.assertTrue(any("target is 6" in item for item in result["warnings"]))


def _write_run_dir(root: Path, words_per_section: int = 20, sections: int = 6) -> Path:
    sentence = "Web application firewalls replay rules against recorded traffic and compare verdicts with analyst labels."
    para = " ".join([sentence] * words_per_section)
    markdown = "# Replay study\n\n## Abstract\n\n%s\n\n" % para
    markdown += "\n\n".join("## Section %d\n\n%s" % (index, para) for index in range(sections))
    (root / "manuscript.md").write_text(markdown, encoding="utf-8")
    (root / "literature.json").write_text(
        json.dumps(
            {
                "run_id": "RUN-FIXTURE",
                "fixture_mode": False,
                "coverage": {
                    "sources_found": 6,
                    "sources_read": 6,
                    "spans_extracted": 3078,
                    "saturation": "saturated",
                },
                "hits": [
                    {"source_id": "LOCAL-%02d" % index, "title": "WAF replay study %d" % index, "year": 2025}
                    for index in range(6)
                ],
            }
        ),
        encoding="utf-8",
    )
    (root / "q0.json").write_text(
        json.dumps({"gate": "Q0", "status": "pass", "reason": "6 full-text sources"}), encoding="utf-8"
    )
    return root


class ProvenanceAppendixTest(unittest.TestCase):
    def test_appendix_only_restates_recorded_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _write_run_dir(Path(tmp))
            appendix = build_provenance_appendix(root, 6)
        self.assertIn("| run | RUN-FIXTURE |", appendix)
        self.assertIn("| sources retrieved | 6 |", appendix)
        self.assertIn("| spans extracted | 3078 |", appendix)
        self.assertIn("| Q0 gate | pass |", appendix)
        self.assertIn("LOCAL-00", appendix)
        self.assertIn("--pages 6", appendix)
        self.assertNotIn("...", appendix)

    def test_missing_artifacts_do_not_invent_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            appendix = build_provenance_appendix(Path(tmp), 6)
            index = build_artifact_index_appendix(Path(tmp), 6)
        self.assertIn("No source rows were recorded", appendix)
        self.assertIn("No run artifacts were found", index)


class JobExportTest(unittest.TestCase):
    def test_missing_manuscript_is_skipped_not_faked(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = export_for_job(Path(tmp), target_pages=6)
        self.assertEqual(result["status"], "skipped")
        self.assertIsNone(result["pages"])

    @unittest.skipUnless(shutil.which("soffice") or shutil.which("libreoffice"), "LibreOffice not installed")
    def test_short_manuscript_converges_to_the_page_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _write_run_dir(Path(tmp))
            result = export_for_job(root, target_pages=6)
            manifest = json.loads((root / "article-export.json").read_text(encoding="utf-8"))
            docx_ok = (root / "article.docx").is_file()
            pdf_ok = (root / "article.pdf").is_file()
        self.assertEqual(result["status"], "on_target")
        self.assertEqual(result["pages"], 6)
        self.assertGreaterEqual(result["appendix_passes"] + result["layout_passes"], 1)
        self.assertEqual(manifest["status"], "on_target")
        self.assertTrue(docx_ok)
        self.assertTrue(pdf_ok)

    @unittest.skipUnless(shutil.which("soffice") or shutil.which("libreoffice"), "LibreOffice not installed")
    def test_long_manuscript_converges_without_truncating_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _write_run_dir(Path(tmp), sections=12)
            source_words = len((root / "manuscript.md").read_text(encoding="utf-8").split())
            result = export_for_job(root, target_pages=6)
            draft_words = len((root / "article.md").read_text(encoding="utf-8").split())
        self.assertEqual(result["status"], "on_target")
        # tightening typography changes the page count, never the words
        self.assertGreaterEqual(draft_words, source_words)
        self.assertEqual(result["appendix_passes"], 0)

    @unittest.skipUnless(shutil.which("soffice") or shutil.which("libreoffice"), "LibreOffice not installed")
    def test_convergence_matrix_lands_on_target_for_varied_lengths(self):
        # Covers every convergence path: direct fit, appendix-only, appendix plus a
        # typographic nudge, appendix overshoot pulled back down, and tightening an
        # over-long draft. The matrix is the guard against the v0.9.7 bug where an
        # appendix overshoot was reported as 7 pages instead of being corrected.
        for sections in (5, 6, 7, 9, 12):
            with self.subTest(sections=sections):
                with tempfile.TemporaryDirectory() as tmp:
                    root = _write_run_dir(Path(tmp), sections=sections)
                    result = export_for_job(root, target_pages=6)
                self.assertEqual(result["status"], "on_target", msg=str(result.get("warnings")))
                self.assertEqual(result["pages"], 6)
                self.assertEqual(result["target_pages"], 6)
                self.assertEqual(result["warnings"], [])


if __name__ == "__main__":
    unittest.main()
