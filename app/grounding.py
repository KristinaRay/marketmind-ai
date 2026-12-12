from __future__ import annotations

import re
from typing import Any

from app.citations import build_citation_index
from app.types import AgentResult, Brief
from app.url_util import domain_from_url

STAT_RE = re.compile(r"\$\s?\d[\d,]*(?:\.\d+)?|\d+(?:\.\d+)?\s?%")
SOURCE_PROSE_RE = re.compile(
    r"\bsource\d+(?:'s)?\s+(?:describes|notes|calls|says|mentions)\s+",
    re.IGNORECASE,
)
SOURCE_ID_RE = re.compile(r"\bsource\d+(?:'s)?\b", re.IGNORECASE)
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
EMPTY_CAVEAT = "No web sources were collected. Findings below are model drafts and were not checked against the web."
UNVERIFIED_FIELD_NOTE = "Not tied to a collected source."
STRATEGY_WITHHELD = "The strategy was withheld because it was not tied to evidence."
GROUNDING_NOTE = (
    "What remains is limited to what those sources actually say. A statement is left out "
    "when it is not tied to a source, when a dollar amount or percentage is not in the "
    "source, or when it says more than the source supports."
)


def withheld_caveat(count: int) -> str:
    if count == 1:
        return (
            "1 statement was left out of this report because the cited sources do not support it."
        )
    return f"{count} statements were left out of this report because the cited sources do not support them."


NO_OPPORTUNITY = "No opportunity had enough cited evidence to summarize."
COMPETITOR_FALLBACK = (
    "Competitor map lists vendors named in the collected sources because structured "
    "competitor output was empty."
)
VENDOR_CHECK_NOTE = "A model check kept only names the sources present as vendors."
_GENERIC_VENDOR_WORDS = frozenset(
    {
        "alternatives",
        "and",
        "assessment",
        "average",
        "best",
        "business",
        "cloud",
        "company",
        "compared",
        "complete",
        "competitor",
        "competitors",
        "consulting",
        "correct",
        "current",
        "customer",
        "customers",
        "feature",
        "firmographics",
        "importance",
        "include",
        "includes",
        "including",
        "infrastructure",
        "landscape",
        "list",
        "market",
        "model",
        "platform",
        "platforms",
        "position",
        "pricing",
        "profile",
        "provider",
        "providers",
        "public",
        "ranked",
        "report",
        "review",
        "reviews",
        "score",
        "selecting",
        "service",
        "services",
        "setup",
        "solution",
        "solutions",
        "the",
        "top",
    }
)
_LIST_SPLIT = re.compile(r"\s*(?:,|&)\s*")
_AND_SPLIT = re.compile(r"\s*(?:,|&|\band\b)\s*", re.IGNORECASE)
_INCLUDE = re.compile(r"\b(?:include|includes|including)\s+", re.IGNORECASE)
_VS_SPLIT = re.compile(r"\s+vs\.?\s+", re.IGNORECASE)
_PROFILE = re.compile(r"^(.+?)\s+company profile\b", re.IGNORECASE)
_BY_VENDOR = re.compile(r"\s+by\s+([^|:]+)", re.IGNORECASE)
_ROUNDUP_SUBJECT = re.compile(r"^(.+?)\s+(?:alternatives|competitors)\b", re.IGNORECASE)
_TRAILING_VENDOR = re.compile(
    r"\s*(?:\(|\b(?:compared|ranked|alternatives|competitors|review|reviews|score)\b).*$",
    re.IGNORECASE,
)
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


def polish_user_prose(text: str) -> str:
    value = SOURCE_PROSE_RE.sub("", text)
    value = SOURCE_ID_RE.sub("", value)
    value = re.sub(r"\s*;\s*", "; ", value)
    value = re.sub(r"\s+", " ", value).strip(" ;")
    if value and value[0].islower():
        value = value[0].upper() + value[1:]
    return value


def competitor_field_text(
    raw_value: Any,
    cited: str,
    *,
    limit: int = 400,
) -> tuple[str, bool]:
    """Return display text and whether unsupported numeric content was dropped."""
    if not isinstance(raw_value, str) or not raw_value.strip():
        return "", False
    cleaned = clean_text(raw_value, cited, limit=limit)
    if cleaned is not None:
        return polish_user_prose(cleaned), False
    if STAT_RE.search(raw_value):
        return "", True
    draft = _draft_text(raw_value, limit=limit)
    if draft:
        return polish_user_prose(draft), False
    return "", False


def clean_text(value: Any, snippets: str, limit: int = 400) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text or not numbers_backed(text, snippets):
        return None
    return text[:limit]


def clean_label(value: Any, snippets: str, limit: int = 400) -> str | None:
    """Keep short labels (names, titles) when they carry no unsourced $ or % figures."""
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text:
        return None
    if numbers_backed(text, snippets):
        return text[:limit]
    if STAT_RE.search(text):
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


def apply_vendor_check(report: dict[str, Any], confirmed: set[str]) -> None:
    """Drop fallback names a model check did not accept. confirmed is casefolded."""
    rows = report.get("competitors")
    if not isinstance(rows, list) or not confirmed:
        return
    kept = [row for row in rows if str(row.get("name") or "").casefold() in confirmed]
    if not kept or len(kept) == len(rows):
        return
    report["competitors"] = kept
    caveats = report.get("caveats")
    if not isinstance(caveats, list):
        caveats = []
        report["caveats"] = caveats
    if VENDOR_CHECK_NOTE not in caveats:
        caveats.append(VENDOR_CHECK_NOTE)


def decide_status(results: dict[str, AgentResult], evidence: list[dict[str, Any]]) -> str:
    succeeded = [results[name] for name in RESEARCH_AGENTS if name in results and results[name].ok]
    failures = [item for item in results.values() if not item.ok]
    if not evidence and not succeeded:
        return "failed"
    if failures:
        return "partial"
    return "complete"


def _competitor_name(title: str) -> str:
    value = " ".join(title.split())
    for sep in (":", "—", " - ", " | ", " vs ", " Vs "):
        if sep in value:
            value = value.split(sep, 1)[0].strip()
    return value[:80]


def _clean_vendor_phrase(raw: str) -> str:
    text = re.sub(r"^#+\s*", "", " ".join(raw.split()))
    text = re.sub(r"\s*\([^)]*\)", "", text)
    text = _TRAILING_VENDOR.sub("", text)
    return text.strip(" .:-|")


def _is_vendor_name(name: str) -> bool:
    if not name or len(name) < 2 or len(name) > 40:
        return False
    words = name.split()
    if not 1 <= len(words) <= 4:
        return False
    if any(mark in name for mark in "/[]()"):
        return False
    if ":" in name and " " in name:
        return False
    if name[0].islower() and "." not in name:
        return False
    if name.endswith(".") or "[...]" in name:
        return False
    folded = [word.casefold().strip(".") for word in words]
    if name.casefold() in _GENERIC_VENDOR_WORDS:
        return False
    if " " in name:
        for word in words:
            core = word.strip(".,&")
            if not core or core.casefold() in {"and", "of", "the"}:
                continue
            if not core[0].isupper():
                return False
    if "," in name:
        return False
    return any(word not in _GENERIC_VENDOR_WORDS and not word.isdigit() for word in folded)


def _pure_name_list(text: str, *, allow_and: bool = False) -> list[str]:
    splitter = _AND_SPLIT if allow_and else _LIST_SPLIT
    parts = [part.strip() for part in splitter.split(text) if part.strip()]
    if len(parts) < 2:
        return []
    names: list[str] = []
    for part in parts:
        name = _clean_vendor_phrase(part)
        if not _is_vendor_name(name):
            return []
        if name.casefold() not in {item.casefold() for item in names}:
            names.append(name)
    return names


def _list_clause(text: str) -> str:
    clause = re.split(r"\s+##|\s+\*\s+|\s+—|\.\s+", text, maxsplit=1)[0]
    return clause[:120]


def _colon_lists(text: str) -> list[str]:
    names: list[str] = []
    for _left, sep, remainder in _colon_parts(text):
        if not sep:
            continue
        for name in _pure_name_list(_list_clause(remainder)):
            if name.casefold() not in {item.casefold() for item in names}:
                names.append(name)
    return names


def _colon_parts(text: str) -> list[tuple[str, str, str]]:
    parts: list[tuple[str, str, str]] = []
    start = 0
    while True:
        at = text.find(":", start)
        if at < 0:
            break
        left = text[max(0, at - 80) : at]
        remainder = text[at + 1 :]
        parts.append((left, ":", remainder))
        start = at + 1
    return parts


def _numbered_vendors(text: str) -> list[str]:
    names: list[str] = []
    for match in re.finditer(r"(?:^|\s)\d+\.\s+([A-Z][^:\n]{1,40})", text):
        name = _clean_vendor_phrase(match.group(1))
        if _is_vendor_name(name) and name.casefold() not in {item.casefold() for item in names}:
            names.append(name)
    return names


def _include_names(text: str) -> list[str]:
    names: list[str] = []
    for match in _INCLUDE.finditer(text):
        tail = text[match.end() : match.end() + 180]
        clause = re.split(r"\.\s+[A-Z]", tail, maxsplit=1)[0].rstrip(".")
        for name in _pure_name_list(clause, allow_and=True):
            if name.casefold() not in {item.casefold() for item in names}:
                names.append(name)
    return names


def _heading_vendors(text: str) -> list[str]:
    names: list[str] = []
    for match in re.finditer(
        r"###\s+([A-Z][A-Za-z0-9.+]*(?:\s+(?:AI|Labs|Cloud|Energy))?)",
        text,
    ):
        name = _clean_vendor_phrase(match.group(1))
        if _is_vendor_name(name) and name.casefold() not in {item.casefold() for item in names}:
            names.append(name)
    return names


def _bullet_vendors(text: str) -> list[str]:
    names: list[str] = []
    for match in re.finditer(
        r"-\s+([A-Z][A-Za-z0-9.&+ ]{0,40}?)(?=\s+\(|\s+-|\s*:|$)",
        text,
    ):
        name = _clean_vendor_phrase(match.group(1))
        if _is_vendor_name(name) and name.casefold() not in {item.casefold() for item in names}:
            names.append(name)
    if len(names) < 2:
        return []
    return names


def _remember_name(found: list[tuple[str, bool]], name: str, *, listed: bool) -> None:
    cleaned = _clean_vendor_phrase(name)
    if not _is_vendor_name(cleaned):
        return
    key = cleaned.casefold()
    for existing, _was_listed in found:
        if existing.casefold() == key:
            return
    found.append((cleaned, listed))


def _names_from_source(title: str, snippet: str) -> list[tuple[str, bool]]:
    """Vendor names a source actually lists. Article headlines are not vendors."""
    found: list[tuple[str, bool]] = []
    blob = f"{title}\n{snippet}"
    for name in _include_names(blob):
        _remember_name(found, name, listed=True)

    headline = title.split(":", 1)[0]
    for text in (title, snippet):
        for name in _colon_lists(text):
            _remember_name(found, name, listed=True)
        for name in _bullet_vendors(text):
            _remember_name(found, name, listed=True)
        for name in _heading_vendors(text):
            _remember_name(found, name, listed=True)
        for name in _numbered_vendors(text):
            _remember_name(found, name, listed=True)
    subject = _ROUNDUP_SUBJECT.match(" ".join(headline.split()))
    if subject:
        _remember_name(found, subject.group(1), listed=True)

    vs_parts = _VS_SPLIT.split(headline)
    if len(vs_parts) == 2:
        for part in vs_parts:
            _remember_name(found, part, listed=True)

    profile = _PROFILE.match(title)
    if profile:
        _remember_name(found, profile.group(1), listed=False)

    by_vendor = _BY_VENDOR.search(title)
    if by_vendor:
        _remember_name(found, by_vendor.group(1), listed=False)

    if found:
        return found
    single = _competitor_name(title)
    if single:
        return [(single, False)]
    return []


def _positioning_for(name: str, snippet: str, *, listed: bool) -> str:
    text = re.sub(r"^#+\s*", "", " ".join(str(snippet or "").split()))
    if not text:
        return ""
    if not listed:
        return text[:280]
    sentences = re.split(r"(?<=[.!?])\s+", text)
    for sentence in sentences:
        if name.casefold() not in sentence.casefold():
            continue
        if _pure_name_list(sentence) or _pure_name_list(sentence, allow_and=True):
            continue
        return sentence[:280]
    return ""


def _competitors_from_evidence(
    evidence: list[dict[str, Any]],
    known: set[str],
    by_id: dict[str, dict[str, Any]],
    *,
    limit: int = 24,
) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    index_by_name: dict[str, int] = {}
    for item in evidence:
        if item.get("kind") != "competitor":
            continue
        eid = item.get("id")
        if not isinstance(eid, str) or eid not in known:
            continue
        title = str(item.get("title") or "")
        snippet = str(item.get("snippet") or "")
        cited = snippets_for([eid], by_id)
        for name, listed in _names_from_source(title, snippet):
            label = clean_label(name, cited, limit=80)
            if not label:
                continue
            key = label.casefold()
            if key in index_by_name:
                row = kept[index_by_name[key]]
                if eid not in row["evidence_ids"]:
                    row["evidence_ids"].append(eid)
                continue
            if len(kept) >= limit:
                continue
            positioning = _positioning_for(label, snippet, listed=listed)
            positioning = clean_label(positioning, cited, limit=280) or ""
            index_by_name[key] = len(kept)
            kept.append(
                {
                    "name": label,
                    "positioning": positioning,
                    "pricing": "",
                    "weakness": "",
                    "evidence_ids": [eid],
                }
            )
    return kept


def _draft_text(value: Any, limit: int = 400) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text:
        return None
    return text[:limit]


def _take_draft(
    rows: Any,
    key: str,
    limit: int = 8,
) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    if not isinstance(rows, list):
        return kept
    for item in rows[:12]:
        if len(kept) >= limit:
            break
        if not isinstance(item, dict):
            continue
        text = _draft_text(item.get(key), limit=400 if key != "name" else 80)
        if not text:
            continue
        ids = item.get("evidence_ids")
        evidence_ids = (
            [raw_id for raw_id in ids if isinstance(raw_id, str)] if isinstance(ids, list) else []
        )
        kept.append({"text": text, "evidence_ids": evidence_ids, "raw": item, "unverified": True})
    return kept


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
        cited = snippets_for(ids, by_id)
        if ids:
            cleaner = clean_label if key == "name" else clean_text
            text = cleaner(item.get(key), cited)
        else:
            text = None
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
    unguarded = not evidence
    if unguarded:
        caveats.append(EMPTY_CAVEAT)

    overview = []
    market_findings = (outputs.get("market-research") or {}).get("findings")
    if unguarded:
        for item in _take_draft(market_findings, "claim"):
            overview.append(
                {
                    "claim": item["text"],
                    "evidence_ids": item["evidence_ids"],
                    "unverified": True,
                }
            )
    else:
        for item in _take(market_findings, "claim", known, by_id, withheld):
            overview.append({"claim": item["text"], "evidence_ids": item["evidence_ids"]})

    competitors = []
    competitor_rows = (outputs.get("competitor-intel") or {}).get("competitors")
    if unguarded:
        for item in _take_draft(competitor_rows, "name", limit=6):
            raw = item["raw"]
            extras = {
                field: polish_user_prose(
                    _draft_text(raw.get(field), limit=280 if field == "positioning" else 400) or ""
                )
                for field in ("positioning", "pricing", "weakness")
            }
            competitors.append(
                {
                    "name": item["text"],
                    **extras,
                    "evidence_ids": item["evidence_ids"],
                    "unverified": True,
                }
            )
    else:
        for item in _take(competitor_rows, "name", known, by_id, withheld, limit=6):
            raw = item["raw"]
            cited = snippets_for(item["evidence_ids"], by_id)
            grounded_extras: dict[str, str] = {}
            for field in ("positioning", "pricing", "weakness"):
                raw_value = raw.get(field)
                limit = 280 if field == "positioning" else 400
                text, dropped = competitor_field_text(raw_value, cited, limit=limit)
                if dropped:
                    withheld[0] += 1
                grounded_extras[field] = text
            competitors.append(
                {
                    "name": item["text"],
                    **grounded_extras,
                    "evidence_ids": item["evidence_ids"],
                }
            )

    if not competitors and isinstance(outputs.get("competitor-intel"), dict):
        comp_evidence = [row for row in evidence if row.get("kind") == "competitor"]
        if comp_evidence:
            competitors = _competitors_from_evidence(comp_evidence, known, by_id)
            if competitors:
                caveats.append(COMPETITOR_FALLBACK)

    pain_points = []
    pain_rows = (outputs.get("customer-intel") or {}).get("pain_points")
    if unguarded:
        for item in _take_draft(pain_rows, "summary"):
            pain_points.append(
                {
                    "summary": item["text"],
                    "evidence_ids": item["evidence_ids"],
                    "unverified": True,
                }
            )
    else:
        for item in _take(pain_rows, "summary", known, by_id, withheld):
            pain_points.append({"summary": item["text"], "evidence_ids": item["evidence_ids"]})

    opportunities = []
    opportunity_rows = (outputs.get("opportunity-analyst") or {}).get("opportunities")
    if unguarded:
        for item in _take_draft(opportunity_rows, "title", limit=4):
            raw = item["raw"]
            summary = _draft_text(raw.get("summary"))
            if not summary:
                continue
            opportunities.append(
                {
                    "title": item["text"],
                    "segment": _draft_text(raw.get("segment")) or "",
                    "summary": summary,
                    "sources": 0,
                    "domains": 0,
                    "pillars": [],
                    "evidence_ids": item["evidence_ids"],
                    "unverified": True,
                }
            )
    else:
        for item in _take(opportunity_rows, "title", known, by_id, withheld, limit=4):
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
            if (
                isinstance(raw.get("segment"), str)
                and raw.get("segment").strip()
                and segment is None
            ):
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

    if unguarded:
        strategy = _strategy_draft(outputs.get("strategy-director"))
        strategy_note = ""
        if isinstance(outputs.get("strategy-director"), dict) and strategy is None:
            strategy_note = "Strategy could not be read from the model output."
    else:
        strategy = _strategy(outputs.get("strategy-director"), known, by_id, evidence, withheld)
        strategy_note = ""
        if isinstance(outputs.get("strategy-director"), dict) and strategy is None:
            caveats.append(STRATEGY_WITHHELD)
            strategy_note = STRATEGY_WITHHELD
    if evidence and not opportunities:
        caveats.append(NO_OPPORTUNITY)
    withheld_note = withheld_caveat(withheld[0]) if withheld[0] else ""
    grounding_note = ""
    if withheld_note:
        caveats.append(withheld_note)
        grounding_note = GROUNDING_NOTE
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
        "strategy_note": strategy_note,
        "evidence": evidence,
        "citation_index": build_citation_index(evidence),
        "caveats": caveats,
        "withheld_note": withheld_note,
        "grounding_note": grounding_note,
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
    raw_steps = raw.get("mvp")
    steps = raw_steps if isinstance(raw_steps, list) else []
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
    raw_notes = raw.get("challenges")
    notes = raw_notes if isinstance(raw_notes, list) else []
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


def _strategy_draft(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    product = _draft_text(raw.get("product"))
    customers = _draft_text(raw.get("customers"))
    if not product or not customers:
        return None
    mvp: list[str] = []
    raw_steps = raw.get("mvp")
    steps = raw_steps if isinstance(raw_steps, list) else []
    for step in steps[:5]:
        if len(mvp) >= 3:
            break
        cleaned = _draft_text(step)
        if cleaned:
            mvp.append(cleaned)
    challenges: list[str] = []
    raw_notes = raw.get("challenges")
    notes = raw_notes if isinstance(raw_notes, list) else []
    for note in notes[:5]:
        if len(challenges) >= 4:
            break
        cleaned = _draft_text(note)
        if cleaned:
            challenges.append(cleaned)
    ids = raw.get("evidence_ids")
    evidence_ids = [item for item in ids if isinstance(item, str)] if isinstance(ids, list) else []
    return {
        "product": product,
        "customers": customers,
        "mvp": mvp,
        "challenges": challenges,
        "evidence_ids": evidence_ids,
        "unverified": True,
    }
