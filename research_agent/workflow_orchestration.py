"""Evidence-driven research process modeling and workflow orchestration.

The method registry describes which stages a method covers and the static port
order of its composition. This module specializes those elements into reusable
research activities, compiles a concrete DAG from the current evidence state,
and executes injected stage handlers with bounded loops, parallel waves,
artifact validation and human-gate stop points.
"""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set

from .canonical import canonical_json
from .storage import read_json


SCHEMA = "ese-research-process-0.1"
DEFAULT_PROCESS_MODEL = Path(__file__).resolve().parents[1] / "modules" / "workflow" / "process-model.json"
HUMAN_GATES = {"G1", "G2", "S5b", "G5"}
LOOP_FACTS = {
    "coverage": "coverage_saturated",
    "candidate_quality": "candidate_ready",
    "design_quality": "design_ready",
    "audit": "manuscript_ready",
}


class WorkflowError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise WorkflowError(message)


@dataclass
class EvidenceState:
    ports: Dict[str, Any] = field(default_factory=dict)
    facts: Dict[str, Any] = field(default_factory=dict)

    def clone(self) -> "EvidenceState":
        return EvidenceState(
            ports={key: value for key, value in self.ports.items()},
            facts={key: value for key, value in self.facts.items()},
        )

    def to_dict(self) -> Dict[str, Any]:
        return {"ports": self.ports, "facts": self.facts}


@dataclass
class StageResult:
    outputs: Dict[str, Any] = field(default_factory=dict)
    facts: Dict[str, Any] = field(default_factory=dict)
    valid: bool = True
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


@dataclass
class WorkflowNode:
    activity_id: str
    stage: str
    label: str
    requires: List[str]
    produces: List[str]
    human: bool
    gate: str
    loop: Optional[Dict[str, Any]]
    validation: str
    facts: Dict[str, Any] = field(default_factory=dict)
    dependencies: List[str] = field(default_factory=list)
    recovered_reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "activity_id": self.activity_id,
            "stage": self.stage,
            "label": self.label,
            "requires": self.requires,
            "produces": self.produces,
            "human": self.human,
            "gate": self.gate,
            "loop": self.loop,
            "validation": self.validation,
            "facts": self.facts,
            "dependencies": self.dependencies,
            "recovered_reason": self.recovered_reason,
        }


@dataclass
class WorkflowPlan:
    method_id: str
    composition: str
    profile: Dict[str, Any]
    nodes: List[WorkflowNode]
    waves: List[List[str]]
    parallel_groups: List[List[str]]
    reused: List[str]
    recovered: List[Dict[str, str]]
    unsupported: List[Dict[str, str]]
    max_cycles: int
    initial_state: EvidenceState

    def to_dict(self) -> Dict[str, Any]:
        payload = {
            "schema": "ese-workflow-plan-0.1",
            "method": self.method_id,
            "composition": self.composition,
            "profile": self.profile,
            "nodes": [node.to_dict() for node in self.nodes],
            "waves": self.waves,
            "parallel_groups": self.parallel_groups,
            "reused": self.reused,
            "recovered": self.recovered,
            "unsupported": self.unsupported,
            "max_cycles": self.max_cycles,
            "initial_state": self.initial_state.to_dict(),
            "boundary": "port-derived DAG; no gate or Claim is created by planning",
        }
        canonical = canonical_json(payload)
        payload["plan_sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return payload


@dataclass
class WorkflowReceipt:
    status: str
    plan: WorkflowPlan
    state: EvidenceState
    events: List[Dict[str, Any]]
    executed_order: List[str]
    parallel_groups: List[List[str]]
    completed: List[str]
    blocked: List[str]
    failed: List[str]
    stop_reason: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema": "ese-workflow-receipt-0.1",
            "status": self.status,
            "stop_reason": self.stop_reason,
            "plan": self.plan.to_dict(),
            "state": self.state.to_dict(),
            "events": self.events,
            "executed_order": self.executed_order,
            "parallel_groups": self.parallel_groups,
            "completed": self.completed,
            "blocked": self.blocked,
            "failed": self.failed,
            "boundary": "workflow events are advisory execution receipts; human gates and Claim/Closure remain external",
        }


StageHandler = Callable[[Dict[str, Any]], StageResult]


def load_process_model(path: Optional[Path] = None) -> Dict[str, Any]:
    model = read_json(Path(path) if path else DEFAULT_PROCESS_MODEL)
    _require(isinstance(model, dict), "process model must be an object")
    _require(model.get("schema") == SCHEMA, "process model schema must be " + SCHEMA)
    activities = model.get("activities")
    _require(isinstance(activities, list) and activities, "process model needs activities")
    seen: Set[str] = set()
    producers: Dict[str, str] = {}
    for activity in activities:
        _require(isinstance(activity, dict), "activity must be an object")
        activity_id = str(activity.get("id") or "")
        _require(bool(activity_id) and activity_id not in seen, "duplicate or empty activity id")
        seen.add(activity_id)
        for key in ("requires", "produces"):
            values = activity.get(key)
            _require(isinstance(values, list), "%s.%s must be a list" % (activity_id, key))
            _require(all(isinstance(value, str) and value for value in values), "%s.%s has invalid port" % (activity_id, key))
        gate = str(activity.get("gate") or "")
        _require(not gate or gate in (HUMAN_GATES | {"Q0"}), "%s has unknown gate %s" % (activity_id, gate))
        _require(bool(activity.get("stage")) and bool(activity.get("label")), "%s needs stage/label" % activity_id)
        for port in activity["produces"]:
            _require(port not in producers, "port %s has multiple producers" % port)
            producers[port] = activity_id
    for rule in model.get("prerequisite_rules") or []:
        _require(rule.get("port") in producers, "prerequisite rule has unknown port")
        _require(all(item in seen for item in rule.get("activities") or []), "prerequisite rule has unknown activity")
    for method_id, profile in (model.get("method_profiles") or {}).items():
        _require(profile.get("composition") in ("confirmatory", "exploratory"), "%s has unknown composition" % method_id)
        _require(isinstance(profile.get("manuscript_inputs"), list), "%s needs manuscript_inputs" % method_id)
        _require(isinstance(profile.get("empirical_closure"), bool), "%s needs empirical_closure" % method_id)
    return model


def _present(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, (str, list, tuple, dict, set)):
        return bool(value)
    return True


def _validate_outputs(node: WorkflowNode, result: StageResult) -> List[str]:
    errors = [str(item) for item in result.errors]
    if not result.valid and not errors:
        errors.append("handler reported invalid output")
    for port in node.produces:
        if port not in result.outputs or not _present(result.outputs.get(port)):
            errors.append("missing output port %s" % port)
    if node.validation == "question_non_empty":
        question = result.outputs.get("research_question")
        if not isinstance(question, str) or not question.strip():
            errors.append("research_question must be a non-empty string")
    return errors


def _topological_waves(nodes: List[WorkflowNode]) -> List[List[str]]:
    by_id = {node.activity_id: node for node in nodes}
    pending = set(by_id)
    completed: Set[str] = set()
    waves: List[List[str]] = []
    while pending:
        ready = sorted(
            activity_id for activity_id in pending
            if all(dep in completed for dep in by_id[activity_id].dependencies)
        )
        if not ready:
            raise WorkflowError("workflow has a port-dependency cycle: " + ", ".join(sorted(pending)))
        waves.append(ready)
        completed.update(ready)
        pending.difference_update(ready)
    return waves


def compile_workflow(
    method_id: str,
    evidence_state: Optional[EvidenceState] = None,
    *,
    process_model: Optional[Dict[str, Any]] = None,
    registry: Optional[Dict[str, Any]] = None,
    max_cycles: int = 3,
) -> WorkflowPlan:
    """Compile a concrete activity DAG from method + current evidence state."""
    model = process_model or load_process_model()
    state = evidence_state or EvidenceState()
    _require(max_cycles >= 1, "max_cycles must be >= 1")
    if method_id == "unbound":
        fit_stages = {"S0", "S1", "S1b", "S2-S3", "S4", "S5", "S5b", "S6", "S8-S12"}
        profile = {
            "composition": "confirmatory",
            "manuscript_inputs": ["claim_record"],
            "empirical_closure": True,
        }
        composition = "confirmatory"
    else:
        if registry is None:
            from .method_registry import load_registry

            registry = load_registry()
        method = next((item for item in registry.get("methods") or [] if item.get("id") == method_id), None)
        _require(method is not None, "unknown method " + method_id)
        fit_stages = set(str(item) for item in method.get("fit_stages") or [])
        profile = dict((model.get("method_profiles") or {}).get(method_id) or {})
        _require(bool(profile), "process model has no profile for method " + method_id)
        composition = str(profile["composition"])

    activity_index = {str(item["id"]): item for item in model["activities"]}
    included: Set[str] = {
        activity_id for activity_id, activity in activity_index.items()
        if activity["stage"] in fit_stages
    }
    recovered: List[Dict[str, str]] = []
    recovered_set: Set[str] = set()

    def make_node(activity_id: str) -> WorkflowNode:
        activity = activity_index[activity_id]
        requires = list(activity.get("requires") or [])
        facts = dict(activity.get("facts") or {})
        rule = ((model.get("method_rules") or {}).get(composition) or {}).get(activity_id) or {}
        if "requires" in rule:
            requires = list(rule["requires"])
        facts.update(rule.get("facts") or {})
        if activity_id == "draft_manuscript":
            requires = list(profile["manuscript_inputs"])
        return WorkflowNode(
            activity_id=activity_id,
            stage=str(activity["stage"]),
            label=str(activity["label"]),
            requires=requires,
            produces=list(activity["produces"]),
            human=bool(activity.get("human")),
            gate=str(activity.get("gate") or ""),
            loop=dict(activity["loop"]) if activity.get("loop") else None,
            validation=str(activity.get("validation") or ""),
            facts=facts,
        )

    unsupported: List[Dict[str, str]] = []
    unsupported_set: Set[str] = set()
    changed = True
    while changed:
        changed = False
        for activity_id in sorted(list(included)):
            node = make_node(activity_id)
            for port in node.requires:
                if port in state.ports:
                    continue
                if any(port in activity_index[item]["produces"] for item in included):
                    continue
                rule = next((item for item in model.get("prerequisite_rules") or [] if item.get("port") == port), None)
                if rule is None or (rule.get("requires_empirical_closure") and not profile.get("empirical_closure")):
                    continue
                for producer in rule.get("activities") or []:
                    if producer not in included:
                        included.add(producer)
                        recovered_set.add(producer)
                        recovered.append({
                            "activity": producer,
                            "reason": str(rule.get("reason") or "required prerequisite"),
                            "for": activity_id,
                            "port": port,
                        })
                        changed = True

    nodes = [make_node(activity_id) for activity_id in activity_index if activity_id in included]
    for node in nodes:
        if node.activity_id in recovered_set:
            node.recovered_reason = next(
                item["reason"] for item in recovered if item["activity"] == node.activity_id
            )
    producers = {port: node.activity_id for node in nodes for port in node.produces}
    for node in nodes:
        for port in node.requires:
            if port not in state.ports and port not in producers:
                key = node.activity_id + ":" + port
                if key not in unsupported_set:
                    unsupported.append({
                        "activity": node.activity_id,
                        "port": port,
                        "reason": "no allowed prerequisite producer for required port",
                    })
                    unsupported_set.add(key)
    for node in nodes:
        dependencies: List[str] = []
        for port in node.requires:
            if port in state.ports:
                continue
            producer = producers.get(port)
            if producer and producer != node.activity_id:
                dependencies.append(producer)
        node.dependencies = sorted(set(dependencies))
    waves = _topological_waves(nodes)
    parallel_groups = [wave for wave in waves if len(wave) > 1]
    reused = [
        node.activity_id for node in nodes
        if not node.human and all(port in state.ports for port in node.produces)
    ]
    return WorkflowPlan(
        method_id=method_id,
        composition=composition,
        profile=profile,
        nodes=nodes,
        waves=waves,
        parallel_groups=parallel_groups,
        reused=reused,
        recovered=recovered,
        unsupported=unsupported,
        max_cycles=max_cycles,
        initial_state=state.clone(),
    )


class WorkflowExecutor:
    def __init__(
        self,
        plan: WorkflowPlan,
        handlers: Dict[str, StageHandler],
        *,
        approvals: Optional[Dict[str, Any]] = None,
        state: Optional[EvidenceState] = None,
        max_workers: int = 4,
    ) -> None:
        _require(max_workers >= 1, "max_workers must be >= 1")
        self.plan = plan
        self.handlers = handlers
        self.approvals = approvals or {}
        self.state = (state or plan.initial_state).clone()
        if "budget_remaining" not in self.state.facts:
            self.state.facts["budget_remaining"] = plan.max_cycles * max(1, len(plan.nodes))
        self.max_workers = max_workers
        self.events: List[Dict[str, Any]] = []
        self.executed_order: List[str] = []
        self.parallel_groups: List[List[str]] = []
        self.completed: Set[str] = set()
        self.blocked: Set[str] = set()
        self.failed: Set[str] = set()
        self.attempts: Dict[str, int] = {}

    def _event(self, kind: str, node: WorkflowNode, status: str, reason: str, **extra: Any) -> None:
        payload = {
            "seq": len(self.events) + 1,
            "kind": kind,
            "activity": node.activity_id,
            "stage": node.stage,
            "attempt": self.attempts.get(node.activity_id, 0),
            "status": status,
            "reason": reason,
        }
        payload.update(extra)
        self.events.append(payload)

    def _ready(self, pending: Set[str], by_id: Dict[str, WorkflowNode]) -> List[str]:
        return sorted(
            activity_id for activity_id in pending
            if all(dep in self.completed for dep in by_id[activity_id].dependencies)
        )

    def _call(self, node: WorkflowNode) -> StageResult:
        handler = self.handlers.get(node.activity_id)
        if handler is None:
            if node.human and node.gate in self.approvals:
                approval = self.approvals[node.gate]
                if isinstance(approval, dict) and isinstance(approval.get("outputs"), dict):
                    return StageResult(outputs=dict(approval["outputs"]))
            return StageResult(valid=False, errors=["no handler registered for " + node.activity_id])
        context = {
            "node": node.to_dict(),
            "attempt": self.attempts.get(node.activity_id, 0),
            "state": self.state.clone(),
            "approval": self.approvals.get(node.gate) if node.human and node.gate else None,
        }
        try:
            result = handler(context)
        except Exception as exc:
            return StageResult(valid=False, errors=["%s: %s" % (type(exc).__name__, exc)])
        if not isinstance(result, StageResult):
            return StageResult(valid=False, errors=["handler returned non-StageResult"])
        return result

    def _should_repeat(self, node: WorkflowNode, result: StageResult) -> bool:
        if not node.loop:
            return False
        kind = str(node.loop.get("kind") or "")
        attempt = self.attempts.get(node.activity_id, 0)
        limit = max(1, min(int(node.loop.get("max_cycles") or 1), self.plan.max_cycles))
        if attempt >= limit:
            return False
        if kind == "retry_on_invalid":
            return not result.valid
        if not result.valid:
            return False
        fact = LOOP_FACTS.get(kind)
        if fact:
            return not bool(self.state.facts.get(fact)) and int(self.state.facts.get("budget_remaining", 1)) > 0
        return False

    def _apply(self, node: WorkflowNode, result: StageResult) -> str:
        errors = _validate_outputs(node, result)
        self.state.facts.update(result.facts)
        if self._should_repeat(node, result):
            self.state.facts["budget_remaining"] = max(0, int(self.state.facts.get("budget_remaining", 1)) - 1)
            self._event("stage_repeat", node, "repeat", "loop condition remains true", facts=result.facts)
            return "repeat"
        if errors:
            self.failed.add(node.activity_id)
            self._event("stage_failed", node, "failed", "; ".join(errors), errors=errors)
            return "failed"
        if node.gate == "Q0" and result.facts.get("q0_status") != "pass":
            self.blocked.add(node.activity_id)
            self._event("gate_blocked", node, "blocked", "automatic Q0 evidence gate did not pass", q0_status=result.facts.get("q0_status"))
            return "gate_failed"
        for port in node.produces:
            self.state.ports[port] = result.outputs[port]
        self.state.facts.update(node.facts)
        self.completed.add(node.activity_id)
        output_hashes = {
            port: hashlib.sha256(json.dumps(
                result.outputs.get(port), ensure_ascii=False, sort_keys=True,
                separators=(",", ":"), default=str,
            ).encode("utf-8")).hexdigest()
            for port in node.produces
        }
        self._event(
            "stage_complete", node, "completed", "outputs validated",
            outputs=list(result.outputs), output_sha256=output_hashes,
            facts=result.facts, warnings=result.warnings,
        )
        return "completed"

    def run(self) -> WorkflowReceipt:
        by_id = {node.activity_id: node for node in self.plan.nodes}
        for node in self.plan.nodes:
            if node.activity_id in self.plan.reused and not node.human:
                self.completed.add(node.activity_id)
                self._event("stage_reused", node, "reused", "required outputs already present in evidence state")
        pending = set(by_id) - self.completed
        stop_reason = ""
        status = "blocked"
        while pending:
            ready = self._ready(pending, by_id)
            if not ready:
                gate_waiting = [
                    activity_id for activity_id in (pending | self.blocked)
                    if by_id[activity_id].human and by_id[activity_id].gate
                    and by_id[activity_id].gate not in self.approvals
                ]
                if gate_waiting:
                    for activity_id in gate_waiting:
                        if activity_id not in self.blocked:
                            self.blocked.add(activity_id)
                            self._event("gate_blocked", by_id[activity_id], "needs_human", "human gate approval missing")
                    status, stop_reason = "needs_human", "human_gate_pending"
                else:
                    status = "blocked"
                    stop_reason = "required_port_unsupported" if self.plan.unsupported else "no_ready_activity"
                break
            executable: List[str] = []
            for activity_id in ready:
                node = by_id[activity_id]
                if node.human and node.gate and node.gate not in self.approvals:
                    if activity_id not in self.blocked:
                        self.blocked.add(activity_id)
                        self._event("gate_blocked", node, "needs_human", "human gate approval missing")
                else:
                    executable.append(activity_id)
            if not executable:
                status, stop_reason = "needs_human", "human_gate_pending"
                break
            group = sorted(executable)
            if len(group) > 1:
                self.parallel_groups.append(group)
            if len(group) == 1:
                activity_id = group[0]
                self.attempts[activity_id] = self.attempts.get(activity_id, 0) + 1
                self.executed_order.append(activity_id)
                result = self._call(by_id[activity_id])
                outcome = self._apply(by_id[activity_id], result)
                if outcome in ("completed", "failed", "gate_failed"):
                    pending.discard(activity_id)
                if outcome == "gate_failed":
                    status, stop_reason = "blocked", "q0_blocked"
                    break
            else:
                for activity_id in group:
                    self.attempts[activity_id] = self.attempts.get(activity_id, 0) + 1
                    self.executed_order.append(activity_id)
                with ThreadPoolExecutor(max_workers=min(self.max_workers, len(group))) as pool:
                    futures = {activity_id: pool.submit(self._call, by_id[activity_id]) for activity_id in group}
                    results = {activity_id: future.result() for activity_id, future in futures.items()}
                outcomes = []
                for activity_id in group:
                    outcome = self._apply(by_id[activity_id], results[activity_id])
                    outcomes.append(outcome)
                    if outcome in ("completed", "failed", "gate_failed"):
                        pending.discard(activity_id)
                if "gate_failed" in outcomes:
                    status, stop_reason = "blocked", "q0_blocked"
                    break
            if int(self.state.facts.get("budget_remaining", 1)) <= 0 and pending:
                status, stop_reason = "exhausted", "budget_exhausted"
                break
            if self.failed:
                status, stop_reason = "blocked", "handler_failed"
                break
            if not pending:
                status, stop_reason = "completed", "all_included_activities_completed"
        if not stop_reason:
            if pending:
                status = "blocked"
                stop_reason = "required_port_unsupported" if self.plan.unsupported else "no_ready_activity"
            else:
                status = "completed"
                stop_reason = "all_included_activities_completed"
        return WorkflowReceipt(
            status=status,
            plan=self.plan,
            state=self.state,
            events=self.events,
            executed_order=self.executed_order,
            parallel_groups=self.parallel_groups,
            completed=sorted(self.completed),
            blocked=sorted(self.blocked),
            failed=sorted(self.failed),
            stop_reason=stop_reason,
        )


def execute_workflow(
    plan: WorkflowPlan,
    handlers: Dict[str, StageHandler],
    *,
    approvals: Optional[Dict[str, Any]] = None,
    state: Optional[EvidenceState] = None,
    max_workers: int = 4,
) -> WorkflowReceipt:
    return WorkflowExecutor(
        plan, handlers, approvals=approvals, state=state, max_workers=max_workers
    ).run()
