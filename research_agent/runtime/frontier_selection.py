"""Recompile the research candidate chosen for a local job."""

import json
from typing import Any, Dict, Optional

from ..frontier_radar import FrontierError, compile_frontier_plan
from ..research_blueprint import validate_blueprint


SELECTION_ARTIFACT = "frontier-selection.json"


def prepare_frontier_selection(request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    selection = request.pop("frontier_candidate", None)
    if selection is None:
        return None
    ledger = selection["ledger"]
    try:
        size = len(json.dumps(ledger, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    except (ValueError, RecursionError, UnicodeError) as exc:
        raise FrontierError("候选台账包含无效 JSON 数据") from exc
    if size > 1024 * 1024:
        raise FrontierError("候选台账超过 1 MiB")
    plan = compile_frontier_plan(ledger)
    if plan["plan_sha256"] != selection["plan_sha256"]:
        raise FrontierError("评估版本已变化，请重新评估并选择候选")
    candidate = next((row for row in plan["candidates"] if row["candidate_id"] == selection["candidate_id"]), None)
    if candidate is None:
        raise FrontierError("这条候选未通过本次评估，请重新选择")
    if plan["fixture_mode"] and any(request.get(source) for source in ("real_corpus", "local_corpus", "openalex")):
        raise FrontierError("固定样本候选须选择示例语料")
    method = candidate["method_id"]
    if request.get("method") and request["method"] != method:
        raise FrontierError("本次运行的方法与选定候选不一致")
    blueprint_audit = None
    blueprint = selection.get("blueprint")
    if blueprint is not None:
        try:
            size = len(json.dumps(blueprint, ensure_ascii=False, allow_nan=False).encode("utf-8"))
        except (ValueError, RecursionError, UnicodeError) as exc:
            raise FrontierError("研究蓝图包含无效 JSON 数据") from exc
        if size > 1024 * 1024:
            raise FrontierError("研究蓝图超过 1 MiB")
        if not isinstance(blueprint, dict):
            raise FrontierError("研究蓝图必须是 JSON 对象")
        if blueprint.get("status") == "refused":
            raise FrontierError("已拒答的研究蓝图不能启动运行")
        blueprint_audit = validate_blueprint(blueprint)
        if not blueprint_audit.get("ok"):
            raise FrontierError("研究蓝图校验失败：" + "；".join(blueprint_audit.get("errors") or ["unknown error"]))
        if blueprint.get("candidate_id") != candidate["candidate_id"]:
            raise FrontierError("研究蓝图与选定候选不一致")
        if blueprint.get("method_id") != method:
            raise FrontierError("研究蓝图与候选方法不一致")
        if blueprint.get("frontier_plan_sha256") != plan["plan_sha256"]:
            raise FrontierError("研究蓝图与前沿评估版本不一致")
    request["method"] = method
    summary = {
        "candidate_id": candidate["candidate_id"],
        "plan_sha256": plan["plan_sha256"],
        "title": (candidate.get("technical_combination") or {}).get("proposal_id") or candidate["concept"],
        "method_id": method,
        "fixture_mode": plan["fixture_mode"],
        "artifact": SELECTION_ARTIFACT,
    }
    if blueprint is not None:
        summary["blueprint_sha256"] = blueprint["blueprint_sha256"]
        summary["blueprint_status"] = blueprint["status"]
    request["frontier_selection"] = summary
    artifact = {
        "schema": "frontier-selection-0.1",
        "selection": summary,
        "plan": plan,
        "scope": "candidate and method selected for this job; provenance pointers for review only",
    }
    if blueprint is not None:
        artifact["blueprint"] = blueprint
        artifact["blueprint_audit"] = blueprint_audit
    return artifact
