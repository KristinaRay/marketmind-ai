from pathlib import Path

from app.citations import citation_title
from app.desk_constants import (
    BANNER_DEMO,
    format_agent_duration,
    idle_states,
    idle_timings,
)
from app.desk_render import (
    apply_event,
    competitors_html,
    evidence_html,
    opportunities_html,
    paint_slots,
    panels_html,
    roster_html,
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
    assert any("Run complete." in el.body and 'class="banner"' in el.body for el in at.html)


def test_failed_run_renders_status_message():
    desk = _completed_desk()
    desk["snap"]["status"] = "failed"
    desk["snap"]["error"] = "Upstream timeout"

    at = AppTest.from_file(APP_PATH)
    at.session_state["desk"] = desk
    at.run()
    assert not at.exception
    assert any("Upstream timeout" in el.body and 'class="banner"' in el.body for el in at.html)
    assert not any('<p class="status">' in el.body for el in at.html)


def test_finished_banner_joins_the_live_label_and_the_outcome():
    html = paint_slots(
        banner="Live run.",
        status="Run complete.",
        states={},
        log=[],
        snap={"status": "complete"},
    )
    assert html["banner"] == '<p class="banner">Live run. Run complete.</p>'
    assert html["status"] == ""


def test_status_html_returns_empty_for_complete_and_blank_status():
    assert status_html("Run complete.", {"status": "complete"}) == ""
    assert status_html("   ", None) == ""
    assert status_html("Run failed.", {"status": "failed"}) == '<p class="status">Run failed.</p>'
    assert status_html("", {"status": "failed", "error": "Boom"}) == '<p class="status">Boom</p>'


def test_competitors_html_labels_each_field():
    rows = [
        {
            "name": "AWS",
            "positioning": "Hyperscaler with regional UAE infrastructure.",
            "pricing": "Not specified in retrieved evidence",
            "weakness": "",
            "evidence_ids": ["e1"],
        }
    ]
    by_id = {"e1": {"id": "e1", "title": "UAE cloud compare", "url": "https://example.test/a"}}
    rendered = competitors_html(rows, by_id)
    assert "<h3>AWS</h3>" in rendered
    assert '<span class="field-label">Positioning:</span>' in rendered
    assert "Hyperscaler with regional UAE infrastructure." in rendered
    assert '<span class="field-label">Pricing:</span>' in rendered
    assert "Not specified in retrieved evidence" in rendered
    assert "Weakness:" not in rendered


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
    assert '<span class="field-label">Segment:</span>' in rendered
    assert '<span class="field-label">Summary:</span>' in rendered
    assert "Rising AI spend meets weeks-long quota approvals" in rendered
    assert '<span class="field-label">Evidence breadth:</span>' in rendered
    assert "3 domains · Competitor, Customer, Market" in rendered
    assert 'class="score"' not in rendered
    assert 'class="track"' not in rendered
    assert "/30" not in rendered


def test_panels_html_renders_grounding_note():
    desk = _completed_desk()
    desk["snap"]["report"]["withheld_note"] = (
        "1 statement was withheld because it lacked support in the cited evidence."
    )
    desk["snap"]["report"]["caveats"] = [desk["snap"]["report"]["withheld_note"]]
    desk["snap"]["report"]["grounding_note"] = (
        "Withheld lines are omitted from the report cards when grounding checks fail."
    )
    rendered = panels_html(desk["snap"])
    assert "caveat-withheld" in rendered
    assert "1 statement was withheld" in rendered
    assert "omitted from the report cards when grounding checks fail" in rendered


def test_panels_html_renders_opportunity_note():
    desk = _completed_desk()
    desk["snap"]["report"]["opportunity_note"] = (
        "Each opportunity is a grounded 1-sentence summary of demand, customer pain, and competitive gap."
    )
    rendered = panels_html(desk["snap"])
    assert "grounded 1-sentence summary of demand, customer pain, and competitive gap." in rendered


def test_format_agent_duration():
    assert format_agent_duration(850) == "850 ms"
    assert format_agent_duration(12345) == "12.3 s"


def test_apply_event_records_zero_ms_duration_on_roster():
    states = idle_states()
    timings = idle_timings()
    apply_event(
        {"kind": "agent_start", "agent": "market-research", "payload": {}},
        states=states,
        log=[],
        timings=timings,
    )
    apply_event(
        {
            "kind": "agent_end",
            "agent": "market-research",
            "payload": {"ok": True, "duration_ms": 0},
        },
        states=states,
        log=[],
        timings=timings,
    )
    assert timings["market-research"] == 0
    assert states["market-research"] == "done"
    assert "Done" in roster_html(states, timings)


def test_apply_event_shows_tokens_on_roster_not_feed():
    states = idle_states()
    timings = idle_timings()
    agent_usage: dict[str, dict[str, int]] = {}
    log: list[tuple[str, str]] = []
    apply_event(
        {
            "kind": "agent_end",
            "agent": "competitor-intel",
            "payload": {
                "ok": True,
                "duration_ms": 9400,
                "input_tokens": 9400,
                "output_tokens": 1200,
            },
        },
        states=states,
        log=log,
        timings=timings,
        agent_usage=agent_usage,
    )
    assert states["competitor-intel"] == "done"
    assert timings["competitor-intel"] == 9400
    rendered = roster_html(states, timings, agent_usage=agent_usage)
    assert "state-stacked" in rendered
    assert "9.4k in" in rendered
    assert "9.4 s" in rendered
    assert "state-secondary" in rendered
    assert log[-1] == ("Competitor intelligence", "Finished")


def test_source_ids_render_in_citations_and_evidence_cards():
    row = {
        "id": "source2",
        "source": "tavily",
        "title": "UAE AI data residency notice",
        "url": "https://example.test/residency",
        "snippet": "Residency rules apply.",
    }
    assert citation_title(row, limit=72) == "UAE AI data residency notice"
    rendered = evidence_html([row], {"source2": 1})
    assert 'id="reference-1"' in rendered
