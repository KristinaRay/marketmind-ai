from pathlib import Path

from app.desk_constants import BANNER_DEMO, idle_states
from app.desk_render import (
    cite_name,
    evidence_html,
    opportunities_html,
    panels_html,
    status_html,
)
from streamlit.testing.v1 import AppTest

APP_PATH = str(Path(__file__).resolve().parents[1] / "ui" / "streamlit_app.py")


def _completed_desk() -> dict:
    return {
        "banner": BANNER_DEMO,
        "status": "Run complete.",
        "states": dict.fromkeys(idle_states(), "done"),
        "log": [("Orchestrator", "Finished")],
        "snap": {
            "status": "complete",
            "execution": "demo",
            "report": {
                "overview": [],
                "competitors": [],
                "pain_points": [],
                "opportunities": [],
                "strategy": None,
                "evidence": [],
                "caveats": [],
            },
            "usage": {
                "llm_calls": 1,
                "input_tokens": 10,
                "output_tokens": 20,
                "cost_usd": 0.0,
                "langsmith": "skipped",
                "latency_ms": 50,
            },
        },
    }


def test_completed_run_renders_without_empty_html_error():
    at = AppTest.from_file(APP_PATH)
    at.run()
    assert not at.exception
    assert any('<p class="status">The team has not started.' in el.body for el in at.html)

    at.session_state["desk"] = _completed_desk()
    at.run()
    assert not at.exception
    assert not any('<p class="status">' in el.body for el in at.html)


def test_failed_run_renders_status_message():
    desk = _completed_desk()
    desk["snap"]["status"] = "failed"
    desk["snap"]["error"] = "Upstream timeout"

    at = AppTest.from_file(APP_PATH)
    at.session_state["desk"] = desk
    at.run()
    assert not at.exception
    assert any('<p class="status">Upstream timeout</p>' in el.body for el in at.html)


def test_status_html_returns_empty_for_complete_and_blank_status():
    assert status_html("Run complete.", {"status": "complete"}) == ""
    assert status_html("   ", None) == ""
    assert status_html("Run failed.", {"status": "failed"}) == '<p class="status">Run failed.</p>'
    assert status_html("", {"status": "failed", "error": "Boom"}) == '<p class="status">Boom</p>'


def test_opportunities_html_renders_summary_and_breadth_without_scores():
    rows = [
        {
            "title": "Reserved GPU blocks",
            "segment": "Enterprises buying accelerator capacity",
            "summary": "Rising AI spend meets weeks-long quota approvals and missing self-serve APIs.",
            "domains": 3,
            "pillars": ["competitor", "customer", "market"],
            "evidence_ids": ["e1"],
        }
    ]
    by_id = {"e1": {"id": "e1", "title": "Trade briefing", "url": "https://example.test/a"}}
    rendered = opportunities_html(rows, by_id)
    assert "Reserved GPU blocks" in rendered
    assert "Rising AI spend meets weeks-long quota approvals" in rendered
    assert "3 domains · Competitor, Customer, Market" in rendered
    assert 'class="score"' not in rendered
    assert 'class="track"' not in rendered
    assert "/30" not in rendered


def test_panels_html_renders_opportunity_note():
    desk = _completed_desk()
    desk["snap"]["report"]["opportunity_note"] = (
        "Each opportunity is a grounded 1-sentence summary of demand, customer pain, and competitive gap."
    )
    rendered = panels_html(desk["snap"])
    assert "grounded 1-sentence summary of demand, customer pain, and competitive gap." in rendered


def test_source_ids_render_in_citations_and_evidence_cards():
    row = {
        "id": "source2",
        "source": "tavily",
        "title": "UAE AI data residency notice",
        "url": "https://example.test/residency",
        "snippet": "Residency rules apply.",
    }
    assert cite_name("source2", {"source2": row}) == "source2: UAE AI data residency notice"
    rendered = evidence_html([row])
    assert '<p class="meta">source2 · tavily</p>' in rendered
