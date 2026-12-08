import re

import pytest
from app.config import Settings
from app.main import create_app
from app.metrics import normalize_path
from app.tracing import Tracer
from httpx import ASGITransport, AsyncClient


def counter_value(body: str, metric: str, **labels: str) -> float:
    label_text = ",".join(f'{key}="{value}"' for key, value in sorted(labels.items()))
    pattern = rf"^{metric}\{{{label_text}\}} (\d+(?:\.\d+)?)"
    match = re.search(pattern, body, re.MULTILINE)
    return float(match.group(1)) if match else 0.0


def gauge_value(body: str, metric: str) -> float:
    match = re.search(rf"^{metric} (\d+(?:\.\d+)?)", body, re.MULTILINE)
    return float(match.group(1)) if match else 0.0


def make_settings(**kwargs) -> Settings:
    data = {
        "db_path": ":memory:",
        "demo_step_s": 0,
        "trace_timeout_s": 1.5,
        "anthropic_api_key": "",
        "tavily_api_key": "",
    }
    data.update(kwargs)
    return Settings(**kwargs)


@pytest.mark.asyncio
async def test_metrics_endpoint_and_demo_run_counters():
    app = create_app(make_settings(demo_step_s=0), tracer=Tracer())
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        before = (await client.get("/metrics")).text
        assert "marketmind_http_requests_total" in before
        started_before = counter_value(
            before, "marketmind_runs_started_total", mode="discover", execution="demo"
        )
        finished_before = counter_value(
            before,
            "marketmind_runs_finished_total",
            mode="discover",
            execution="demo",
            status="complete",
        )
        agent_before = counter_value(
            before,
            "marketmind_agent_runs_total",
            agent="market-research",
            execution="demo",
            outcome="ok",
        )
        evidence_before = counter_value(before, "marketmind_evidence_items_total", source="demo")

        response = await client.post(
            "/api/runs",
            json={
                "market": "Harbor City",
                "industry": "meal logistics",
                "mode": "discover",
                "execution": "demo",
            },
        )
        assert response.status_code == 202
        run_id = response.json()["id"]
        await app.state.tasks[run_id]

        after = (await client.get("/metrics")).text
        assert (
            counter_value(after, "marketmind_runs_started_total", mode="discover", execution="demo")
            == started_before + 1
        )
        assert (
            counter_value(
                after,
                "marketmind_runs_finished_total",
                mode="discover",
                execution="demo",
                status="complete",
            )
            == finished_before + 1
        )
        assert gauge_value(after, "marketmind_runs_active") == 0.0
        assert (
            counter_value(
                after,
                "marketmind_agent_runs_total",
                agent="market-research",
                execution="demo",
                outcome="ok",
            )
            == agent_before + 1
        )
        assert (
            counter_value(after, "marketmind_evidence_items_total", source="demo")
            >= evidence_before + 1
        )


@pytest.mark.asyncio
async def test_live_refusal_increments_refused_metric():
    app = create_app(make_settings(), tracer=Tracer())
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        before = (await client.get("/metrics")).text
        refused_before = counter_value(
            before, "marketmind_runs_refused_total", reason="missing_keys"
        )
        response = await client.post(
            "/api/runs",
            json={
                "market": "Harbor City",
                "industry": "meal logistics",
                "mode": "discover",
                "execution": "live",
            },
        )
        assert response.status_code == 409
        after = (await client.get("/metrics")).text
        assert (
            counter_value(after, "marketmind_runs_refused_total", reason="missing_keys")
            == refused_before + 1
        )
        assert gauge_value(after, "marketmind_runs_active") == 0.0


def test_normalize_path_avoids_run_id_cardinality():
    rid = "a" * 32
    assert normalize_path(f"/api/runs/{rid}") == "/api/runs/{run_id}"
    assert normalize_path(f"/api/runs/{rid}/events") == "/api/runs/{run_id}/events"
    assert normalize_path(f"/api/runs/{rid}/events/list") == "/api/runs/{run_id}/events/list"
    assert normalize_path("/static/main.js") == "/static"
