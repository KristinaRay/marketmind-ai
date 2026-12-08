from __future__ import annotations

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
BANNER_LIVE = "Live run. Figures that were not on the collected pages were withheld."


def banner_for(execution: str | None) -> str:
    if execution == "demo":
        return BANNER_DEMO
    if execution == "live":
        return BANNER_LIVE
    return ""


def idle_states() -> dict[str, str]:
    return {name: "idle" for name, _wide in ROSTER}
