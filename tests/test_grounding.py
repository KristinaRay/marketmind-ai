import json

from app.demo_data import demo_evidence, demo_payload
from app.grounding import (
    COMPETITOR_FALLBACK,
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


def brief(
    *,
    market: str = "Harbor City",
    industry: str = "meal logistics",
    idea: str | None = None,
    mode: str = "discover",
    execution: str = "demo",
) -> Brief:
    return Brief(
        market=market,
        industry=industry,
        idea=idea,
        mode=mode,
        execution=execution,
    )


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
    assert any("left out of this report" in note for note in report["caveats"])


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
    assert any("left out of this report" in note for note in report["caveats"])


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


def test_competitor_qualitative_pricing_strips_source_ids_from_prose():
    evidence = [
        ev(
            "source7",
            "Pricing is competitive and transparent with automatic long-term discounts.",
            kind="competitor",
        ),
        ev("source9", "The pricing model is clean and simple.", kind="competitor"),
    ]
    report = assemble(
        brief(execution="live"),
        evidence,
        {
            "competitor-intel": ok(
                {
                    "competitors": [
                        {
                            "name": "Acme Cloud",
                            "positioning": "UAE cloud provider.",
                            "pricing": (
                                "Source7 describes pricing as competitive and transparent with "
                                "automatic long-term discounts; source9 calls its pricing model "
                                "clean and simple. No specific figures are supported."
                            ),
                            "weakness": (
                                "Source7 notes a smaller enterprise presence than AWS and Azure; "
                                "source9 notes a smaller ecosystem of local UAE integrators."
                            ),
                            "evidence_ids": ["source7", "source9"],
                        }
                    ]
                }
            )
        },
    )
    pricing = report["competitors"][0]["pricing"]
    weakness = report["competitors"][0]["weakness"]
    assert "source7" not in pricing.casefold()
    assert "source9" not in pricing.casefold()
    assert "competitive and transparent" in pricing
    assert "No specific figures" in pricing
    assert "source7" not in weakness.casefold()
    assert "enterprise presence" in weakness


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
    assert report["withheld_note"] == (
        "1 statement was left out of this report because the cited sources do not support it."
    )
    assert any("left out of this report" in note for note in report["caveats"])
    assert report["grounding_note"]
    assert "limited to what those sources actually say" in report["grounding_note"]


def test_empty_competitor_output_falls_back_to_competitor_evidence():
    evidence = [
        {
            **ev("source3", "Northfork lists a flat delivery fee.", kind="competitor"),
            "title": "Northfork delivery pricing",
        },
        {
            **ev(
                "source4",
                "CoreWeave offers reserved GPU blocks in the UAE.",
                kind="competitor",
                url="https://core.example/gpu",
            ),
            "title": "CoreWeave vs Nebius: GPU Cloud Pricing",
        },
    ]
    report = assemble(
        brief(execution="live"),
        evidence,
        {
            "competitor-intel": ok({"competitors": []}),
            "market-research": ok({"findings": []}),
        },
    )
    names = {row["name"] for row in report["competitors"]}
    assert "Northfork delivery pricing" in names
    assert "CoreWeave" in names
    assert "Nebius" in names
    assert COMPETITOR_FALLBACK in report["caveats"]


def test_empty_competitor_output_lists_vendors_not_article_titles():
    evidence = [
        {
            **ev(
                "source4",
                "# Top Cloud Solution Providers in UAE: "
                "AWS, Azure, Google Cloud, IBM & Oracle Compared ## The importance of selecting "
                "the correct cloud services provider.",
                kind="competitor",
            ),
            "title": "Top Cloud Solution Providers in UAE",
        },
        {
            **ev(
                "source16",
                "Nebius competitors and assessment of broad incumbents.",
                kind="competitor",
            ),
            "title": "Nebius company profile: firmographics, business model, customers",
        },
        {
            **ev(
                "source18",
                "Nebius AI Cloud competitors include Crusoe Cloud, CoreWeave, "
                "Paperspace and Run:ai. Compare the platforms.",
                kind="competitor",
            ),
            "title": "Nebius AI Cloud Alternatives & Competitors 2026",
        },
    ]
    report = assemble(
        brief(execution="live"),
        evidence,
        {"competitor-intel": ok({"competitors": []})},
    )
    names = [row["name"] for row in report["competitors"]]
    assert "Top Cloud Solution Providers in UAE" not in names
    assert "Nebius company profile" not in names
    for vendor in (
        "AWS",
        "Azure",
        "Google Cloud",
        "IBM",
        "Oracle",
        "Nebius",
        "Nebius AI Cloud",
        "Crusoe Cloud",
        "CoreWeave",
        "Paperspace",
        "Run:ai",
    ):
        assert vendor in names
    assert "Complete List" not in names
    assert "Market Landscape" not in names


def test_article_title_fragments_are_not_vendors():
    evidence = [
        {
            **ev(
                "source18",
                "# Nebius competitors ## List of Nebius competitors "
                "aws.amazon.com - ### Crusoe Sustainable cloud computing "
                "### CoreWeave Specialized cloud provider "
                "### Together AI Cloud platform for open-source models "
                "### Lambda GPU cloud platform",
                kind="competitor",
            ),
            "title": "Nebius Competitors: Complete List & Market Landscape",
        }
    ]
    report = assemble(
        brief(execution="live"),
        evidence,
        {"competitor-intel": ok({"competitors": []})},
    )
    names = [row["name"] for row in report["competitors"]]
    assert "Complete List" not in names
    assert "Market Landscape" not in names
    for vendor in ("Crusoe", "CoreWeave", "Together AI", "Lambda", "Nebius"):
        assert vendor in names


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
    assert report["strategy_note"] == (
        "The strategy was withheld because it was not tied to evidence."
    )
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


def test_empty_evidence_still_shows_agent_drafts():
    report = assemble(
        brief(execution="live"),
        [],
        {
            "market-research": ok(
                {
                    "findings": [
                        {
                            "claim": "Demand is rising in office districts.",
                            "evidence_ids": ["missing"],
                        }
                    ]
                }
            ),
            "opportunity-analyst": ok(
                {
                    "opportunities": [
                        {
                            "title": "Office lunch windows",
                            "segment": "Employers",
                            "summary": "Teams want reliable midday delivery windows.",
                            "evidence_ids": [],
                        }
                    ]
                }
            ),
            "strategy-director": ok(
                {
                    "product": "A scheduled lunch drop.",
                    "customers": "Office managers.",
                    "mvp": ["Book a pilot kitchen."],
                    "challenges": ["Carrier reliability"],
                    "evidence_ids": [],
                }
            ),
        },
    )
    assert EMPTY_CAVEAT in report["caveats"]
    assert report["overview"][0]["claim"] == "Demand is rising in office districts."
    assert report["overview"][0]["unverified"] is True
    assert report["opportunities"][0]["summary"].startswith("Teams want")
    assert report["strategy"]["product"] == "A scheduled lunch drop."
    assert not report["withheld_note"]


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
    assert len(report["citation_index"]) == len(evidence)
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
