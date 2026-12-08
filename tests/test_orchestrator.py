import json
import threading
from types import SimpleNamespace

import pytest
from app.agents import DemoRunner
from app.config import Settings
from app.demo_data import demo_evidence, demo_payload
from app.grounding import TIMEOUT_CAVEAT
from app.orchestrator import RESEARCH, SDK_MISSING, _trace, guarded, under_call_budget
from app.store import Store
from app.tracing import Tracer
from app.types import AgentResult, Brief, Usage


def settings(**kwargs) -> Settings:
    data = {
        "db_path": ":memory:",
        "demo_step_s": 0,
        "trace_timeout_s": 1.5,
        "agent_timeout_s": 2,
        "research_agent_timeout_s": 2,
        "run_timeout_s": 5,
    }
    data.update(kwargs)
    return Settings(**data)


def make_ctx(execution="demo", market="Harbor City", runner=None, tracer=None, **setting_overrides):
    cfg = settings(**setting_overrides)
    store = Store(":memory:")
    idea = None
    brief = Brief(market, "meal logistics", idea, "discover", execution)
    run_id = store.create_run(
        mode=brief.mode, execution=execution, market=market, industry=brief.industry, idea=idea
    )
    return store, run_id, _ctx(cfg, store, run_id, brief, runner or Boom(), tracer or Tracer())


class Boom:
    async def run(self, spec):
        raise AssertionError("live runner should stay idle during demo")


def _ctx(cfg, store, run_id, brief, runner, tracer):
    from app.orchestrator import RunContext

    return RunContext(
        settings=cfg,
        store=store,
        run_id=run_id,
        brief=brief,
        runner=runner,
        demo_runner=DemoRunner(),
        tracer=tracer,
        searcher=None,
    )


@pytest.mark.asyncio
async def test_demo_run_orders_agents_and_skips_the_model():
    store, run_id, ctx = make_ctx()
    await guarded(ctx)
    snap = store.snapshot(run_id)
    ends = [
        event["agent"] for event in store.events_after(run_id, 0) if event["kind"] == "agent_end"
    ]
    assert ends == [
        "orchestrator",
        "market-research",
        "competitor-intel",
        "customer-intel",
        "opportunity-analyst",
        "strategy-director",
    ]
    assert snap["status"] == "complete"
    assert snap["usage"]["llm_calls"] == 0
    assert snap["usage"]["langsmith"] == "skipped"
    assert snap["report"]["opportunities"][0]["summary"]
    assert snap["report"]["opportunities"][0]["domains"] == 3
    assert "score" not in snap["report"]["opportunities"][0]
    assert any(event["kind"] == "done" for event in store.events_after(run_id, 0))


@pytest.mark.asyncio
async def test_partial_failure_keeps_sibling_findings():
    evidence = demo_evidence("Harbor City")

    class Scripted:
        def __init__(self):
            self.calls = []

        async def run(self, spec):
            self.calls.append(spec.name)
            if spec.name == "customer-intel":
                return AgentResult(ok=False, error="provider_error")
            if spec.name == "market-research":
                for item in evidence:
                    store.add_evidence(run_id, item)
            return AgentResult(
                ok=True,
                output=demo_payload(spec.name, spec.brief, evidence),
                llm_call=True,
                usage=Usage(3, 2, 0.01),
            )

    store, run_id, ctx = make_ctx(execution="live", runner=Scripted())
    await guarded(ctx)
    snap = store.snapshot(run_id)
    assert snap["status"] == "partial"
    assert snap["report"]["overview"]
    assert any("Customer intelligence" in note for note in snap["report"]["caveats"])


@pytest.mark.asyncio
async def test_total_research_failure_skips_synthesis():
    class Scripted:
        def __init__(self):
            self.calls = []

        async def run(self, spec):
            self.calls.append(spec.name)
            return AgentResult(ok=False, error="provider_error", llm_call=True)

    scripted = Scripted()
    store, run_id, ctx = make_ctx(execution="live", runner=scripted)
    await guarded(ctx)
    snap = store.snapshot(run_id)
    assert snap["status"] == "failed"
    assert set(scripted.calls) == set(RESEARCH)
    assert "opportunity-analyst" not in scripted.calls


@pytest.mark.asyncio
async def test_live_path_stops_at_five_model_calls():
    evidence = demo_evidence("Harbor City")

    class Scripted:
        def __init__(self):
            self.calls = []

        async def run(self, spec):
            self.calls.append(spec.name)
            if spec.name == "market-research":
                for item in evidence:
                    store.add_evidence(run_id, item)
            return AgentResult(
                ok=True,
                output=demo_payload(spec.name, spec.brief, evidence),
                llm_call=True,
                usage=Usage(3, 2, 0.01),
            )

    store, run_id, ctx = make_ctx(execution="live", runner=Scripted())
    await guarded(ctx)
    snap = store.snapshot(run_id)
    assert len(ctx.runner.calls) == 5
    assert snap["usage"]["llm_calls"] == 5
    assert snap["usage"]["input_tokens"] == 15
    assert snap["usage"]["cost_usd"] == 0.05


@pytest.mark.asyncio
async def test_run_timeout_adds_a_caveat():
    store, run_id, ctx = make_ctx(demo_step_s=1, run_timeout_s=0.15)
    await guarded(ctx)
    snap = store.snapshot(run_id)
    assert TIMEOUT_CAVEAT in snap["report"]["caveats"]
    assert snap["status"] in {"partial", "failed"}


@pytest.mark.asyncio
async def test_agent_timeout_and_secret_error_text():
    class Slow:
        async def run(self, spec):
            if spec.name == "market-research":
                return AgentResult(ok=False, error="boom-secret")
            import asyncio

            await asyncio.sleep(1)
            return AgentResult(ok=True, output={})

    store, run_id, ctx = make_ctx(
        execution="live",
        runner=Slow(),
        agent_timeout_s=0.05,
        research_agent_timeout_s=0.05,
        run_timeout_s=2,
    )
    await guarded(ctx)
    snap = store.snapshot(run_id)
    blob = json.dumps(snap)
    assert "boom-secret" not in blob
    assert "timeout" in blob
    assert snap["status"] == "failed"


@pytest.mark.asyncio
async def test_missing_sdk_message():
    class Missing:
        async def run(self, spec):
            return AgentResult(ok=False, error="sdk_missing")

    store, run_id, ctx = make_ctx(execution="live", runner=Missing())
    await guarded(ctx)
    snap = store.snapshot(run_id)
    assert snap["status"] == "failed"
    assert snap["error"] == SDK_MISSING


@pytest.mark.asyncio
async def test_trace_payload_omits_page_text():
    class Fake:
        def __init__(self):
            self.runs = []

        def create_run(self, **kwargs):
            self.runs.append(kwargs)

    fake = Fake()
    _store, _run_id, ctx = make_ctx(tracer=Tracer(fake, enabled=True))
    await guarded(ctx)
    blob = json.dumps(fake.runs, default=str)
    assert "trade-board" not in blob
    assert "snippet" not in blob
    for run in fake.runs:
        assert set(run["inputs"]) <= {"market", "industry", "mode", "execution", "agent"}


@pytest.mark.asyncio
async def test_trace_timeout_does_not_raise():
    release = threading.Event()
    started = threading.Event()

    class SlowTracer:
        def record(self, *args, **kwargs):
            started.set()
            release.wait(2)
            return "recorded"

    ctx = SimpleNamespace(
        tracer=SlowTracer(), settings=settings(trace_timeout_s=0.05), trace_statuses=[]
    )
    await _trace(ctx, "market-research", {"market": "Harbor City"}, {"ok": True}, Usage())
    assert ctx.trace_statuses == ["error"]
    release.set()
    assert started.is_set()


def test_call_budget():
    full = {str(i): AgentResult(ok=True, llm_call=True) for i in range(5)}
    assert under_call_budget(full, "live") is False
    assert under_call_budget(full, "demo") is True
    assert under_call_budget({}, "live") is True
