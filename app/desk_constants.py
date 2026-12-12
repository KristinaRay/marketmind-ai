from __future__ import annotations

HISTORY_VISIBLE = 10
FEED_VISIBLE = 10

DEFAULT_BRIEF = {
    "market": "UAE",
    "industry": "cloud AI infrastructure",
    "idea": "Nebius competitors in the UAE",
    "mode": "idea",
    "execution": "live",
}

LABELS = {
    "orchestrator": "Orchestrator",
    "market-research": "Market research",
    "competitor-intel": "Competitor intelligence",
    "customer-intel": "Customer intelligence",
    "opportunity-analyst": "Opportunity analyst",
    "strategy-director": "Strategy director",
}

RESEARCH_ROSTER_AGENTS = frozenset(
    {"market-research", "competitor-intel", "customer-intel"},
)

ROSTER = (
    ("orchestrator", True),
    ("market-research", False),
    ("competitor-intel", False),
    ("customer-intel", False),
    ("opportunity-analyst", True),
    ("strategy-director", True),
)

STATE_TEXT = {
    "idle": "Idle",
    "running": "Working",
    "done": "Done",
    "failed": "Stopped",
    "skipped": "Skipped",
}

TERMINAL = frozenset({"complete", "partial", "failed"})

WAITING = '<p class="empty">Waiting for the team.</p>'

BANNER_DEMO = "Demo evidence. These cards are fixtures for the walkthrough."
BANNER_LIVE = "Live run."

# Competitor map card fields: (report key, display label).
COMPETITOR_FIELDS: tuple[tuple[str, str], ...] = (
    ("positioning", "Positioning"),
    ("pricing", "Pricing"),
    ("weakness", "Weakness"),
)


def banner_for(execution: str | None) -> str:
    if execution == "demo":
        return BANNER_DEMO
    if execution == "live":
        return BANNER_LIVE
    return ""


def idle_states() -> dict[str, str]:
    return {name: "idle" for name, _wide in ROSTER}


def idle_timings() -> dict[str, int]:
    return {name: 0 for name, _wide in ROSTER}


def idle_agent_usage() -> dict[str, dict[str, int]]:
    return {}


def format_agent_tokens(input_tokens: int | None, output_tokens: int | None) -> str:
    tokens_in = max(0, int(input_tokens or 0))
    tokens_out = max(0, int(output_tokens or 0))
    if tokens_in < 1 and tokens_out < 1:
        return ""

    def compact(count: int) -> str:
        if count >= 1_000_000:
            return f"{count / 1_000_000:.1f}M"
        if count >= 1000:
            return f"{count / 1000:.1f}k"
        return str(count)

    return f"{compact(tokens_in)} in · {compact(tokens_out)} out"


def format_agent_roster_detail(
    usage: dict[str, int] | None,
    duration_ms: int | None,
) -> str:
    parts: list[str] = []
    tokens = format_agent_tokens(
        (usage or {}).get("input_tokens"),
        (usage or {}).get("output_tokens"),
    )
    timing = format_agent_duration(duration_ms)
    if tokens:
        parts.append(tokens)
    if timing:
        parts.append(timing)
    return " · ".join(parts)


def format_agent_duration(duration_ms: int | None) -> str:
    if duration_ms is None or duration_ms < 1:
        return ""
    if duration_ms < 1000:
        return f"{duration_ms} ms"
    seconds = duration_ms / 1000
    if seconds < 60:
        return f"{seconds:.1f} s"
    minutes = int(seconds // 60)
    remainder = seconds % 60
    return f"{minutes}m {remainder:.0f}s"
