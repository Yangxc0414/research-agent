# coding: utf-8
"""Research judgment, main RQ draft and scientific contrast contracts."""
import ast
import hashlib
import json
from pathlib import Path

from .adapters.research_models import _complete_json
from .canonical import canonical_sha256
from .paths import REPO_ROOT

PROMPT_DIR = REPO_ROOT / "modules" / "research-flow" / "prompts"


def _text(value, name, limit=3000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("%s must be nonempty text" % name)
    return value.strip()


def _string_list(value, name, minimum=0):
    if not isinstance(value, list) or len(value) < minimum or any(not isinstance(row, str) or not row.strip() for row in value):
        raise ValueError("%s must be a string list" % name)
    return [row.strip() for row in value]


def build_research_judgment(model, problem, stage, relation, evidence_spans):
    prompt = (PROMPT_DIR / "m1-research-judgment.md").read_text(encoding="utf-8")
    reply = _complete_json(model, prompt, {
        "task": "m1_research_judgment", "problem": problem, "stage": stage,
        "relation": relation, "evidence_spans": evidence_spans,
    }, strict=True, max_attempts=1)
    valid_spans = set()
    for row in evidence_spans:
        span_id = row.get("span_id") if isinstance(row, dict) else None
        if not span_id and isinstance(row, dict) and str(row.get("ref", "")).startswith("P:"):
            span_id = row["ref"][2:]
        if span_id:
            valid_spans.add(span_id)
    evidence = reply.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        raise ValueError("research judgment evidence must be a nonempty list")
    for row in evidence:
        if not isinstance(row, dict) or row.get("span_id") not in valid_spans or row.get("role") not in ("supporting", "counter"):
            raise ValueError("research judgment has an invalid evidence span")
    explanations = reply.get("alternative_explanations")
    if not isinstance(explanations, list) or len(explanations) < 2:
        raise ValueError("research judgment needs at least two explanations")
    normalized = []
    for row in explanations:
        if not isinstance(row, dict):
            raise ValueError("explanation must be an object")
        normalized.append({"explanation": _text(row.get("explanation"), "explanation"),
                           "design_implication": _text(row.get("design_implication"), "design_implication")})
    result = {
        "phenomenon": _text(reply.get("phenomenon"), "phenomenon"),
        "context": _text(reply.get("context"), "context"),
        "evidence": evidence,
        "alternative_explanations": normalized,
        "decision_affected": _text(reply.get("decision_affected"), "decision_affected"),
        "minimum_distinguishing_observation": _text(reply.get("minimum_distinguishing_observation"), "minimum_distinguishing_observation"),
    }
    result["sha256"] = canonical_sha256(result)
    return result


def build_main_rq_draft(model, research_judgment, problem, solution):
    prompt = (PROMPT_DIR / "m2-main-rq-draft.md").read_text(encoding="utf-8")
    reply = _complete_json(model, prompt, {
        "task": "m2_main_rq_draft", "research_judgment": research_judgment,
        "problem": problem, "solution": solution,
    }, strict=True, max_attempts=1)
    result = {
        "main_rq_draft": _text(reply.get("main_rq_draft"), "main_rq_draft", 1500),
        "mechanism_hypothesis": _text(reply.get("mechanism_hypothesis"), "mechanism_hypothesis"),
        "strongest_simple_alternative": _text(reply.get("strongest_simple_alternative"), "strongest_simple_alternative"),
        "transfer_assumptions": _string_list(reply.get("transfer_assumptions"), "transfer_assumptions", 1),
        "failure_conditions": _string_list(reply.get("failure_conditions"), "failure_conditions", 1),
        "expected_contribution": _text(reply.get("expected_contribution"), "expected_contribution"),
        "disconfirming_result": _text(reply.get("disconfirming_result"), "disconfirming_result"),
    }
    result["sha256"] = canonical_sha256(result)
    return result


def build_scope_contract(model, research_judgment, main_rq_draft, problem, solution, domain=None):
    prompt = (PROMPT_DIR / "m2-scope-contract.md").read_text(encoding="utf-8")
    reply = _complete_json(model, prompt, {
        "task": "m2_scope_contract", "research_judgment": research_judgment,
        "main_rq_draft": main_rq_draft, "problem": problem, "solution": solution,
    }, strict=True, max_attempts=1)
    result = {
        "domain": _text(domain or reply.get("domain"), "scope.domain"),
        "subproblem": _text(reply.get("subproblem"), "scope.subproblem"),
        "included": _string_list(reply.get("included"), "scope.included", 1),
        "excluded": _string_list(reply.get("excluded"), "scope.excluded"),
        "domain_challenge": _text(reply.get("domain_challenge") or reply.get("agent_memory_challenge"), "scope.domain_challenge"),
        "expected_contribution": _text(reply.get("expected_contribution"), "scope.expected_contribution"),
        "non_goals": _string_list(reply.get("non_goals"), "scope.non_goals"),
    }
    result["sha256"] = canonical_sha256(result)
    return result


def _override_binding_design(design):
    if not isinstance(design, dict):
        return design
    result = {key: design.get(key) for key in ("methods", "datasets", "metrics", "conditions",
            "rationale", "decision_criteria", "answerability")}
    if design.get("splits") and design["splits"] != ["default"]:
        result["splits"] = design["splits"]
    return result


def review_question_override(model, original_question, revised_question, design, harness):
    prompt = (PROMPT_DIR / "m4-question-override-review.md").read_text(encoding="utf-8")
    reply = _complete_json(model, prompt, {"task": "m4_question_override_review",
                          "original_question": original_question, "revised_question": revised_question,
                          "design": design, "harness": harness}, strict=True, max_attempts=1)
    level = reply.get("revision_level")
    if level not in ("wording", "operationalization", "research_target"):
        raise ValueError("invalid question override revision level")
    issues = reply.get("issues")
    if not isinstance(issues, list) or any(not isinstance(item, str) for item in issues):
        raise ValueError("question override issues must be a string list")
    return {"revision_level": level, "ok": reply.get("ok") is True,
            "issues": issues, "summary": _text(reply.get("summary"), "override summary"),
            "binding_sha256": canonical_sha256({"original_question": original_question,
                "revised_question": revised_question, "design": _override_binding_design(design),
                "harness_sha256": canonical_sha256(harness)})}




def build_code_evidence_plan(workspace, harness, *, model=None, research_target=None):
    from .research_flow_reading import json_bytes, model_input_budget
    from .research_flow_execution import _check_python_entries

    workspace = Path(workspace)
    command = harness.get("experiment_command") if isinstance(harness, dict) else []
    entries = [str(item) for item in command if str(item).endswith(".py")] if isinstance(command, list) else []
    if not entries and (workspace / "experiment.py").is_file():
        entries = ["experiment.py"]
    if not entries:
        return {"entry_files": [], "imported_files": [], "excerpts": [], "reviewed_files": [],
                "unreviewed_files": [], "truncated": False, "implementation_code": "",
                "implementation_file_sha256": "", "excerpt_sha256": ""}
    checked = _check_python_entries(["python"] + entries, workspace)
    entry_set = set(entries)
    imported = [path for path in checked if path not in entry_set]
    candidates = []
    for relative in checked:
        path = workspace / relative
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        try:
            tree = ast.parse(text, filename=relative)
        except SyntaxError:
            continue
        functions = [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
        for node in sorted(functions, key=lambda item: (item.lineno, item.name)):
            start = max(1, node.lineno)
            end = min(len(lines), getattr(node, "end_lineno", node.lineno))
            excerpt = "\n".join(lines[start - 1:end])
            candidates.append({"path": relative, "start_line": start, "end_line": end,
                               "text": excerpt, "reason": "function:" + node.name})
        if lines:
            candidates.append({"path": relative, "start_line": 1, "end_line": len(lines),
                               "text": text, "reason": "module"})
    budget = model_input_budget(model)
    # The contrast request carries code in the evidence plan and in implementation_code.
    limit = budget // 4 if budget is not None else 84000
    total_candidates = len(candidates)
    if model is not None and json_bytes(candidates) > limit:
        catalog = [{"index": i, "path": row["path"], "reason": row["reason"],
                    "lines": [row["start_line"], row["end_line"]], "bytes": json_bytes(row)}
                   for i, row in enumerate(candidates)]
        decision = _complete_json(model, (PROMPT_DIR / "m3-select-code.md").read_text(encoding="utf-8"),
                                  {"task": "m3_select_code", "target": research_target,
                                   "entries": entries, "catalog": catalog, "budget_bytes": limit},
                                  strict=True, max_attempts=1)
        order = decision.get("indices") if isinstance(decision, dict) else None
        if not isinstance(order, list) or not order or any(type(i) is not int or not 0 <= i < len(candidates) for i in order):
            raise ValueError("invalid M3 code evidence selection")
        candidates = [candidates[i] for i in dict.fromkeys(order)]
    excerpts, used_bytes, reviewed = [], 0, set()
    for row in candidates:
        size = json_bytes(row)
        if used_bytes + size > limit:
            continue
        excerpts.append({"path": row["path"], "start_line": row["start_line"], "end_line": row["end_line"],
                         "reason": row["reason"], "text": row["text"],
                         "sha256": hashlib.sha256(row["text"].encode("utf-8")).hexdigest()})
        used_bytes += size
        reviewed.add(row["path"])
    implementation_code = "\n\n".join("### %s:%d-%d (%s)\n%s" %
        (row["path"], row["start_line"], row["end_line"], row["reason"], row["text"]) for row in excerpts)
    primary = entries[0]
    primary_path = workspace / primary
    primary_hash = hashlib.sha256(primary_path.read_bytes()).hexdigest() if primary_path.is_file() else ""
    return {"entry_files": entries, "imported_files": imported, "excerpts": excerpts,
            "reviewed_files": sorted(reviewed), "unreviewed_files": sorted(set(checked) - reviewed),
            "truncated": len(reviewed) < len(checked) or len(excerpts) < total_candidates,
            "implementation_code": implementation_code, "implementation_file_sha256": primary_hash,
            "excerpt_sha256": hashlib.sha256(implementation_code.encode("utf-8")).hexdigest()}


def build_contrast_contract(model, research_judgment, main_rq_draft, problem, solution, harness, workspace):
    prompt = (PROMPT_DIR / "m3-contrast-contract.md").read_text(encoding="utf-8")
    workspace = Path(workspace)
    files = []
    implementation_code = ""
    for path in sorted(workspace.rglob("*")):
        if path.is_file() and len(files) < 80:
            files.append({"path": path.relative_to(workspace).as_posix(), "bytes": path.stat().st_size})
    code_evidence_plan = build_code_evidence_plan(workspace, harness, model=model, research_target=main_rq_draft)
    implementation_code = code_evidence_plan["implementation_code"]
    implementation_file_sha256 = code_evidence_plan["implementation_file_sha256"]
    reply = _complete_json(model, prompt, {
        "task": "m3_contrast_contract", "research_judgment": research_judgment,
        "main_rq_draft": main_rq_draft, "problem": problem, "solution": solution,
        "harness": harness, "workspace_files": files, "implementation_code": implementation_code,
        "code_evidence_plan": code_evidence_plan,
    }, strict=True, max_attempts=1)
    refs = reply.get("file_refs")
    if not isinstance(refs, list):
        raise ValueError("file_refs must be a list")
    for row in refs:
        if not isinstance(row, dict) or not isinstance(row.get("path"), str) or not (workspace / row["path"]).is_file():
            raise ValueError("contrast contract references a missing workspace file")
        _text(row.get("reason"), "file_ref.reason")
    decision_inputs = set(_string_list(reply.get("decision_time_inputs"), "decision_time_inputs"))
    evaluation_inputs = set(_string_list(reply.get("evaluation_only_inputs"), "evaluation_only_inputs"))
    if decision_inputs & evaluation_inputs:
        raise ValueError("evaluation-only inputs cannot be available at method decision time")
    result = {
        "actual_differences": _string_list(reply.get("actual_differences"), "actual_differences", 1),
        "held_constant": _string_list(reply.get("held_constant"), "held_constant", 1),
        "decision_time_inputs": sorted(decision_inputs),
        "evaluation_only_inputs": sorted(evaluation_inputs),
        "supported_claims": _string_list(reply.get("supported_claims"), "supported_claims", 1),
        "unsupported_claims": _string_list(reply.get("unsupported_claims"), "unsupported_claims"),
        "mock_limitations": _string_list(reply.get("mock_limitations"), "mock_limitations"),
        "file_refs": refs,
    }
    if implementation_code:
        result["implementation_evidence"] = {
            "path": code_evidence_plan["entry_files"][0] if code_evidence_plan["entry_files"] else "experiment.py",
            "file_sha256": implementation_file_sha256,
            "excerpt_sha256": code_evidence_plan["excerpt_sha256"],
            "excerpt_truncated": code_evidence_plan["truncated"],
            "excerpt": implementation_code,
            "excerpts": code_evidence_plan["excerpts"],
            "coverage": {"entry_files": code_evidence_plan["entry_files"],
                         "imported_files": code_evidence_plan["imported_files"],
                         "reviewed_files": code_evidence_plan["reviewed_files"],
                         "unreviewed_files": code_evidence_plan["unreviewed_files"]}}
    result["sha256"] = canonical_sha256(result)
    return result


def audit_result_interpretation(model, paper, experiment_plan):
    prompt = (PROMPT_DIR / "m6-interpretation-audit.md").read_text(encoding="utf-8")
    rq_ids = [row["id"] for row in experiment_plan.get("questions", [])]
    reply = _complete_json(model, prompt, {"task": "m6_interpretation_audit",
        "rq_details": paper.get("rq_details", {}),
        "answerability_tables": paper.get("answerability_tables", []),
        "answerability_bindings": paper.get("answerability_bindings", []),
        "result_notes": paper.get("result_notes", {}),
        "claim_scope": experiment_plan.get("claim_scope", {}),
        "rq_designs": experiment_plan.get("rq_designs", [])}, strict=True, max_attempts=1)
    rows = reply.get("rqs") if isinstance(reply, dict) else None
    if not isinstance(rows, list):
        raise ValueError("interpretation audit requires rqs")
    by_id = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("rq_id") not in rq_ids or row["rq_id"] in by_id:
            raise ValueError("interpretation audit returned an unknown or duplicate RQ")
        status = row.get("status")
        if status not in ("supported", "contradicted", "inconclusive"):
            raise ValueError("invalid interpretation status")
        by_id[row["rq_id"]] = {"rq_id": row["rq_id"], "status": status,
            "claim_revision_needed": row.get("claim_revision_needed") is True,
            "reason": _text(row.get("reason"), "interpretation reason"),
            "safe_statement": _text(row.get("safe_statement"), "interpretation safe_statement")}
    if set(by_id) != set(rq_ids):
        raise ValueError("interpretation audit must cover every RQ")
    return {"status": "complete", "rqs": [by_id[rid] for rid in rq_ids],
            "summary": _text(reply.get("summary"), "interpretation summary")}
