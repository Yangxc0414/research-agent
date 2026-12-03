"""S4 experiment design: produce a pre-registration-shaped design card."""

import hashlib
import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..contracts import seed_count, ExperimentDesign, ProtocolCard
from ..flow import design_sha256
from ..models import ModelRequiredError
from ..specs import ModuleSpec


class ExperimentError(RuntimeError):
    pass


# S5 executes a metric identifier. The designer is asked to emit one, but output
# wobbles run to run, so a description is deterministically normalised back to an
# identifier before the draft is frozen into a design card.
_METRIC_ALIASES = (
    ("f1", ("f1", "f-measure", "f measure")),
    ("fpr", ("fpr", "false positive", "false-positive", "false alarm")),
    ("precision", ("precision",)),
    ("recall", ("recall", "true positive rate", "tpr", "sensitivity")),
    ("accuracy", ("accuracy",)),
    ("auc", ("auc", "area under")),
    ("error_rate", ("error rate", "error-rate")),
    ("detection_rate", ("detection rate", "detection-rate")),
    ("mutation_score", ("mutation score", "mutation-score")),
)


def normalise_metric_identifier(text: str) -> str:
    """Map a metric description onto the identifier S5 will compute, or ''."""
    lowered = str(text or "").lower()
    for identifier, aliases in _METRIC_ALIASES:
        for alias in aliases:
            if alias in lowered:
                return identifier
    return ""


@dataclass
class ExperimentRequest:
    question: str
    hypothesis: str = ""
    baseline: str = ""
    primary_metric: str = ""
    controls: List[str] = field(default_factory=list)
    seeds: int = 3
    budget: str = ""
    evidence_refs: List[str] = field(default_factory=list)
    evidence: List[Dict[str, str]] = field(default_factory=list)
    precedents: List[Dict[str, str]] = field(default_factory=list)
    language: str = "zh"
    idea_id: str = ""
    run_id: str = ""
    method_context: Optional[Dict[str, Any]] = None


ExperimentDesigner = Callable[[Dict[str, Any]], Optional[Dict[str, Any]]]


class ExperimentDesignAgent:
    module_id = "experiment"

    def __init__(
        self,
        spec: ModuleSpec,
        designer: Optional[ExperimentDesigner] = None,
        strict_model: bool = False,
    ):
        if spec.id != self.module_id:
            raise ExperimentError("spec id must be 'experiment'")
        self.spec = spec
        self.designer = designer
        self.strict_model = strict_model

    def _run_id(self, provided: str) -> str:
        if provided:
            return provided
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        return "DESIGN-%s-%s" % (stamp, uuid.uuid4().hex[:6])

    @staticmethod
    def _is_missing(value: Any) -> bool:
        text = str(value or "").strip()
        return not text or text in ("待人工补全", "待补全", "TODO", "TBD")

    def _designer_payload(self, request: ExperimentRequest, current: Dict[str, Any]) -> Dict[str, Any]:
        payload = {
            "question": request.question,
            "language": request.language,
            "current": current,
            "evidence": [
                {
                    "ref": item.get("ref", ""),
                    "section": item.get("section", ""),
                    "text": str(item.get("text", ""))[:500],
                }
                for item in request.evidence[:20]
            ],
            # What neighbouring papers actually measured, on which data, against
            # which baselines. The designer must anchor its metric/dataset/baseline
            # choices here instead of inventing generic template text.
            "experiment_precedents": list(request.precedents),
        }
        if isinstance(request.method_context, dict):
            payload["method_context"] = request.method_context
        return payload

    def _apply_model_draft(
        self,
        draft: Dict[str, Any],
        current: Dict[str, Any],
        allow_replace: tuple = (),
    ) -> Dict[str, Any]:
        accepted: Dict[str, Any] = {}
        for key in ("hypothesis", "baseline", "primary_metric", "budget"):
            if key not in allow_replace and not self._is_missing(current.get(key)):
                continue
            value = str(draft.get(key) or "").strip()
            if 3 <= len(value) <= 600:
                accepted[key] = value
        if not current.get("controls") or "controls" in allow_replace:
            raw_controls = draft.get("controls")
            if isinstance(raw_controls, list):
                controls = [
                    str(item).strip()[:200]
                    for item in raw_controls
                    if str(item).strip()
                ][:5]
                if controls:
                    accepted["controls"] = controls
        return accepted

    @staticmethod
    def _metric_looks_like_identifier(value: str) -> bool:
        text = (value or "").strip()
        if not text:
            return True
        if len(text) > 48 or " " in text or text.endswith("."):
            return False
        return not any(mark in text for mark in (",", ";", "：", ":", "。", "，"))

    @staticmethod
    def _budget_looks_specified(value: str) -> bool:
        text = (value or "").strip()
        if not text:
            return True
        low = text.lower()
        if any(mark in low for mark in ("not specified", "unspecified", "tbd", "to be decided", "待定")):
            return False
        return any(char.isdigit() for char in text)

    def run(self, request: ExperimentRequest) -> ExperimentDesign:
        if self.spec.status in ("revoked", "deprecated"):
            raise ExperimentError("module spec status is %s; refusing to run" % self.spec.status)
        if request.language not in ("zh", "en"):
            raise ExperimentError("language must be zh or en")
        warnings = [
            "design draft only; G2 must be signed by a human",
            "no run, no metric, no Claim is produced by this module",
        ]
        hypothesis = request.hypothesis
        baseline = request.baseline
        primary_metric = request.primary_metric
        budget = request.budget
        controls = list(request.controls)
        model_fields: List[str] = []

        current = {
            "hypothesis": hypothesis,
            "baseline": baseline,
            "primary_metric": primary_metric,
            "controls": controls,
            "budget": budget,
        }
        missing_before = [
            key for key, value in current.items()
            if self._is_missing(value) and key != "controls"
        ]
        if not controls:
            missing_before.append("controls")
        # An upstream field that exists but is not executable blocks the design just
        # as much as an empty one: a metric sentence S5 cannot compute, or a budget
        # with no number, cannot be frozen at G2. Let the designer redraft exactly
        # those fields and say so — the replacement still needs human confirmation.
        allow_replace = set()
        if budget and not self._budget_looks_specified(budget):
            allow_replace.add("budget")
        if primary_metric and not self._metric_looks_like_identifier(primary_metric):
            allow_replace.add("primary_metric")
        missing_before.extend(sorted(allow_replace))
        if self.strict_model and self.designer is None and missing_before:
            raise ModelRequiredError("strict experiment mode requires a model designer")
        if self.designer is not None and missing_before and not request.evidence:
            # Span-only invariant: an ungrounded design request would only invite invention.
            warnings.append(
                "experiment designer skipped: no span-level evidence to ground a model design"
            )
        if self.designer is not None and missing_before and request.evidence:
            try:
                draft = self.designer(self._designer_payload(request, current))
            except Exception as exc:
                if isinstance(exc, ModelRequiredError):
                    raise
                if self.strict_model:
                    raise ModelRequiredError(
                        "experiment designer failed: %s" % type(exc).__name__
                    )
                draft = None
                warnings.append("experiment designer failed: %s" % type(exc).__name__)
            if isinstance(draft, dict):
                accepted = self._apply_model_draft(draft, current, allow_replace=tuple(allow_replace))
                model_fields = sorted(accepted)
                hypothesis = accepted.get("hypothesis", hypothesis)
                baseline = accepted.get("baseline", baseline)
                primary_metric = accepted.get("primary_metric", primary_metric)
                budget = accepted.get("budget", budget)
                controls = list(accepted.get("controls", controls))
                replaced = sorted(set(accepted) & allow_replace)
                if replaced:
                    warnings.append(
                        "upstream field(s) %s were not executable and were redrafted from "
                        "corpus precedents; the replacement requires human confirmation"
                        % ", ".join(replaced)
                    )
                # Deterministic fallbacks: the model may still return prose where an
                # identifier belongs, or re-echo the unmeasurable upstream budget.
                if primary_metric and not self._metric_looks_like_identifier(primary_metric):
                    identifier = normalise_metric_identifier(primary_metric)
                    if identifier:
                        warnings.append(
                            "primary_metric normalised from description to identifier '%s'; "
                            "human confirmation still required" % identifier
                        )
                        primary_metric = identifier
                if budget and not self._budget_looks_specified(budget):
                    arms = len(controls) + 1
                    budget = "%d seeds x %d arms; dataset per precedent spans; human confirmation required" % (
                        max(1, int(request.seeds)),
                        arms,
                    )
                    warnings.append(
                        "budget fell back to the deterministic seeds x arms form; it states "
                        "real run counts only and still needs human confirmation"
                    )
                if model_fields:
                    warnings.append(
                        "model-drafted fields require human confirmation: "
                        + ", ".join(model_fields)
                    )
                elif self.strict_model:
                    raise ModelRequiredError(
                        "experiment designer returned no usable fields"
                    )
            else:
                if self.strict_model:
                    raise ModelRequiredError("experiment designer returned no usable draft")
                warnings.append("experiment designer returned no usable draft")

        required = {
            "hypothesis": hypothesis,
            "baseline": baseline,
            "primary_metric": primary_metric,
            "budget": budget,
        }
        missing = [key for key, value in required.items() if self._is_missing(value)]
        if missing:
            warnings.append("missing pre-registration fields: " + ", ".join(missing))
        if not controls:
            warnings.append("no negative/positive control supplied")
        if self.strict_model and (missing or not controls):
            raise ModelRequiredError(
                "experiment designer did not produce a complete pre-registration draft"
            )
        seeds = max(1, int(request.seeds))
        if seeds < 3:
            warnings.append("fewer than 3 seeds; variance/CI will be weak")
        # S5 executes a metric identifier, not a sentence. A model (or a human) may fill
        # primary_metric with a description; the draft stays usable as prose but cannot be
        # executed, so say so instead of letting design.required pass on "non-empty".
        if primary_metric and not self._metric_looks_like_identifier(primary_metric):
            warnings.append(
                "primary_metric is a description, not a metric identifier: "
                + repr(str(primary_metric)[:60])
                + "; name the metric S5 will compute (e.g. accuracy, r2, mutation_score)"
            )
        if request.precedents:
            warnings.append(
                "design grounded in %d experiment precedent span(s) from the retrieved corpus; "
                "precedents are advisory, not evidence" % len(request.precedents)
            )
        else:
            warnings.append(
                "corpus yielded no dataset/metric/protocol precedent spans; the "
                "design choice is unanchored and needs extra human scrutiny at G2"
            )
        if budget and not self._budget_looks_specified(budget):
            warnings.append(
                "budget does not state a measurable budget: "
                + repr(str(budget)[:60])
                + "; give seeds x evaluations or a numeric cap, or mark it explicitly as unspecified"
            )
        stopping_rule = "预注册后由人冻结；主指标、样本量、停止条件不得事后修改"
        if isinstance(request.method_context, dict):
            method_rule = str((request.method_context.get("iteration_rule") or {}).get("detail") or "").strip()
            if method_rule:
                stopping_rule = method_rule + "；" + stopping_rule
            warnings.append(
                "method_context=%s:%s sha256=%s" % (
                    request.method_context.get("method", "?"),
                    request.method_context.get("stage", "?"),
                    request.method_context.get("context_sha256", ""),
                )
            )
        status = "ready_for_g2" if not missing and controls and not model_fields else "needs_human"
        if model_fields:
            warnings.append(
                "model-drafted design stays needs_human until a human confirms it; no automatic G2"
            )
        if self.spec.status != "active":
            warnings.append("spec status=%s; development-only" % self.spec.status)
        return ExperimentDesign(
            design_id=self._run_id(request.run_id),
            question=request.question,
            hypothesis=hypothesis or "待人工补全",
            baseline=baseline or "待人工补全",
            primary_metric=primary_metric or "待人工补全",
            controls=controls,
            seeds=seeds,
            budget=budget or "待人工补全",
            stopping_rule=stopping_rule,
            evidence_refs=list(request.evidence_refs),
            status=status,
            warnings=warnings,
            idea_id=request.idea_id,
        )

    def freeze_design(
        self,
        design: Dict[str, Any],
        limitation: str,
        human_reason: str,
        output_dir: Path,
    ) -> Dict[str, Any]:
        """Freeze the design before S5; does not require a RunCapsule."""
        if design.get("status") != "ready_for_g2":
            raise ExperimentError("design must be ready_for_g2 before freezing")
        if not limitation.strip() or not human_reason.strip():
            raise ExperimentError("limitation and human_reason are required for G2")
        design_hash = design_sha256(design)
        card = ProtocolCard(
            protocol_id="PROT-" + uuid.uuid4().hex[:10],
            design_sha256=design_hash,
            capsule_sha256="",
            hypothesis=str(design.get("hypothesis", "")),
            baseline=str(design.get("baseline", "")),
            primary_metric=str(design.get("primary_metric", "")),
            controls=list(design.get("controls", [])),
            seeds=seed_count(design.get("seeds", 0)),
            limitation=limitation.strip(),
            human_reason=human_reason.strip(),
            status="frozen",
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        path = output_dir / "protocol-card.json"
        with open(str(path), "w", encoding="utf-8", newline="\n") as handle:
            json.dump(asdict(card), handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        return {"protocol": asdict(card), "path": str(path), "design_sha256": design_hash}

    def freeze(
        self,
        design: Dict[str, Any],
        capsule_path: Path,
        limitation: str,
        human_reason: str,
        output_dir: Path,
    ) -> Dict[str, Any]:
        if design.get("status") != "ready_for_g2":
            raise ExperimentError("design must be ready_for_g2 before freezing")
        if not limitation.strip() or not human_reason.strip():
            raise ExperimentError("limitation and human_reason are required for G2")
        capsule_path = Path(capsule_path)
        if not capsule_path.is_file():
            raise ExperimentError("run capsule not found: " + str(capsule_path))
        capsule = json.loads(capsule_path.read_text(encoding="utf-8"))
        if capsule.get("status") != "completed":
            raise ExperimentError("run capsule must be completed before G2")
        design_sha = design_sha256(design)
        capsule_sha = hashlib.sha256(capsule_path.read_bytes()).hexdigest()
        card = ProtocolCard(
            protocol_id="PROT-" + uuid.uuid4().hex[:10],
            design_sha256=design_sha,
            capsule_sha256=capsule_sha,
            hypothesis=str(design.get("hypothesis", "")),
            baseline=str(design.get("baseline", "")),
            primary_metric=str(design.get("primary_metric", "")),
            controls=list(design.get("controls", [])),
            seeds=seed_count(design.get("seeds", 0)),
            limitation=limitation.strip(),
            human_reason=human_reason.strip(),
            status="frozen",
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        path = output_dir / "protocol-card.json"
        with open(str(path), "w", encoding="utf-8", newline="\n") as handle:
            json.dump(asdict(card), handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        return {"protocol": asdict(card), "path": str(path)}

