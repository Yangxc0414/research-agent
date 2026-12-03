"""CLI entry points for bounded six-stage execution and inspection."""

import argparse
import json
from pathlib import Path

from .research_flow import ResearchFlowService
from .research_flow_execution import execute_prepared, ingest_prepared


def _show(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _execute(args):
    try:
        receipt = execute_prepared(Path(args.project), args.run_id, args.purpose,
                                   args.plan_sha, allow_execute=args.allow_execute)
    except (OSError, ValueError) as exc:
        _show({"verified": False, "status": "refused", "error": str(exc)})
        return 2
    _show(receipt)
    return 0 if receipt.get("verified") is True else 2


def _ingest(args):
    receipt = ingest_prepared(Path(args.project), args.run_id, args.purpose)
    _show(receipt)
    return 0 if receipt.get("verified") is True else 2


def _status(args):
    service = ResearchFlowService(Path(args.project), source_root=Path.cwd())
    try:
        _show(service.get(args.run_id) if args.run_id else service.list())
    except (OSError, ValueError) as exc:
        _show({"status": "unavailable", "error": str(exc)})
        return 2
    finally:
        service.shutdown()
    return 0


def add_research_flow_parsers(sub: argparse._SubParsersAction):
    root = sub.add_parser("research-flow", help="six-task research execution; never signs or publishes")
    commands = root.add_subparsers(dest="research_flow_command", required=True)
    status = commands.add_parser("status", help="read the six-task project/session")
    status.add_argument("--project", required=True)
    status.add_argument("--run-id", default="")
    status.set_defaults(func=_status)
    for name, handler in (("execute", _execute), ("ingest", _ingest)):
        command = commands.add_parser(name, help="explicit local execution" if name == "execute" else "read-only receipt verification")
        command.add_argument("--project", required=True)
        command.add_argument("--run-id", required=True)
        command.add_argument("--purpose", choices=("validation", "confirmatory"), required=True)
        if name == "execute":
            command.add_argument("--plan-sha", required=True)
            command.add_argument("--allow-execute", action="store_true")
        command.set_defaults(func=handler)
