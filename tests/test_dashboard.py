from app.dashboard import build_dashboard, sentiment
from app.types import Brief


def brief() -> Brief:
    return Brief("Harbor City", "meal logistics", "desk lunches", "idea", "demo")


def _tiles(dashboard: dict) -> dict[str, str]:
    return {row["label"]: row["value"] for row in dashboard["tiles"]}


def test_dashboard_counts_pages_domains_presence_and_sample_share():
    report = {
        "competitors": [{"name": "Northfork"}, {"name": " "}, {"name": "northfork"}],
        "opportunities": [
            {
                "title": "Office lunch",
                "summary": "Rising weekday demand meets slow replies and hidden fees.",
                "domains": 2,
                "pillars": ["competitor", "customer", "market"],
            }
        ],
        "evidence": [
            {
                "kind": "market",
                "title": "City demand",
                "url": "https://www.news.example/a",
                "snippet": "desk lunches are growing",
            },
            {
                "kind": "competitor",
                "title": "Menu",
                "url": "https://northfork.example/menu",
                "snippet": "Northfork serves offices",
            },
            {
                "kind": "customer",
                "title": "Forum",
                "url": "https://news.example/thread",
                "snippet": "slow reply and hidden fees",
            },
        ],
    }
    dash = build_dashboard(brief(), report)
    assert _tiles(dash) == {
        "Pages": "3",
        "Domains": "2",
        "Brand presence": "1 of 3",
        "Sentiment": "Negative",
    }
    assert dash["mix"] == [
        {"label": "Market", "count": 1},
        {"label": "Competitor", "count": 1},
        {"label": "Customer", "count": 1},
    ]
    assert dash["share"] == [
        {"label": "desk lunches", "count": 1},
        {"label": "Northfork", "count": 1},
    ]
    assert dash["opportunities"] == [
        {
            "label": "Office lunch",
            "summary": "Rising weekday demand meets slow replies and hidden fees.",
            "domains": 2,
            "pillars": ["competitor", "customer", "market"],
        }
    ]
    assert "scores" not in dash
    assert any("demand, customer pain, and competitive gap" in note for note in dash["notes"])
    assert "illustration" not in " ".join(dash["notes"]).lower()


def test_names_match_as_whole_phrases():
    report = {
        "competitors": [{"name": "Rail"}],
        "evidence": [
            {
                "kind": "market",
                "title": "CoreRail",
                "url": "https://a.example/x",
                "snippet": "desk lunches and desk lunches again",
            }
        ],
    }
    share = {row["label"]: row["count"] for row in build_dashboard(brief(), report)["share"]}
    assert share["desk lunches"] == 2
    assert share["Rail"] == 0


def test_brand_presence_without_an_idea():
    bare = Brief("Harbor City", "meal logistics", "", "discover", "demo")
    dash = build_dashboard(
        bare,
        {
            "competitors": [{"name": "Northfork"}],
            "evidence": [
                {"kind": "market", "title": "x", "url": "https://a.example", "snippet": "Northfork"}
            ],
        },
    )
    assert _tiles(dash)["Brand presence"] == "No idea named"
    assert dash["share"] == [{"label": "Northfork", "count": 1}]


def test_sentiment_rubric_counts_customer_words_only():
    evidence = [
        {"kind": "market", "snippet": "slow growth rising demand"},
        {"kind": "customer", "snippet": "Hidden fees and a slow reply."},
    ]
    mood = sentiment(evidence)
    assert mood["label"] == "Negative"
    assert mood["negative"] == 2
    assert mood["positive"] == 0


def test_sentiment_is_absent_without_customer_evidence():
    mood = sentiment([{"kind": "market", "snippet": "rising demand"}])
    assert mood["label"] is None
    dash = build_dashboard(brief(), {"opportunities": [], "evidence": []})
    assert _tiles(dash)["Sentiment"] == "No customer evidence"
    assert _tiles(dash)["Pages"] == "0"
    assert _tiles(dash)["Brand presence"] == "0 of 0"
