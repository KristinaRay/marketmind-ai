import json

import pytest
from app.tavily_mcp import (
    REMOTE_HOOK_MATCHER,
    REMOTE_TOOL_NAMES,
    RemoteMcpTracker,
    build_remote_tavily_config,
    build_remote_tavily_hooks,
    parse_tavily_extract_response,
    parse_tavily_map_response,
    parse_tavily_search_response,
)
from app.tools import EvidenceBus


def test_remote_tavily_config_sets_http_bearer_and_default_parameters():
    cfg = build_remote_tavily_config("tvly-test-key", "https://mcp.tavily.com/mcp/")
    assert cfg["type"] == "http"
    assert cfg["url"] == "https://mcp.tavily.com/mcp/"
    assert cfg["headers"]["Authorization"] == "Bearer tvly-test-key"
    defaults = json.loads(cfg["headers"]["DEFAULT_PARAMETERS"])
    assert defaults == {
        "include_answer": False,
        "include_images": False,
        "max_results": 3,
        "search_depth": "basic",
    }
    assert REMOTE_TOOL_NAMES == [
        "mcp__tavily__tavily_search",
        "mcp__tavily__tavily_extract",
        "mcp__tavily__tavily_map",
    ]


def test_parsers_handle_dict_json_string_content_blocks_and_formatted_text():
    raw_dict = {
        "results": [
            {"title": "Desk", "url": "https://demo.marketmind.test/a", "content": "office towers"},
        ]
    }
    assert parse_tavily_search_response(raw_dict) == [
        {"title": "Desk", "url": "https://demo.marketmind.test/a", "snippet": "office towers"}
    ]
    blocks = [{"type": "text", "text": json.dumps(raw_dict)}]
    assert parse_tavily_search_response(blocks) == [
        {"title": "Desk", "url": "https://demo.marketmind.test/a", "snippet": "office towers"}
    ]
    formatted_text = (
        "Detailed Results:\n"
        "Title: Harbor Report\n"
        "URL: https://demo.marketmind.test/report\n"
        "Content: Lunch orders rose 18% near office towers.\n"
    )
    assert parse_tavily_search_response([{"type": "text", "text": formatted_text}]) == [
        {
            "title": "Harbor Report",
            "url": "https://demo.marketmind.test/report",
            "snippet": "Lunch orders rose 18% near office towers.",
        }
    ]

    map_blocks = [
        {
            "type": "text",
            "text": "Mapped URLs:\n- https://demo.marketmind.test/pricing\n- https://demo.marketmind.test/docs",
        }
    ]
    assert parse_tavily_map_response(map_blocks) == [
        "https://demo.marketmind.test/pricing",
        "https://demo.marketmind.test/docs",
    ]

    extract_dict = {
        "results": [
            {"url": "https://demo.marketmind.test/pricing", "raw_content": "Starter is $49"}
        ]
    }
    assert parse_tavily_extract_response(extract_dict) == (
        "https://demo.marketmind.test/pricing",
        "Starter is $49",
    )


@pytest.mark.asyncio
async def test_pre_post_and_failure_hooks_enforce_budgets_and_record_evidence():
    bus = EvidenceBus()
    tracker = RemoteMcpTracker()
    hooks = build_remote_tavily_hooks(bus, "competitor-intel", "competitor", tracker)
    assert hooks["PreToolUse"][0].matcher == REMOTE_HOOK_MATCHER
    pre = hooks["PreToolUse"][0].hooks[0]
    post = hooks["PostToolUse"][0].hooks[0]
    fail = hooks["PostToolUseFailure"][0].hooks[0]

    # Empty search query denied
    empty = await pre(
        {
            "hook_event_name": "PreToolUse",
            "tool_name": "mcp__tavily__tavily_search",
            "tool_input": {"query": "  "},
            "tool_use_id": "1",
        },
        "1",
        {"signal": None},
    )
    assert empty["hookSpecificOutput"]["permissionDecision"] == "deny"

    # First search allowed & clamped
    allowed = await pre(
        {
            "hook_event_name": "PreToolUse",
            "tool_name": "mcp__tavily__tavily_search",
            "tool_input": {
                "query": "meal logistics competitors",
                "max_results": 20,
                "search_depth": "advanced",
            },
            "tool_use_id": "2",
        },
        "2",
        {"signal": None},
    )
    assert allowed["hookSpecificOutput"]["permissionDecision"] == "allow"
    assert allowed["hookSpecificOutput"]["updatedInput"]["max_results"] == 3
    assert allowed["hookSpecificOutput"]["updatedInput"]["search_depth"] == "basic"

    # PostToolUse ingests search results and injects source1 ID
    post_search = await post(
        {
            "hook_event_name": "PostToolUse",
            "tool_name": "mcp__tavily__tavily_search",
            "tool_input": {"query": "meal logistics competitors"},
            "tool_response": {
                "results": [
                    {
                        "title": "PlateLane",
                        "url": "https://demo.marketmind.test",
                        "content": "B2B meal service",
                    }
                ]
            },
            "tool_use_id": "2",
        },
        "2",
        {"signal": None},
    )
    assert tracker.tool_succeeded is True
    assert len(bus.items) == 1
    assert (
        "source1 | PlateLane | https://demo.marketmind.test | B2B meal service"
        in post_search["hookSpecificOutput"]["updatedToolOutput"]
    )

    # Map denied for unknown URL, allowed for known URL
    bad_map = await pre(
        {
            "hook_event_name": "PreToolUse",
            "tool_name": "mcp__tavily__tavily_map",
            "tool_input": {"url": "https://unknown.test"},
            "tool_use_id": "3",
        },
        "3",
        {"signal": None},
    )
    assert bad_map["hookSpecificOutput"]["permissionDecision"] == "deny"

    good_map = await pre(
        {
            "hook_event_name": "PreToolUse",
            "tool_name": "mcp__tavily__tavily_map",
            "tool_input": {"url": "https://demo.marketmind.test", "max_depth": 5, "limit": 50},
            "tool_use_id": "4",
        },
        "4",
        {"signal": None},
    )
    assert good_map["hookSpecificOutput"]["permissionDecision"] == "allow"
    assert good_map["hookSpecificOutput"]["updatedInput"]["max_depth"] == 1
    assert good_map["hookSpecificOutput"]["updatedInput"]["limit"] == 6

    post_map = await post(
        {
            "hook_event_name": "PostToolUse",
            "tool_name": "mcp__tavily__tavily_map",
            "tool_input": {"url": "https://demo.marketmind.test"},
            "tool_response": {"results": ["https://demo.marketmind.test/pricing"]},
            "tool_use_id": "4",
        },
        "4",
        {"signal": None},
    )
    assert (
        "https://demo.marketmind.test/pricing"
        in post_map["hookSpecificOutput"]["updatedToolOutput"]
    )
    assert len(bus.items) == 1

    # Extract allowed for URL discovered by map, clamped to 1 URL
    good_extract = await pre(
        {
            "hook_event_name": "PreToolUse",
            "tool_name": "mcp__tavily__tavily_extract",
            "tool_input": {
                "urls": ["https://demo.marketmind.test/pricing", "https://demo.marketmind.test"]
            },
            "tool_use_id": "5",
        },
        "5",
        {"signal": None},
    )
    assert good_extract["hookSpecificOutput"]["permissionDecision"] == "allow"
    assert good_extract["hookSpecificOutput"]["updatedInput"]["urls"] == [
        "https://demo.marketmind.test/pricing"
    ]

    post_extract = await post(
        {
            "hook_event_name": "PostToolUse",
            "tool_name": "mcp__tavily__tavily_extract",
            "tool_input": {"urls": ["https://demo.marketmind.test/pricing"]},
            "tool_response": {
                "results": [
                    {"url": "https://demo.marketmind.test/pricing", "raw_content": "Starter $49/mo"}
                ]
            },
            "tool_use_id": "5",
        },
        "5",
        {"signal": None},
    )
    assert len(bus.items) == 2
    assert "source2 | Starter $49/mo" in post_extract["hookSpecificOutput"]["updatedToolOutput"]

    # Second extract denied (budget reached)
    over_extract = await pre(
        {
            "hook_event_name": "PreToolUse",
            "tool_name": "mcp__tavily__tavily_extract",
            "tool_input": {"urls": ["https://demo.marketmind.test"]},
            "tool_use_id": "6",
        },
        "6",
        {"signal": None},
    )
    assert over_extract["hookSpecificOutput"]["permissionDecision"] == "deny"

    # Failure hook marks tracker.remote_failed
    await fail(
        {
            "hook_event_name": "PostToolUseFailure",
            "tool_name": "mcp__tavily__tavily_search",
            "tool_input": {"query": "x"},
            "tool_use_id": "7",
            "error": "connection refused",
        },
        "7",
        {"signal": None},
    )
    assert tracker.remote_failed is True


class _FakeMsg:
    def __init__(self, subtype="success", structured=None, usage=None, cost=None, data=None):
        self.subtype = subtype
        self.structured_output = structured
        self.model_usage = usage
        self.total_cost_usd = cost
        self.data = data or {}


class _FakeOptions:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


@pytest.mark.asyncio
async def test_sdk_runner_uses_remote_tavily_mcp_and_falls_back_to_local_on_failure():
    from app.agents import LOCAL_TOOL_NAMES, SdkAgentRunner, research_specs
    from app.types import Brief

    calls = []
    bus = EvidenceBus()

    async def query(*, prompt, options):
        calls.append(options.kwargs)
        if len(calls) == 1:
            # First attempt uses remote HTTP Tavily MCP and fails
            yield _FakeMsg(
                subtype="init",
                data={"mcp_servers": [{"name": "tavily", "status": "failed"}]},
            )
            yield _FakeMsg(
                subtype="error_during_execution",
                structured=None,
                usage={"input_tokens": 5, "output_tokens": 2},
                cost=0.01,
            )
            return
        # Second attempt uses local in-process evidence MCP server and succeeds
        yield _FakeMsg(
            subtype="success",
            structured={"findings": [{"claim": "office towers", "evidence_ids": ["source1"]}]},
            usage={"input_tokens": 10, "output_tokens": 4},
            cost=0.02,
        )

    spec = research_specs(
        Brief("Harbor City", "meal logistics", None, "discover", "live"),
        "/tmp/marketmind",
        use_tools=True,
        bus=bus,
        searcher=object(),
        tavily_api_key="tvly-secret",
        tavily_mcp_mode="remote",
    )[0]
    # Simulate remote PreToolUse consuming search slots before failure (no evidence stored)
    await bus.try_search(spec.name)
    await bus.try_search(spec.name)

    runner = SdkAgentRunner(
        query_fn=query,
        options_cls=_FakeOptions,
        server_factory=lambda _spec: {"type": "sdk", "name": "evidence"},
    )
    result = await runner.run(spec)

    assert result.ok is True
    assert len(calls) == 2
    assert "tavily" in calls[0]["mcp_servers"]
    assert calls[0]["mcp_servers"]["tavily"]["type"] == "http"
    assert calls[0]["allowed_tools"] == REMOTE_TOOL_NAMES
    assert "PreToolUse" in calls[0]["hooks"]
    assert "evidence" in calls[1]["mcp_servers"]
    assert calls[1]["allowed_tools"] == LOCAL_TOOL_NAMES
    assert result.usage.input_tokens == 15
    assert result.usage.output_tokens == 6
    assert result.usage.cost_usd == pytest.approx(0.03)
    # Budget was reset before fallback since 0 evidence items were stored
    assert await bus.try_search(spec.name) is True


@pytest.mark.asyncio
async def test_sdk_runner_respects_local_tavily_mcp_mode_and_settings_env(monkeypatch):
    from app.agents import LOCAL_TOOL_NAMES, SdkAgentRunner, research_specs
    from app.config import Settings
    from app.types import Brief

    monkeypatch.setenv("MARKETMIND_TAVILY_MCP_MODE", "local")
    monkeypatch.setenv("TAVILY_MCP_URL", "https://custom.tavily.test/mcp/")
    cfg = Settings.from_env(env_file=None)
    assert cfg.tavily_mcp_mode == "local"
    assert cfg.tavily_mcp_url == "https://custom.tavily.test/mcp/"

    seen = []

    async def query(*, prompt, options):
        seen.append(options.kwargs)
        yield _FakeMsg(
            subtype="success",
            structured={"findings": [{"claim": "local", "evidence_ids": ["source1"]}]},
        )

    spec = research_specs(
        Brief("Harbor City", "meal logistics", None, "discover", "live"),
        "/tmp/marketmind",
        use_tools=True,
        bus=EvidenceBus(),
        searcher=object(),
        tavily_api_key="tvly-secret",
        tavily_mcp_mode="local",
    )[0]
    runner = SdkAgentRunner(
        query_fn=query,
        options_cls=_FakeOptions,
        server_factory=lambda _spec: {"type": "sdk", "name": "evidence"},
    )
    result = await runner.run(spec)
    assert result.ok is True
    assert len(seen) == 1
    assert "evidence" in seen[0]["mcp_servers"]
    assert seen[0]["allowed_tools"] == LOCAL_TOOL_NAMES


def test_remote_mcp_options_construct_with_real_sdk():
    sdk = pytest.importorskip("claude_agent_sdk")
    from app.agents import option_kwargs, research_specs
    from app.types import Brief

    bus = EvidenceBus()
    tracker = RemoteMcpTracker()
    spec = research_specs(
        Brief("Harbor City", "meal logistics", None, "discover", "live"),
        "/tmp/marketmind",
        use_tools=True,
        bus=bus,
        searcher=object(),
        tavily_api_key="tvly-secret",
        tavily_mcp_mode="remote",
    )[0]
    kwargs = option_kwargs(spec, use_remote_mcp=True)
    kwargs["mcp_servers"] = {
        "tavily": build_remote_tavily_config(spec.tavily_api_key, spec.tavily_mcp_url)
    }
    kwargs["hooks"] = build_remote_tavily_hooks(bus, spec.name, "market", tracker)
    options = sdk.ClaudeAgentOptions(**kwargs)
    assert options.skills == ["market-intelligence"]
    assert options.allowed_tools == REMOTE_TOOL_NAMES
    assert "tavily" in options.mcp_servers
