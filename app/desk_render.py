"""HTML builders shared by the Streamlit desk (static desk uses main.js in the browser)."""

from __future__ import annotations

import html
from collections.abc import Callable
from typing import Any

from app.citations import (
    REF_COLLAPSE_AT,
    build_citation_index,
    citation_meta_line,
    citation_title,
    reference_anchor,
    sorted_evidence_ids,
)
from app.desk_constants import (
    COMPETITOR_FIELDS,
    FEED_VISIBLE,
    LABELS,
    RESEARCH_ROSTER_AGENTS,
    ROSTER,
    STATE_TEXT,
    TERMINAL,
    WAITING,
    format_agent_duration,
    format_agent_roster_detail,
    format_agent_tokens,
    idle_states,
)
from app.grounding import UNVERIFIED_FIELD_NOTE

__all__ = [
    "LABELS",
    "ROSTER",
    "TERMINAL",
    "WAITING",
    "apply_event",
    "breadth_text",
    "evidence_html",
    "evidence_index",
    "idle_states",
    "opportunities_html",
    "panels_html",
    "status_html",
]


def esc(value: object) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _external_link(url: object) -> str:
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return ""
    return (
        f'<a class="reference-open" href="{esc(url)}" rel="noopener noreferrer" '
        f'target="_blank">Open</a>'
    )


def reference_item_html(
    ev_id: str, by_id: dict[str, dict[str, Any]], citation_index: dict[str, int]
) -> str:
    item = by_id.get(ev_id) or {}
    ref = citation_index.get(ev_id, 0)
    title = citation_title(item)
    if not title and not ref:
        return ""
    anchor = reference_anchor(ref) if ref else ""
    title_html = (
        f'<a class="reference-title" href="#{esc(anchor)}">{esc(title or ev_id)}</a>'
        if anchor
        else f'<span class="reference-title">{esc(title or ev_id)}</span>'
    )
    meta_line = citation_meta_line(item)
    num = f'<span class="field-label">{ref}:</span> ' if ref else ""
    open_html = _external_link(item.get("url"))
    meta_bits: list[str] = []
    if meta_line:
        meta_bits.append(esc(meta_line))
    if open_html:
        meta_bits.append(open_html)
    meta_html = f'<p class="note reference-meta">{" · ".join(meta_bits)}</p>' if meta_bits else ""
    return f'<div class="reference-entry"><p>{num}{title_html}</p>{meta_html}</div>'


def meta(
    ids: list[str] | None,
    by_id: dict[str, dict[str, Any]],
    citation_index: dict[str, int] | None = None,
) -> str:
    if citation_index is not None:
        index = citation_index
    else:
        index = build_citation_index(list(by_id.values()))
    refs = sorted_evidence_ids(ids, index)
    if not refs:
        return ""
    items = "".join(reference_item_html(i, by_id, index) for i in refs)
    list_html = f'<div class="references-list">{items}</div>'
    if len(refs) > REF_COLLAPSE_AT:
        return (
            '<div class="labeled-section references">'
            f'<details class="references-collapse">'
            f'<summary class="references-summary field-label section-label">'
            f"References ({len(refs)})</summary>"
            f"{list_html}</details></div>"
        )
    return (
        '<div class="labeled-section references">'
        '<p><span class="field-label">References:</span></p>'
        f"{list_html}</div>"
    )


def evidence_index(rows: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for row in rows or []:
        if row.get("id"):
            out[str(row["id"])] = row
    return out


def tool_log_line(payload: dict[str, Any]) -> str:
    tool = " ".join(str(payload.get("tool") or "tool").split())
    detail = " ".join(str(payload.get("detail") or "").split())
    if detail:
        tail = detail if len(detail) <= 96 else f"{detail[:93]}…"
        return f"{tool} {tail}"
    return tool


def _agent_state_label(
    state: str,
    usage: dict[str, int] | None,
    duration_ms: int | None = None,
) -> str:
    if state in {"done", "failed", "skipped"}:
        detail = format_agent_roster_detail(usage, duration_ms)
        if detail:
            return detail
    return STATE_TEXT.get(state, state)


def _research_roster_state_html(
    state: str,
    usage: dict[str, int] | None,
    duration_ms: int | None,
) -> str:
    timing = format_agent_duration(duration_ms)
    if state in {"done", "failed", "skipped"}:
        tokens = format_agent_tokens(
            (usage or {}).get("input_tokens"),
            (usage or {}).get("output_tokens"),
        )
        if tokens or timing:
            primary = esc(tokens) if tokens else esc(STATE_TEXT.get(state, state))
            secondary = esc(timing) if timing else "\u00a0"
            return (
                '<span class="state state-stacked">'
                f'<span class="state-primary">{primary}</span>'
                f'<span class="state-secondary">{secondary}</span>'
                "</span>"
            )
    primary = esc(STATE_TEXT.get(state, state))
    return (
        '<span class="state state-stacked">'
        f'<span class="state-primary">{primary}</span>'
        '<span class="state-secondary">\u00a0</span>'
        "</span>"
    )


def _roster_state_html(
    name: str,
    state: str,
    usage: dict[str, int] | None,
    duration_ms: int | None,
) -> str:
    if name in RESEARCH_ROSTER_AGENTS:
        return _research_roster_state_html(state, usage, duration_ms)
    return f'<span class="state">{esc(_agent_state_label(state, usage, duration_ms))}</span>'


def apply_event(
    event: dict[str, Any],
    *,
    states: dict[str, str],
    log: list[tuple[str, str]],
    timings: dict[str, int] | None = None,
    agent_usage: dict[str, dict[str, int]] | None = None,
    llm_view: dict[str, str] | None = None,
) -> None:
    kind = event.get("kind")
    agent = str(event.get("agent") or "")
    payload = event.get("payload") or {}
    label = LABELS.get(agent, agent)
    if kind == "agent_start" and agent:
        states[agent] = "running"
        if timings is not None:
            timings.pop(agent, None)
        if agent_usage is not None:
            agent_usage.pop(agent, None)
    elif kind == "agent_end" and agent:
        duration_ms = int(payload.get("duration_ms") or 0)
        if timings is not None:
            timings[agent] = duration_ms
        if agent_usage is not None:
            agent_usage[agent] = {
                "input_tokens": int(payload.get("input_tokens") or 0),
                "output_tokens": int(payload.get("output_tokens") or 0),
            }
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
    elif kind == "tool_use" and agent:
        log.append((label, tool_log_line(payload)))
    elif kind == "evidence":
        who = label if agent else "evidence"
        title = " ".join(str(payload.get("title") or "").split())
        log.append((who, f"Filed {title or payload.get('id') or 'a source'}"))
    elif kind == "plan" and isinstance(payload.get("steps"), list) and payload["steps"]:
        log.append(("Orchestrator", str(payload["steps"][0])))


def roster_html(
    states: dict[str, str],
    timings: dict[str, int] | None = None,
    *,
    agent_usage: dict[str, dict[str, int]] | None = None,
) -> str:
    parts = ['<section class="roster" aria-label="Agent roster">']
    for name, wide in ROSTER:
        state = states.get(name, "idle")
        usage = (agent_usage or {}).get(name) if agent_usage else None
        duration_ms = (timings or {}).get(name) if timings else None
        wide_cls = " wide" if wide else ""
        parts.append(
            f'<article class="agent{wide_cls}" data-state="{esc(state)}">'
            f'<span class="who">{esc(LABELS[name])}</span>'
            f"{_roster_state_html(name, state, usage, duration_ms)}"
            "</article>"
        )
    parts.append("</section>")
    return "".join(parts)


def llm_stream_html(view: dict[str, str] | None) -> str:
    text = " ".join(str((view or {}).get("text") or "").split())
    if not text:
        return ""
    agent = esc((view or {}).get("agent") or "Agent")
    channel = esc((view or {}).get("channel") or "thinking")
    return (
        '<section class="panel span llm-stream-panel">'
        "<h2>Live reasoning</h2>"
        f'<p class="note">{agent} · {channel}</p>'
        f'<pre class="llm-stream">{esc((view or {}).get("text") or "")}</pre>'
        "</section>"
    )


def feed_html(log: list[tuple[str, str]]) -> str:
    items = []
    for label, text in reversed(log[-FEED_VISIBLE:]):
        items.append(f"<li><span>{esc(label)}</span><span>{esc(text)}</span></li>")
    return f'<ol class="feed">{"".join(items)}</ol>'


def banner_html(text: str) -> str:
    if not text:
        return '<div class="banner-slot"></div>'
    return f'<p class="banner">{esc(text)}</p>'


def headline(banner: str, detail: str) -> str:
    label = (banner or "").strip()
    extra = " ".join(str(detail or "").split())
    if label and extra:
        return f"{label} {extra}"
    return label or extra


def cards_or_empty(rows: list[dict[str, Any]] | None, draw: Callable[..., str]) -> str:
    if not rows:
        return '<p class="empty">Nothing cited yet.</p>'
    return "".join(draw(row, index) for index, row in enumerate(rows))


def unverified_card_note_html(row: dict[str, Any] | None) -> str:
    if not isinstance(row, dict) or not row.get("unverified"):
        return ""
    return f'<p class="note card-unverified">{esc(UNVERIFIED_FIELD_NOTE)}</p>'


def labeled_field_html(label: str, value: object, *, note: bool = False) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        return ""
    cls = ' class="note"' if note else ""
    return f"<p{cls}>" f'<span class="field-label">{esc(label)}:</span> ' f"{esc(text)}</p>"


def competitor_field_html(label: str, value: object) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        return ""
    return labeled_field_html(label, text)


def labeled_list_section(label: str, items: list[str], *, ordered: bool, empty: str) -> str:
    tag = "ol" if ordered else "ul"
    if items:
        inner = f"<{tag}>" + "".join(f"<li>{esc(step)}</li>" for step in items) + f"</{tag}>"
    else:
        inner = f"<p>{esc(empty)}</p>"
    return (
        f'<div class="labeled-section">'
        f'<p class="field-label section-label">{esc(label)}</p>{inner}</div>'
    )


def overview_html(
    rows: list[dict[str, Any]] | None,
    by_id: dict[str, dict[str, Any]],
    citation_index: dict[str, int] | None = None,
) -> str:
    return cards_or_empty(
        rows,
        lambda row, _index: (
            '<article class="card">'
            f"{labeled_field_html('Finding', row.get('claim'))}"
            f"{unverified_card_note_html(row)}"
            f"{meta(row.get('evidence_ids'), by_id, citation_index)}</article>"
        ),
    )


def competitors_html(
    rows: list[dict[str, Any]] | None,
    by_id: dict[str, dict[str, Any]],
    citation_index: dict[str, int] | None = None,
) -> str:
    def draw(row: dict[str, Any], _index: int) -> str:
        lines = "".join(
            competitor_field_html(label, row.get(key)) for key, label in COMPETITOR_FIELDS
        )
        return (
            '<article class="card">'
            f"<h3>{esc(row.get('name') or '')}</h3>{lines}"
            f"{unverified_card_note_html(row)}"
            f"{meta(row.get('evidence_ids'), by_id, citation_index)}</article>"
        )

    return cards_or_empty(rows, draw)


def pains_html(
    rows: list[dict[str, Any]] | None,
    by_id: dict[str, dict[str, Any]],
    citation_index: dict[str, int] | None = None,
) -> str:
    return cards_or_empty(
        rows,
        lambda row, _index: (
            '<article class="card">'
            f"{labeled_field_html('Pain point', row.get('summary'))}"
            f"{unverified_card_note_html(row)}"
            f"{meta(row.get('evidence_ids'), by_id, citation_index)}</article>"
        ),
    )


def _text_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if item is not None and str(item).strip()]


def breadth_text(row: dict[str, Any]) -> str:
    domains = int(row.get("domains") or 0)
    pillars_raw = row.get("pillars")
    raw_pillars: list[Any] = pillars_raw if isinstance(pillars_raw, list) else []
    pillars = ", ".join(str(p).capitalize() for p in raw_pillars if p)
    domain_part = f"{domains} {'domain' if domains == 1 else 'domains'}" if domains else ""
    return " · ".join(part for part in (domain_part, pillars) if part)


def opportunities_html(
    rows: list[dict[str, Any]] | None,
    by_id: dict[str, dict[str, Any]],
    citation_index: dict[str, int] | None = None,
) -> str:
    def draw(row: dict[str, Any], _index: int) -> str:
        fields = "".join(
            (
                labeled_field_html("Segment", row.get("segment")),
                labeled_field_html("Summary", row.get("summary")),
                labeled_field_html("Evidence breadth", breadth_text(row), note=True),
            )
        )
        return (
            '<article class="card">'
            f"<h3>{esc(row.get('title') or '')}</h3>"
            f"{fields}{unverified_card_note_html(row)}"
            f"{meta(row.get('evidence_ids'), by_id, citation_index)}</article>"
        )

    return cards_or_empty(rows, draw)


def strategy_html(
    strategy: dict[str, Any] | None,
    by_id: dict[str, dict[str, Any]],
    citation_index: dict[str, int] | None = None,
    *,
    strategy_note: str = "",
) -> str:
    if not strategy:
        note = str(strategy_note or "").strip()
        if note:
            return f'<p class="empty note">{esc(note)}</p>'
        return '<p class="empty">No grounded strategy.</p>'
    steps = _text_list(strategy.get("mvp"))
    challenges = _text_list(strategy.get("challenges"))
    return (
        f"<h3>{esc(strategy.get('product') or '')}</h3>"
        f"{labeled_field_html('Target customers', strategy.get('customers'))}"
        f"{labeled_list_section('MVP', steps, ordered=True, empty='No grounded MVP steps.')}"
        f"{labeled_list_section('Challenges', challenges, ordered=False, empty='No grounded challenges.')}"
        f"{unverified_card_note_html(strategy)}"
        f"{meta(strategy.get('evidence_ids'), by_id, citation_index)}"
    )


def evidence_html(
    rows: list[dict[str, Any]] | None,
    citation_index: dict[str, int] | None = None,
) -> str:
    index = citation_index or build_citation_index(rows)

    def draw(row: dict[str, Any], _index: int) -> str:
        ev_id = str(row.get("id") or "")
        ref = index.get(ev_id, 0)
        anchor = reference_anchor(ref) if ref else ""
        anchor_attr = f' id="{esc(anchor)}"' if anchor else ""
        num = f'<span class="field-label">{ref}:</span> ' if ref else ""
        meta_line = citation_meta_line(row)
        source = str(row.get("source") or "").strip()
        meta_label = f"{meta_line} · {source}" if source and meta_line else meta_line or source
        url = row.get("url")
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            url_html = f'<p><a href="{esc(url)}" rel="noopener noreferrer" target="_blank">{esc(url)}</a></p>'
        else:
            url_html = f"<p>{esc(url or '')}</p>"
        title = citation_title(row, limit=120) or ev_id
        return (
            f'<article class="evidence reference-card"{anchor_attr}>'
            f'<p>{num}<span class="reference-title">{esc(title)}</span></p>'
            f'<p class="note reference-meta">{esc(meta_label)}</p>'
            f"<p>{esc(row.get('snippet') or '')}</p>{url_html}</article>"
        )

    return cards_or_empty(rows, draw)


def caveats_html(rows: list[str] | None, *, withheld_note: str = "") -> str:
    withheld = str(withheld_note or "").strip()
    notes = [note for note in (rows or []) if str(note or "").strip() and note != withheld]
    top = f'<p class="note caveat-withheld">{esc(withheld)}</p>' if withheld else ""
    if not notes:
        body = "" if withheld else '<p class="empty">None.</p>'
        return top + body
    return top + "<ul>" + "".join(f"<li>{esc(note)}</li>" for note in notes) + "</ul>"


def usage_html(usage: dict[str, Any] | None) -> str:
    if not usage:
        return '<p class="empty">No usage recorded.</p>'
    text = (
        f"Model calls {usage.get('llm_calls', 0)}. "
        f"Tokens in {usage.get('input_tokens', 0)}, out {usage.get('output_tokens', 0)}. "
        f"Cost {usage.get('cost_usd', 0)}. LangSmith {usage.get('langsmith', 'skipped')}. "
        f"Run time {usage.get('latency_ms', 0)} ms."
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
        f'<section class="panel span"><h2>References</h2>{WAITING}</section>'
        '<section class="panel"><h2>Caveats</h2><p class="empty">None yet.</p>'
        '<p class="note" id="grounding-note"></p></section>'
        '<section class="panel"><h2>Usage</h2><p class="empty">No run yet.</p></section>'
        "</div>"
    )


def panels_html(snap: dict[str, Any]) -> str:
    report = snap.get("report") or {}
    evidence_rows = report.get("evidence") or snap.get("evidence")
    by_id = evidence_index(evidence_rows)
    citation_index = report.get("citation_index") or build_citation_index(evidence_rows)
    note = esc(report.get("opportunity_note") or "")
    grounding_note = esc(report.get("grounding_note") or "")
    grounding_html = (
        f'<p class="note" id="grounding-note">{grounding_note}</p>'
        if grounding_note
        else '<p class="note" id="grounding-note"></p>'
    )
    return (
        '<div class="panels">'
        f'<section class="panel"><h2>Market overview</h2>'
        f"{overview_html(report.get('overview'), by_id, citation_index)}</section>"
        f'<section class="panel"><h2>Competitor map</h2>'
        f"{competitors_html(report.get('competitors'), by_id, citation_index)}</section>"
        f'<section class="panel"><h2>Customer pain</h2>'
        f"{pains_html(report.get('pain_points'), by_id, citation_index)}</section>"
        '<section class="panel"><h2>Opportunities</h2>'
        f"{opportunities_html(report.get('opportunities'), by_id, citation_index)}"
        f'<p class="note">{note}</p></section>'
        f'<section class="panel span"><h2>Strategy</h2>'
        f"{strategy_html(report.get('strategy'), by_id, citation_index, strategy_note=str(report.get('strategy_note') or ''))}</section>"
        '<section class="panel span"><h2>References</h2>'
        f"{evidence_html(evidence_rows, citation_index)}</section>"
        '<section class="panel"><h2>Caveats</h2>'
        f'{caveats_html(report.get("caveats"), withheld_note=str(report.get("withheld_note") or ""))}{grounding_html}</section>'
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
    timings: dict[str, int] | None = None,
    agent_usage: dict[str, dict[str, int]] | None = None,
    llm_view: dict[str, str] | None = None,
) -> dict[str, str]:
    """Return HTML fragments for banner, status, roster, feed, and panels."""
    terminal_snap = snap if snap is not None and str(snap.get("status") or "") in TERMINAL else None
    if terminal_snap is not None:
        detail = (
            str(terminal_snap.get("error") or "").strip() or f"Run {terminal_snap.get('status')}."
        )
        banner_text = headline(banner, detail)
        status_body = ""
        panels_body = panels_html(terminal_snap)
    else:
        banner_text = banner
        status_body = status_html(status, None)
        panels_body = waiting_panels()
    return {
        "banner": banner_html(banner_text),
        "status": status_body,
        "roster": roster_html(states, timings, agent_usage=agent_usage),
        "feed": feed_html(log),
        "thinking": "",
        "panels": panels_body,
    }
