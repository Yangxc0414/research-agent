"""Prepare a real-corpus, offline project for the local workbench."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from research_agent.adapters.real_corpus_retriever import RealCorpusRetriever
from research_agent.manuscript_writer import generate_manuscript
from research_agent.paths import DEFAULT_REAL_CORPUS_PATH
from research_agent.pipeline import PipelineRequest, PipelineRunner, write_pipeline_artifacts
from research_agent.project import init_project, update_run_index
from research_agent.storage import now_iso, write_json_atomic
from research_agent.writing_pack import build_writing_pack, render_writing_pack

GOAL = "基于 4 篇 CC-BY 全文，分析自改进智能体的证据、评测与失败归因缺口，提出可证伪假设与实验设计。"


def prepare_demo(project_dir=None, run_id="RUN-LOCAL-REAL", force=False):
    project = Path(project_dir or ROOT / "runtime_data" / "local-workbench-project").resolve()
    init_project(project, "本地验收项目")
    run_path = project / "runs" / run_id
    required = (
        "demo.json", "literature-ledger.json", "idea.json", "idea-review.json",
        "experiment.json", "paper.md", "manuscript-draft.md", "writing-pack.json", "writing-pack.md",
    )
    if all((run_path / name).is_file() for name in required) and not force:
        return {
            "project": str(project),
            "run_id": run_id,
            "status": "already_prepared",
            "fixture_mode": False,
        }
    runner = PipelineRunner(
        retriever=RealCorpusRetriever(DEFAULT_REAL_CORPUS_PATH),
        source_scope=["real"],
        run_output_dir=run_path,
    )
    result = runner.run(PipelineRequest(
        topic=GOAL,
        language="zh",
        venue_type="zh_core_journal",
        max_sources=4,
        flow_mode="review",
        run_id=run_id,
    ))
    write_pipeline_artifacts(result, run_path)
    update_run_index(project, {
        "run_id": result.run_id,
        "topic": result.topic,
        "status": result.status,
        "stopped_at": result.stopped_at,
        "fixture_mode": result.fixture_mode,
        "created_at": now_iso(),
    })
    pack = build_writing_pack(project, result.run_id, max_sources=4, max_spans_per_source=3)
    write_json_atomic(run_path / "writing-pack.json", pack)
    (run_path / "writing-pack.md").write_text(render_writing_pack(pack), encoding="utf-8")
    draft = generate_manuscript(
        project, result.run_id, run_path / "manuscript-draft.md", offline_draft=True
    )
    summary = {
        "schema_version": "local-workbench-demo-0.1",
        "project": str(project),
        "run_id": result.run_id,
        "status": result.status,
        "stopped_at": result.stopped_at,
        "fixture_mode": result.fixture_mode,
        "source_scope": ["real"],
        "artifacts": [
            "demo.json", "literature-ledger.json", "idea.json", "idea-review.json",
            "experiment.json", "paper.md", "manuscript-draft.md", "writing-pack.json", "writing-pack.md",
        ],
        "boundary": "real frozen CC-BY literature; deterministic offline draft; no Claim or Closure signature",
        "manuscript_audit": draft.get("audit", {}).get("status"),
        "paper_template": pack["writing_contract"]["paper_template"]["profile"],
    }
    write_json_atomic(project / "local-demo.json", summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description="prepare the local workbench demo project")
    parser.add_argument("--project", default="")
    parser.add_argument("--run-id", default="RUN-LOCAL-REAL")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    print(json.dumps(prepare_demo(args.project, args.run_id, args.force), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
