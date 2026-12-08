from __future__ import annotations

import re
from typing import Any

from app.types import AgentResult, Brief
from app.url_util import domain_from_url

STAT_RE = re.compile(r"\$\s?\d[\d,]*(?:\.\d+)?|\d+(?:\.\d+)?\s?%")
PILLAR_KINDS = ("market", "competitor", "customer")
AGENT_LABELS = {
    "market-research": "Market research",
    "competitor-intel": "Competitor intelligence",
    "customer-intel": "Customer intelligence",
    "opportunity-analyst": "Opportunity analyst",
    "strategy-director": "Strategy director",
}
RESEARCH_AGENTS = ("market-research", "competitor-intel", "customer-intel")
DEMO_CAVEAT = "This run used fixture evidence labeled demo."
TIMEOUT_CAVEAT = "The run exceeded the time budget."
EMPTY_CAVEAT = "No web evidence was collected, so no opportunities were identified."
WITHHELD = "{count} statements were withheld because they lacked support in the cited evidence."
STRATEGY_WITHHELD = "The strategy was withheld because it was not tied to evidence."
NO_OPPORTUNITY = "No opportunity had enough cited evidence to summarize."
OPPORTUNITY_NOTE_DEMO = (
    "Each opportunity is a 1-sentence summary of demand, customer pain, and competitive gap "
    "from fixture sources. No model was called."
)
OPPORTUNITY_NOTE_LIVE = (
    "Each opportunity is a grounded 1-sentence summary of demand, customer pain, and competitive gap "
    "from cited sources."
)


def _norm(text: str) -> str:
    return text.replace(" ", "").replace(",", "")


def numbers_backed(text: str, snippets: str) -> bool:
    hay = _norm(snippets or "")
    return all(_norm(raw) in hay for raw in STAT_RE.findall(text or ""))


def clean_text(value: Any, snippets: str, limit: int = 400) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text or not numbers_backed(text, snippets):
        return None
    return text[:limit]


def valid_ids(ids: Any, known: set[str]) -> list[str]:
    if not isinstance(ids, list):
        return []
    kept: list[str] = []
    for item in ids:
        if isinstance(item, str) and item in known and item not in kept:
            kept.append(item)
    return kept


def snippets_for(ids: list[str], by_id: dict[str, dict[str, Any]]) -> str:
    return "\n".join((by_id[item].get("snippet") or "") for item in ids if item in by_id)


def distinct_domains(ids: list[str], by_id: dict[str, dict[str, Any]]) -> int:
    seen: set[str] = set()
    for item_id in ids:
        row = by_id.get(item_id)
        if not row:
            continue
        host = domain_from_url(str(row.get("url") or ""))
        seen.add(host or item_id)
    return len(seen)


def cited_pillars(ids: list[str], by_id: dict[str, dict[str, Any]]) -> list[str]:
    found = {
        str(by_id[item_id].get("kind") or "")
        for item_id in ids
        if item_id in by_id and by_id[item_id].get("kind") in PILLAR_KINDS
    }
    return sorted(found)


def decide_status(results: dict[str, AgentResult], evidence: list[dict[str, Any]]) -> str:
    succeeded = [results[name] for name in RESEARCH_AGENTS if name in results and results[name].ok]
    failures = [item for item in results.values() if not item.ok]
    if not evidence and not succeeded:
        return "failed"
    if failures:
        return "partial"
    return "complete"


def _take(
    rows: Any,
    key: str,
    known: set[str],
    by_id: dict[str, dict[str, Any]],
    withheld: list[int],
    limit: int = 8,
) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    if not isinstance(rows, list):
        return kept
    for item in rows[:12]:
        if len(kept) >= limit:
            break
        if not isinstance(item, dict):
            withheld[0] += 1
            continue
        ids = valid_ids(item.get("evidence_ids"), known)
        text = clean_text(item.get(key), snippets_for(ids, by_id)) if ids else None
        if not ids or text is None:
            withheld[0] += 1
            continue
        kept.append({"text": text, "evidence_ids": ids, "raw": item})
    return kept


def assemble(
    brief: Brief,
    evidence: list[dict[str, Any]],
    results: dict[str, AgentResult],
    extra_caveats: list[str] | None = None,
) -> dict[str, Any]:
    by_id = {item["id"]: item for item in evidence}
    known = set(by_id)
    outputs = {
        name: result.output
        for name, result in results.items()
        if result.ok and isinstance(result.output, dict)
    }
    withheld = [0]
    caveats: list[str] = []
    if brief.execution == "demo":
        caveats.append(DEMO_CAVEAT)
    for name, result in results.items():
        if not result.ok:
            label = AGENT_LABELS.get(name, name)
            caveats.append(f"{label} did not finish ({result.error}).")
    if not evidence:
        caveats.append(EMPTY_CAVEAT)

    overview = []
    for item in _take(
        (outputs.get("market-research") or {}).get("findings"), "claim", known, by_id, withheld
    ):
        overview.append({"claim": item["text"], "evidence_ids": item["evidence_ids"]})

    competitors = []
    for item in _take(
        (outputs.get("competitor-intel") or {}).get("competitors"),
        "name",
        known,
        by_id,
        withheld,
        limit=6,
    ):
        raw = item["raw"]
        cited = snippets_for(item["evidence_ids"], by_id)
        extras: dict[str, str] = {}
        for field in ("positioning", "pricing", "weakness"):
            raw_value = raw.get(field)
            cleaned = clean_text(raw_value, cited)
            if isinstance(raw_value, str) and raw_value.strip() and cleaned is None:
                withheld[0] += 1
            extras[field] = cleaned or ""
        competitors.append({"name": item["text"], **extras, "evidence_ids": item["evidence_ids"]})

    pain_points = []
    for item in _take(
        (outputs.get("customer-intel") or {}).get("pain_points"), "summary", known, by_id, withheld
    ):
        pain_points.append({"summary": item["text"], "evidence_ids": item["evidence_ids"]})

    opportunities = []
    for item in _take(
        (outputs.get("opportunity-analyst") or {}).get("opportunities"),
        "title",
        known,
        by_id,
        withheld,
        limit=4,
    ):
        raw = item["raw"]
        cited = snippets_for(item["evidence_ids"], by_id)
        sources = len(item["evidence_ids"])
        domains = distinct_domains(item["evidence_ids"], by_id)
        pillars = cited_pillars(item["evidence_ids"], by_id)
        summary = clean_text(raw.get("summary"), cited)
        if domains <= 0 or summary is None:
            withheld[0] += 1
            continue
        segment = clean_text(raw.get("segment"), cited)
        if isinstance(raw.get("segment"), str) and raw.get("segment").strip() and segment is None:
            withheld[0] += 1
        opportunities.append(
            {
                "title": item["text"],
                "segment": segment or "",
                "summary": summary,
                "sources": sources,
                "domains": domains,
                "pillars": pillars,
                "evidence_ids": item["evidence_ids"],
            }
        )
    opportunities.sort(
        key=lambda row: (len(row["pillars"]), row["domains"], row["sources"]), reverse=True
    )

    strategy = _strategy(outputs.get("strategy-director"), known, by_id, evidence, withheld)
    if isinstance(outputs.get("strategy-director"), dict) and strategy is None:
        caveats.append(STRATEGY_WITHHELD)
    if evidence and not opportunities:
        caveats.append(NO_OPPORTUNITY)
    if withheld[0]:
        caveats.append(WITHHELD.format(count=withheld[0]))
    if extra_caveats:
        for note in extra_caveats:
            if note not in caveats:
                caveats.append(note)

    return {
        "execution": brief.execution,
        "mode": brief.mode,
        "market": brief.market,
        "industry": brief.industry,
        "idea": brief.idea,
        "overview": overview,
        "competitors": competitors,
        "pain_points": pain_points,
        "opportunities": opportunities,
        "strategy": strategy,
        "evidence": evidence,
        "caveats": caveats,
        "opportunity_note": OPPORTUNITY_NOTE_DEMO
        if brief.execution == "demo"
        else OPPORTUNITY_NOTE_LIVE,
        "agents": [
            {
                "name": name,
                "ok": result.ok,
                "error": result.error,
            }
            for name, result in results.items()
        ],
    }


def _strategy(
    raw: Any,
    known: set[str],
    by_id: dict[str, dict[str, Any]],
    evidence: list[dict[str, Any]],
    withheld: list[int],
) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    ids = valid_ids(raw.get("evidence_ids"), known)
    if not ids:
        withheld[0] += 1
        return None
    cited = snippets_for(ids, by_id)
    product = clean_text(raw.get("product"), cited)
    customers = clean_text(raw.get("customers"), cited)
    if product is None or customers is None:
        withheld[0] += 1
        return None
    mvp: list[str] = []
    steps = raw.get("mvp") if isinstance(raw.get("mvp"), list) else []
    for step in steps[:5]:
        if len(mvp) >= 3:
            break
        cleaned = clean_text(step, cited)
        if cleaned:
            mvp.append(cleaned)
        elif isinstance(step, str) and step.strip():
            withheld[0] += 1
    all_snips = "\n".join((item.get("snippet") or "") for item in evidence)
    challenges: list[str] = []
    notes = raw.get("challenges") if isinstance(raw.get("challenges"), list) else []
    for note in notes[:5]:
        if len(challenges) >= 4:
            break
        cleaned = clean_text(note, all_snips)
        if cleaned:
            challenges.append(cleaned)
        elif isinstance(note, str) and note.strip():
            withheld[0] += 1
    return {
        "product": product,
        "customers": customers,
        "mvp": mvp,
        "challenges": challenges,
        "evidence_ids": ids,
    }
