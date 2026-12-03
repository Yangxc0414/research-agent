"""Export one real run's method/execution conformance report for the method page.

Read-only. Prefers recent ESE runs with method+events; never fabricates a green
report. Missing local artifacts keeps a committed copy if present.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research_agent.process_orchestration import orchestration_conformance  # noqa: E402
from research_agent.storage import write_json_atomic  # noqa: E402

CANDIDATES = [
    "runtime_data/ese-explore-20261118/pipeline",
    "runtime_data/ese-frontier-20261118",
    "runtime_data/e2e-closed-loop/runs/RUN-E2E-02",
]


def main() -> int:
    target = ROOT / "site" / "data" / "orchestration-review.json"
    for relative in CANDIDATES:
        run_dir = ROOT / relative
        if not (run_dir / "events.ndjson").is_file():
            continue
        report = orchestration_conformance(run_dir)
        if report.get("status") == "method_unbound":
            continue
        payload = {
            "schema": "ese-orchestration-review-page-0.1",
            "source": relative,
            "report": report,
            "boundary": (
                "real local run, read-only conformance report; it is not a gate and does "
                "not auto-reorder; a nonconformant report is retained honestly, not replaced by a fixture"
            ),
        }
        write_json_atomic(target, payload)
        print("wrote %s from %s (%s)" % (target, relative, report.get("status")))
        return 0
    if target.is_file():
        print("no candidate run; kept committed copy " + str(target))
        return 0
    write_json_atomic(target, {
        "schema": "ese-orchestration-review-page-0.1",
        "source": "",
        "report": None,
        "boundary": "no local method-bound run found; no report is fabricated",
    })
    print("no candidate run; wrote empty report marker")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())