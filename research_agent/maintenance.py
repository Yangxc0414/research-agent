"""Closed-loop maintenance: plan a change, then only auto-reclose safe cases.

The important boundary is what this module refuses to do: it never runs S5,
rewrites a slot, signs a claim, or publishes an export. It turns a change into
a plan; reclosure is allowed only when every affected node is a recheck.
"""

import hashlib
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from .closure import ClosureAgent, ClosureError
from .lineage import LineageAgent, LineageError
from .storage import JsonStoreError, read_json, write_json_atomic

PLAN_SCHEMA = "maintenance-plan-0.2"
RECLOSURE_SCHEMA = "reclosure-report-0.1"


class MaintenanceError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read_object(path: Path, label: str) -> Dict[str, Any]:
    try:
        value = read_json(Path(path))
    except JsonStoreError as exc:
        raise MaintenanceError(str(exc))
    if value is None:
        raise MaintenanceError("%s not found: %s" % (label, path))
    if not isinstance(value, dict):
        raise MaintenanceError("%s must contain a JSON object" % label)
    return value


def _maintenance_tasks(plan_id: str, impact: Dict[str, Any]) -> List[Dict[str, Any]]:
    stale = impact.get("stale") or []
    by_node = {str(item.get("node_id") or ""): item for item in stale}
    ordered_ids = sorted(by_node)
    task_ids = {node_id: "%s-T%02d" % (plan_id, index) for index, node_id in enumerate(ordered_ids, 1)}
    dispositions = {str(item.get("node_id") or ""): item for item in impact.get("dispositions") or []}
    dependencies: Dict[str, List[str]] = {}
    for node_id, item in by_node.items():
        upstream = [str(dep) for dep in item.get("dependencies") or []]
        if not upstream:
            reason = str(item.get("reason") or "")
            upstream = reason[len("upstream:"):].split(",") if reason.startswith("upstream:") else []
        dependencies[node_id] = sorted({task_ids[dep] for dep in upstream if dep in task_ids})

    action_order = {"rerun": 0, "rewrite": 1, "recheck": 2}
    remaining = set(ordered_ids)
    emitted: set = set()
    ordered: List[str] = []
    while remaining:
        ready = sorted(
            (node_id for node_id in remaining if set(dependencies[node_id]) <= emitted),
            key=lambda node_id: (
                action_order.get(str((dispositions.get(node_id) or {}).get("action") or ""), 3),
                node_id,
            ),
        )
        if not ready:
            raise MaintenanceError("maintenance task dependencies contain a cycle")
        for node_id in ready:
            ordered.append(node_id)
            emitted.add(task_ids[node_id])
            remaining.remove(node_id)

    tasks: List[Dict[str, Any]] = []
    for node_id in ordered:
        item = by_node[node_id]
        disposition = dispositions.get(node_id) or {}
        kind = str(item.get("kind") or "unknown")
        action = str(disposition.get("action") or "recheck")
        tasks.append({
            "task_id": task_ids[node_id],
            "action": action,
            "target_node_id": node_id,
            "target_kind": kind,
            "target_label": str(item.get("label") or ""),
            "target_path": str(item.get("path") or ""),
            "input_sha256": str(item.get("sha256") or ""),
            "status": "pending",
            "depends_on": dependencies[node_id],
            "human_review_required": kind in ("claim", "closure", "signature", "paper_slot", "paper"),
            "detail": str(disposition.get("detail") or ""),
        })
    return tasks


def _claim_sha256(impact: Dict[str, Any], baseline_manifest: Path) -> str:
    for item in impact.get("stale") or []:
        if item.get("kind") == "claim" and item.get("sha256"):
            return str(item["sha256"])
    baseline = _read_object(Path(baseline_manifest), "lineage manifest")
    for node in baseline.get("nodes") or []:
        if node.get("kind") == "claim":
            return str(node.get("sha256") or "")
    return ""


class MaintenanceAgent:
    def plan(
        self,
        baseline_manifest: Path,
        bundle: Path,
        actor: str,
        reason: str,
        output_dir: Path,
    ) -> Dict[str, Any]:
        actor = " ".join(str(actor or "").split())
        reason = " ".join(str(reason or "").split())
        if not actor or not reason:
            raise MaintenanceError("actor and reason are required for a maintenance plan")
        try:
            impact = LineageAgent().verify(Path(baseline_manifest), Path(bundle))
        except LineageError as exc:
            raise MaintenanceError("cannot compute impact: %s" % exc)
        actions = impact.get("action_counts") or {}
        rerun_or_rewrite = bool(actions.get("rerun") or actions.get("rewrite"))
        stale = impact.get("status") == "stale"
        if not stale:
            status = "clean"
            auto_reclose_allowed = False
        elif rerun_or_rewrite:
            status = "blocked_pending_work"
            auto_reclose_allowed = False
        elif actions.get("recheck"):
            status = "ready_for_reclosure"
            auto_reclose_allowed = True
        else:
            status = "blocked_pending_work"
            auto_reclose_allowed = False
        plan_id = "MNT-" + uuid.uuid4().hex[:10]
        tasks = _maintenance_tasks(plan_id, impact)
        task_counts: Dict[str, int] = {}
        for task in tasks:
            task_counts[task["action"]] = task_counts.get(task["action"], 0) + 1
        plan = {
            "schema_version": PLAN_SCHEMA,
            "plan_id": plan_id,
            "created_at": _now(),
            "actor": actor,
            "reason": reason,
            "baseline_manifest": str(Path(baseline_manifest).resolve()),
            "bundle_root": str(Path(bundle).resolve()),
            "status": status,
            "auto_reclose_allowed": auto_reclose_allowed,
            "requires_human_signature": stale,
            "export_allowed": bool(impact.get("export_allowed")) and not stale,
            "changes": impact.get("changed") or [],
            "stale": impact.get("stale") or [],
            "stale_ids": [str(item.get("node_id")) for item in impact.get("stale") or []],
            "dispositions": impact.get("dispositions") or [],
            "action_counts": actions,
            "tasks": tasks,
            "task_counts": task_counts,
            "claim_sha256": _claim_sha256(impact, Path(baseline_manifest)),
            "next_steps": impact.get("next_steps") or [],
        }
        output_dir = Path(output_dir)
        path = output_dir / "maintenance-plan.json"
        write_json_atomic(path, plan)
        return {"plan": plan, "path": str(path)}

    def reclose(
        self,
        plan_path: Path,
        bundle: Path,
        demo: Path,
        claim: Path,
        output_dir: Path,
    ) -> Dict[str, Any]:
        plan = _read_object(Path(plan_path), "maintenance plan")
        if plan.get("schema_version") != PLAN_SCHEMA:
            raise MaintenanceError("unsupported maintenance plan")
        if not str(plan.get("actor") or "").strip() or not str(plan.get("reason") or "").strip():
            raise MaintenanceError("maintenance plan has no actor/reason")
        bundle_root = Path(bundle).resolve()
        if str(bundle_root) != str(plan.get("bundle_root")):
            raise MaintenanceError("bundle does not match the maintenance plan")
        demo_path = Path(demo).resolve()
        claim_path = Path(claim).resolve()
        for label, path in (("demo", demo_path), ("claim", claim_path)):
            try:
                path.relative_to(bundle_root)
            except ValueError:
                raise MaintenanceError("%s must live inside the maintenance bundle" % label)
        try:
            current = LineageAgent().verify(Path(str(plan["baseline_manifest"])), Path(bundle))
        except (LineageError, KeyError) as exc:
            raise MaintenanceError("cannot verify current bundle: %s" % exc)
        expected_claim_sha256 = str(plan.get("claim_sha256") or "")
        if expected_claim_sha256:
            if not claim_path.is_file():
                raise MaintenanceError("claim file not found")
            if hashlib.sha256(claim_path.read_bytes()).hexdigest() != expected_claim_sha256:
                raise MaintenanceError("claim does not match the maintenance plan hash")
        current_actions = current.get("action_counts") or {}
        current_stale_ids = [str(item.get("node_id")) for item in current.get("stale") or []]
        if current_stale_ids != sorted(plan.get("stale_ids") or []):
            # The plan may have been made before another edit; never reclose a
            # bundle whose impact changed underneath it.
            return {
                "status": "stale_plan",
                "plan_id": plan.get("plan_id"),
                "current_action_counts": current_actions,
                "current_stale_ids": current_stale_ids,
                "required_action": "create a new maintenance plan",
                "signed": False,
                "export_allowed": False,
            }
        if current.get("status") == "clean":
            return {
                "status": "clean",
                "plan_id": plan.get("plan_id"),
                "signed": False,
                "export_allowed": bool(current.get("export_allowed")),
                "required_action": "none",
            }
        if not plan.get("auto_reclose_allowed") or current_actions.get("rerun") or current_actions.get("rewrite"):
            return {
                "status": "blocked_pending_work",
                "plan_id": plan.get("plan_id"),
                "current_action_counts": current_actions,
                "next_steps": current.get("next_steps") or plan.get("next_steps") or [],
                "signed": False,
                "export_allowed": False,
                "required_action": "complete rerun/rewrite work, then create a new plan",
            }
        if current_actions.get("recheck") and not plan.get("auto_reclose_allowed"):
            return {
                "status": "blocked_pending_work",
                "plan_id": plan.get("plan_id"),
                "current_action_counts": current_actions,
                "signed": False,
                "export_allowed": False,
                "required_action": "create a new maintenance plan",
            }
        try:
            closure = ClosureAgent().check(Path(demo), Path(claim), Path(output_dir))
        except ClosureError as exc:
            raise MaintenanceError("cannot run closure: %s" % exc)
        closure_report = closure.get("report") or {}
        ready = closure_report.get("status") == "ready"
        result = {
            "schema_version": RECLOSURE_SCHEMA,
            "created_at": _now(),
            "plan_id": plan.get("plan_id"),
            "status": "ready_for_resign" if ready else "blocked_closure",
            "closure_report_path": str(closure.get("path", "")),
            "closure_status": closure_report.get("status"),
            "auto_reclose_allowed": True,
            "signed": False,
            "export_allowed": False,
            "required_action": "human closure sign, then closure publish" if ready else "fix closure blockers",
            "plan": plan,
        }
        output_dir = Path(output_dir)
        path = output_dir / "reclosure-report.json"
        write_json_atomic(path, result)
        return {"report": result, "path": str(path)}
