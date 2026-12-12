from pathlib import Path

from app.config import (
    DEFAULT_AGENT_TIMEOUT_S,
    DEFAULT_ANTHROPIC_RESEARCH_MODEL,
    DEFAULT_ANTHROPIC_SYNTH_MODEL,
    DEFAULT_DB_PATH,
    DEFAULT_LANGSMITH_PROJECT,
    DEFAULT_MARKET_RESEARCH_TIMEOUT_S,
    DEFAULT_NEBIUS_BASE_URL,
    DEFAULT_NEBIUS_MODEL,
    DEFAULT_RESEARCH_AGENT_TIMEOUT_S,
    DEFAULT_RUN_TIMEOUT_S,
    DEFAULT_TAVILY_MCP_MODE,
    DEFAULT_TAVILY_MCP_URL,
    SETTINGS_ENV_KEYS,
    Settings,
)


def _example_assignments() -> dict[str, str]:
    root = Path(__file__).resolve().parents[1]
    text = (root / ".env.example").read_text(encoding="utf-8")
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip()] = value.strip()
    return out


def test_env_example_lists_every_settings_key_with_defaults():
    assignments = _example_assignments()
    missing = [key for key in SETTINGS_ENV_KEYS if key not in assignments]
    assert not missing, f".env.example missing keys: {missing}"


def test_env_example_defaults_match_config_constants():
    assignments = _example_assignments()
    assert assignments["ANTHROPIC_RESEARCH_MODEL"] == DEFAULT_ANTHROPIC_RESEARCH_MODEL
    assert assignments["ANTHROPIC_SYNTH_MODEL"] == DEFAULT_ANTHROPIC_SYNTH_MODEL
    assert assignments["NEBIUS_BASE_URL"] == DEFAULT_NEBIUS_BASE_URL
    assert assignments["NEBIUS_RESEARCH_MODEL"] == DEFAULT_NEBIUS_MODEL
    assert assignments["MARKETMIND_TAVILY_MCP_MODE"] == DEFAULT_TAVILY_MCP_MODE
    assert assignments["TAVILY_MCP_URL"] == DEFAULT_TAVILY_MCP_URL
    assert assignments["LANGSMITH_PROJECT"] == DEFAULT_LANGSMITH_PROJECT
    assert assignments["MARKETMIND_DB"] == DEFAULT_DB_PATH
    assert float(assignments["MARKETMIND_AGENT_TIMEOUT_S"]) == DEFAULT_AGENT_TIMEOUT_S
    assert (
        float(assignments["MARKETMIND_RESEARCH_AGENT_TIMEOUT_S"])
        == DEFAULT_RESEARCH_AGENT_TIMEOUT_S
    )
    assert (
        float(assignments["MARKETMIND_MARKET_RESEARCH_TIMEOUT_S"])
        == DEFAULT_MARKET_RESEARCH_TIMEOUT_S
    )
    assert float(assignments["MARKETMIND_RUN_TIMEOUT_S"]) == DEFAULT_RUN_TIMEOUT_S


def test_settings_without_env_file_uses_config_defaults(monkeypatch):
    monkeypatch.delenv("LANGSMITH_PROJECT", raising=False)
    settings = Settings.from_env(env_file=None)
    assert settings.research_model == DEFAULT_ANTHROPIC_RESEARCH_MODEL
    assert settings.synth_model == DEFAULT_ANTHROPIC_SYNTH_MODEL
    assert settings.nebius_base_url == DEFAULT_NEBIUS_BASE_URL
    assert settings.tavily_mcp_url == DEFAULT_TAVILY_MCP_URL
    assert settings.langsmith_project == DEFAULT_LANGSMITH_PROJECT
    assert settings.db_path == DEFAULT_DB_PATH
    assert settings.agent_timeout_s == DEFAULT_AGENT_TIMEOUT_S
