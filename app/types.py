from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def _int(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _float(value: Any) -> float:
    if isinstance(value, bool) or value is None:
        return 0.0
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return 0.0


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0

    def add(self, other: Usage) -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cost_usd += other.cost_usd


def usage_from_sdk(model_usage: Any, cost: Any) -> Usage:
    usage = Usage()
    if isinstance(model_usage, dict):
        if "input_tokens" in model_usage or "inputTokens" in model_usage:
            usage.input_tokens = _int(
                model_usage.get("input_tokens") or model_usage.get("inputTokens")
            )
            usage.output_tokens = _int(
                model_usage.get("output_tokens") or model_usage.get("outputTokens")
            )
        else:
            for row in model_usage.values():
                if not isinstance(row, dict):
                    continue
                usage.input_tokens += _int(row.get("inputTokens") or row.get("input_tokens"))
                usage.output_tokens += _int(row.get("outputTokens") or row.get("output_tokens"))
                usage.cost_usd += _float(row.get("costUSD") or row.get("cost_usd"))
    if cost is not None:
        usage.cost_usd = _float(cost)
    return usage


@dataclass
class Brief:
    market: str
    industry: str
    idea: str | None
    mode: str
    execution: str


@dataclass
class AgentSpec:
    name: str
    system: str
    prompt: str
    schema: dict[str, Any]
    model: str
    max_turns: int
    max_budget_usd: float
    use_tools: bool
    brief: Brief
    evidence: list[dict[str, Any]] = field(default_factory=list)
    cwd: str | None = None
    bus: Any = None
    searcher: Any = None
    tavily_api_key: str = ""
    tavily_mcp_mode: str = "remote"
    tavily_mcp_url: str = "https://mcp.tavily.com/mcp/"
    llm_streaming: bool = False
    llm_thinking: bool = False
    stream_emitter: Any = None


@dataclass
class AgentResult:
    ok: bool
    output: dict[str, Any] | None = None
    error: str | None = None
    usage: Usage = field(default_factory=Usage)
    llm_call: bool = False


SAFE_ERRORS = {
    "timeout",
    "no_structured_output",
    "error_during_execution",
    "error_max_turns",
    "error_max_budget_usd",
    "error_max_structured_output_retries",
    "sdk_missing",
    "provider_error",
}


def public_error(code: str | None) -> str:
    if code in SAFE_ERRORS:
        return code
    return "provider_error"
