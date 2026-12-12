"""MarketMind Streamlit desk — same layout as static/index.html."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import httpx
import streamlit as st
from app.desk_constants import (
    DEFAULT_BRIEF,
    HISTORY_VISIBLE,
    TERMINAL,
    banner_for,
    idle_agent_usage,
    idle_states,
    idle_timings,
)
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
    timings: dict[str, int],
    agent_usage: dict[str, dict[str, int]],
) -> tuple[int, dict[str, Any]]:
    listed = client.get(f"/api/runs/{run_id}/events/list", params={"after": seq}, timeout=30.0)
    listed.raise_for_status()
    body = listed.json()
    for event in body.get("events") or []:
        apply_event(event, states=states, log=log, timings=timings, agent_usage=agent_usage)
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
    timings: dict[str, int] | None = None,
    agent_usage: dict[str, dict[str, int]] | None = None,
) -> None:
    html = paint_slots(
        banner=banner,
        status=status,
        states=states,
        log=log,
        snap=snap,
        timings=timings,
        agent_usage=agent_usage,
    )
    slots["banner"].html(html["banner"])
    if html["status"]:
        slots["status"].html(html["status"])
    else:
        slots["status"].empty()
    slots["roster"].html(html["roster"])
    slots["feed"].html(html["feed"])
    slots["thinking"].empty()
    slots["panels"].html(html["panels"])


def ensure_brief() -> None:
    for key, value in DEFAULT_BRIEF.items():
        st.session_state.setdefault(key, value)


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


def history_meta_line(run: dict[str, Any]) -> str:
    exec_label = "Demo" if run.get("execution") == "demo" else "Live"
    if run.get("mode") == "discover":
        subtitle = "Discover opportunities"
    else:
        idea = " ".join(str(run.get("idea") or "").split())
        subtitle = (idea[:69] + "…") if len(idea) > 72 else (idea or "Evaluate an idea")
    when = str(run.get("created_at") or "")[:16].replace("T", " ")
    status = str(run.get("status") or "unknown")
    return f"{subtitle} · {exec_label} · {status} · {when}"


def request_history_run(run_id: str) -> None:
    st.session_state["open_history_run_id"] = str(run_id)


def apply_pending_history_open() -> bool:
    run_id = st.session_state.pop("open_history_run_id", None)
    if not run_id:
        return False
    base = api_base()
    try:
        with httpx.Client(base_url=base, timeout=60.0) as client:
            open_run_view(client, str(run_id))
    except httpx.HTTPError:
        st.session_state["history_open_failed"] = True
        return False
    st.session_state.pop("history_open_failed", None)
    return True


def open_run_view(client: httpx.Client, run_id: str) -> None:
    snap_resp = client.get(f"/api/runs/{run_id}", timeout=30.0)
    snap_resp.raise_for_status()
    snap = snap_resp.json()
    st.session_state["view_run_id"] = run_id

    if snap.get("status") not in TERMINAL:
        st.session_state.pop("desk", None)
        st.session_state["poll_run_id"] = run_id
        st.session_state["poll_seq"] = 0
        st.session_state["poll_states"] = idle_states()
        st.session_state["poll_timings"] = idle_timings()
        st.session_state["poll_agent_usage"] = idle_agent_usage()
        st.session_state["poll_log"] = []
        st.session_state["poll_banner"] = banner_for(str(snap.get("execution") or ""))
        st.session_state.pop("poll_snap", None)
        return

    states = idle_states()
    timings = idle_timings()
    agent_usage = idle_agent_usage()
    log: list[tuple[str, str]] = []
    listed = client.get(f"/api/runs/{run_id}/events/list", timeout=30.0)
    listed.raise_for_status()
    for event in listed.json().get("events") or []:
        apply_event(event, states=states, log=log, timings=timings, agent_usage=agent_usage)

    status = str(snap.get("error") or f"Run {snap.get('status')}.")
    st.session_state["desk"] = {
        "banner": banner_for(str(snap.get("execution") or "")),
        "status": status,
        "states": states,
        "timings": timings,
        "agent_usage": dict(agent_usage),
        "log": log,
        "snap": snap,
    }
    for key in (
        "poll_run_id",
        "poll_seq",
        "poll_states",
        "poll_timings",
        "poll_agent_usage",
        "poll_log",
        "poll_banner",
        "poll_snap",
    ):
        st.session_state.pop(key, None)


def render_run_history_sidebar() -> None:
    with st.container(key="run_history"):
        if st.session_state.pop("history_open_failed", False):
            st.caption("Could not open that run. Check that the API is running.")
        st.html('<section class="panel run-history"><h2>Run history</h2>')
        base = api_base()
        try:
            with httpx.Client(base_url=base, timeout=15.0) as client:
                response = client.get("/api/runs", params={"limit": 40})
                if response.status_code >= 400:
                    st.caption("Could not load history.")
                    st.html("</section>")
                    return
                runs = response.json().get("runs") or []
        except httpx.HTTPError:
            st.caption("Could not reach the API for history.")
            st.html("</section>")
            return

        if not runs:
            st.html('<p class="note">No briefings yet.</p></section>')
            return

        view_id = st.session_state.get("view_run_id") or st.session_state.get("poll_run_id")

        def history_button(run: dict[str, Any], *, key_prefix: str) -> None:
            run_id = str(run.get("id") or "")
            is_active = run_id == view_id
            title = f"{run.get('market')} · {run.get('industry')}"
            st.button(
                title,
                key=f"{key_prefix}_{run_id}",
                use_container_width=True,
                type="primary" if is_active else "secondary",
                on_click=request_history_run,
                args=(run_id,),
            )
            st.caption(history_meta_line(run))

        for run in runs[:HISTORY_VISIBLE]:
            history_button(run, key_prefix="hist")
        if len(runs) > HISTORY_VISIBLE:
            with st.expander("More", expanded=False):
                for run in runs[HISTORY_VISIBLE:]:
                    history_button(run, key_prefix="hist_more")
        st.html("</section>")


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
    st.session_state["poll_timings"] = idle_timings()
    st.session_state["poll_agent_usage"] = idle_agent_usage()
    st.session_state["poll_log"] = []
    st.session_state["poll_banner"] = banner_for(str(payload.get("execution") or ""))
    st.session_state["view_run_id"] = run_id
    st.session_state.pop("poll_snap", None)
    return True


def advance_poll() -> None:
    run_id = st.session_state.get("poll_run_id")
    if not run_id:
        return
    states: dict[str, str] = st.session_state.setdefault("poll_states", idle_states())
    timings: dict[str, int] = st.session_state.setdefault("poll_timings", idle_timings())
    agent_usage: dict[str, dict[str, int]] = st.session_state.setdefault(
        "poll_agent_usage", idle_agent_usage()
    )
    log: list[tuple[str, str]] = st.session_state.setdefault("poll_log", [])
    seq = int(st.session_state.get("poll_seq") or 0)
    base = api_base()
    try:
        with httpx.Client(base_url=base, timeout=60.0) as client:
            seq, snap = poll_run(client, str(run_id), seq, states, log, timings, agent_usage)
    except httpx.HTTPError:
        st.session_state.pop("poll_run_id", None)
        st.session_state.pop("poll_snap", None)
        return

    st.session_state["poll_seq"] = seq
    st.session_state["poll_states"] = states
    st.session_state["poll_timings"] = timings
    st.session_state["poll_agent_usage"] = agent_usage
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
        "timings": timings,
        "agent_usage": dict(agent_usage),
        "log": log,
        "snap": snap,
    }
    st.session_state["view_run_id"] = str(run_id)
    for key in (
        "poll_run_id",
        "poll_seq",
        "poll_states",
        "poll_timings",
        "poll_agent_usage",
        "poll_log",
        "poll_banner",
        "poll_snap",
    ):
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
            timings=saved.get("timings"),
            agent_usage=saved.get("agent_usage"),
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
            timings=st.session_state.get("poll_timings") or idle_timings(),
            agent_usage=st.session_state.get("poll_agent_usage") or idle_agent_usage(),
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
    apply_pending_history_open()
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
            error_slot = st.empty()
        render_run_history_sidebar()

    with right:
        with st.container(key="desk"):
            slots = {
                "banner": st.empty(),
                "status": st.empty(),
                "roster": st.empty(),
                "feed": st.empty(),
                "thinking": st.empty(),
                "panels": st.empty(),
            }

            @st.fragment(run_every=0.4)
            def live_desk() -> None:
                render_live_desk(slots)

            live_desk()

    start = bool(run_clicked)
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
from app.desk_render import evidence_html, opportunities_html, panels_html  # noqa: E402

__all__ = [
    "evidence_html",
    "idle_states",
    "opportunities_html",
    "panels_html",
    "status_html",
]


if __name__ == "__main__":
    main()
