#!/usr/bin/env python3
"""Debug a briefing locally: demo fixtures + grounding, or reload a stored run."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.demo_data import demo_evidence, demo_payload  # noqa: E402
from app.desk_constants import COMPETITOR_FIELDS  # noqa: E402
from app.desk_render import breadth_text  # noqa: E402
from app.grounding import assemble, decide_status  # noqa: E402
from app.store import open_store  # noqa: E402
from app.types import AgentResult, Brief  # noqa: E402

AGENTS = (
    "market-research",
    "competitor-intel",
    "customer-intel",
    "opportunity-analyst",
    "strategy-director",
)


def run_demo(brief: Brief) -> dict:
    evidence = demo_evidence(brief.market)
    results = {
        name: AgentResult(ok=True, output=demo_payload(name, brief, evidence)) for name in AGENTS
    }
    report = assemble(brief, evidence, results)
    status = decide_status(results, evidence)
    return {
        "status": status,
        "brief": {
            "market": brief.market,
            "industry": brief.industry,
            "idea": brief.idea,
            "mode": brief.mode,
            "execution": brief.execution,
        },
        "report": report,
        "usage": {"llm_calls": 0},
    }


def load_run(db_path: str, run_id: str, *, database_url: str = "") -> dict:
    snap = open_store(db_path=db_path, database_url=database_url).snapshot(run_id)
    if snap is None:
        raise SystemExit(f"Run not found: {run_id}")
    return snap


def _opportunity_line(idx: int, row: dict) -> str:
    title = row.get("title") or "(untitled)"
    summary = " ".join(str(row.get("summary") or "").split())
    breadth = breadth_text(row)
    suffix = f" ({breadth})" if breadth else ""
    if summary:
        return f"opportunity {idx}: {title} — {summary}{suffix}"
    score = row.get("score")
    if score is not None:
        return f"opportunity {idx}: score={score} — {title}{suffix}"
    return f"opportunity {idx}: {title}{suffix}"


def summarize(payload: dict) -> str:
    report = payload.get("report") or {}
    lines = [
        f"status: {payload.get('status', '?')}",
        f"market: {payload.get('market') or payload.get('brief', {}).get('market', '?')}",
        f"idea: {payload.get('idea') or payload.get('brief', {}).get('idea') or '(none)'}",
    ]
    strategy = report.get("strategy") or {}
    if strategy.get("product"):
        lines.append(f"strategy.product: {strategy['product']}")
    competitors = report.get("competitors") or []
    if competitors:
        for idx, row in enumerate(competitors, start=1):
            name = row.get("name") or "(unnamed)"
            lines.append(f"competitor {idx}.name: {name}")
            for key, _label in COMPETITOR_FIELDS:
                value = " ".join(str(row.get(key) or "").split())
                if value:
                    lines.append(f"competitor {idx}.{key}: {value}")
    else:
        lines.append("competitors: (none)")
    for idx, row in enumerate(report.get("opportunities") or [], start=1):
        lines.append(_opportunity_line(idx, row))
    for caveat in report.get("caveats") or []:
        lines.append(f"caveat: {caveat}")
    usage = payload.get("usage") or {}
    if "llm_calls" in usage:
        lines.append(f"llm_calls: {usage['llm_calls']}")
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Debug MarketMind briefing output without the web UI."
    )
    parser.add_argument(
        "idea",
        nargs="?",
        help="Idea string (required for idea mode unless --run-id is set)",
    )
    parser.add_argument("--market", default="UAE", help="Market name (default: UAE)")
    parser.add_argument(
        "--industry",
        default="cloud AI infrastructure",
        help="Industry (default: cloud AI infrastructure)",
    )
    parser.add_argument(
        "--mode",
        choices=("idea", "discover"),
        default="idea",
        help="Briefing mode (default: idea)",
    )
    parser.add_argument(
        "--execution",
        choices=("demo", "live"),
        default="demo",
        help="demo uses fixtures only; live is rejected here (use the API for live)",
    )
    parser.add_argument(
        "--run-id", metavar="ID", help="Load a finished run from SQLite instead of simulating demo"
    )
    parser.add_argument("--db", help=f"SQLite path (default: {Settings.from_env().db_path})")
    parser.add_argument("--json", action="store_true", help="Print full JSON")
    parser.add_argument(
        "--verbose", action="store_true", help="Include evidence titles in text output"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    settings = Settings.from_env()
    db_path = args.db or settings.db_path

    if args.run_id:
        payload = load_run(db_path, args.run_id, database_url=settings.database_url)
    else:
        if args.execution == "live":
            raise SystemExit(
                "This script only simulates demo fixtures. Use POST /api/runs for live execution."
            )
        idea = " ".join(args.idea.split()) if args.idea else None
        if args.mode == "idea" and not idea:
            raise SystemExit(
                "idea mode requires an idea string (positional) or use --mode discover"
            )
        if args.mode == "discover":
            idea = None
        brief = Brief(args.market.strip(), args.industry.strip(), idea, args.mode, "demo")
        payload = run_demo(brief)

    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    print(summarize(payload))
    if args.verbose:
        report = payload.get("report") or {}
        print("\n--- evidence ---")
        for row in report.get("evidence") or payload.get("evidence") or []:
            print(f"[{row.get('id')}] {row.get('title')}: {row.get('snippet', '')[:120]}…")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
