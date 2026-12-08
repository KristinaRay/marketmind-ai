"""Dashboard figures for a finished briefing.

Every count comes from the pages stored for this run. Opportunity summaries are
copied from the grounded report. Sentiment is a word rubric over customer
snippets.
"""

from __future__ import annotations

import re
from typing import Any

from app.types import Brief
from app.url_util import domain_from_url

OPPORTUNITY_NOTE = (
    "Opportunities summarize demand, customer pain, and competitive gap from cited sources, "
    "ranked by source breadth."
)
SENTIMENT_NOTE = "Sentiment counts positive and negative words in customer-source snippets."
PAGES_NOTE = "Pages and domains count the sources stored for this run."
PRESENCE_NOTE = "Brand presence is how many of those pages name the idea."
SHARE_NOTE = (
    "Sample share counts how often the idea and each competitor name appear in those pages."
)
_KINDS = (("market", "Market"), ("competitor", "Competitor"), ("customer", "Customer"))

_POSITIVE = frozenset(
    [
        "growth",
        "rising",
        "demand",
        "faster",
        "fastest",
        "available",
        "support",
        "reserved",
        "adopt",
        "adoption",
        "gain",
        "gains",
    ]
)
_NEGATIVE = frozenset(
    [
        "slow",
        "fail",
        "failure",
        "failed",
        "gap",
        "lack",
        "hide",
        "hides",
        "hidden",
        "delay",
        "delayed",
        "complaint",
        "complaints",
        "risk",
        "outage",
        "weeks",
        "week",
        "frustration",
        "expensive",
        "missing",
    ]
)
_WORD = re.compile(r"[a-z]+")


def sentiment(evidence: list[dict[str, Any]]) -> dict[str, Any]:
    positive = 0
    negative = 0
    for item in evidence:
        if item.get("kind") != "customer":
            continue
        words = _WORD.findall(str(item.get("snippet") or "").lower())
        positive += sum(1 for word in words if word in _POSITIVE)
        negative += sum(1 for word in words if word in _NEGATIVE)
    label = _sentiment_label(positive, negative)
    return {"label": label, "positive": positive, "negative": negative, "note": SENTIMENT_NOTE}


def _sentiment_label(positive: int, negative: int) -> str | None:
    if positive == 0 and negative == 0:
        return None
    if positive == 0:
        return "Negative"
    if negative == 0:
        return "Positive"
    if min(positive, negative) * 2 >= max(positive, negative):
        return "Mixed"
    return "Positive" if positive > negative else "Negative"


def _rows(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [row for row in value if isinstance(row, dict)]


def _pattern(name: str) -> re.Pattern[str] | None:
    parts = [re.escape(part) for part in name.split() if part]
    if not parts:
        return None
    return re.compile(r"\b" + r"\s+".join(parts) + r"\b", re.IGNORECASE)


def _page_text(item: dict[str, Any]) -> str:
    return f"{item.get('title') or ''} {item.get('snippet') or ''}"


def _mentions(pattern: re.Pattern[str] | None, pages: list[dict[str, Any]]) -> int:
    if pattern is None:
        return 0
    return sum(len(pattern.findall(_page_text(item))) for item in pages)


def _names(brief: Brief, report: dict[str, Any]) -> list[tuple[str, re.Pattern[str]]]:
    idea = " ".join((brief.idea or "").split())
    found: list[tuple[str, re.Pattern[str]]] = []
    seen: set[str] = set()
    idea_pattern = _pattern(idea)
    if idea_pattern is not None:
        found.append((idea, idea_pattern))
        seen.add(idea.casefold())
    for row in _rows(report.get("competitors")):
        label = " ".join(str(row.get("name") or "").split())
        key = label.casefold()
        pattern = _pattern(label)
        if pattern is None or key in seen:
            continue
        seen.add(key)
        found.append((label, pattern))
    return found


def build_dashboard(brief: Brief, report: dict[str, Any]) -> dict[str, Any]:
    pages = _rows(report.get("evidence"))
    domains = {
        host for host in (domain_from_url(str(item.get("url") or "")) for item in pages) if host
    }
    named = _names(brief, report)
    idea = " ".join((brief.idea or "").split())
    idea_pattern = _pattern(idea)
    if idea_pattern is None:
        presence = "No idea named"
    else:
        hits = sum(1 for item in pages if idea_pattern.search(_page_text(item)))
        presence = f"{hits} of {len(pages)}"
    mix = [
        {"label": label, "count": sum(1 for item in pages if item.get("kind") == kind)}
        for kind, label in _KINDS
    ]
    opportunities = [
        {
            "label": str(row.get("title") or "Opportunity"),
            "summary": str(row.get("summary") or ""),
            "domains": int(row.get("domains") or 0),
            "pillars": list(row.get("pillars") or []),
        }
        for row in _rows(report.get("opportunities"))
    ]
    mood = sentiment(pages)
    return {
        "tiles": [
            {"label": "Pages", "value": str(len(pages))},
            {"label": "Domains", "value": str(len(domains))},
            {"label": "Brand presence", "value": presence},
            {"label": "Sentiment", "value": mood["label"] or "No customer evidence"},
        ],
        "mix": mix,
        "share": [{"label": label, "count": _mentions(pattern, pages)} for label, pattern in named],
        "opportunities": opportunities,
        "sentiment": mood,
        "notes": [PAGES_NOTE, PRESENCE_NOTE, SHARE_NOTE, SENTIMENT_NOTE, OPPORTUNITY_NOTE],
    }
