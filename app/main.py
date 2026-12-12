from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from app.agents import DemoRunner, SdkAgentRunner
from app.config import Settings
from app.metrics import (
    PrometheusMiddleware,
    metrics_body,
    record_run_refused,
    record_run_started,
)
from app.nebius import NebiusClient, NebiusResearchRunner, SplitRunner
from app.orchestrator import RunContext, guarded
from app.store import open_store
from app.tavily import TavilyClient
from app.tracing import build_tracer
from app.types import Brief

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    market: str
    industry: str
    idea: str | None = None
    mode: str
    execution: str

    @field_validator("mode")
    @classmethod
    def mode_ok(cls, value: str) -> str:
        if value not in {"idea", "discover"}:
            raise ValueError("mode must be idea or discover")
        return value

    @field_validator("execution")
    @classmethod
    def execution_ok(cls, value: str) -> str:
        if value not in {"live", "demo"}:
            raise ValueError("execution must be live or demo")
        return value

    @field_validator("market", "industry")
    @classmethod
    def short_text(cls, value: str) -> str:
        text = " ".join(str(value).split())
        if not 2 <= len(text) <= 80:
            raise ValueError("must be 2 to 80 characters")
        return text

    @field_validator("idea")
    @classmethod
    def idea_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = " ".join(str(value).split())
        if not text:
            return None
        if len(text) > 400:
            raise ValueError("must be at most 400 characters")
        return text

    @model_validator(mode="after")
    def idea_required(self) -> RunRequest:
        if self.mode == "discover":
            self.idea = None
        elif not self.idea:
            raise ValueError("An idea is required in idea mode")
        return self


def _live_runner(settings: Settings, runner: object | None) -> object:
    if runner is not None:
        return runner
    sdk = SdkAgentRunner()
    if not settings.nebius_research or not settings.nebius_api_key:
        return sdk
    client = NebiusClient(settings.nebius_api_key, settings.nebius_base_url)
    return SplitRunner(sdk, NebiusResearchRunner(client), settings.research_model)


def create_app(
    settings: Settings | None = None,
    *,
    runner: object | None = None,
    tracer: object | None = None,
    searcher: object | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    if not settings.database_url and settings.db_path != ":memory:":
        Path(settings.db_path).parent.mkdir(parents=True, exist_ok=True)
    store = open_store(db_path=settings.db_path, database_url=settings.database_url)
    app = FastAPI(title="MarketMind")
    app.add_middleware(PrometheusMiddleware)
    app.state.settings = settings
    app.state.store = store
    app.state.tasks = {}
    app.state.runner = _live_runner(settings, runner)
    app.state.demo_runner = DemoRunner()
    app.state.searcher = searcher if searcher is not None else TavilyClient(settings.tavily_api_key)
    app.state.tracer = tracer if tracer is not None else build_tracer(settings)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/metrics")
    def metrics() -> Response:
        body, content_type = metrics_body()
        return Response(body, media_type=content_type)

    @app.post("/api/runs", status_code=202)
    async def create_run(body: RunRequest) -> dict[str, str]:
        if body.execution == "live" and (
            not settings.anthropic_api_key or not settings.tavily_api_key
        ):
            record_run_refused("missing_keys")
            raise HTTPException(
                status_code=409,
                detail="Live execution needs ANTHROPIC_API_KEY and TAVILY_API_KEY. Choose demo to use fixture evidence.",
            )
        run_id = store.create_run(
            mode=body.mode,
            execution=body.execution,
            market=body.market,
            industry=body.industry,
            idea=body.idea,
        )
        ctx = RunContext(
            settings=settings,
            store=store,
            run_id=run_id,
            brief=Brief(body.market, body.industry, body.idea, body.mode, body.execution),
            runner=app.state.runner,
            demo_runner=app.state.demo_runner,
            tracer=app.state.tracer,
            searcher=app.state.searcher,
        )
        record_run_started(body.mode, body.execution)
        app.state.tasks[run_id] = asyncio.create_task(guarded(ctx))
        return {"id": run_id, "status": "running"}

    @app.get("/api/runs")
    def list_runs(limit: int = 40) -> dict[str, list[dict]]:
        if limit < 1 or limit > 100:
            raise HTTPException(status_code=422, detail="limit must be between 1 and 100")
        return {"runs": store.list_runs(limit=limit)}

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str) -> dict:
        snapshot = store.snapshot(run_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return snapshot

    @app.get("/api/runs/{run_id}/events")
    async def events(run_id: str) -> StreamingResponse:
        if store.snapshot(run_id) is None:
            raise HTTPException(status_code=404, detail="Run not found")

        async def gen():
            seq = 0
            deadline = time.monotonic() + settings.run_timeout_s + 20
            while time.monotonic() < deadline:
                for row in store.events_after(run_id, seq):
                    seq = row["seq"]
                    yield f"data: {json.dumps(row)}\n\n"
                snap = store.snapshot(run_id)
                if snap and snap["status"] in {"complete", "partial", "failed"}:
                    for row in store.events_after(run_id, seq):
                        seq = row["seq"]
                        yield f"data: {json.dumps(row)}\n\n"
                    break
                await asyncio.sleep(0.05)

        return StreamingResponse(
            gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
        )

    @app.get("/api/runs/{run_id}/events/list")
    def list_events(run_id: str, after: int = 0) -> dict:
        if store.snapshot(run_id) is None:
            raise HTTPException(status_code=404, detail="Run not found")
        if after < 0:
            raise HTTPException(status_code=422, detail="after must be non-negative")
        rows = store.events_after(run_id, after)
        last = rows[-1]["seq"] if rows else after
        return {"events": rows, "last_seq": last}

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
