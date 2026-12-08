import importlib.util
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "debug_brief.py"
spec = importlib.util.spec_from_file_location("debug_brief", SCRIPT)
assert spec and spec.loader
debug_brief = importlib.util.module_from_spec(spec)
sys.modules["debug_brief"] = debug_brief
spec.loader.exec_module(debug_brief)


def test_opportunity_line_uses_summary_and_breadth():
    row = {
        "title": "GPU blocks",
        "summary": "Demand rises while quotas lag.",
        "domains": 2,
        "pillars": ["market", "customer"],
    }
    line = debug_brief._opportunity_line(1, row)
    assert "GPU blocks" in line
    assert "Demand rises while quotas lag." in line
    assert "2 domains" in line
    assert "score=" not in line


def test_opportunity_line_legacy_score():
    row = {"title": "Lunch drop", "score": 74}
    assert debug_brief._opportunity_line(1, row) == "opportunity 1: score=74 — Lunch drop"


def test_run_demo_summarize_has_no_score_none():
    brief = debug_brief.Brief("UAE", "cloud AI", "Nebius in UAE", "idea", "demo")
    text = debug_brief.summarize(debug_brief.run_demo(brief))
    assert "score=None" not in text
    assert "opportunity 1:" in text
