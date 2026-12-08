from __future__ import annotations

import re
import time
from collections.abc import Callable

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp

_RUN_PATH = re.compile(r"^/api/runs/[0-9a-f]{32}(/events(?:/list)?)?$")


def normalize_path(path: str) -> str:
    if path.startswith("/static/"):
        return "/static"
    matched = _RUN_PATH.match(path)
    if matched:
        suffix = matched.group(1) or ""
        return f"/api/runs/{{run_id}}{suffix}"
    return path


def status_class(code: int) -> str:
    return f"{code // 100}xx"


HTTP_REQUESTS = Counter(
    "marketmind_http_requests_total",
    "HTTP requests by route and status class",
    ["method", "route", "status_class"],
)
HTTP_LATENCY = Histogram(
    "marketmind_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 90),
)

RUNS_ACTIVE = Gauge("marketmind_runs_active", "Background briefing runs in progress")
RUNS_STARTED = Counter(
    "marketmind_runs_started_total",
    "Accepted briefing runs",
    ["mode", "execution"],
)
RUNS_REFUSED = Counter(
    "marketmind_runs_refused_total",
    "Briefing runs rejected before start",
    ["reason"],
)
RUNS_FINISHED = Counter(
    "marketmind_runs_finished_total",
    "Completed briefing runs",
    ["mode", "execution", "status"],
)
RUN_DURATION = Histogram(
    "marketmind_run_duration_seconds",
    "Briefing run wall time in seconds",
    ["mode", "execution", "status"],
    buckets=(0.5, 1, 2, 5, 10, 20, 30, 45, 60, 90, 120, 180, 240, 300, 360, 420),
)

AGENT_RUNS = Counter(
    "marketmind_agent_runs_total",
    "Agent invocations",
    ["agent", "execution", "outcome"],
)
AGENT_DURATION = Histogram(
    "marketmind_agent_duration_seconds",
    "Agent wall time in seconds",
    ["agent", "execution"],
    buckets=(0.1, 0.25, 0.5, 1, 2, 5, 10, 20, 25, 40, 60, 90, 120, 180),
)

EVIDENCE_ADDED = Counter(
    "marketmind_evidence_items_total",
    "Evidence rows stored",
    ["source"],
)
LLM_CALLS = Counter(
    "marketmind_llm_calls_total",
    "Model calls that ran",
    ["execution"],
)
LLM_TOKENS = Counter(
    "marketmind_llm_tokens_total",
    "LLM tokens by direction",
    ["direction"],
)
LLM_COST = Counter("marketmind_llm_cost_usd_total", "Estimated LLM spend in USD")

TAVILY_REQUESTS = Counter(
    "marketmind_tavily_requests_total",
    "Tavily HTTP calls",
    ["operation", "outcome"],
)
TAVILY_LATENCY = Histogram(
    "marketmind_tavily_request_duration_seconds",
    "Tavily HTTP latency in seconds",
    ["operation"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10),
)

LANGSMITH_WRITES = Counter(
    "marketmind_langsmith_writes_total",
    "LangSmith create_run attempts",
    ["status"],
)


def metrics_body() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST


def record_run_started(mode: str, execution: str) -> None:
    RUNS_ACTIVE.inc()
    RUNS_STARTED.labels(mode=mode, execution=execution).inc()


def record_run_refused(reason: str) -> None:
    RUNS_REFUSED.labels(reason=reason).inc()


def record_run_finished(mode: str, execution: str, status: str, duration_s: float) -> None:
    RUNS_ACTIVE.dec()
    RUNS_FINISHED.labels(mode=mode, execution=execution, status=status).inc()
    RUN_DURATION.labels(mode=mode, execution=execution, status=status).observe(max(0.0, duration_s))


def record_agent(agent: str, execution: str, outcome: str, duration_s: float) -> None:
    AGENT_RUNS.labels(agent=agent, execution=execution, outcome=outcome).inc()
    AGENT_DURATION.labels(agent=agent, execution=execution).observe(max(0.0, duration_s))


def agent_outcome(ok: bool, error: str | None, skipped: bool = False) -> str:
    if skipped:
        return "skipped"
    if ok:
        return "ok"
    if error == "timeout":
        return "timeout"
    if error == "sdk_missing":
        return "sdk_missing"
    return "failed"


def record_llm_usage(
    execution: str, *, calls: int, input_tokens: int, output_tokens: int, cost_usd: float
) -> None:
    if calls:
        LLM_CALLS.labels(execution=execution).inc(calls)
    if input_tokens:
        LLM_TOKENS.labels(direction="input").inc(input_tokens)
    if output_tokens:
        LLM_TOKENS.labels(direction="output").inc(output_tokens)
    if cost_usd:
        LLM_COST.inc(cost_usd)


def record_evidence(source: str) -> None:
    EVIDENCE_ADDED.labels(source=source or "unknown").inc()


def record_tavily(operation: str, outcome: str, duration_s: float) -> None:
    TAVILY_REQUESTS.labels(operation=operation, outcome=outcome).inc()
    TAVILY_LATENCY.labels(operation=operation).observe(max(0.0, duration_s))


def record_langsmith(status: str) -> None:
    LANGSMITH_WRITES.labels(status=status).inc()


class PrometheusMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        path = request.url.path
        if path == "/metrics":
            return await call_next(request)
        route = normalize_path(path)
        start = time.perf_counter()
        response = await call_next(request)
        elapsed = time.perf_counter() - start
        method = request.method
        HTTP_REQUESTS.labels(
            method=method, route=route, status_class=status_class(response.status_code)
        ).inc()
        HTTP_LATENCY.labels(method=method, route=route).observe(elapsed)
        return response
