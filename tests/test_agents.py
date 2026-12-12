import pytest
from app.agents import (
    ANALYST_SYSTEM,
    DIRECTOR_SYSTEM,
    RESEARCH_SYSTEM,
    TOOL_NAMES,
    SdkAgentRunner,
    build_sdk_server,
    option_kwargs,
    research_specs,
    synth_specs,
)
from app.demo_data import demo_evidence
from app.tools import EvidenceBus
from app.tracing import Tracer
from app.types import Brief, usage_from_sdk


def brief() -> Brief:
    return Brief("Harbor City", "meal logistics", None, "discover", "live")


def test_prompts_stay_short_and_options_block_shell():
    assert len(RESEARCH_SYSTEM) < 500
    assert "Do not invent" in RESEARCH_SYSTEM
    assert "Do not invent" in ANALYST_SYSTEM
    assert "Do not invent" in DIRECTOR_SYSTEM
    spec = research_specs(brief(), "/tmp/marketmind")[0]
    assert spec.model == "haiku"
    assert len(spec.prompt) < 800
    options = option_kwargs(spec)
    assert options["max_turns"] == 8
    assert options["max_budget_usd"] == 0.5
    assert options["tools"] == ["Skill"]
    assert options["skills"] == ["market-intelligence"]
    assert options["setting_sources"] == ["project"]
    assert options["allowed_tools"] == TOOL_NAMES
    assert "mcp__evidence__tavily_map" in TOOL_NAMES
    assert "Skill" not in options["disallowed_tools"]
    assert "Bash" in options["disallowed_tools"]
    assert "WebSearch" in options["disallowed_tools"]
    assert options["strict_mcp_config"] is True
    assert options["permission_mode"] == "dontAsk"
    director = synth_specs(brief(), demo_evidence("Harbor City"), "/tmp/marketmind")[1]
    assert director.name == "strategy-director"
    assert director.model == "sonnet"
    director_options = option_kwargs(director)
    assert director_options["max_turns"] == 4
    assert director_options["allowed_tools"] == []
    assert director_options["skills"] == ["market-intelligence"]
    assert "source1 [market]" in director.prompt
    assert "did not finish" not in director.prompt


def test_usage_parser_prefers_total_cost():
    usage = usage_from_sdk({"m": {"inputTokens": 11, "outputTokens": 4, "costUSD": 0.02}}, 0.03)
    assert usage.input_tokens == 11
    assert usage.output_tokens == 4
    assert usage.cost_usd == 0.03
    flat = usage_from_sdk({"input_tokens": 2, "output_tokens": 1}, None)
    assert flat.input_tokens == 2


class _Message:
    def __init__(self, subtype="success", structured=None, usage=None, cost=None):
        self.subtype = subtype
        self.structured_output = structured
        self.model_usage = usage
        self.total_cost_usd = cost


class _Options:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


@pytest.mark.asyncio
async def test_sdk_runner_reads_structured_usage():
    seen = {}

    async def query(*, prompt, options):
        seen["prompt"] = prompt
        seen["model"] = options.kwargs["model"]
        yield _Message(
            structured={"findings": [{"claim": "offices", "evidence_ids": ["source1"]}]},
            usage={"m": {"inputTokens": 11, "outputTokens": 4, "costUSD": 0.02}},
            cost=0.03,
        )

    spec = research_specs(brief(), None, use_tools=False)[0]
    runner = SdkAgentRunner(query_fn=query, options_cls=_Options)
    result = await runner.run(spec)
    assert result.ok
    assert result.llm_call is True
    assert result.usage.input_tokens == 11
    assert result.usage.cost_usd == 0.03
    assert seen["model"] == "haiku"
    assert "Harbor City" in seen["prompt"]


@pytest.mark.asyncio
async def test_sdk_runner_hides_provider_exceptions_and_missing_sdk():
    async def explode(*, prompt, options):
        raise RuntimeError("boom-secret")
        yield None

    spec = research_specs(brief(), None, use_tools=False)[0]
    failed = await SdkAgentRunner(query_fn=explode, options_cls=_Options).run(spec)
    assert failed.error == "provider_error"
    assert failed.llm_call is True

    def missing():
        raise ImportError("missing")

    absent = await SdkAgentRunner(query_loader=missing).run(spec)
    assert absent.error == "sdk_missing"
    assert absent.llm_call is False


@pytest.mark.asyncio
async def test_sdk_runner_reports_max_turns_and_json_text():
    async def stopped(*, prompt, options):
        yield _Message(subtype="error_max_turns", structured=None)

    spec = research_specs(brief(), None, use_tools=False)[0]
    result = await SdkAgentRunner(query_fn=stopped, options_cls=_Options).run(spec)
    assert result.error == "error_max_turns"

    async def text(*, prompt, options):
        yield _Message(structured='{"findings": []}')

    parsed = await SdkAgentRunner(query_fn=text, options_cls=_Options).run(spec)
    assert parsed.ok
    assert parsed.output == {"findings": []}


def test_options_construct_when_sdk_is_installed():
    sdk = pytest.importorskip("claude_agent_sdk")
    spec = research_specs(brief(), None, use_tools=False)[0]
    options = sdk.ClaudeAgentOptions(**option_kwargs(spec))
    assert options.max_turns == 8
    assert options.model == "haiku"
    assert options.skills == ["market-intelligence"]
    assert options.setting_sources == ["project"]


def test_server_builds_when_sdk_is_installed():
    pytest.importorskip("claude_agent_sdk")
    spec = research_specs(brief(), None, use_tools=True, bus=EvidenceBus(), searcher=object())[0]
    assert build_sdk_server(spec) is not None


def test_tracer_allowlist_and_errors():
    class Fake:
        def __init__(self):
            self.runs = []

        def create_run(self, **kwargs):
            self.runs.append(kwargs)

    fake = Fake()
    tracer = Tracer(fake, enabled=True, project="marketmind")
    assert (
        tracer.record(
            "market-research",
            {"market": "Harbor City", "snippet": "secret page"},
            {"ok": True},
            usage_from_sdk(None, None),
        )
        == "recorded"
    )
    assert "snippet" not in fake.runs[0]["inputs"]
    assert fake.runs[0]["project_name"] == "marketmind"

    class Boom:
        def create_run(self, **kwargs):
            raise RuntimeError("down")

    assert (
        Tracer(Boom(), enabled=True).record(
            "marketmind", {"market": "Harbor City"}, {}, usage_from_sdk(None, None)
        )
        == "error"
    )
    assert (
        Tracer(enabled=False).record("marketmind", {}, {}, usage_from_sdk(None, None)) == "skipped"
    )


def test_market_intelligence_skill_exists_and_stages_isolated(tmp_path):
    from pathlib import Path

    from app.orchestrator import SKILL_NAME, stage_skills

    root = Path(__file__).resolve().parents[1]
    skill_md = root / ".claude" / "skills" / "market-intelligence" / "SKILL.md"
    assert skill_md.is_file()
    text = skill_md.read_text(encoding="utf-8")
    assert f"name: {SKILL_NAME}" in text
    assert "description: Use when " in text
    assert len(text.splitlines()) < 150

    staged = stage_skills(str(tmp_path))
    assert staged is not None
    assert (tmp_path / ".claude" / "skills" / "market-intelligence" / "SKILL.md").is_file()
    assert not (tmp_path / ".env").exists()
    assert not (tmp_path / ".claude" / "settings.json").exists()


def test_opportunity_schema_uses_summary_not_numeric_scores():
    from app.agents import OPPORTUNITY_SCHEMA

    item_schema = OPPORTUNITY_SCHEMA["properties"]["opportunities"]["items"]
    props = item_schema["properties"]
    assert "summary" in props
    assert set(item_schema["required"]) == {"title", "summary", "evidence_ids"}
    for removed in ("demand_score", "pain_score", "gap_score", "confidence", "rationale"):
        assert removed not in props
