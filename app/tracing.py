from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from app.config import Settings
from app.types import Usage

ALLOWED_INPUTS = {"market", "industry", "mode", "execution", "agent", "ok"}


class Tracer:
    def __init__(
        self, client: Any = None, enabled: bool = False, project: str = "marketmind"
    ) -> None:
        self._client = client
        self.enabled = bool(enabled and client is not None)
        self._project = project

    def record(
        self,
        name: str,
        inputs: dict[str, Any],
        outputs: dict[str, Any],
        usage: Usage,
        error: str | None = None,
    ) -> str:
        if not self.enabled or self._client is None:
            return "skipped"
        safe_inputs = {key: value for key, value in inputs.items() if key in ALLOWED_INPUTS}
        now = datetime.now(UTC)
        try:
            self._client.create_run(
                id=str(uuid.uuid4()),
                name=name,
                run_type="chain",
                inputs=safe_inputs,
                outputs=outputs or {},
                error=error,
                start_time=now,
                end_time=now,
                extra={
                    "metadata": {
                        "input_tokens": usage.input_tokens,
                        "output_tokens": usage.output_tokens,
                        "cost_usd": usage.cost_usd,
                    }
                },
                project_name=self._project,
            )
        except Exception:
            return "error"
        return "recorded"


def rollup(statuses: list[str]) -> str:
    if any(item == "error" for item in statuses):
        return "error"
    if any(item == "recorded" for item in statuses):
        return "recorded"
    return "skipped"


def build_tracer(settings: Settings) -> Tracer:
    if not (settings.langsmith_tracing and settings.langsmith_api_key):
        return Tracer(enabled=False, project=settings.langsmith_project)
    try:
        from langsmith import Client
    except ImportError:
        return Tracer(enabled=False, project=settings.langsmith_project)
    try:
        client = Client(api_key=settings.langsmith_api_key)
    except Exception:
        return Tracer(enabled=False, project=settings.langsmith_project)
    return Tracer(client, enabled=True, project=settings.langsmith_project)
