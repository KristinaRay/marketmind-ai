"""Run-scoped bibliography numbers and citation display helpers."""

from __future__ import annotations

from typing import Any

from app.url_util import domain_from_url

REF_COLLAPSE_AT = 3

KIND_LABELS = {
    "market": "Market",
    "competitor": "Competitor",
    "customer": "Customer",
}


def build_citation_index(evidence: list[dict[str, Any]] | None) -> dict[str, int]:
    index: dict[str, int] = {}
    for pos, row in enumerate(evidence or []):
        ev_id = row.get("id")
        if ev_id:
            index[str(ev_id)] = pos + 1
    return index


def citation_title(row: dict[str, Any] | None, *, limit: int = 80) -> str:
    if not row:
        return ""
    title = " ".join(str(row.get("title") or "").split())
    if not title:
        return ""
    if len(title) > limit:
        return title[: limit - 1] + "…"
    return title


def kind_label(kind: str | None) -> str:
    if not kind:
        return ""
    return KIND_LABELS.get(str(kind), str(kind).capitalize())


def citation_meta_line(row: dict[str, Any] | None) -> str:
    if not row:
        return ""
    parts: list[str] = []
    domain = domain_from_url(str(row.get("url") or ""))
    if domain:
        parts.append(domain)
    label = kind_label(str(row.get("kind") or ""))
    if label:
        parts.append(label)
    return " · ".join(parts)


def reference_anchor(ref: int) -> str:
    return f"reference-{ref}"


def sorted_evidence_ids(ids: list[str] | None, citation_index: dict[str, int] | None) -> list[str]:
    refs = [item for item in (ids or []) if item]
    if citation_index:
        refs.sort(key=lambda item: citation_index.get(item, 10**9))
    return refs
