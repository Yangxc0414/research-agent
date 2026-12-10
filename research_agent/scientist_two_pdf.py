# coding: utf-8
"""Local LaTeX-to-PDF compilation with explicit receipts; not a sandbox."""
import hashlib
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, Optional

from .storage import now_iso, write_json_atomic


class PdfRenderError(RuntimeError):
    pass


def compile_latex(tex_path: Path, output_dir: Path, *, compiler: str = "pdflatex",
                  timeout: int = 180, runner=None) -> Dict[str, Any]:
    tex_path, output_dir = Path(tex_path).resolve(), Path(output_dir).resolve()
    if not tex_path.is_file():
        raise PdfRenderError("LaTeX source is missing")
    output_dir.mkdir(parents=True, exist_ok=True)
    executable = shutil.which(compiler)
    if executable is None:
        return {"status": "compiler_unavailable", "ok": False, "compiler": compiler,
                "created_at": now_iso(), "boundary": "No PDF was produced."}
    argv = [executable, "-interaction=nonstopmode", "-halt-on-error", "-output-directory", str(output_dir), str(tex_path)]
    started = time.monotonic()
    try:
        completed = (runner or subprocess.run)(argv, cwd=str(tex_path.parent), capture_output=True,
                                               text=True, timeout=max(1, int(timeout)), check=False)
        ok = completed.returncode == 0
        stdout, stderr, returncode = completed.stdout, completed.stderr, completed.returncode
    except subprocess.TimeoutExpired as exc:
        ok = False
        stdout = exc.stdout or ""
        stderr = (exc.stderr or "") + "\nTIMEOUT"
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        returncode = -1
    (output_dir / "pdflatex.stdout.log").write_text(stdout, encoding="utf-8")
    (output_dir / "pdflatex.stderr.log").write_text(stderr, encoding="utf-8")
    pdf = output_dir / (tex_path.stem + ".pdf")
    receipt = {"status": "rendered" if ok and pdf.is_file() else "failed", "ok": ok and pdf.is_file(),
               "compiler": compiler, "argv": argv, "returncode": returncode,
               "elapsed_seconds": round(time.monotonic() - started, 3),
               "pdf": pdf.name if pdf.is_file() else None,
               "pdf_sha256": hashlib.sha256(pdf.read_bytes()).hexdigest() if pdf.is_file() else None,
               "stdout_sha256": hashlib.sha256(stdout.encode("utf-8")).hexdigest(),
               "stderr_sha256": hashlib.sha256(stderr.encode("utf-8")).hexdigest(),
               "created_at": now_iso()}
    write_json_atomic(output_dir / "pdf-receipt.json", receipt)
    if not receipt["ok"]:
        raise PdfRenderError("LaTeX compilation failed; see pdf-receipt.json")
    return receipt
