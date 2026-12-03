"""Optional evidence-driven pipeline path built on the workflow runtime.

The classic PipelineRunner remains the compatibility/full-manuscript path. This
adapter registers the existing literature/idea/experiment/run/figure/paper agents
as workflow stage handlers; it does not copy their business logic or create any
Claim, gate, signature or closure itself.
"""

import json
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from .adapters.fixture_retriever import FixtureRetriever
from .contracts import ExperimentDesign, RunRequest, Span
from .design_audit import audit_design
from .epistemics import claim_support_check
from .evidence_packages import summarize_evidence_packages
from .flow import FlowError, load_g1_decision, protocol_binding, q0_decision, validate_frozen_protocol
from .idea_review import build_idea_review
from .frontier_review import build_frontier_review
from .literature_ledger import build_source_ledger
from .literature_synthesis import synthesize_sources_deterministic
from .loop_capsule import project_root_for_run
from .manuscript import build_manuscript
from .method_registry import check as method_check
from .method_registry import pipeline_stage_plan, recommend_methods
from .modules.experiment import ExperimentRequest, design_sha256
from .modules.idea import IdeaCard, IdeaRequest, load_idea_result
from .modules.literature import LiteratureRequest
from .modules.paper import PaperRequest
from .modules.run import RunAgent
from .run_contract import build_run_contract, verify_run_contract
from .stage_orchestration import skipped_design, skipped_idea, skipped_literature, skipped_paper, NullFigure
from .storage import read_json, sha256_file
from .workflow_orchestration import (
    EvidenceState,
    StageResult,
    WorkflowError,
    compile_workflow,
    execute_workflow,
    load_process_model,
)


def _idea_cards(payload: Dict[str, Any]) -> List[IdeaCard]:
    cards: List[IdeaCard] = []
    for item in payload.get("candidates") or []:
        if not isinstance(item, dict):
            continue
        values = {key: item[key] for key in IdeaCard.__dataclass_fields__ if key in item}
        try:
            cards.append(IdeaCard(**values))
        except TypeError:
            continue
    return cards


def _design_from_payload(payload: Dict[str, Any]) -> Optional[ExperimentDesign]:
    if not isinstance(payload, dict):
        return None
    values = {key: payload[key] for key in ExperimentDesign.__dataclass_fields__ if key in payload}
    try:
        return ExperimentDesign(**values)
    except TypeError:
        return None


def _spans_from_payload(payload: Dict[str, Any]) -> List[Span]:
    spans: List[Span] = []
    for item in payload.get("spans") or []:
        if not isinstance(item, dict):
            continue
        values = {key: item[key] for key in Span.__dataclass_fields__ if key in item}
        try:
            spans.append(Span(**values))
        except TypeError:
            continue
    return spans


def _sources_for_synthesis(literature: Dict[str, Any]) -> List[Dict[str, Any]]:
    sources: Dict[str, Dict[str, Any]] = {}
    for hit in literature.get("hits") or []:
        sources.setdefault(str(hit.get("source_id") or ""), {
            "source_id": hit.get("source_id"),
            "ref_id": hit.get("source_id"),
            "title": hit.get("title"),
            "full_text": bool(hit.get("full_text")),
            "spans": [],
        })
    for span in literature.get("spans") or []:
        entry = sources.setdefault(str(span.get("source_id") or ""), {
            "source_id": span.get("source_id"),
            "ref_id": span.get("source_id"),
            "title": span.get("source_id"),
            "full_text": True,
            "spans": [],
        })
        entry["spans"].append({"span_id": span.get("span_id"), "text": span.get("text")})
    return list(sources.values())


def _claim_draft(capsule: Dict[str, Any], evidence: Dict[str, Any], dataset: str) -> Dict[str, Any]:
    if dataset == "chemlab":
        deltas = [item["delta_r2"] for item in capsule["metrics_by_seed"]]
        statement = (
            "On the local ChemLab protocol, Ridge improves R2 over a mean baseline "
            "by %.3f on average over seeds %s." % (sum(deltas) / len(deltas), capsule["seeds"])
        )
    else:
        statement = (
            "On the local %s protocol, mean %s is %.3f over seeds %s."
            % (dataset, capsule["metric_name"], capsule["mean"], capsule["seeds"])
        )
    return {
        "status": "draft_needs_human",
        "statement": statement,
        "evidence_refs": [evidence["artifact_id"]],
        "scope": "S5/demo/%s" % dataset,
        "capsule": "",
        "ea": "",
        "note": "Draft only; a human must sign the claim before it can bind to writing.",
    }


class DynamicPipelineRunner:
    def __init__(self, runner: Any, request: Any) -> None:
        self.runner = runner
        self.request = request
        self.modules: Dict[str, Any] = {}
        self.warnings: List[str] = []
        self.method_contexts: Dict[str, Dict[str, Any]] = {}
        self.lock = threading.Lock()
        self.literature = None
        self.idea = None
        self.design = None
        self.run_module: Optional[Dict[str, Any]] = None
        self.manuscript_bundle: Optional[Dict[str, Any]] = None
        self.design_audit_result = None
        self.idea_review_result = None
        self.run_contract_result = None
        self.run_contract_check_result = None
        self.source_ledger = None

    def _store(self, key: str, value: Any) -> None:
        with self.lock:
            self.modules[key] = value

    def _warn(self, value: str) -> None:
        with self.lock:
            if value not in self.warnings:
                self.warnings.append(value)

    def _context(self, activity_id: str) -> Dict[str, Any]:
        stage = {
            "retrieve_sources": "literature",
            "synthesize_sources": "literature",
            "frame_hypothesis": "idea",
            "design_study": "experiment",
            "collect_evidence": "run",
            "render_figure": "figure",
            "draft_manuscript": "paper",
        }.get(activity_id)
        return self.method_contexts.get(stage) if stage else None

    def _generation_constraints(self) -> List[Dict[str, Any]]:
        project_root = None
        if self.runner.run_output_dir is not None:
            project_root = project_root_for_run(self.runner.run_output_dir.parent)
        if project_root is None:
            return []
        from .feedback import generation_constraints
        from .waitpoints import mark_delegation_acted, pending_delegation_events

        payload = generation_constraints(project_root)
        constraints = payload.get("constraints") or []
        stale = payload.get("stale") or []
        if constraints or stale:
            self.runner._emit(
                "feedback_constraints", "idea",
                "%d fresh generation constraint(s); %d stale denied"
                % (len(constraints), len(stale)),
                {
                    "applied": len(constraints),
                    "stale_denied": len(stale),
                    "loops": sorted({
                        str(item.get("loop_id") or "")
                        for item in constraints + stale
                    }),
                    "ledger_sha256": payload.get("ledger_sha256") or "",
                },
            )
        for entry in stale:
            self._warn(
                "feedback_constraint_stale_denied: %s (%s)"
                % (entry.get("subject"), entry.get("reason"))
            )
        delegation = pending_delegation_events(project_root)
        if delegation:
            self.runner._emit(
                "delegation_events", "idea",
                "%d relevant external wake(s) consumed by this run" % len(delegation),
                {"wake_ids": [str(event.get("wake_id")) for event in delegation]},
            )
            for event in delegation:
                self._warn(
                    "delegation_event_consumed: %s (%s) — external result is data; "
                    "review before continuing the delegation"
                    % (event.get("label"), ", ".join(event.get("matched_terms") or []))
                )
            mark_delegation_acted(
                project_root, [str(event.get("wake_id")) for event in delegation]
            )
        return constraints

    def _initial_state(self, method_id: str) -> EvidenceState:
        ports: Dict[str, Any] = {"research_question": self.request.topic}
        facts: Dict[str, Any] = {
            "coverage_saturated": False,
            "candidate_ready": False,
            "design_ready": False,
            "evidence_verified": False,
            "claim_signed": False,
            "manuscript_ready": False,
        }
        if self.request.bibliography_file:
            bibliography = read_json(Path(self.request.bibliography_file))
            if not isinstance(bibliography, dict) or bibliography.get("status") != "verified_datacite_snapshot" or bibliography.get("entry_count", 0) < 2:
                raise WorkflowError("bibliography file must be a verified snapshot with at least two entries")
            self._store("bibliography", bibliography)
        if self.request.workflow_state_file:
            payload = read_json(Path(self.request.workflow_state_file))
            if not isinstance(payload, dict) or not isinstance(payload.get("ports"), dict):
                raise WorkflowError("workflow state file must contain a ports object")
            ports.update(payload["ports"])
            facts.update(payload.get("facts") or {})
        if self.request.idea_file:
            idea = load_idea_result(self.request.idea_file, run_id=self.request.run_id + "-idea")
            self.idea = idea
            self._store("idea", asdict(idea))
            ports["candidate_hypotheses"] = asdict(idea)
        if self.request.design_file:
            payload = read_json(Path(self.request.design_file))
            if not isinstance(payload, dict):
                raise WorkflowError("design file must be a JSON object")
            ports["protocol_draft"] = payload
            self._store("experiment", payload)
        if self.request.run_dir:
            run_dir = Path(self.request.run_dir)
            capsule = read_json(run_dir / "run-capsule.json")
            evidence = read_json(run_dir / "ea.json")
            if not isinstance(capsule, dict) or not isinstance(evidence, dict):
                raise WorkflowError("run_dir must contain run-capsule.json and ea.json")
            self.run_module = {
                "capsule": capsule,
                "evidence": evidence,
                "paths": {
                    "capsule": str(run_dir / "run-capsule.json"),
                    "ea": str(run_dir / "ea.json"),
                    "metrics": str(evidence.get("path") or ""),
                },
                "status": capsule.get("status", "failed"),
            }
            ports["run_evidence"] = self.run_module
            facts["evidence_verified"] = capsule.get("status") == "completed"
            self._store("run", self.run_module)
        if self.request.claim_file:
            claim = read_json(Path(self.request.claim_file))
            if not isinstance(claim, dict) or claim.get("status") != "supported" or not claim.get("evidence_refs"):
                raise WorkflowError("claim file must be supported and reference an EA")
            if "[delegated:autopilot]" not in str(claim.get("human_reason") or ""):
                ports["claim_record"] = claim
                facts["claim_signed"] = True
            else:
                self._warn("delegated autopilot claim is not a human S5b approval")
        self._validate_resume_ports(ports)
        return EvidenceState(ports=ports, facts=facts)

    def _validate_resume_ports(self, ports: Dict[str, Any]) -> None:
        draft = ports.get("protocol_draft")
        protocol = ports.get("study_protocol")
        if isinstance(draft, dict) and isinstance(protocol, dict):
            if str(protocol.get("design_sha256") or "") != design_sha256(draft):
                raise WorkflowError("resumed study_protocol does not match protocol_draft")
        candidates = ports.get("candidate_hypotheses") or {}
        selected = ports.get("selected_hypothesis")
        if isinstance(selected, dict):
            ids = {str(item.get("idea_id") or "") for item in candidates.get("candidates") or []}
            if ids and str(selected.get("idea_id") or "") not in ids:
                raise WorkflowError("resumed selected_hypothesis is not in candidate_hypotheses")
        run = ports.get("run_evidence")
        claim = ports.get("claim_record")
        if isinstance(run, dict):
            capsule = run.get("capsule") or {}
            evidence = run.get("evidence") or {}
            if capsule.get("status") != "completed" or not evidence.get("artifact_id"):
                raise WorkflowError("resumed run_evidence is incomplete")
            metrics_path = Path(str(evidence.get("path") or ""))
            if not metrics_path.is_file():
                raise WorkflowError("resumed evidence metrics artifact is missing")
            if evidence.get("sha256") and sha256_file(metrics_path) != evidence["sha256"]:
                raise WorkflowError("resumed evidence metrics hash does not match")
        if isinstance(claim, dict):
            if not isinstance(run, dict):
                raise WorkflowError("resumed claim_record requires current run_evidence")
            ea_id = str((run.get("evidence") or {}).get("artifact_id") or "")
            if ea_id not in [str(item) for item in claim.get("evidence_refs") or []]:
                raise WorkflowError("resumed claim_record does not reference the current EA")

    def _handlers(self, method_id: str, run_id: str) -> Dict[str, Any]:
        request = self.request

        def retrieve(context: Dict[str, Any]) -> StageResult:
            attempt = int(context.get("attempt") or 1)
            budget = min(50, request.max_sources + (attempt - 1) * max(2, request.max_sources // 2))
            result = self.runner._agent("literature").run(
                LiteratureRequest(
                    question=request.topic,
                    max_sources=budget,
                    source_scope=list(self.runner.source_scope),
                    run_id=run_id + "-lit-%d" % attempt,
                    coverage_plan=True,
                    followup_plan=True,
                    method_context=self._context("retrieve_sources"),
                )
            )
            self.literature = result
            payload = asdict(result)
            self._store("literature", payload)
            q0 = q0_decision(result)
            self._store("q0", q0)
            self.source_ledger = build_source_ledger(payload, request.topic, list(self.runner.source_scope))
            return StageResult(
                outputs={"source_corpus": payload},
                facts={
                    "coverage_saturated": bool(result.brief and result.brief.saturation == "saturated"),
                    "coverage_score": result.brief.coverage_score if result.brief else 0.0,
                    "q0_status": q0["status"],
                },
                valid=bool(result.spans),
                errors=[] if result.spans else ["no locatable span; retrieval cannot satisfy Q0"],
                warnings=list(result.warnings),
            )

        def synthesize(context: Dict[str, Any]) -> StageResult:
            literature = self.modules.get("literature") or context["state"].ports.get("source_corpus") or {}
            matrix = synthesize_sources_deterministic(_sources_for_synthesis(literature))
            if matrix.get("themes"):
                self._store("synthesis", matrix)
            return StageResult(
                outputs={"evidence_map": matrix},
                facts={"synthesis_ready": bool(matrix.get("themes"))},
                warnings=list(matrix.get("warnings") or []),
            )

        def hypothesis(context: Dict[str, Any]) -> StageResult:
            state = context["state"]
            corpus = state.ports.get("source_corpus") or {}
            spans = corpus.get("spans") if isinstance(corpus, dict) else []
            if not spans:
                return StageResult(valid=False, errors=["hypothesis generation needs locatable source spans"])
            constraints = self._generation_constraints()
            frontier_review = self.modules.get("frontier_review")
            if request.frontier_context and not frontier_review:
                frontier_review = build_frontier_review(
                    request.frontier_context, corpus.get("hits") or [],
                    self.runner._agent("literature"), self.runner.source_scope, request.language,
                )
                self._store("frontier_review", frontier_review)
            result = self.runner._agent("idea").run(
                IdeaRequest(
                    topic=request.topic,
                    spans=self.literature.spans if self.literature else [],
                    max_candidates=max(1, min(int(request.max_candidates), 8)),
                    run_id=run_id + "-idea-%d" % int(context.get("attempt") or 1),
                    language=request.language,
                    gap_pack={
                        "gaps": (corpus.get("coverage") or {}).get("gaps") or [],
                        "brief_gaps": (corpus.get("brief") or {}).get("gaps") or [],
                        "themes": (self.modules.get("synthesis") or {}).get("themes") or [],
                    },
                    generation_constraints=constraints or None,
                    method_context=self._context("frame_hypothesis"),
                    frontier_review=frontier_review,
                )
            )
            self.idea = result
            payload = asdict(result)
            research_frame = self.modules.get("research_frame") or {}
            if research_frame:
                payload["research_candidates"] = research_frame.get("idea_candidates") or []
                payload["research_candidate_id"] = research_frame.get("selected_candidate_id") or ""
                payload["research_boundary"] = "frontier-derived advisory candidates; not S1-grounded IdeaCards and not G1 decisions"
                if request.security_domain:
                    payload["security_research_candidates"] = research_frame.get("idea_candidates") or []
                    payload["security_research_candidate_id"] = research_frame.get("selected_candidate_id") or ""
                    payload["security_research_boundary"] = payload["research_boundary"]
            self._store("idea", payload)
            self.idea_review_result = build_idea_review(payload, self.modules.get("literature") or {})
            ready = bool(result.candidates) and all(card.falsification for card in result.candidates)
            return StageResult(
                outputs={"candidate_hypotheses": payload},
                facts={"candidate_ready": ready, "post_hoc_hypothesis": bool(context["node"]["facts"].get("post_hoc_hypothesis"))},
                warnings=list(result.warnings),
            )

        def select(context: Dict[str, Any]) -> StageResult:
            candidates = _idea_cards(self.modules.get("idea") or context["state"].ports.get("candidate_hypotheses") or {})
            decision = load_g1_decision(Path(context["approval"]), candidates)
            selected = next(card for card in candidates if card.idea_id == decision["selected_idea_id"])
            self._store("g1_decision", decision)
            return StageResult(outputs={"selected_hypothesis": asdict(selected)}, facts={"g1_approved": True})

        def design(context: Dict[str, Any]) -> StageResult:
            state = context["state"]
            selected = state.ports.get("selected_hypothesis") or {}
            hypothesis = selected.get("hypothesis") or "待人工补全"
            baseline = "待人工补全"
            metric = request.primary_metric
            controls = list(request.controls)
            seeds = request.run_seeds
            budget = request.budget
            if request.run_dataset in ("iris", "breast_cancer"):
                hypothesis = "StandardScaler + logistic regression exceeds the majority-class baseline on the fixed protocol."
                baseline = "majority class"
                metric = metric or "accuracy"
                controls = controls or ["majority baseline"]
                budget = budget or "%d seeds x stratified split" % seeds
            elif request.run_dataset == "chemlab":
                hypothesis = "Ridge on B/C Morgan fingerprints predicts LCAP conversion better than a mean baseline."
                baseline = "mean predictor (DummyRegressor)"
                metric = metric or "delta_r2"
                controls = controls or ["mean baseline"]
                budget = budget or "%d seeds x 418 train / 22 test" % seeds
            research_frame = self.modules.get("research_frame") or {}
            if research_frame.get("idea_candidates"):
                advisory_idea = research_frame["idea_candidates"][0]
                hypothesis = advisory_idea["hypothesis"]
                baseline = "、".join(advisory_idea.get("baselines") or []) or baseline
                metric_names = (
                    (research_frame.get("security_assessment_plan") or {}).get("metrics")
                    or (research_frame.get("execution_plan") or {}).get("metrics")
                    or []
                )
                metric = metric or (metric_names[0] if metric_names else metric)
                controls = list(advisory_idea.get("baselines") or []) or controls
                if request.security_domain:
                    seeds = 1
                    budget = budget or "single authorized input snapshot; multi-arm baseline comparison pending"
                else:
                    budget = budget or "selected method workflow; multi-arm baseline comparison pending"
            corpus = state.ports.get("source_corpus") or {}
            spans = corpus.get("spans") or []
            result = self.runner._agent("experiment").run(
                ExperimentRequest(
                    question=request.topic,
                    hypothesis=hypothesis,
                    baseline=baseline,
                    primary_metric=metric,
                    controls=controls,
                    seeds=seeds,
                    budget=budget,
                    evidence_refs=[item.get("span_id") for item in spans[:4] if item.get("span_id")],
                    evidence=[{"ref": item.get("span_id", ""), "section": item.get("section", ""), "text": str(item.get("text") or "")[:500]} for item in spans[:12]],
                    language=request.language,
                    idea_id=str(selected.get("idea_id") or ""),
                    run_id=run_id + "-design-%d" % int(context.get("attempt") or 1),
                    method_context=self._context("design_study"),
                )
            )
            self.design = result
            payload = asdict(result)
            self._store("experiment", payload)
            self.design_audit_result = audit_design(payload)
            if method_id != "unbound":
                report = method_check(method_id, {**payload, "research_questions": [request.topic]})
                report["stage"] = "S4"
                report["context_sha256"] = (self._context("design_study") or {}).get("context_sha256", "")
                self._store("method_check", report)
            return StageResult(
                outputs={"protocol_draft": payload},
                facts={"design_ready": result.status == "ready_for_g2"},
                warnings=list(result.warnings),
            )

        def freeze(context: Dict[str, Any]) -> StageResult:
            payload = self.modules.get("experiment") or context["state"].ports.get("protocol_draft") or {}
            protocol = validate_frozen_protocol(Path(context["approval"]), payload)
            self._store("protocol", {key: value for key, value in protocol.items() if not key.startswith("_")})
            return StageResult(outputs={"study_protocol": protocol}, facts={"protocol_frozen": True})

        def collect(context: Dict[str, Any]) -> StageResult:
            if self.run_module is None:
                if request.security_domain:
                    if self.runner.run_output_dir is None:
                        return StageResult(valid=False, errors=["dynamic security assessment requires run_output_dir"])
                    from .security_assessment import SecurityAssessmentError, execute_assessment

                    try:
                        result = execute_assessment(
                            request.security_domain,
                            Path(request.security_input),
                            Path(request.security_authorization),
                            self.runner.run_output_dir,
                            run_id,
                            question=request.topic,
                            protocol=self.modules.get("protocol") or {},
                            design=self.modules.get("experiment") or {},
                        )
                    except (OSError, ValueError, SecurityAssessmentError) as exc:
                        return StageResult(valid=False, errors=["security assessment failed: %s" % exc])
                    self.run_module = {**result, "status": result["capsule"]["status"]}
                    self._store("security_assessment", result.get("security_assessment"))
                    self._store("run", self.run_module)
                elif not request.run_dataset:
                    return StageResult(valid=False, errors=["no executable dataset/run_dir/security assessment for evidence collection"])
                else:
                    if self.runner.run_output_dir is None:
                        return StageResult(valid=False, errors=["dynamic evidence collection requires run_output_dir"])
                    protocol = self.modules.get("protocol") or {}
                    result = RunAgent(self.runner.store.load("run")).execute(
                        RunRequest(
                            protocol_id=str(protocol.get("protocol_id") or request.run_protocol_id),
                            protocol_sha256=str(protocol.get("design_sha256") or ""),
                            dataset=request.run_dataset,
                            seeds=request.run_seeds,
                            method_context=self._context("collect_evidence"),
                        ),
                        self.runner.run_output_dir,
                    )
                    self.run_module = {**result, "status": result["capsule"]["status"]}
                    draft = _claim_draft(result["capsule"], result["evidence"], request.run_dataset)
                    draft["capsule"] = result["paths"]["capsule"]
                    draft["ea"] = result["paths"]["ea"]
                    self.run_module["claim_draft_record"] = draft
                    self._store("run", self.run_module)
            capsule = self.run_module.get("capsule") or {}
            contract = build_run_contract(self.modules.get("protocol") or {}, self.modules.get("experiment") or {}, self.run_module)
            contract_check = verify_run_contract(contract, self.run_module)
            self.run_contract_result = contract
            self.run_contract_check_result = contract_check
            if method_id != "unbound":
                support = claim_support_check(
                    method_id,
                    evidence_items=[{
                        "source_id": str(capsule.get("dataset_id") or "unknown"),
                        "kind": "measurement",
                        "evidence_id": str((self.run_module.get("evidence") or {}).get("artifact_id") or ""),
                    }],
                    assertions=[],
                )
                support["stage"] = "S5b"
                support["context_sha256"] = (self._context("collect_evidence") or {}).get("context_sha256", "")
                self._store("method_support", support)
            return StageResult(
                outputs={"run_evidence": self.run_module},
                facts={"evidence_verified": capsule.get("status") == "completed" and contract_check.get("status") != "blocked"},
                valid=capsule.get("status") == "completed",
                errors=[] if capsule.get("status") == "completed" else ["run capsule is not completed"],
                warnings=list(contract_check.get("blockers") or []),
            )

        def draft_claim(context: Dict[str, Any]) -> StageResult:
            run = context["state"].ports.get("run_evidence") or self.run_module or {}
            capsule = run.get("capsule") or {}
            evidence = run.get("evidence") or {}
            draft = run.get("claim_draft_record") or _claim_draft(capsule, evidence, request.run_dataset or str(capsule.get("dataset_id") or "unknown"))
            run["claim_draft_record"] = draft
            self._store("run", run)
            return StageResult(outputs={"claim_draft": draft})

        def sign(context: Dict[str, Any]) -> StageResult:
            claim = read_json(Path(context["approval"]))
            if not isinstance(claim, dict) or claim.get("status") != "supported" or not claim.get("evidence_refs"):
                return StageResult(valid=False, errors=["claim approval must be supported and reference an EA"])
            reason = str(claim.get("human_reason") or "")
            if "[delegated:autopilot]" in reason:
                return StageResult(valid=False, errors=["delegated autopilot signature is not a human S5b approval"])
            ea_id = str((self.run_module or {}).get("evidence", {}).get("artifact_id") or "")
            if ea_id and ea_id not in claim["evidence_refs"]:
                return StageResult(valid=False, errors=["claim evidence_refs do not match the current EA"])
            return StageResult(outputs={"claim_record": claim}, facts={"claim_signed": True})

        def figure(context: Dict[str, Any]) -> StageResult:
            from .modules.figure import build_result_figure

            run = context["state"].ports.get("run_evidence") or self.run_module or {}
            if run.get("result_figure"):
                return StageResult(outputs={"figure_manifest": run["result_figure"].get("manifest") or {}})
            capsule = run.get("capsule") or {}
            evidence = run.get("evidence") or {}
            result = build_result_figure(
                capsule,
                Path(str((run.get("paths") or {}).get("capsule") or "")).parent,
                [str(evidence.get("artifact_id") or "")],
                figure_id=run_id + "-result",
            )
            run["result_figure"] = result
            self._store("run", run)
            return StageResult(outputs={"figure_manifest": result.get("manifest") or {}})

        def manuscript(context: Dict[str, Any]) -> StageResult:
            state = context["state"]
            corpus = state.ports.get("source_corpus") or {}
            claim = state.ports.get("claim_record") or {}
            figure = state.ports.get("figure_manifest") or {}
            protocol = state.ports.get("study_protocol") or {}
            design = self.design or _design_from_payload(state.ports.get("protocol_draft") or {})
            spans = self.literature.spans if self.literature else _spans_from_payload(corpus)
            candidates = list(self.idea.candidates) if self.idea else _idea_cards(state.ports.get("candidate_hypotheses") or {})
            result = self.runner._agent("paper").run(
                PaperRequest(
                    topic=request.topic,
                    language=request.language,
                    venue_type=request.venue_type,
                    evidence_refs=[item.get("span_id") for item in (corpus.get("spans") or [])[:4] if item.get("span_id")],
                    spans=spans,
                    literature_brief=self.literature.brief if self.literature else None,
                    synthesis=self.modules.get("synthesis") or state.ports.get("evidence_map"),
                    idea_candidates=candidates,
                    design=design,
                    claim_refs=[str(claim.get("claim_id") or "")] if claim else [],
                    protocol_refs=[str(protocol.get("protocol_id") or "")] if protocol else [],
                    claim_statements=[str(claim.get("statement") or "")] if claim else [],
                    claim_assertions=list(claim.get("assertions") or []),
                    result_figure_refs=[str(figure.get("figure_id") or "")] if figure else [],
                    fixture_mode=bool(getattr(self.runner.retriever or FixtureRetriever(), "fixture_mode", False)),
                    run_summary={
                        "status": (self.run_module or {}).get("status", ""),
                        "run_id": (self.run_module or {}).get("capsule", {}).get("run_id", ""),
                        "security_assessment": self.modules.get("security_assessment") if request.security_domain else None,
                    },
                    method_context=self._context("draft_manuscript"),
                    research_frame=self.modules.get("research_frame"),
                )
            )
            payload = asdict(result)
            self._store("paper", payload)
            return StageResult(
                outputs={"manuscript_draft": payload},
                facts={"manuscript_ready": result.status == "ready"},
                warnings=list(result.warnings),
            )

        def audit(context: Dict[str, Any]) -> StageResult:
            paper = self.modules.get("paper") or context["state"].ports.get("manuscript_draft") or {}
            bundle = build_manuscript(
                paper=paper,
                literature=self.modules.get("literature") or {},
                bibliography=self.modules.get("bibliography"),
                topic=request.topic,
                language=request.language,
                venue_type=request.venue_type,
                context={"claim_statements": [str((context["state"].ports.get("claim_record") or {}).get("statement") or "")]},
            )
            self.manuscript_bundle = bundle
            audit = bundle.get("audit") or {}
            self._store("manuscript_audit", audit)
            research_frame = self.modules.get("research_frame") or {}
            if research_frame:
                from .manuscript import render_manuscript_markdown

                manuscript_text = render_manuscript_markdown(bundle.get("manuscript") or {})
                if request.security_domain:
                    from .security_research import iterate_after_review, review_security_research

                    review = review_security_research(research_frame, manuscript_text, self.modules.get("security_assessment"))
                    iteration = iterate_after_review(research_frame, review)
                else:
                    from .research_frame_review import iterate_frame_after_review, review_research_frame

                    review = review_research_frame(research_frame, manuscript_text)
                    iteration = iterate_frame_after_review(research_frame, review)
                self._store("research_review", review)
                self._store("research_frame_iteration", iteration)
            return StageResult(
                outputs={"manuscript_binding": bundle},
                facts={"manuscript_ready": audit.get("status") == "ready_for_human_review", "submission_ready": False},
            )

        return {
            "retrieve_sources": retrieve,
            "synthesize_sources": synthesize,
            "frame_hypothesis": hypothesis,
            "select_hypothesis": select,
            "design_study": design,
            "freeze_protocol": freeze,
            "collect_evidence": collect,
            "draft_claim": draft_claim,
            "sign_claim": sign,
            "render_figure": figure,
            "draft_manuscript": manuscript,
            "audit_manuscript": audit,
        }

    def _gates(self, plan: Any, receipt: Any) -> List[Dict[str, str]]:
        activity_by_gate = {node.gate: node.activity_id for node in plan.nodes if node.human and node.gate}
        q0 = self.modules.get("q0") or {"status": "not_applicable", "reason": "literature activity not included"}
        gates: List[Dict[str, str]] = [q0]
        for gate_name in ("G1", "G2"):
            activity = activity_by_gate.get(gate_name)
            if not activity:
                gates.append({"gate": gate_name, "status": "not_applicable", "reason": "activity not required by this process"})
            elif activity in receipt.completed:
                gates.append({"gate": gate_name, "status": "pass", "reason": "human approval artifact validated"})
            else:
                gates.append({"gate": gate_name, "status": "needs_human", "reason": "workflow waiting for " + gate_name})
        has_ea = "run_evidence" in receipt.state.ports
        has_claim = "claim_record" in receipt.state.ports
        gates.append({
            "gate": "S5",
            "status": "pass" if has_ea and has_claim else "needs_human" if has_ea else "not_applicable",
            "reason": "run evidence and human-signed claim are both required",
        })
        gates.extend([
            {"gate": "G3", "status": "blocked", "reason": "dynamic workflow does not create Closure; paper remains provisional"},
            {"gate": "G5", "status": "blocked", "reason": "Closure/signature/export remain CLI-only"},
        ])
        return gates

    def run(self) -> Any:
        from .pipeline import PipelineResult, _method_execution_contexts

        request = self.request
        if request.study_dataset:
            raise WorkflowError("dynamic workflow does not register the search-study arm; use the classic pipeline")
        if request.grant_scheme:
            self._warn("dynamic workflow does not register the grant arm; use the classic pipeline for grant output")
        if request.adaptive_retrieval:
            self._warn("dynamic workflow uses its own bounded coverage loop; adaptive_retrieval is ignored")
        method_selection = None
        method_id = request.method_id or "unbound"
        if method_id == "auto":
            recommendation = recommend_methods(request.topic)
            method_id = recommendation["proposed"] or "unbound"
            method_selection = {
                "mode": "auto",
                "status": recommendation["status"],
                "proposed": recommendation["proposed"],
                "candidates": recommendation["candidates"],
                "needs_human": True,
                "boundary": "advisory selection; workflow still requires explicit method/gates",
            }
        run_id = self.runner._run_id(request.run_id)
        if request.security_domain:
            from .security_research import compile_security_research

            frame = compile_security_research(
                request.security_domain,
                request.topic,
                Path(request.security_input),
                Path(request.security_authorization),
                run_id,
            )
            self.modules["research_frame"] = frame
            self.modules["frontier_plan"] = frame.get("frontier_plan")
            self.modules["research_blueprint"] = frame.get("blueprint")
            self.modules["frontier_review"] = {
                "source": "security_research_frame",
                "candidate_id": frame.get("selected_candidate_id"),
                "problem_space": frame.get("problem_space"),
                "solution_space": frame.get("solution_space"),
                "idea_candidates": frame.get("idea_candidates"),
                "fixture_mode": frame.get("fixture_mode"),
                "boundary": "advisory composition; S1 span grounding and human G1 are still required",
            }
            self._warn("security research frame compiled; candidate requires human G1")
        elif request.frontier_context and isinstance(request.frontier_context.get("plan"), dict):
            from .research_frame_review import compile_frame_from_frontier_selection

            frame = compile_frame_from_frontier_selection({
                "selection": {"candidate_id": request.frontier_context.get("candidate_id")},
                "plan": request.frontier_context["plan"],
                "blueprint": request.frontier_context.get("blueprint"),
            })
            self.modules["research_frame"] = frame
            self.modules["frontier_plan"] = frame.get("frontier_plan")
            self.modules["research_blueprint"] = frame.get("blueprint")
            self._warn("frontier research frame compiled; candidate requires human G1")
        model = load_process_model()
        state = self._initial_state(method_id)
        plan = compile_workflow(
            method_id, state, process_model=model,
            max_cycles=int(request.workflow_max_cycles),
        )
        if (request.run_dataset or request.run_dir or request.security_domain) and not any(node.activity_id == "collect_evidence" for node in plan.nodes):
            self._warn("run inputs were supplied but this process does not include evidence collection; they are not executed")
        if method_id != "unbound":
            try:
                self.modules["composition_plan"] = pipeline_stage_plan(method_id)
                self.method_contexts = _method_execution_contexts(method_id)
                self.modules["method_contexts"] = self.method_contexts
            except Exception as exc:
                self._warn("method context unavailable: %s" % exc)
        if method_selection:
            self.modules["method_selection"] = method_selection
        self.modules["resolved_method_id"] = method_id
        self.modules["workflow_plan"] = plan.to_dict()
        approvals: Dict[str, Any] = {}
        if request.g1_decision_file:
            approvals["G1"] = request.g1_decision_file
        if request.protocol_file:
            approvals["G2"] = request.protocol_file
        if request.claim_file and "[delegated:autopilot]" not in str(read_json(Path(request.claim_file)).get("human_reason") or ""):
            approvals["S5b"] = request.claim_file
        receipt = execute_workflow(
            plan,
            self._handlers(method_id, run_id),
            approvals=approvals,
            state=state,
            max_workers=int(request.workflow_max_workers),
        )
        self.modules["workflow_receipt"] = receipt.to_dict()
        self.modules["workflow_events"] = receipt.events
        included = {node.activity_id for node in plan.nodes}
        if "retrieve_sources" not in included:
            self._store("literature", asdict(skipped_literature(run_id + "-lit")))
        if "frame_hypothesis" not in included:
            self._store("idea", asdict(skipped_idea(run_id + "-idea")))
        if "design_study" not in included:
            self._store("experiment", asdict(skipped_design(run_id + "-design")))
        if "draft_manuscript" not in included:
            self._store("paper", asdict(skipped_paper(request.topic)))
        if "render_figure" not in included:
            self._store("figure", NullFigure(run_id + "-figure").to_dict())
        gates = self._gates(plan, receipt)
        if receipt.status == "needs_human":
            status = "needs_human"
            stopped_at = next((node.gate for node in plan.nodes if node.activity_id in receipt.blocked and node.gate), "workflow")
        elif receipt.status == "completed":
            paper_status = self.modules.get("paper", {}).get("status")
            status = "draft_ready" if paper_status == "ready" else "needs_evidence" if paper_status not in (None, "not_applicable") else "needs_human"
            stopped_at = "evidence_binding" if status == "needs_evidence" else ""
            if not plan.profile.get("empirical_closure") and status == "needs_evidence":
                self._warn("non-statistical process has no Claim/Closure path; manuscript remains needs_evidence")
        else:
            status = "blocked"
            stopped_at = "workflow"
        self._warn("dynamic workflow status=%s stop=%s; Claim/Closure/gates remain external" % (receipt.status, receipt.stop_reason))
        for item in plan.unsupported:
            self._warn("workflow unsupported port %s required by %s" % (item["port"], item["activity"]))
        seen: set = set()
        phase_by_slot = {
            "S0": "composition", "S1": "literature", "S1b": "literature",
            "S2-S3": "idea", "S4": "experiment", "S5": "run", "S5b": "run",
            "S6": "figure", "S8-S12": "paper", "S13-S16": "closure", "META": "composition",
        }
        for event in receipt.events:
            activity = str(event.get("activity") or "")
            phase = phase_by_slot.get(str(event.get("stage") or ""), "composition")
            if activity and activity not in seen:
                self.runner._emit("stage_start", phase, "workflow " + activity)
                seen.add(activity)
            kind = "stage_end" if event.get("kind") in ("stage_complete", "stage_reused") else "workflow_event"
            self.runner._emit(kind, phase, str(event.get("reason") or ""), event)
        spec_versions = {key: spec.version for key, spec in self.runner.specs.items()}
        spec_versions["workflow"] = self.runner.store.load("workflow").version
        return PipelineResult(
            run_id=run_id,
            topic=request.topic,
            status=status,
            fixture_mode=bool(getattr(self.runner.retriever or FixtureRetriever(), "fixture_mode", False)),
            modules=self.modules,
            gates=gates,
            warnings=self.warnings,
            spec_versions=spec_versions,
            evidence_packages=summarize_evidence_packages(self.modules, gates),
            flow_mode=request.flow_mode,
            stopped_at=stopped_at,
            manuscript=self.manuscript_bundle.get("manuscript") if self.manuscript_bundle else None,
            manuscript_audit=self.manuscript_bundle.get("audit") if self.manuscript_bundle else None,
            argument_ledger=self.manuscript_bundle.get("argument_ledger") if self.manuscript_bundle else None,
            claim_registry=self.manuscript_bundle.get("claim_registry") if self.manuscript_bundle else None,
            literature_ledger=self.source_ledger,
            design_audit=self.design_audit_result,
            idea_review=self.idea_review_result,
            run_contract=self.run_contract_result,
            run_contract_check=self.run_contract_check_result,
            events=list(self.runner._events),
        )


def run_dynamic_pipeline(runner: Any, request: Any) -> Any:
    return DynamicPipelineRunner(runner, request).run()
