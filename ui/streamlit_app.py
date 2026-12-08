"""MarketMind Streamlit desk — same layout as static/index.html."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import httpx
import streamlit as st
from app.desk_constants import DEFAULT_BRIEF, TERMINAL, banner_for, idle_states
from app.desk_render import apply_event, esc, paint_slots, status_html

ROOT = Path(__file__).resolve().parent.parent


def api_base() -> str:
    return os.environ.get("MARKETMIND_API_URL", "http://127.0.0.1:8000").rstrip("/")


def poll_run(
    client: httpx.Client,
    run_id: str,
    seq: int,
    states: dict[str, str],
    log: list[tuple[str, str]],
) -> tuple[int, dict[str, Any]]:
    listed = client.get(f"/api/runs/{run_id}/events/list", params={"after": seq}, timeout=30.0)
    listed.raise_for_status()
    body = listed.json()
    for event in body.get("events") or []:
        apply_event(event, states=states, log=log)
        seq = int(event.get("seq") or seq)
    snap = client.get(f"/api/runs/{run_id}", timeout=30.0)
    snap.raise_for_status()
    return int(body.get("last_seq") or seq), snap.json()


def paint(
    slots: dict[str, Any],
    *,
    banner: str,
    status: str,
    states: dict[str, str],
    log: list[tuple[str, str]],
    snap: dict[str, Any] | None,
) -> None:
    html = paint_slots(banner=banner, status=status, states=states, log=log, snap=snap)
    slots["banner"].html(html["banner"])
    if html["status"]:
        slots["status"].html(html["status"])
    else:
        slots["status"].empty()
    slots["roster"].html(html["roster"])
    slots["feed"].html(html["feed"])
    slots["panels"].html(html["panels"])


def ensure_brief() -> None:
    for key, value in DEFAULT_BRIEF.items():
        st.session_state.setdefault(key, value)
    if st.session_state.pop("_apply_sample", False):
        for key, value in DEFAULT_BRIEF.items():
            st.session_state[key] = value
        st.session_state["_start_run"] = True


def error_text(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return "The request failed."
    detail = body.get("detail") if isinstance(body, dict) else None
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list):
        return " ".join(
            str(item.get("msg") or "Check the briefing.")
            for item in detail
            if isinstance(item, dict)
        )
    return "Check the briefing."


def start_briefing(payload: dict[str, Any], error_slot: Any) -> bool:
    error_slot.html('<p class="form-error" role="alert"></p>')
    base = api_base()
    try:
        with httpx.Client(base_url=base, timeout=60.0) as client:
            created = client.post("/api/runs", json=payload)
            if created.status_code >= 400:
                error_slot.html(
                    f'<p class="form-error" role="alert">{esc(error_text(created))}</p>'
                )
                return False
            run_id = created.json()["id"]
    except httpx.HTTPError as exc:
        error_slot.html(
            f'<p class="form-error" role="alert">{esc(f"Could not reach the API at {base}. Start the API. ({exc})")}</p>'
        )
        return False

    st.session_state.pop("desk", None)
    st.session_state["poll_run_id"] = run_id
    st.session_state["poll_seq"] = 0
    st.session_state["poll_states"] = idle_states()
    st.session_state["poll_log"] = []
    st.session_state["poll_banner"] = banner_for(str(payload.get("execution") or ""))
    st.session_state.pop("poll_snap", None)
    return True


def advance_poll() -> None:
    run_id = st.session_state.get("poll_run_id")
    if not run_id:
        return
    states: dict[str, str] = st.session_state.setdefault("poll_states", idle_states())
    log: list[tuple[str, str]] = st.session_state.setdefault("poll_log", [])
    seq = int(st.session_state.get("poll_seq") or 0)
    base = api_base()
    try:
        with httpx.Client(base_url=base, timeout=60.0) as client:
            seq, snap = poll_run(client, str(run_id), seq, states, log)
    except httpx.HTTPError:
        st.session_state.pop("poll_run_id", None)
        st.session_state.pop("poll_snap", None)
        return

    st.session_state["poll_seq"] = seq
    st.session_state["poll_states"] = states
    st.session_state["poll_log"] = log
    st.session_state["poll_snap"] = snap
    if snap.get("status") not in TERMINAL:
        return

    banner = str(st.session_state.get("poll_banner") or "")
    status = str(snap.get("error") or f"Run {snap.get('status')}.")
    st.session_state["desk"] = {
        "banner": banner_for(str(snap.get("execution") or "")) or banner,
        "status": status,
        "states": states,
        "log": log,
        "snap": snap,
    }
    for key in ("poll_run_id", "poll_seq", "poll_states", "poll_log", "poll_banner", "poll_snap"):
        st.session_state.pop(key, None)


def render_live_desk(slots: dict[str, Any]) -> None:
    if st.session_state.get("poll_run_id"):
        advance_poll()

    saved = st.session_state.get("desk")
    if saved:
        paint(
            slots,
            banner=saved["banner"],
            status=saved["status"],
            states=saved["states"],
            log=saved["log"],
            snap=saved["snap"],
        )
        return

    if st.session_state.get("poll_run_id"):
        snap = st.session_state.get("poll_snap")
        paint(
            slots,
            banner=str(st.session_state.get("poll_banner") or ""),
            status="The team is working.",
            states=st.session_state.get("poll_states") or idle_states(),
            log=st.session_state.get("poll_log") or [],
            snap=snap if isinstance(snap, dict) else None,
        )
        return

    paint(
        slots,
        banner="",
        status="The team has not started. Give them a market.",
        states=idle_states(),
        log=[],
        snap=None,
    )


def main() -> None:
    st.set_page_config(page_title="MarketMind", layout="wide", initial_sidebar_state="collapsed")
    st.html(ROOT / "static" / "styles.css")
    st.html(ROOT / "ui" / "desk.css")
    ensure_brief()
    st.html(
        '<header class="top"><p class="eyebrow">Local intelligence desk</p>'
        "<h1>MarketMind</h1>"
        '<p class="pitch">A team of agents researches a market, cites what it finds, and leaves a strategy.</p>'
        "</header>"
    )

    left, right = st.columns([300, 862], gap=18, vertical_alignment="top")
    with left:
        with st.container(key="briefing"):
            st.html("<h2>Briefing</h2>")
            market = st.text_input("Market", max_chars=80, key="market")
            industry = st.text_input("Industry", max_chars=80, key="industry")
            mode = st.selectbox(
                "Mode",
                options=["idea", "discover"],
                format_func=lambda value: (
                    "Evaluate an idea" if value == "idea" else "Discover opportunities"
                ),
                key="mode",
            )
            idea_disabled = mode == "discover"
            idea = st.text_area(
                "Idea",
                max_chars=400,
                height=96,
                disabled=idea_disabled,
                placeholder="Not used in discover mode" if idea_disabled else DEFAULT_BRIEF["idea"],
                key="idea",
            )
            if idea_disabled:
                st.caption(
                    "Discover mode does not use an idea. Switch mode to **Evaluate an idea** to edit this field."
                )
            execution = st.selectbox(
                "Evidence",
                options=["demo", "live"],
                format_func=lambda value: "Demo fixtures" if value == "demo" else "Live web",
                key="execution",
            )
            run_clicked = st.button("Run briefing", type="primary")
            sample_clicked = st.button("Run sample briefing", type="secondary")
            error_slot = st.empty()

    with right:
        slots = {
            "banner": st.empty(),
            "status": st.empty(),
            "roster": st.empty(),
            "feed": st.empty(),
            "panels": st.empty(),
        }

        @st.fragment(run_every=0.4)
        def live_desk() -> None:
            render_live_desk(slots)

        live_desk()

    if sample_clicked:
        st.session_state["_apply_sample"] = True
        st.rerun()

    start = bool(run_clicked or st.session_state.pop("_start_run", False))
    if start:
        payload = {
            "market": market.strip(),
            "industry": industry.strip(),
            "mode": mode,
            "execution": execution,
            "idea": None if mode == "discover" else (idea or "").strip(),
        }
        if mode == "idea" and not payload["idea"]:
            error_slot.html(
                '<p class="form-error" role="alert">An idea is required in idea mode.</p>'
            )
        else:
            start_briefing(payload, error_slot)


# Re-export rendering helpers for tests that import from this module.
from app.desk_render import (  # noqa: E402
    cite_name,
    evidence_html,
    opportunities_html,
    panels_html,
)

__all__ = [
    "cite_name",
    "evidence_html",
    "idle_states",
    "opportunities_html",
    "panels_html",
    "status_html",
]


if __name__ == "__main__":
    main()
