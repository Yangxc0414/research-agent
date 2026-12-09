import json
import re
from datetime import datetime
from pathlib import Path

from research_agent.models import GatewayStore, ModelGateway
from research_agent.models.gateway import GatewayModelPort
from research_agent.research_flow_expression import (
    draw_method_figure,
    load_reference_cards,
    review_rendered_paper,
)
from research_agent.research_flow_latex import (
    compile_working_latex,
    paper_latex_assets,
)
from research_agent.research_flow_writing import generate_preexperiment_paper


REPO = Path(__file__).resolve().parent
OUTPUT_ROOT = REPO.parent / "产出"
ARCHIVE = OUTPUT_ROOT / "RUN-20261204T122211Z-01abea"
OUTPUT = OUTPUT_ROOT / ("M5-01abea-" + datetime.now().strftime("%Y%m%d-%H%M%S"))


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def safe_evidence(contexts):
    excluded = re.compile(
        r"https?://|[<>{}`]|\b(?:payload|exploit|bypass|evasion|injection|command)\b",
        re.IGNORECASE,
    )
    relevant = re.compile(r"false positive|benign|traffic|evaluation|firewall", re.IGNORECASE)
    result = {}
    for reference, spans in contexts.items():
        selected = []
        for span in spans:
            sentences = re.split(r"(?<=[.!?])\s+", span.get("text", ""))
            usable = [
                sentence.strip()
                for sentence in sentences
                if 30 <= len(sentence.strip()) <= 320
                and relevant.search(sentence)
                and not excluded.search(sentence)
            ]
            if usable:
                selected.append({"text": " ".join(usable[:2])})
            if len(selected) == 3:
                break
        result[reference] = selected
    return result


def main():
    state = load(ARCHIVE / "research-session.json")
    stages = {item["id"]: item for item in state["stages"]}

    def artifact(stage):
        return load(ARCHIVE / stages[stage]["artifact_ref"]["path"])

    choice = state["decisions"]["problem"]
    card = next(
        item for item in artifact("problem")["frame"]["problem_space"]["problems"]
        if item["id"] == choice["problem_id"]
    )
    problem = dict(card, problem_stage=choice["problem_stage"])
    solution = next(
        item for item in artifact("radar")["technical_combinations"]
        if item["proposal_id"] == state["decisions"]["plan"]["proposal_id"]
    )
    matrix = artifact("experiment")["matrix"]
    plan = load(ARCHIVE / state["input_refs"]["experiment_plan"]["path"])
    receipt = artifact("method")["receipt"]

    method_facts = {
        "code_sha256": receipt["code_sha256"],
        "archive_status": "Historical method description, not a new platform attestation.",
        "method": [
            "Define subgroup boundaries from training-side evidence only.",
            "Use fixed offline decisions on a separate benign holdout.",
            "Compare pooled and stratified false-positive summaries on the same decisions.",
            "Report subgroup counts, false-positive rates, coverage, and dispersion.",
            "Provide diagnostic evidence for human review without changing deployed rules.",
        ],
    }
    method_brief = {
        "mechanism": "Offline stratified auditing of defensive decisions on benign traffic.",
        "components": ["Training-side strata", "Fixed benign holdout", "Pooled and stratified reports"],
    }

    store = GatewayStore(REPO / "runtime_data" / "model_gateway.json")
    gateway = ModelGateway(store, timeout=180, max_retries=1)
    profile_id = store.bindings["paper"]
    provider = store.provider(store.profile(profile_id).provider_id)
    key = load(REPO / "runtime_data" / "m5-local.json")["CUSTOM_MODEL_API_KEY"]
    gateway.keys.set(provider.provider_id, key)

    class ArchivePaperModel(GatewayModelPort):
        def complete(self, messages, json_mode=True):
            try:
                payload = json.loads(messages[-1]["content"])
            except (TypeError, ValueError):
                payload = None
            task = payload.get("task") if isinstance(payload, dict) else None
            if task:
                print(task, payload.get("section_id", ""), flush=True)
                if "problem" in payload:
                    payload["problem"] = {
                        "statement": "Can pooled summaries hide false-positive concentration on benign traffic?"
                    }
                if "solution" in payload:
                    payload["solution"] = method_brief
                if "contexts" in payload:
                    payload["contexts"] = safe_evidence(payload["contexts"])
                for field in ("input_coverage", "entry_code", "code_excerpts"):
                    payload.pop(field, None)
                if "experiment_plan" in payload:
                    registered = payload["experiment_plan"]
                    payload["experiment_plan"] = {
                        field: registered[field]
                        for field in ("rq_ids", "methods", "datasets", "metrics", "seeds", "budget_seconds")
                    }
                messages = [dict(item) for item in messages]
                messages[-1]["content"] = json.dumps(payload, ensure_ascii=False)
                messages[0]["content"] += (
                    "\nDescribe defensive offline evaluation in English. "
                    "Do not request source code or include payloads, evasion guidance, "
                    "or operational attack details. Do not claim measured results."
                )
            reply = super().complete(messages, json_mode=json_mode)
            if task == "paper_outline":
                (OUTPUT / "outline.json").write_text(reply, encoding="utf-8")
            return reply

    def draw(language):
        return draw_method_figure(
            OUTPUT / "drawing",
            OUTPUT_ROOT / "dsh-credentials.patch.yml",
            method_brief,
            method_facts,
            language,
        )

    OUTPUT.mkdir()
    print("输出目录:", OUTPUT, flush=True)
    model = ArchivePaperModel(gateway, profile_id)
    try:
        paper = generate_preexperiment_paper(
            "Defensive False-Positive Auditing with Stratified Shadow Decisions",
            problem,
            solution,
            matrix,
            plan,
            layout={"language": "en", "target_pages": 10},
            model=model,
            method_facts=method_facts,
            reference_cards=load_reference_cards(),
            figure_builder=draw,
        )
        (OUTPUT / "paper.md").write_text(paper["markdown"], encoding="utf-8")
        (OUTPUT / "paper.tex").write_text(paper["latex"], encoding="utf-8")
        assets = tuple(paper_latex_assets(paper))
        for name, content in assets:
            (OUTPUT / name).write_bytes(content)
        pdf = compile_working_latex(paper["latex"], assets)
        (OUTPUT / "paper.pdf").write_bytes(pdf)
        save_json(OUTPUT / "layout-review.json", review_rendered_paper(paper, pdf, model))
    except Exception as exc:
        message = str(exc).replace(key, "[redacted]")
        raise SystemExit(f"M5 停止：{type(exc).__name__}: {message}") from None
    print("PDF:", OUTPUT / "paper.pdf")


if __name__ == "__main__":
    main()