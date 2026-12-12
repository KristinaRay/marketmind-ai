from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.agents import DemoRunner, research_specs, synth_specs
from app.config import Settings
from app.dashboard import build_dashboard
from app.demo_data import demo_buckets, demo_evidence
from app.grounding import (
    COMPETITOR_FALLBACK,
    TIMEOUT_CAVEAT,
    apply_vendor_check,
    assemble,
    decide_status,
)
from app.metrics import (
    agent_outcome,
    record_agent,
    record_evidence,
    record_langsmith,
    record_llm_usage,
    record_run_finished,
)
from app.nebius import NebiusClient, NebiusError, verify_vendor_names
from app.store import Store
from app.tools import MAX_EVIDENCE, EvidenceBus
from app.tracing import Tracer, rollup
from app.types import AgentResult, AgentSpec, Brief, Usage, public_error

logger = logging.getLogger("marketmind")

MAX_LLM_CALLS = 5
RESEARCH = ("market-research", "competitor-intel", "customer-intel")
SYNTH = ("opportunity-analyst", "strategy-director")
PLAN_STEPS = [
    "Search demand, competitors, and customer complaints.",
    "Summarize only opportunities that cite collected evidence.",
    "Strategy director challenges unsupported figures and writes an MVP.",
]
SDK_MISSING = "Claude Agent SDK is not installed."
ROOT = Path(__file__).resolve().parent.parent
SKILL_NAME = "market-intelligence"
SKILLS_ROOT = ROOT / ".claude" / "skills"


def stage_skills(cwd: str, skills_root: Path | None = None) -> Path | None:
    src = (skills_root or SKILLS_ROOT) / SKILL_NAME
    if not (src / "SKILL.md").is_file():
        return None
    dst = Path(cwd) / ".claude" / "skills" / SKILL_NAME
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst, dirs_exist_ok=True)
    return dst


def under_call_budget(results: dict[str, AgentResult], execution: str) -> bool:
    if execution != "live":
        return True
    used = sum(1 for result in results.values() if result.llm_call)
    return used < MAX_LLM_CALLS


@dataclass
class RunContext:
    settings: Settings
    store: Store
    run_id: str
    brief: Brief
    runner: Any
    demo_runner: DemoRunner
    tracer: Tracer
    searcher: Any
    results: dict[str, AgentResult] = field(default_factory=dict)
    trace_statuses: list[str] = field(default_factory=list)
    t0: float = 0.0
    run_metrics_recorded: bool = False


def _end_payload(
    result: AgentResult, skipped: bool = False, *, duration_ms: int = 0
) -> dict[str, Any]:
    return {
        "ok": True if skipped else result.ok,
        "error": None if skipped else result.error,
        "skipped": skipped,
        "llm_call": False if skipped else result.llm_call,
        "input_tokens": 0 if skipped else result.usage.input_tokens,
        "output_tokens": 0 if skipped else result.usage.output_tokens,
        "cost_usd": 0 if skipped else result.usage.cost_usd,
        "duration_ms": 0 if skipped else max(0, int(duration_ms)),
    }


def _nebius_client(runner: Any) -> NebiusClient | None:
    research = getattr(runner, "_research", None)
    client = getattr(research, "_client", None)
    return client if isinstance(client, NebiusClient) else None


async def _check_fallback_vendors(
    ctx: RunContext, evidence: list[dict[str, Any]], report: dict[str, Any]
) -> Usage | None:
    if ctx.brief.execution != "live":
        return None
    caveats = report.get("caveats")
    if not isinstance(caveats, list) or COMPETITOR_FALLBACK not in caveats:
        return None
    client = _nebius_client(ctx.runner)
    if client is None or not ctx.settings.nebius_api_key:
        return None
    rows = report.get("competitors")
    if not isinstance(rows, list) or not rows:
        return None
    names = [str(row.get("name") or "") for row in rows if row.get("name")]
    by_id = {item.get("id"): item for item in evidence if item.get("id")}
    sources: list[tuple[str, str]] = []
    seen: set[str] = set()
    for row in rows:
        for eid in row.get("evidence_ids") or []:
            if eid in seen or eid not in by_id:
                continue
            seen.add(eid)
            item = by_id[eid]
            sources.append((str(item.get("title") or ""), str(item.get("snippet") or "")))
    try:
        confirmed, usage = await verify_vendor_names(
            client, ctx.settings.nebius_research_model, sources, names
        )
    except NebiusError:
        logger.error("vendor check failed")
        return None
    if confirmed:
        apply_vendor_check(report, {name.casefold() for name in confirmed})
    record_llm_usage(
        ctx.brief.execution,
        calls=1,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cost_usd=usage.cost_usd,
    )
    return usage


def _totals(ctx: RunContext) -> tuple[Usage, int]:
    usage = Usage()
    calls = 0
    for result in ctx.results.values():
        usage.add(result.usage)
        if result.llm_call:
            calls += 1
    return usage, calls


async def _trace(
    ctx: RunContext,
    name: str,
    inputs: dict[str, Any],
    outputs: dict[str, Any],
    usage: Usage,
    error: str | None = None,
) -> None:
    try:
        status = await asyncio.wait_for(
            asyncio.to_thread(ctx.tracer.record, name, inputs, outputs, usage, error),
            ctx.settings.trace_timeout_s,
        )
    except TimeoutError:
        status = "error"
    ctx.trace_statuses.append(status)


def _trace_inputs(ctx: RunContext, agent: str | None = None) -> dict[str, Any]:
    data = {
        "market": ctx.brief.market,
        "industry": ctx.brief.industry,
        "mode": ctx.brief.mode,
        "execution": ctx.brief.execution,
    }
    if agent:
        data["agent"] = agent
    return data


def specialist_timeout_s(ctx: RunContext, name: str) -> float:
    if name == "market-research":
        return ctx.settings.market_research_timeout_s
    if name in RESEARCH:
        return ctx.settings.research_agent_timeout_s
    return ctx.settings.agent_timeout_s


async def run_agent(
    ctx: RunContext,
    spec: AgentSpec,
    before: Callable[[], Awaitable[None]] | None = None,
    *,
    timeout_s: float | None = None,
) -> None:
    ctx.store.add_event(ctx.run_id, "agent_start", spec.name, {})
    t0 = time.perf_counter()
    if before is not None:
        await before()
    if not under_call_budget(ctx.results, ctx.brief.execution):
        result = AgentResult(ok=False, error="provider_error", llm_call=False)
    else:
        runner = ctx.demo_runner if ctx.brief.execution == "demo" else ctx.runner
        try:
            limit = timeout_s if timeout_s is not None else ctx.settings.agent_timeout_s
            result = await asyncio.wait_for(runner.run(spec), limit)
        except TimeoutError:
            result = AgentResult(ok=False, error="timeout", llm_call=ctx.brief.execution == "live")
        except Exception:
            logger.error("agent %s failed", spec.name)
            result = AgentResult(
                ok=False, error="provider_error", llm_call=ctx.brief.execution == "live"
            )
    if not result.ok:
        result.error = public_error(result.error)
    record_agent(
        spec.name,
        ctx.brief.execution,
        agent_outcome(result.ok, result.error),
        time.perf_counter() - t0,
    )
    if result.llm_call:
        record_llm_usage(
            ctx.brief.execution,
            calls=1,
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            cost_usd=result.usage.cost_usd,
        )
    ctx.results[spec.name] = result
    duration_ms = int((time.perf_counter() - t0) * 1000)
    ctx.store.add_event(
        ctx.run_id, "agent_end", spec.name, _end_payload(result, duration_ms=duration_ms)
    )
    await _trace(
        ctx,
        spec.name,
        _trace_inputs(ctx, spec.name),
        {"ok": result.ok},
        result.usage,
        None if result.ok else result.error,
    )


async def shutdown(
    ctx: RunContext,
    *,
    extra_caveats: list[str] | None = None,
    force_status: str | None = None,
    error: str | None = None,
) -> None:
    evidence = ctx.store.list_evidence(ctx.run_id)
    report = assemble(ctx.brief, evidence, ctx.results, extra_caveats=extra_caveats)
    vendor_check = await _check_fallback_vendors(ctx, evidence, report)
    status = force_status or decide_status(ctx.results, evidence)
    if extra_caveats and status == "complete":
        status = "partial"
    research = [ctx.results[name] for name in RESEARCH if name in ctx.results]
    if research and all((not item.ok) and item.error == "sdk_missing" for item in research):
        status = "failed"
        error = error or SDK_MISSING
    usage, calls = _totals(ctx)
    if vendor_check is not None:
        usage.add(vendor_check)
        calls += 1
    latency_ms = int((time.perf_counter() - ctx.t0) * 1000) if ctx.t0 else 0
    await _trace(ctx, "marketmind", _trace_inputs(ctx), {"ok": status != "failed"}, usage, error)
    langsmith = rollup(ctx.trace_statuses)
    for trace_status in ctx.trace_statuses:
        record_langsmith(trace_status)
    if not ctx.run_metrics_recorded:
        ctx.run_metrics_recorded = True
        duration_s = (time.perf_counter() - ctx.t0) if ctx.t0 else 0.0
        record_run_finished(ctx.brief.mode, ctx.brief.execution, status, duration_s)
    usage_payload = {
        "llm_calls": calls,
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "cost_usd": round(usage.cost_usd, 6),
        "latency_ms": latency_ms,
        "langsmith": langsmith,
    }
    report["usage"] = usage_payload
    report["dashboard"] = build_dashboard(ctx.brief, report)
    wrote = ctx.store.finish(
        ctx.run_id,
        status=status,
        report=report,
        usage=usage_payload,
        langsmith=langsmith,
        error=error,
    )
    if wrote or not any(event["kind"] == "done" for event in ctx.store.events_after(ctx.run_id, 0)):
        ctx.store.add_event(ctx.run_id, "done", "orchestrator", {"status": status})


async def execute(ctx: RunContext) -> None:
    orch_t0 = time.perf_counter()
    ctx.store.add_event(ctx.run_id, "agent_start", "orchestrator", {})
    ctx.store.add_event(ctx.run_id, "plan", "orchestrator", {"steps": PLAN_STEPS})
    cwd = tempfile.mkdtemp(prefix="marketmind-")
    stage_skills(cwd)
    try:
        if ctx.brief.execution == "demo":
            evidence = demo_evidence(ctx.brief.market)
            buckets = demo_buckets(evidence)
            specs = research_specs(
                ctx.brief,
                cwd,
                evidence=evidence,
                use_tools=False,
                model=ctx.settings.specialist_model(),
            )
            for spec in specs:
                batch = buckets[spec.name]

                async def before(
                    items: list[dict[str, Any]] = batch, agent: str = spec.name
                ) -> None:
                    for item in items:
                        record_evidence(str(item.get("source") or "demo"))
                        ctx.store.add_evidence(ctx.run_id, item)
                        ctx.store.add_event(ctx.run_id, "evidence", agent, item)
                        if ctx.settings.demo_step_s:
                            await asyncio.sleep(ctx.settings.demo_step_s)

                await run_agent(ctx, spec, before, timeout_s=specialist_timeout_s(ctx, spec.name))
        else:

            async def on_add(item: dict[str, Any]) -> None:
                record_evidence(str(item.get("source") or "tavily"))
                ctx.store.add_evidence(ctx.run_id, item)
                agent_name = str(item.get("agent") or "")
                ctx.store.add_event(ctx.run_id, "evidence", agent_name, item)

            async def on_tool(agent: str, tool: str, detail: str) -> None:
                ctx.store.add_event(
                    ctx.run_id,
                    "tool_use",
                    agent,
                    {"tool": tool, "detail": detail},
                )

            cap = ctx.settings.max_evidence or MAX_EVIDENCE
            bus = EvidenceBus(limit=cap, on_add=on_add, on_tool=on_tool)
            specs = research_specs(
                ctx.brief,
                cwd,
                use_tools=True,
                bus=bus,
                searcher=ctx.searcher,
                model=ctx.settings.specialist_model(),
                tavily_api_key=ctx.settings.tavily_api_key,
                tavily_mcp_mode=ctx.settings.tavily_mcp_mode,
                tavily_mcp_url=ctx.settings.tavily_mcp_url,
            )
            await asyncio.gather(
                *(
                    run_agent(ctx, spec, timeout_s=specialist_timeout_s(ctx, spec.name))
                    for spec in specs
                )
            )

        evidence_now = ctx.store.list_evidence(ctx.run_id)
        research_ok = any(name in ctx.results and ctx.results[name].ok for name in RESEARCH)
        if evidence_now:
            for spec in synth_specs(ctx.brief, evidence_now, cwd, model=ctx.settings.synth_model):
                await run_agent(ctx, spec)
                if ctx.brief.execution == "demo" and ctx.settings.demo_step_s:
                    await asyncio.sleep(ctx.settings.demo_step_s)
        elif research_ok:
            for spec in synth_specs(ctx.brief, [], cwd, model=ctx.settings.synth_model):
                if not under_call_budget(ctx.results, ctx.brief.execution):
                    break
                await run_agent(ctx, spec)
                if ctx.brief.execution == "demo" and ctx.settings.demo_step_s:
                    await asyncio.sleep(ctx.settings.demo_step_s)
        else:
            for name in SYNTH:
                skip_t0 = time.perf_counter()
                ctx.store.add_event(ctx.run_id, "agent_start", name, {})
                record_agent(name, ctx.brief.execution, "skipped", 0.0)
                skip_ms = int((time.perf_counter() - skip_t0) * 1000)
                ctx.store.add_event(
                    ctx.run_id,
                    "agent_end",
                    name,
                    _end_payload(AgentResult(ok=True), skipped=True, duration_ms=skip_ms),
                )
        orch_ms = int((time.perf_counter() - orch_t0) * 1000)
        ctx.store.add_event(
            ctx.run_id,
            "agent_end",
            "orchestrator",
            _end_payload(AgentResult(ok=True), duration_ms=orch_ms),
        )
        await shutdown(ctx)
    finally:
        shutil.rmtree(cwd, ignore_errors=True)


async def guarded(ctx: RunContext) -> None:
    ctx.t0 = time.perf_counter()
    try:
        await asyncio.wait_for(execute(ctx), ctx.settings.run_timeout_s)
    except TimeoutError:
        await shutdown(ctx, extra_caveats=[TIMEOUT_CAVEAT])
    except Exception:
        logger.error("run failed")
        await shutdown(ctx, force_status="failed", error=ctx.settings.public_error)
