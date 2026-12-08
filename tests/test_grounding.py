import json

from app.demo_data import demo_evidence, demo_payload
from app.grounding import (
    DEMO_CAVEAT,
    EMPTY_CAVEAT,
    OPPORTUNITY_NOTE_DEMO,
    OPPORTUNITY_NOTE_LIVE,
    assemble,
    decide_status,
)
from app.types import AgentResult, Brief


def ev(eid: str, snippet: str, kind: str = "market", url: str | None = None) -> dict:
    return {
        "id": eid,
        "kind": kind,
        "title": "Page",
        "url": url or f"https://{eid}.demo.marketmind.test/page",
        "snippet": snippet,
        "source": "demo",
    }


def brief(**kwargs) -> Brief:
    data = {
        "market": "Harbor City",
        "industry": "meal logistics",
        "idea": None,
        "mode": "discover",
        "execution": "demo",
    }
    data.update(kwargs)
    return Brief(**data)


def ok(output: dict) -> AgentResult:
    return AgentResult(ok=True, output=output)


def test_opportunities_rank_by_pillar_and_domain_breadth_without_scores():
    evidence = [
        ev(
            "source1",
            "Enterprise demand for GPU clusters is growing.",
            kind="market",
            url="https://alpha.example/demand",
        ),
        ev(
            "source2",
            "Another article on the same domain.",
            kind="market",
            url="https://alpha.example/more",
        ),
        ev(
            "source3",
            "Incumbent lacks self-serve API.",
            kind="competitor",
            url="https://beta.example/pricing",
        ),
        ev(
            "source4",
            "Buyers complain about weeks-long approvals.",
            kind="customer",
            url="https://gamma.example/forum",
        ),
    ]
    report = assemble(
        brief(execution="live"),
        evidence,
        {
            "opportunity-analyst": ok(
                {
                    "opportunities": [
                        {
                            "title": "Same-domain single-pillar hype",
                            "segment": "General",
                            "summary": "Enterprise demand for GPU clusters is growing.",
                            "evidence_ids": ["source1", "source2"],
                        },
                        {
                            "title": "Triangulated GPU self-serve gap",
                            "segment": "Enterprise ML teams",
                            "summary": "Demand for GPU clusters is growing while buyers face weeks-long approvals and incumbents lack a self-serve API.",
                            "evidence_ids": ["source1", "source3", "source4"],
                        },
                    ]
                }
            )
        },
    )
    top, low = report["opportunities"]
    assert top["title"] == "Triangulated GPU self-serve gap"
    assert top["summary"].startswith("Demand for GPU clusters")
    assert top["domains"] == 3
    assert top["pillars"] == ["competitor", "customer", "market"]
    assert "score" not in top
    assert "score_cap" not in top
    assert "score_breakdown" not in top

    assert low["title"] == "Same-domain single-pillar hype"
    assert low["domains"] == 1
    assert low["pillars"] == ["market"]
    assert report["opportunity_note"] == OPPORTUNITY_NOTE_LIVE


def test_opportunity_summary_missing_or_with_unbacked_stat_is_withheld():
    evidence = [ev("source1", "Enterprise demand for GPU clusters is growing.", kind="market")]
    report = assemble(
        brief(execution="live"),
        evidence,
        {
            "opportunity-analyst": ok(
                {
                    "opportunities": [
                        {
                            "title": "Invented stat opportunity",
                            "segment": "General",
                            "summary": "Demand grew 80% with $500M in spend.",
                            "evidence_ids": ["source1"],
                        },
                        {
                            "title": "Missing summary opportunity",
                            "segment": "General",
                            "summary": "",
                            "evidence_ids": ["source1"],
                        },
                    ]
                }
            )
        },
    )
    assert report["opportunities"] == []
    assert any("withheld" in note for note in report["caveats"])


def test_unknown_citation_and_uncited_money_are_dropped():
    evidence = [ev("source1", "Weekday lunch orders cluster near office towers.")]
    report = assemble(
        brief(execution="live"),
        evidence,
        {
            "market-research": ok(
                {
                    "findings": [
                        {"claim": "The market is worth $4 billion.", "evidence_ids": ["source1"]},
                        {
                            "claim": "Weekday lunch orders cluster near office towers.",
                            "evidence_ids": ["source9"],
                        },
                        {
                            "claim": "Weekday lunch orders cluster near office towers.",
                            "evidence_ids": ["source1"],
                        },
                    ]
                }
            )
        },
    )
    assert len(report["overview"]) == 1
    assert "$" not in report["overview"][0]["claim"]
    assert any("withheld" in note for note in report["caveats"])


def test_money_and_percent_stay_when_the_page_has_them():
    evidence = [ev("source1", "The page lists a fee of $18 and growth of 12%.")]
    report = assemble(
        brief(execution="live"),
        evidence,
        {
            "market-research": ok(
                {
                    "findings": [
                        {
                            "claim": "The page lists a fee of $18 and growth of 12%.",
                            "evidence_ids": ["source1"],
                        }
                    ]
                }
            )
        },
    )
    assert report["overview"][0]["claim"].startswith("The page lists")


def test_competitor_price_without_a_source_is_removed():
    evidence = [ev("source3", "Northfork lists a flat delivery fee.")]
    report = assemble(
        brief(execution="live"),
        evidence,
        {
            "competitor-intel": ok(
                {
                    "competitors": [
                        {
                            "name": "Northfork",
                            "pricing": "Fee is $4.",
                            "positioning": "Marina towers.",
                            "weakness": "",
                            "evidence_ids": ["source3"],
                        }
                    ]
                }
            )
        },
    )
    assert report["competitors"][0]["name"] == "Northfork"
    assert report["competitors"][0]["pricing"] == ""
    assert any("withheld" in note for note in report["caveats"])


def test_strategy_with_invented_revenue_is_withheld():
    evidence = [ev("source1", "Offices close before 16:00.")]
    report = assemble(
        brief(execution="live"),
        evidence,
        {
            "strategy-director": ok(
                {
                    "product": "Launch a $4 billion desk.",
                    "customers": "Office workers.",
                    "mvp": ["List kitchens."],
                    "challenges": [],
                    "evidence_ids": ["source1"],
                }
            )
        },
    )
    assert report["strategy"] is None
    assert any("strategy was withheld" in note.lower() for note in report["caveats"])


def test_challenge_with_invented_share_is_dropped():
    evidence = [ev("source1", "Offices close before 16:00.")]
    report = assemble(
        brief(execution="live"),
        evidence,
        {
            "strategy-director": ok(
                {
                    "product": "A lunch drop.",
                    "customers": "Office workers.",
                    "mvp": ["List kitchens."],
                    "challenges": ["Share is $9."],
                    "evidence_ids": ["source1"],
                }
            )
        },
    )
    assert report["strategy"]["challenges"] == []
    assert "$" not in json.dumps(report["strategy"])


def test_empty_evidence_skips_scoring():
    report = assemble(brief(execution="live"), [], {})
    assert EMPTY_CAVEAT in report["caveats"]
    assert report["opportunities"] == []


def test_status_rules():
    failed = AgentResult(ok=False, error="timeout")
    assert (
        decide_status(
            {"market-research": failed, "competitor-intel": failed, "customer-intel": failed}, []
        )
        == "failed"
    )
    assert (
        decide_status(
            {"market-research": failed, "competitor-intel": ok({})}, [ev("source1", "offices")]
        )
        == "partial"
    )
    assert decide_status({"market-research": ok({})}, [ev("source1", "offices")]) == "complete"


def test_demo_payload_survives_grounding():
    sample = brief(
        market="Dubai",
        industry="cloud AI infrastructure",
        idea="Nebius-class GPU cloud",
        mode="idea",
    )
    evidence = demo_evidence(sample.market)
    names = [
        "market-research",
        "competitor-intel",
        "customer-intel",
        "opportunity-analyst",
        "strategy-director",
    ]
    results = {name: ok(demo_payload(name, sample, evidence)) for name in names}
    report = assemble(sample, evidence, results)
    assert report["opportunities"][0]["summary"]
    assert "score" not in report["opportunities"][0]
    assert report["opportunities"][0]["sources"] == 3
    assert report["opportunities"][0]["domains"] == 3
    assert report["opportunities"][0]["pillars"] == ["competitor", "customer", "market"]
    assert report["opportunities"][1]["domains"] == 2
    assert report["opportunities"][1]["summary"]
    assert report["opportunity_note"] == OPPORTUNITY_NOTE_DEMO
    assert "Nebius-class GPU cloud" in report["strategy"]["product"]
    assert {row["name"] for row in report["competitors"]} == {"VoltStack", "CoreRail", "NebulaGrid"}
    assert report["caveats"][0] == DEMO_CAVEAT
    cited = []
    for row in report["overview"] + report["pain_points"]:
        cited.extend(row["evidence_ids"])
    for row in report["competitors"] + report["opportunities"]:
        cited.extend(row["evidence_ids"])
    cited.extend(report["strategy"]["evidence_ids"])
    assert set(cited) <= {item["id"] for item in evidence}
    assert "$" not in json.dumps(
        report["overview"] + report["competitors"] + report["opportunities"] + [report["strategy"]]
    )
    assert "%" not in json.dumps(report["strategy"])
