import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from research_agent.scientist_two_pdf import PdfRenderError, compile_latex


class ScientistTwoPdfTest(unittest.TestCase):
    def test_compile_latex_with_injected_runner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tex = root / "manuscript.tex"
            tex.write_text("\\documentclass{article}\\begin{document}Test\\end{document}\n", encoding="utf-8")
            def runner(argv, **kwargs):
                output = Path(argv[argv.index("-output-directory") + 1])
                (output / "manuscript.pdf").write_bytes(b"%PDF-test")
                return SimpleNamespace(returncode=0, stdout="ok", stderr="")
            receipt = compile_latex(tex, root / "pdf", runner=runner)
            self.assertTrue(receipt["ok"])
            self.assertEqual(receipt["pdf"], "manuscript.pdf")
            self.assertTrue((root / "pdf" / "manuscript.pdf").is_file())

    def test_missing_compiler_is_explicit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tex = root / "manuscript.tex"
            tex.write_text("test", encoding="utf-8")
            receipt = compile_latex(tex, root / "pdf", compiler="definitely-missing-compiler")
            self.assertEqual(receipt["status"], "compiler_unavailable")
            self.assertFalse(receipt["ok"])


if __name__ == "__main__":
    unittest.main()
