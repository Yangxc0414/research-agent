"""Run the efficacy compiler on two contrasting briefs (read-only prototype).

    python scripts/efficacy_demo.py

It writes plans to runtime_data/efficacy-demo/ and prints the key decision
fields. Nothing is executed, signed, or promoted to a Claim.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from research_agent.efficacy_compiler import compile_plan, validate_plan  # noqa: E402

CASES = (
    ("repository-causal-refused", {
        "question": "仓库中的缺陷修复是否导致测试共变？",
        "claim_strength": "causal", "domain": "software_engineering",
        "method_id": "repository-mining",
    }, {
        "forms": {"repo_observation": 20},
        "independent_units": {"repo_observation": 3},
        "independent_units": {"repo_observation": 3},
        "provenance": ["fixed-snapshot", "no-causal-claim"],
    }, 10, []),
    ("controlled-provenance-missing", {
        "question": "方法 A 是否在 held-out 上显著优于基线？",
        "claim_strength": "performance", "domain": "software_engineering",
        "method_id": "controlled-experiment",
    }, {"forms": {"ea_rerun": 1}, "independent_units": {"ea_rerun": 1}}, 20, ["controlled_run"]),
    ("controlled-provenance-ready", {
        "question": "方法 A 是否在 held-out 上显著优于基线？",
        "claim_strength": "performance", "domain": "software_engineering",
        "method_id": "controlled-experiment",
    }, {
        "forms": {"ea_rerun": 1},
        "independent_units": {"ea_rerun": 1},
        "provenance": ["hypothesis-before-data"],
    }, 20, ["controlled_run"]),
    ("survey-causal-refused", {
        "question": "使用某实践是否导致更高交付质量？",
        "claim_strength": "causal", "domain": "software_engineering",
        "method_id": "survey",
    }, {
        "forms": {"response_dataset": 500},
        "independent_units": {"response_dataset": 500},
        "provenance": ["sampling-frame", "response-rate"],
    }, 10, []),
)


def main():
    output = ROOT / "runtime_data" / "efficacy-demo"
    output.mkdir(parents=True, exist_ok=True)
    for name, brief, evidence, budget, allowed in CASES:
        plan = compile_plan(brief, evidence, budget, allowed)
        validation = validate_plan(plan)
        payload = {"plan": plan, "validation": validation}
        (output / (name + ".json")).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(name, "->", plan["status"], "| validation:", validation,
              "| flip:", (plan.get("falsification") or {}).get("affordable_within_budget"))
        if plan["status"] == "refused":
            refusal = plan["refusal"]
            print("  reason:", refusal["reason"],
                  "missing:", refusal.get("missing_evidence_forms", []),
                  "provenance:", refusal.get("missing_provenance", []),
                  "suggested:", [item["step"] for item in refusal.get("suggested_steps", [])])
    print("wrote", output.relative_to(ROOT))


if __name__ == "__main__":
    main()
