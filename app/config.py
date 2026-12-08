from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_ANTHROPIC_RESEARCH_MODEL = "claude-haiku-5-5"
_DEFAULT_ANTHROPIC_SYNTH_MODEL = "claude-sonnet-5-5"
_DEFAULT_NEBIUS_MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017-fast"


def project_env_file() -> Path:
    return _PROJECT_ROOT / ".env"


def resolve_env_file(env_file: str | Path | None) -> Path | None:
    if env_file is None:
        return None
    path = Path(env_file)
    if path.name == ".env" and not path.is_absolute():
        return _PROJECT_ROOT / ".env"
    return path


def _model(name: str, default: str) -> str:
    value = os.environ.get(name, "").strip()
    return value or default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes"}


def _timeout_s(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(1.0, float(raw))
    except ValueError:
        return default


def load_env_file(path: str | Path) -> None:
    file = Path(path)
    if not file.is_file():
        return
    for raw in file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass
class Settings:
    anthropic_api_key: str = ""
    research_model: str = _DEFAULT_ANTHROPIC_RESEARCH_MODEL
    synth_model: str = _DEFAULT_ANTHROPIC_SYNTH_MODEL
    nebius_api_key: str = ""
    nebius_base_url: str = "https://api.tokenfactory.nebius.com/v1/"
    nebius_research_model: str = _DEFAULT_NEBIUS_MODEL
    nebius_research: bool = False
    tavily_api_key: str = ""
    tavily_mcp_mode: str = "remote"
    tavily_mcp_url: str = "https://mcp.tavily.com/mcp/"
    langsmith_api_key: str = ""
    langsmith_project: str = "marketmind"
    langsmith_tracing: bool = False
    db_path: str = "data/marketmind.sqlite"
    agent_timeout_s: float = 120
    research_agent_timeout_s: float = 180
    market_research_timeout_s: float = 240
    run_timeout_s: float = 420
    demo_step_s: float = 0.35
    trace_timeout_s: float = 1.5
    public_error: str = "The run stopped before it could finish."

    def specialist_model(self) -> str:
        if self.nebius_research:
            return self.nebius_research_model
        return self.research_model

    @classmethod
    def from_env(cls, env_file: str | Path | None = ".env") -> Settings:
        path = resolve_env_file(env_file)
        if path is not None:
            load_env_file(path)
        langsmith_key = os.environ.get("LANGSMITH_API_KEY", "")
        tracing_raw = os.environ.get("LANGSMITH_TRACING", "")
        if tracing_raw:
            tracing = tracing_raw.lower() in {"1", "true", "yes"}
        else:
            tracing = bool(langsmith_key)
        return cls(
            anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
            research_model=_model("ANTHROPIC_RESEARCH_MODEL", _DEFAULT_ANTHROPIC_RESEARCH_MODEL),
            synth_model=_model("ANTHROPIC_SYNTH_MODEL", _DEFAULT_ANTHROPIC_SYNTH_MODEL),
            nebius_api_key=os.environ.get("NEBIUS_API_KEY", "").strip(),
            nebius_base_url=_model("NEBIUS_BASE_URL", "https://api.tokenfactory.nebius.com/v1/"),
            nebius_research_model=_model("NEBIUS_RESEARCH_MODEL", _DEFAULT_NEBIUS_MODEL),
            nebius_research=_env_bool("MARKETMIND_USE_NEBIUS_RESEARCH", False)
            and bool(os.environ.get("NEBIUS_API_KEY", "").strip()),
            tavily_api_key=os.environ.get("TAVILY_API_KEY", ""),
            tavily_mcp_mode=(
                os.environ.get("MARKETMIND_TAVILY_MCP_MODE", "remote").strip().lower()
                if os.environ.get("MARKETMIND_TAVILY_MCP_MODE", "").strip().lower()
                in {"remote", "local"}
                else "remote"
            ),
            tavily_mcp_url=_model("TAVILY_MCP_URL", "https://mcp.tavily.com/mcp/"),
            langsmith_api_key=langsmith_key,
            langsmith_project=os.environ.get("LANGSMITH_PROJECT", "marketmind"),
            langsmith_tracing=tracing,
            db_path=os.environ.get("MARKETMIND_DB", "data/marketmind.sqlite"),
            agent_timeout_s=_timeout_s("MARKETMIND_AGENT_TIMEOUT_S", 120),
            research_agent_timeout_s=_timeout_s("MARKETMIND_RESEARCH_AGENT_TIMEOUT_S", 180),
            market_research_timeout_s=_timeout_s("MARKETMIND_MARKET_RESEARCH_TIMEOUT_S", 240),
            run_timeout_s=_timeout_s("MARKETMIND_RUN_TIMEOUT_S", 420),
        )
