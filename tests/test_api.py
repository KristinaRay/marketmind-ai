import json
from pathlib import Path

import pytest
from app.config import Settings
from app.main import create_app
from app.tracing import Tracer
from httpx import ASGITransport, AsyncClient

ROOT = Path(__file__).resolve().parents[1]


def make_settings(**kwargs) -> Settings:
    data = {
        "db_path": ":memory:",
        "demo_step_s": 0,
        "trace_timeout_s": 1.5,
        "anthropic_api_key": "",
        "tavily_api_key": "",
        "langsmith_api_key": "",
        "langsmith_tracing": False,
    }
    data.update(kwargs)
    return Settings(**data)  # type: ignore[arg-type]


@pytest.fixture
async def api():
    app = create_app(make_settings(), tracer=Tracer())
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, app


async def post_and_wait(client, app, payload):
    response = await client.post("/api/runs", json=payload)
    if response.status_code != 202:
        return response, None
    run_id = response.json()["id"]
    await app.state.tasks[run_id]
    return response, run_id


@pytest.mark.asyncio
async def test_health_and_validation(api):
    client, app = api
    assert (await client.get("/api/health")).json()["status"] == "ok"
    blank = await client.post(
        "/api/runs",
        json={
            "market": "  ",
            "industry": "food",
            "mode": "idea",
            "execution": "demo",
            "idea": "a desk",
        },
    )
    assert blank.status_code == 422
    missing = await client.post(
        "/api/runs",
        json={
            "market": "Dubai",
            "industry": "food technology",
            "mode": "idea",
            "execution": "demo",
        },
    )
    assert missing.status_code == 422
    assert (await client.get("/api/runs/missing")).status_code == 404
    bad_limit = await client.get("/api/runs", params={"limit": 0})
    assert bad_limit.status_code == 422
    assert len(app.state.tasks) == 0


@pytest.mark.asyncio
async def test_list_runs_returns_recent_briefings(api):
    client, app = api
    base = {
        "industry": "cloud AI infrastructure",
        "mode": "idea",
        "execution": "demo",
        "idea": "a desk",
    }
    _, first = await post_and_wait(client, app, {**base, "market": "Harbor"})
    _, second = await post_and_wait(client, app, {**base, "market": "Cedar"})
    listed = await client.get("/api/runs", params={"limit": 10})
    assert listed.status_code == 200
    runs = listed.json()["runs"]
    assert len(runs) >= 2
    ids = [row["id"] for row in runs]
    assert first in ids and second in ids
    assert ids.index(second) < ids.index(first)
    cedar = next(row for row in runs if row["id"] == second)
    assert cedar["market"] == "Cedar"
    assert "created_at" in runs[0]
    assert "report_json" not in runs[0]


@pytest.mark.asyncio
async def test_live_without_keys_is_refused(api):
    client, app = api
    before = len(app.state.tasks)
    response = await client.post(
        "/api/runs",
        json={
            "market": "Dubai",
            "industry": "food technology",
            "mode": "discover",
            "execution": "live",
        },
    )
    assert response.status_code == 409
    assert "demo" in response.json()["detail"].lower()
    assert len(app.state.tasks) == before


@pytest.mark.asyncio
async def test_default_brief_demo_run_and_event_replay(api):
    client, app = api
    response, run_id = await post_and_wait(
        client,
        app,
        {
            "market": "UAE",
            "industry": "cloud AI infrastructure",
            "idea": "Nebius competitors in the UAE",
            "mode": "idea",
            "execution": "demo",
        },
    )
    assert response.status_code == 202
    snap = (await client.get(f"/api/runs/{run_id}")).json()
    assert snap["status"] == "complete"
    assert snap["usage"]["llm_calls"] == 0
    assert snap["evidence"][0]["source"] == "demo"
    assert snap["report"]["opportunities"][0]["summary"]
    assert snap["report"]["opportunities"][0]["domains"] == 3
    assert "score" not in snap["report"]["opportunities"][0]
    assert snap["report"]["opportunity_note"]
    assert "Nebius competitors in the UAE" in snap["report"]["strategy"]["product"]
    assert "fixture evidence" in " ".join(snap["report"]["caveats"])
    async with client.stream("GET", f"/api/runs/{run_id}/events") as streamed:
        body = (await streamed.aread()).decode()
    assert "strategy-director" in body
    assert "done" in body
    listed = (await client.get(f"/api/runs/{run_id}/events/list")).json()
    assert listed["events"]
    assert listed["last_seq"] == listed["events"][-1]["seq"]
    page = (
        await client.get(f"/api/runs/{run_id}/events/list", params={"after": listed["last_seq"]})
    ).json()
    assert page["events"] == []


@pytest.mark.asyncio
async def test_discover_drops_idea_and_runs_stay_isolated(api):
    client, app = api
    _, discover_id = await post_and_wait(
        client,
        app,
        {
            "market": "Harbor City",
            "industry": "meal logistics",
            "idea": "should vanish",
            "mode": "discover",
            "execution": "demo",
        },
    )
    discover = (await client.get(f"/api/runs/{discover_id}")).json()
    assert discover["idea"] is None
    assert "should vanish" not in json.dumps(discover["report"])

    async def run(market, industry):
        _response, run_id = await post_and_wait(
            client,
            app,
            {"market": market, "industry": industry, "mode": "discover", "execution": "demo"},
        )
        return run_id

    import asyncio

    first, second = await asyncio.gather(
        run("Harbor City", "meal logistics"),
        run("Cedar Port", "parcel lockers"),
    )
    harbor = (await client.get(f"/api/runs/{first}")).json()
    cedar = (await client.get(f"/api/runs/{second}")).json()
    assert "Harbor City" in json.dumps(harbor["evidence"])
    assert "Cedar Port" not in json.dumps(harbor["evidence"])
    assert "Cedar Port" in json.dumps(cedar["evidence"])
    assert "Harbor City" not in json.dumps(cedar["evidence"])


@pytest.mark.asyncio
async def test_sql_text_and_secrets_stay_in_their_lane(api, monkeypatch):
    client, app = api
    market = "Harbor'; drop table runs;--"
    _response, run_id = await post_and_wait(
        client,
        app,
        {"market": market, "industry": "meal logistics", "mode": "discover", "execution": "demo"},
    )
    snap = (await client.get(f"/api/runs/{run_id}")).json()
    assert snap["market"] == market
    _again, other = await post_and_wait(
        client,
        app,
        {
            "market": "Cedar Port",
            "industry": "parcel lockers",
            "mode": "discover",
            "execution": "demo",
        },
    )
    assert other != run_id
    secret_app = create_app(
        make_settings(
            anthropic_api_key="super-secret-anthropic", tavily_api_key="super-secret-tavily"
        ),
        tracer=Tracer(),
    )
    transport = ASGITransport(app=secret_app)
    async with AsyncClient(transport=transport, base_url="http://test") as secret_client:
        _response, secret_id = await post_and_wait(
            secret_client,
            secret_app,
            {
                "market": "Harbor City",
                "industry": "meal logistics",
                "mode": "discover",
                "execution": "demo",
            },
        )
        secret_snap = (await secret_client.get(f"/api/runs/{secret_id}")).json()
        events = secret_app.state.store.events_after(secret_id, 0)
    blob = json.dumps({"snap": secret_snap, "events": events})
    assert "super-secret-anthropic" not in blob
    assert "super-secret-tavily" not in blob


def test_dashboard_uses_text_nodes():
    js = (ROOT / "static" / "main.js").read_text(encoding="utf-8")
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert "innerHTML" not in js
    assert "noopener noreferrer" in js
    assert 'id="sample"' not in html
    assert 'value="live"' in html or "selected>Live web" in html
    assert 'value="UAE"' in html
    assert "Nebius competitors in the UAE" in html
    assert 'id="opportunity-note"' in html
    assert 'id="score-note"' not in html
    assert "score_breakdown" not in js
    for name in (
        "market-research",
        "competitor-intel",
        "customer-intel",
        "opportunity-analyst",
        "strategy-director",
    ):
        assert name in html


@pytest.mark.asyncio
async def test_root_serves_desk():
    app = create_app(make_settings())
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/")
        styles = await client.get("/static/styles.css")
    assert response.status_code == 200
    assert "MarketMind" in response.text
    assert "Briefing" in response.text
    assert styles.status_code == 200


def test_env_file_does_not_override_existing(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "from-env")
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_RESEARCH_MODEL", raising=False)
    monkeypatch.delenv("ANTHROPIC_SYNTH_MODEL", raising=False)
    monkeypatch.delenv("NEBIUS_API_KEY", raising=False)
    monkeypatch.delenv("NEBIUS_BASE_URL", raising=False)
    monkeypatch.delenv("NEBIUS_RESEARCH_MODEL", raising=False)
    monkeypatch.delenv("MARKETMIND_USE_NEBIUS_RESEARCH", raising=False)
    path = tmp_path / ".env"
    path.write_text(
        "ANTHROPIC_API_KEY=from-file\nTAVILY_API_KEY=file-tavily\n"
        "ANTHROPIC_RESEARCH_MODEL=claude-haiku-4-5\nANTHROPIC_SYNTH_MODEL=\n"
        "NEBIUS_API_KEY=nebius-from-file\n"
        "NEBIUS_RESEARCH_MODEL=Qwen/Qwen3.8-27B\n",
        encoding="utf-8",
    )
    loaded = Settings.from_env(str(path))
    assert loaded.anthropic_api_key == "from-env"
    assert loaded.tavily_api_key == "file-tavily"
    assert loaded.research_model == "claude-haiku-4-5"
    assert loaded.synth_model == "claude-sonnet-5-5"
    assert loaded.nebius_api_key == "nebius-from-file"
    assert loaded.specialist_model() == "claude-haiku-4-5"
    path.write_text(
        path.read_text(encoding="utf-8") + "MARKETMIND_USE_NEBIUS_RESEARCH=true\n",
        encoding="utf-8",
    )
    with_nebius = Settings.from_env(str(path))
    assert with_nebius.specialist_model() == "Qwen/Qwen3.8-27B"
