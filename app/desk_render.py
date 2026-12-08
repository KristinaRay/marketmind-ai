"""HTML builders shared by the Streamlit desk (static desk uses main.js in the browser)."""

from __future__ import annotations

import html
from collections.abc import Callable
from typing import Any

from app.desk_constants import (
    LABELS,
    ROSTER,
    STATE_TEXT,
    TERMINAL,
    WAITING,
    idle_states,
)

__all__ = [
    "LABELS",
    "ROSTER",
    "TERMINAL",
    "WAITING",
    "apply_event",
    "breadth_text",
    "cite_name",
    "evidence_html",
    "evidence_index",
    "idle_states",
    "opportunities_html",
    "panels_html",
    "status_html",
]


def esc(value: object) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def cite_name(ev_id: str, by_id: dict[str, dict[str, Any]]) -> str:
    item = by_id.get(ev_id) or {}
    title = " ".join(str(item.get("title") or "").split())
    if not title:
        return ev_id
    if len(title) > 72:
        title = title[:69] + "…"
    return f"{ev_id}: {title}"


def cite_html(ev_id: str, by_id: dict[str, dict[str, Any]]) -> str:
    name = esc(cite_name(ev_id, by_id))
    url = (by_id.get(ev_id) or {}).get("url")
    if isinstance(url, str) and url.startswith(("http://", "https://")):
        return f'<a href="{esc(url)}" rel="noopener noreferrer" target="_blank">{name}</a>'
    return name


def meta(ids: list[str] | None, by_id: dict[str, dict[str, Any]]) -> str:
    body = " · ".join(cite_html(i, by_id) for i in (ids or []))
    return f'<p class="meta">{body}</p>'


def evidence_index(rows: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for row in rows or []:
        if row.get("id"):
            out[str(row["id"])] = row
    return out


def apply_event(
    event: dict[str, Any], *, states: dict[str, str], log: list[tuple[str, str]]
) -> None:
    kind = event.get("kind")
    agent = str(event.get("agent") or "")
    payload = event.get("payload") or {}
    label = LABELS.get(agent, agent)
    if kind == "agent_start" and agent:
        states[agent] = "running"
    elif kind == "agent_end" and agent:
        if payload.get("skipped"):
            states[agent] = "skipped"
            tail = "Skipped"
        elif payload.get("ok"):
            states[agent] = "done"
            tail = "Finished"
        else:
            states[agent] = "failed"
            tail = "Stopped"
        log.append((label, tail))
    elif kind == "evidence":
        title = " ".join(str(payload.get("title") or "").split())
        log.append((label, f"Filed {title or payload.get('id') or 'a source'}"))
    elif kind == "plan" and isinstance(payload.get("steps"), list) and payload["steps"]:
        log.append(("Orchestrator", str(payload["steps"][0])))


def roster_html(states: dict[str, str]) -> str:
    parts = ['<section class="roster" aria-label="Agent roster">']
    for name, wide in ROSTER:
        state = states.get(name, "idle")
        wide_cls = " wide" if wide else ""
        parts.append(
            f'<article class="agent{wide_cls}" data-state="{esc(state)}">'
            f'<span class="who">{esc(LABELS[name])}</span>'
            f'<span class="state">{esc(STATE_TEXT.get(state, state))}</span>'
            "</article>"
        )
    parts.append("</section>")
    return "".join(parts)


def feed_html(log: list[tuple[str, str]]) -> str:
    items = []
    for label, text in reversed(log[-8:]):
        items.append(f"<li><span>{esc(label)}</span><span>{esc(text)}</span></li>")
    return f'<ol class="feed">{"".join(items)}</ol>'


def banner_html(text: str) -> str:
    if not text:
        return '<div class="banner-slot"></div>'
    return f'<p class="banner">{esc(text)}</p>'


def cards_or_empty(rows: list[dict[str, Any]] | None, draw: Callable[..., str]) -> str:
    if not rows:
        return '<p class="empty">Nothing cited yet.</p>'
    return "".join(draw(row, index) for index, row in enumerate(rows))


def overview_html(rows: list[dict[str, Any]] | None, by_id: dict[str, dict[str, Any]]) -> str:
    return cards_or_empty(
        rows,
        lambda row, _index: (
            '<article class="card">'
            f"<p>{esc(row.get('claim') or '')}</p>"
            f"{meta(row.get('evidence_ids'), by_id)}</article>"
        ),
    )


def competitors_html(rows: list[dict[str, Any]] | None, by_id: dict[str, dict[str, Any]]) -> str:
    def draw(row: dict[str, Any], _index: int) -> str:
        lines = "".join(
            f"<p>{esc(row.get(key))}</p>"
            for key in ("positioning", "pricing", "weakness")
            if row.get(key)
        )
        return (
            '<article class="card">'
            f"<h3>{esc(row.get('name') or '')}</h3>{lines}{meta(row.get('evidence_ids'), by_id)}</article>"
        )

    return cards_or_empty(rows, draw)


def pains_html(rows: list[dict[str, Any]] | None, by_id: dict[str, dict[str, Any]]) -> str:
    return cards_or_empty(
        rows,
        lambda row, _index: (
            '<article class="card">'
            f"<p>{esc(row.get('summary') or '')}</p>{meta(row.get('evidence_ids'), by_id)}</article>"
        ),
    )


def breadth_text(row: dict[str, Any]) -> str:
    domains = int(row.get("domains") or 0)
    raw_pillars = row.get("pillars") if isinstance(row.get("pillars"), list) else []
    pillars = ", ".join(str(p).capitalize() for p in raw_pillars if p)
    domain_part = f"{domains} {'domain' if domains == 1 else 'domains'}" if domains else ""
    return " · ".join(part for part in (domain_part, pillars) if part)


def opportunities_html(rows: list[dict[str, Any]] | None, by_id: dict[str, dict[str, Any]]) -> str:
    def draw(row: dict[str, Any], _index: int) -> str:
        segment = row.get("segment") or ""
        segment_html = f"<p>{esc(segment)}</p>" if segment else ""
        summary = row.get("summary") or ""
        summary_html = f"<p>{esc(summary)}</p>" if summary else ""
        breadth = breadth_text(row)
        breadth_html = f'<p class="note">{esc(breadth)}</p>' if breadth else ""
        return (
            '<article class="card">'
            f"<h3>{esc(row.get('title') or '')}</h3>"
            f"{segment_html}{summary_html}{breadth_html}"
            f"{meta(row.get('evidence_ids'), by_id)}</article>"
        )

    return cards_or_empty(rows, draw)


def strategy_html(strategy: dict[str, Any] | None, by_id: dict[str, dict[str, Any]]) -> str:
    if not strategy:
        return '<p class="empty">No grounded strategy.</p>'
    steps = strategy.get("mvp") if isinstance(strategy.get("mvp"), list) else []
    if steps:
        step_html = "<ol>" + "".join(f"<li>{esc(step)}</li>" for step in steps) + "</ol>"
    else:
        step_html = "<p>No grounded MVP steps.</p>"
    challenges = strategy.get("challenges") if isinstance(strategy.get("challenges"), list) else []
    challenge_html = "<ul>" + "".join(f"<li>{esc(note)}</li>" for note in challenges) + "</ul>"
    return (
        f"<h3>{esc(strategy.get('product') or '')}</h3>"
        f"<p>{esc(strategy.get('customers') or '')}</p>"
        f"{step_html}{challenge_html}{meta(strategy.get('evidence_ids'), by_id)}"
    )


def evidence_html(rows: list[dict[str, Any]] | None) -> str:
    def draw(row: dict[str, Any], _index: int) -> str:
        url = row.get("url")
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            url_html = f'<p><a href="{esc(url)}" rel="noopener noreferrer" target="_blank">{esc(url)}</a></p>'
        else:
            url_html = f"<p>{esc(url or '')}</p>"
        meta_label = " · ".join(str(part) for part in (row.get("id"), row.get("source")) if part)
        return (
            '<article class="evidence">'
            f'<p class="meta">{esc(meta_label)}</p>'
            f"<h3>{esc(row.get('title') or '')}</h3>"
            f"<p>{esc(row.get('snippet') or '')}</p>{url_html}</article>"
        )

    return cards_or_empty(rows, draw)


def caveats_html(rows: list[str] | None) -> str:
    if not rows:
        return '<p class="empty">None.</p>'
    return "<ul>" + "".join(f"<li>{esc(note)}</li>" for note in rows) + "</ul>"


def usage_html(usage: dict[str, Any] | None) -> str:
    if not usage:
        return '<p class="empty">No usage recorded.</p>'
    text = (
        f"Model calls {usage.get('llm_calls', 0)}. "
        f"Tokens in {usage.get('input_tokens', 0)}, out {usage.get('output_tokens', 0)}. "
        f"Cost {usage.get('cost_usd', 0)}. LangSmith {usage.get('langsmith', 'skipped')}. "
        f"{usage.get('latency_ms', 0)} ms."
    )
    return f"<p>{esc(text)}</p>"


def waiting_panels() -> str:
    return (
        '<div class="panels">'
        f'<section class="panel"><h2>Market overview</h2>{WAITING}</section>'
        f'<section class="panel"><h2>Competitor map</h2>{WAITING}</section>'
        f'<section class="panel"><h2>Customer pain</h2>{WAITING}</section>'
        f'<section class="panel"><h2>Opportunities</h2>{WAITING}<p class="note"></p></section>'
        f'<section class="panel span"><h2>Strategy</h2>{WAITING}</section>'
        f'<section class="panel span"><h2>Evidence</h2>{WAITING}</section>'
        '<section class="panel"><h2>Caveats</h2><p class="empty">None yet.</p></section>'
        '<section class="panel"><h2>Usage</h2><p class="empty">No run yet.</p></section>'
        "</div>"
    )


def panels_html(snap: dict[str, Any]) -> str:
    report = snap.get("report") or {}
    by_id = evidence_index(report.get("evidence") or snap.get("evidence"))
    note = esc(report.get("opportunity_note") or "")
    return (
        '<div class="panels">'
        f'<section class="panel"><h2>Market overview</h2>{overview_html(report.get("overview"), by_id)}</section>'
        f'<section class="panel"><h2>Competitor map</h2>{competitors_html(report.get("competitors"), by_id)}</section>'
        f'<section class="panel"><h2>Customer pain</h2>{pains_html(report.get("pain_points"), by_id)}</section>'
        '<section class="panel"><h2>Opportunities</h2>'
        f'{opportunities_html(report.get("opportunities"), by_id)}<p class="note">{note}</p></section>'
        f'<section class="panel span"><h2>Strategy</h2>{strategy_html(report.get("strategy"), by_id)}</section>'
        '<section class="panel span"><h2>Evidence</h2>'
        f"{evidence_html(report.get('evidence') or snap.get('evidence'))}</section>"
        f'<section class="panel"><h2>Caveats</h2>{caveats_html(report.get("caveats"))}</section>'
        f'<section class="panel"><h2>Usage</h2>'
        f"{usage_html(snap.get('usage') or report.get('usage'))}</section>"
        "</div>"
    )


def status_html(status: str, snap: dict[str, Any] | None) -> str:
    if snap:
        err = snap.get("error")
        if err:
            return f'<p class="status">{esc(err)}</p>'
        run_status = str(snap.get("status") or "")
        if run_status == "complete":
            return ""
        if run_status in TERMINAL:
            return f'<p class="status">Run {esc(run_status)}.</p>'
    text = (status or "").strip()
    if not text:
        return ""
    return f'<p class="status">{esc(text)}</p>'


def paint_slots(
    *,
    banner: str,
    status: str,
    states: dict[str, str],
    log: list[tuple[str, str]],
    snap: dict[str, Any] | None,
) -> dict[str, str]:
    """Return HTML fragments for banner, status, roster, feed, and panels."""
    done = bool(snap) and snap.get("status") in TERMINAL
    status_body = status_html(status, snap if done else None)
    return {
        "banner": banner_html(banner),
        "status": status_body,
        "roster": roster_html(states),
        "feed": feed_html(log),
        "panels": panels_html(snap) if done else waiting_panels(),
    }
