"""Export every method's metamodel-derived orchestration plan (with sourced order
rationale) into site/data/method-plans.json for the dynamic orchestration page.

Read-only projection of modules/method-registry/{registry,epistemics}.json; it
creates no Claim/EA/gate and never reorders the pipeline. Run:
    python scripts/export_method_plans.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research_agent.method_registry import execution_context, load_registry  # noqa: E402
from research_agent.process_orchestration import orchestration_plan_with_why  # noqa: E402
from research_agent.epistemics import load_epistemics  # noqa: E402
from research_agent.storage import write_json_atomic  # noqa: E402
from research_agent.workflow_orchestration import EvidenceState, compile_workflow, load_process_model  # noqa: E402
from research_agent.efficacy_compiler import METHOD_CONTRACTS  # noqa: E402


def main() -> int:
    registry = load_registry()
    epistemics = load_epistemics()
    process_model = load_process_model()
    evidence_states = {
        "question_only": EvidenceState(ports={"research_question": "示例研究问题"}),
        "literature_ready": EvidenceState(ports={
            "research_question": "示例研究问题",
            "source_corpus": {"sample": True},
            "evidence_map": {"sample": True},
        }),
        "empirical_ready": EvidenceState(ports={
            "research_question": "示例研究问题",
            "source_corpus": {"sample": True},
            "evidence_map": {"sample": True},
            "candidate_hypotheses": {"sample": True},
            "selected_hypothesis": {"sample": True},
            "protocol_draft": {"sample": True},
            "study_protocol": {"sample": True},
            "run_evidence": {"sample": True},
        }),
    }
    methods = []
    for method in registry.get("methods") or []:
        mid = str(method.get("id") or "")
        plan = orchestration_plan_with_why(mid, registry, epistemics)
        for contract in plan.get("contracts") or []:
            contract["execution_context"] = execution_context(
                mid, str(contract.get("stage") or ""), registry, epistemics
            )
        methods.append(
            {
                "id": mid,
                "name_zh": method.get("name_zh", ""),
                "name_en": method.get("name_en", ""),
                "fit_stages": method.get("fit_stages", []),
                "guidelines": method.get("guidelines", []),
                "iteration_rule": method.get("iteration_rule", {}),
                "selection_signals": method.get("selection_signals", []),
                "cannot_support": method.get("cannot_support", []),
                "validity_focus": method.get("validity_focus", {}),
                "efficacy_contract": METHOD_CONTRACTS.get(mid, {}),
                "plan": plan,
                "workflow_plans": {
                    name: compile_workflow(mid, state, process_model=process_model, registry=registry).to_dict()
                    for name, state in evidence_states.items()
                },
            }
        )
    payload = {
        "schema": "ese-method-plans-0.4",
        "stages": registry.get("stages", []),
        "elements": registry.get("elements", []),
        "methods": methods,
        "boundary": (
            "read-only projection for the dynamic orchestration demo; ordering is derived "
            "from port dependencies + sourced epistemic constraints, not personal habit; "
            "gates/ports are the invariant layer; workflow_plans are sample evidence-state projections, "
            "not real run receipts; no Claim/EA/gate is created"
        ),
    }
    target = ROOT / "site" / "data" / "method-plans.json"
    write_json_atomic(target, payload)
    print("wrote %s (%d methods)" % (target, len(methods)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())