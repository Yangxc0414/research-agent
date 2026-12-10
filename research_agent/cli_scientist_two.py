"""CLI for the ScientistTwo-style autonomous research loop."""
import argparse
import json
from pathlib import Path

from .models import GatewayModelPort, GatewayStore, ModelGateway, SessionKeyStore
from .models.store import default_store_path
from .scientist_two import ScientistTwoConfig, ScientistTwoOrchestrator, set_execution_authorized
from .scientist_two_search import ArxivNoveltySearch
from .scientist_two_review import HttpReviewer, ReviewerRouter
from .storage import read_json


def _show(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _gateway():
    store = GatewayStore(default_store_path())
    return ModelGateway(store, SessionKeyStore(), timeout=600, max_retries=2)


def _model(gateway, profile_id):
    if not profile_id:
        raise ValueError("a model profile is required")
    if profile_id not in gateway.store.profiles:
        raise ValueError("unknown model profile: " + profile_id)
    return GatewayModelPort(gateway, profile_id)


def _role_profiles(values):
    result = {}
    for value in values or []:
        if "=" not in value:
            raise ValueError("--role-profile must be ROLE=PROFILE")
        role, profile = value.split("=", 1)
        role, profile = role.strip(), profile.strip()
        if not role or not profile:
            raise ValueError("--role-profile must be ROLE=PROFILE")
        result[role] = profile
    return result


def _reviewer_router(args):
    allowed = bool(args.allow_reviewer_network)
    in_distribution = HttpReviewer(args.in_distribution_reviewer_url, allow_network=allowed) if args.in_distribution_reviewer_url else None
    held_out = HttpReviewer(args.heldout_reviewer_url, allow_network=allowed) if args.heldout_reviewer_url else None
    return ReviewerRouter(in_distribution, held_out)


def _run(args):
    try:
        config = ScientistTwoConfig.from_dict(json.loads(args.config)) if args.config else {}
        config.update({"problem": args.problem, "repository_path": args.repository,
                       "subset_command": args.subset_command, "full_command": args.full_command,
                       "allow_execute": bool(args.allow_execute),
                       "input_token_price_per_million": args.input_token_price,
                       "output_token_price_per_million": args.output_token_price,
                       "vm_cost_per_hour": args.vm_hourly_cost,
                       "compile_pdf": bool(args.compile_pdf), "latex_compiler": args.latex_compiler,
                       "latex_template": args.latex_template,
                       "in_distribution_reviewer_url": args.in_distribution_reviewer_url,
                       "heldout_reviewer_url": args.heldout_reviewer_url,
                       "allow_reviewer_network": bool(args.allow_reviewer_network)})
        if args.frontier_context:
            context = read_json(Path(args.frontier_context))
            if not isinstance(context, (dict, list)):
                raise ValueError("frontier context must be a JSON object or list")
            config["frontier_context"] = context if isinstance(context, list) else [context]
        if args.benchmark_grid:
            grid = read_json(Path(args.benchmark_grid))
            if not isinstance(grid, list):
                raise ValueError("benchmark grid must be a JSON list")
            config["benchmark_grid"] = grid
        config = ScientistTwoConfig(**config)
        gateway = _gateway()
        model = _model(gateway, args.model_profile)
        role_profiles = dict(config.role_profiles)
        role_profiles.update(_role_profiles(args.role_profile))
        models = {role: _model(gateway, profile) for role, profile in role_profiles.items()}
        novelty_searcher = ArxivNoveltySearch(allow_network=bool(args.allow_novelty_search))
        set_execution_authorized(args.allow_execute)
        orchestrator = ScientistTwoOrchestrator(Path(args.output), config, model=model, models=models,
                                                novelty_searcher=novelty_searcher,
                                                reviewer_router=_reviewer_router(args), source_root=Path.cwd())
        state = orchestrator.run()
        _show({"run_id": state["run_id"], "status": state["status"], "current_stage": state["current_stage"],
               "best_idea": state.get("best_idea"), "integrity": state.get("integrity"),
               "state_path": str(orchestrator.run_dir / "scientist-two-state.json")})
        return 0 if state["status"] == "completed" else 2
    except (OSError, ValueError, RuntimeError) as exc:
        _show({"status": "failed", "error": str(exc)})
        return 2


def _resume(args):
    try:
        gateway = _gateway()
        model = _model(gateway, args.model_profile)
        role_profiles = _role_profiles(args.role_profile)
        models = {role: _model(gateway, profile) for role, profile in role_profiles.items()}
        novelty_searcher = ArxivNoveltySearch(allow_network=bool(args.allow_novelty_search))
        set_execution_authorized(args.allow_execute)
        orchestrator = ScientistTwoOrchestrator.resume(Path(args.output) / args.run_id, model=model, models=models,
                                                        novelty_searcher=novelty_searcher,
                                                        reviewer_router=_reviewer_router(args), source_root=Path.cwd())
        state = orchestrator.run()
        _show({"run_id": state["run_id"], "status": state["status"], "current_stage": state["current_stage"],
               "best_idea": state.get("best_idea"), "integrity": state.get("integrity"),
               "state_path": str(orchestrator.run_dir / "scientist-two-state.json")})
        return 0 if state["status"] == "completed" else 2
    except (OSError, ValueError, RuntimeError) as exc:
        _show({"status": "failed", "error": str(exc)})
        return 2


def _frontier(args):
    try:
        orchestrator = ScientistTwoOrchestrator.resume(Path(args.output) / args.run_id, source_root=Path.cwd())
        path = orchestrator.export_frontier_context()
        _show({"run_id": args.run_id, "frontier_context": str(path)})
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        _show({"status": "failed", "error": str(exc)})
        return 2


def _render(args):
    try:
        orchestrator = ScientistTwoOrchestrator.resume(Path(args.output) / args.run_id, source_root=Path.cwd())
        orchestrator.config.latex_compiler = args.latex_compiler
        orchestrator.config.latex_template = args.latex_template
        orchestrator._write_latex()
        receipt = orchestrator._render_pdf()
        _show(receipt)
        return 0 if receipt.get("ok") else 2
    except (OSError, ValueError, RuntimeError) as exc:
        _show({"status": "failed", "error": str(exc)})
        return 2


def _status(args):
    path = Path(args.output) / args.run_id / "scientist-two-state.json"
    state = read_json(path)
    if state is None:
        _show({"status": "missing", "path": str(path)})
        return 2
    _show(state)
    return 0


def add_scientist_two_parsers(sub: argparse._SubParsersAction):
    root = sub.add_parser("scientist-two", help="ScientistTwo-style autonomous research loop")
    commands = root.add_subparsers(dest="scientist_two_command", required=True)
    run = commands.add_parser("run", help="run the closed-loop research pipeline")
    run.add_argument("--problem", required=True)
    run.add_argument("--repository", required=True)
    run.add_argument("--subset-command", nargs="+", required=True)
    run.add_argument("--full-command", nargs="+", required=True)
    run.add_argument("--output", required=True)
    run.add_argument("--model-profile", required=True)
    run.add_argument("--role-profile", action="append", default=[], metavar="ROLE=PROFILE",
                     help="override the model profile for a role, e.g. coding=claude-code")
    run.add_argument("--config", default="")
    run.add_argument("--frontier-context", default="", help="JSON file containing previous best methods/results")
    run.add_argument("--benchmark-grid", default="", help="JSON list of dataset/command rows")
    run.add_argument("--allow-execute", action="store_true")
    run.add_argument("--input-token-price", type=float, default=0.0, help="USD per million input tokens")
    run.add_argument("--output-token-price", type=float, default=0.0, help="USD per million output tokens")
    run.add_argument("--vm-hourly-cost", type=float, default=0.0, help="USD per execution hour")
    run.add_argument("--compile-pdf", action="store_true", help="compile manuscript.tex with the local LaTeX toolchain")
    run.add_argument("--latex-compiler", default="pdflatex")
    run.add_argument("--latex-template", choices=("iclr-like", "scientisttwo"), default="iclr-like")
    run.add_argument("--allow-novelty-search", action="store_true",
                     help="allow arXiv novelty retrieval; titles and abstracts remain clue-only")
    run.add_argument("--in-distribution-reviewer-url", default="")
    run.add_argument("--heldout-reviewer-url", default="")
    run.add_argument("--allow-reviewer-network", action="store_true")
    run.set_defaults(func=_run)
    resume = commands.add_parser("resume", help="resume a persisted run and skip completed stages")
    resume.add_argument("--output", required=True)
    resume.add_argument("--run-id", required=True)
    resume.add_argument("--model-profile", required=True)
    resume.add_argument("--role-profile", action="append", default=[], metavar="ROLE=PROFILE")
    resume.add_argument("--allow-execute", action="store_true")
    resume.add_argument("--allow-novelty-search", action="store_true")
    resume.add_argument("--in-distribution-reviewer-url", default="")
    resume.add_argument("--heldout-reviewer-url", default="")
    resume.add_argument("--allow-reviewer-network", action="store_true")
    resume.set_defaults(func=_resume)
    frontier = commands.add_parser("frontier", help="export a run as frontier context for the next cycle")
    frontier.add_argument("--output", required=True)
    frontier.add_argument("--run-id", required=True)
    frontier.set_defaults(func=_frontier)
    render = commands.add_parser("render", help="compile an existing manuscript.tex to PDF")
    render.add_argument("--output", required=True)
    render.add_argument("--run-id", required=True)
    render.add_argument("--latex-compiler", default="pdflatex")
    render.add_argument("--latex-template", choices=("iclr-like", "scientisttwo"), default="iclr-like")
    render.set_defaults(func=_render)
    status = commands.add_parser("status", help="read a persisted run")
    status.add_argument("--output", required=True)
    status.add_argument("--run-id", required=True)
    status.set_defaults(func=_status)
