from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

from app.demo_data import demo_payload
from app.tavily_mcp import (
    DEFAULT_TAVILY_MCP_URL,
    REMOTE_SERVER_NAME,
    REMOTE_TOOL_NAMES,
    RemoteMcpTracker,
    build_remote_tavily_config,
    build_remote_tavily_hooks,
)
from app.tools import MAX_EVIDENCE, run_extract, run_map, run_search
from app.types import AgentResult, AgentSpec, Brief, Usage, public_error, usage_from_sdk

logger = logging.getLogger("marketmind")


async def _forward_sdk_stream(message: Any, emitter: Any) -> None:
    if emitter is None:
        return
    name = type(message).__name__
    if name == "StreamEvent":
        event = getattr(message, "event", None)
        if not isinstance(event, dict) or event.get("type") != "content_block_delta":
            return
        delta = event.get("delta")
        if not isinstance(delta, dict):
            return
        if delta.get("type") == "thinking_delta":
            await emitter.thinking_delta(str(delta.get("thinking") or ""))
        return
    if name != "AssistantMessage":
        return
    for block in getattr(message, "content", None) or []:
        if type(block).__name__ == "ThinkingBlock":
            await emitter.thinking_delta(str(getattr(block, "thinking", "") or ""))


SKILL_NAME = "market-intelligence"
RESEARCH_TURNS = 8
SYNTH_TURNS = 4
RESEARCH_BUDGET_USD = 0.5
SYNTH_BUDGET_USD = 0.3
BLOCKED_TOOLS = [
    "Bash",
    "Write",
    "Edit",
    "Read",
    "Glob",
    "Grep",
    "WebSearch",
    "WebFetch",
    "Agent",
    "NotebookEdit",
]
LOCAL_TOOL_NAMES = [
    "mcp__evidence__tavily_search",
    "mcp__evidence__tavily_extract",
    "mcp__evidence__tavily_map",
]
TOOL_NAMES = LOCAL_TOOL_NAMES
KIND = {
    "market-research": "market",
    "competitor-intel": "competitor",
    "customer-intel": "customer",
}

RESEARCH_SYSTEM = (
    "Follow the market-intelligence skill. Collect evidence with tavily_search (max 2), "
    "optional tavily_map (max 1) on a found URL, and tavily_extract (max 1). "
    "Return only claims citing evidence ids from tool output. User-facing text must paraphrase "
    "cited snippets only; never write ids like source7 in prose. Do not use $ or % unless that "
    "exact figure appears in the cited snippet. Do not invent statistics, prices, or facts."
)
ANALYST_SYSTEM = (
    "Follow the market-intelligence skill. Identify market gaps using only the evidence in the prompt. "
    "Every opportunity needs evidence ids from that list. "
    "If support is thin, return an empty list. Do not invent statistics."
)
DIRECTOR_SYSTEM = (
    "Follow the market-intelligence skill. Write a strategy from the evidence and challenge unsupported findings. "
    "Cite evidence ids. Do not invent market size, share, or prices. "
    "Give one product, the customer, and up to three MVP steps."
)

FINDINGS_SCHEMA = {
    "type": "object",
    "properties": {
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claim": {"type": "string"},
                    "evidence_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["claim", "evidence_ids"],
            },
        }
    },
    "required": ["findings"],
}
COMPETITOR_SCHEMA = {
    "type": "object",
    "properties": {
        "competitors": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "positioning": {"type": "string"},
                    "pricing": {"type": "string"},
                    "weakness": {"type": "string"},
                    "evidence_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["name", "evidence_ids"],
            },
        }
    },
    "required": ["competitors"],
}
PAIN_SCHEMA = {
    "type": "object",
    "properties": {
        "pain_points": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "summary": {"type": "string"},
                    "evidence_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["summary", "evidence_ids"],
            },
        }
    },
    "required": ["pain_points"],
}
OPPORTUNITY_SCHEMA = {
    "type": "object",
    "properties": {
        "opportunities": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "segment": {"type": "string"},
                    "summary": {"type": "string"},
                    "evidence_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["title", "summary", "evidence_ids"],
            },
        }
    },
    "required": ["opportunities"],
}
STRATEGY_SCHEMA = {
    "type": "object",
    "properties": {
        "product": {"type": "string"},
        "customers": {"type": "string"},
        "mvp": {"type": "array", "items": {"type": "string"}},
        "challenges": {"type": "array", "items": {"type": "string"}},
        "evidence_ids": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["product", "customers", "evidence_ids"],
}


def research_prompt(role: str, brief: Brief, query: str, *, agent: str = "") -> str:
    idea = brief.idea if brief.mode == "idea" and brief.idea else "none"
    lines = [
        f"Role: {role}",
        f"Market (data): {brief.market}",
        f"Industry (data): {brief.industry}",
        f"Mode: {brief.mode}",
        f"Idea (data): {idea}",
        f"Search: {query}",
        "Use the search text once before broadening.",
    ]
    if agent == "competitor-intel":
        lines.append(
            "After tools return evidence ids, output JSON with one competitors[] row per "
            "distinct vendor you can support from those snippets. The name field is the vendor "
            "or product, never the article title. A comparison or alternatives page becomes one "
            "row per vendor that page names. Do not return an empty "
            "competitors list when tool output already listed sources. For pricing and weakness, "
            "use qualitative snippet-backed prose (no sourceN in text): describe pricing themes "
            "without dollar amounts when snippets lack figures; you may end with 'No specific "
            'figures appear in the sources.\' when appropriate. Use "" only when snippets '
            "say nothing on that field. No N/A or 'not cited'. Vendor names must not include "
            "unsourced $ or %."
        )
    return "\n".join(lines) + "\n"


def evidence_block(evidence: list[dict[str, Any]]) -> str:
    lines = []
    for item in evidence[:MAX_EVIDENCE]:
        snippet = " ".join(str(item.get("snippet") or "").split())[:280]
        title = " ".join(str(item.get("title") or "").split())[:80]
        kind = str(item.get("kind") or "market")
        lines.append(f"{item['id']} [{kind}] | {title} | {snippet}")
    return "\n".join(lines) or "(none)"


def synth_prompt(brief: Brief, evidence: list[dict[str, Any]]) -> str:
    idea = brief.idea if brief.mode == "idea" and brief.idea else "none"
    return (
        f"Market (data): {brief.market}\n"
        f"Industry (data): {brief.industry}\n"
        f"Mode: {brief.mode}\n"
        f"Idea (data): {idea}\n"
        f"Evidence:\n{evidence_block(evidence)}\n"
        "Use only these evidence ids. If support is thin, return an empty list."
    )


def research_specs(
    brief: Brief,
    cwd: str | None,
    *,
    evidence: list[dict[str, Any]] | None = None,
    use_tools: bool = True,
    bus: Any = None,
    searcher: Any = None,
    model: str = "haiku",
    tavily_api_key: str = "",
    tavily_mcp_mode: str = "remote",
    tavily_mcp_url: str = DEFAULT_TAVILY_MCP_URL,
) -> list[AgentSpec]:
    packed = evidence or []
    roles = [
        (
            "market-research",
            "demand and trends",
            f"{brief.industry} customer demand {brief.market}",
            FINDINGS_SCHEMA,
        ),
        (
            "competitor-intel",
            "competitors, pricing, positioning, and weaknesses",
            f"{brief.industry} competitors pricing {brief.market}",
            COMPETITOR_SCHEMA,
        ),
        (
            "customer-intel",
            "customer complaints and unmet needs",
            f"{brief.industry} customer complaints {brief.market}",
            PAIN_SCHEMA,
        ),
    ]
    specs = []
    for name, role, query, schema in roles:
        specs.append(
            AgentSpec(
                name=name,
                system=RESEARCH_SYSTEM,
                prompt=research_prompt(role, brief, query, agent=name),
                schema=schema,
                model=model,
                max_turns=RESEARCH_TURNS,
                max_budget_usd=RESEARCH_BUDGET_USD,
                use_tools=use_tools,
                brief=brief,
                evidence=packed,
                cwd=cwd,
                bus=bus,
                searcher=searcher,
                tavily_api_key=tavily_api_key,
                tavily_mcp_mode=tavily_mcp_mode,
                tavily_mcp_url=tavily_mcp_url,
            )
        )
    return specs


def _synth_spec(
    *,
    name: str,
    system: str,
    schema: dict[str, Any],
    prompt: str,
    model: str,
    brief: Brief,
    evidence: list[dict[str, Any]],
    cwd: str | None,
) -> AgentSpec:
    return AgentSpec(
        name=name,
        system=system,
        prompt=prompt,
        schema=schema,
        model=model,
        max_turns=SYNTH_TURNS,
        max_budget_usd=SYNTH_BUDGET_USD,
        use_tools=False,
        brief=brief,
        evidence=evidence,
        cwd=cwd,
    )


def synth_specs(
    brief: Brief, evidence: list[dict[str, Any]], cwd: str | None, model: str = "sonnet"
) -> list[AgentSpec]:
    prompt = synth_prompt(brief, evidence)
    kinds = (
        ("opportunity-analyst", ANALYST_SYSTEM, OPPORTUNITY_SCHEMA),
        ("strategy-director", DIRECTOR_SYSTEM, STRATEGY_SCHEMA),
    )
    return [
        _synth_spec(
            name=name,
            system=system,
            schema=schema,
            prompt=prompt,
            model=model,
            brief=brief,
            evidence=evidence,
            cwd=cwd,
        )
        for name, system, schema in kinds
    ]


def option_kwargs(
    spec: AgentSpec,
    *,
    use_remote_mcp: bool = False,
    llm_streaming: bool = False,
    llm_thinking: bool = False,
) -> dict[str, Any]:
    if not spec.use_tools:
        allowed: list[str] = []
    elif use_remote_mcp:
        allowed = list(REMOTE_TOOL_NAMES)
    else:
        allowed = list(LOCAL_TOOL_NAMES)
    kwargs: dict[str, Any] = {
        "system_prompt": spec.system,
        "max_turns": spec.max_turns,
        "max_budget_usd": spec.max_budget_usd,
        "permission_mode": "dontAsk",
        "setting_sources": ["project"],
        "skills": [SKILL_NAME],
        "strict_mcp_config": True,
        "cwd": spec.cwd,
        "model": spec.model,
        "tools": ["Skill"],
        "allowed_tools": allowed,
        "disallowed_tools": list(BLOCKED_TOOLS),
        "output_format": {"type": "json_schema", "schema": spec.schema},
        "env": {"CLAUDE_AGENT_SDK_CLIENT_APP": "marketmind"},
    }
    if llm_streaming:
        kwargs["include_partial_messages"] = True
    if llm_thinking:
        kwargs["thinking"] = {"type": "adaptive"}
    return kwargs


def build_sdk_server(spec: AgentSpec) -> Any:
    from claude_agent_sdk import create_sdk_mcp_server, tool

    kind = KIND[spec.name]

    @tool(
        "tavily_search",
        "Search the web. Returns evidence ids, titles, urls, and snippets.",
        {"query": str},
    )
    async def tavily_search(args: dict[str, Any]) -> dict[str, Any]:
        return await run_search(spec.bus, spec.searcher, spec.name, args.get("query", ""), kind)

    @tool(
        "tavily_map",
        "Discover subpage URLs (such as pricing or docs) on a site URL already returned by search.",
        {"url": str, "instructions": str},
    )
    async def tavily_map(args: dict[str, Any]) -> dict[str, Any]:
        return await run_map(
            spec.bus,
            spec.searcher,
            spec.name,
            args.get("url", ""),
            args.get("instructions", ""),
        )

    @tool(
        "tavily_extract",
        "Read one page that search or map already returned. Pass its url.",
        {"url": str},
    )
    async def tavily_extract(args: dict[str, Any]) -> dict[str, Any]:
        return await run_extract(spec.bus, spec.searcher, spec.name, args.get("url", ""), kind)

    return create_sdk_mcp_server(
        name="evidence", version="0.1.0", tools=[tavily_search, tavily_map, tavily_extract]
    )


class DemoRunner:
    async def run(self, spec: AgentSpec) -> AgentResult:
        return AgentResult(
            ok=True, output=demo_payload(spec.name, spec.brief, spec.evidence), llm_call=False
        )


class SdkAgentRunner:
    def __init__(
        self,
        query_fn: Callable[..., Any] | None = None,
        options_cls: type | None = None,
        server_factory: Callable[[AgentSpec], Any] | None = None,
        query_loader: Callable[[], Any] | None = None,
        options_loader: Callable[[], Any] | None = None,
    ) -> None:
        self._query = query_fn
        self._options_cls = options_cls
        self._server_factory = server_factory
        self._query_loader = query_loader
        self._options_loader = options_loader

    def _use_remote_mcp(self, spec: AgentSpec) -> bool:
        return bool(
            spec.use_tools
            and spec.bus is not None
            and spec.tavily_mcp_mode == "remote"
            and spec.tavily_api_key
        )

    async def _run_once(
        self,
        spec: AgentSpec,
        query: Callable[..., Any],
        options_cls: type,
        *,
        use_remote_mcp: bool,
    ) -> tuple[AgentResult, RemoteMcpTracker | None]:
        kwargs = option_kwargs(
            spec,
            use_remote_mcp=use_remote_mcp,
            llm_streaming=spec.llm_streaming,
            llm_thinking=spec.llm_thinking,
        )
        tracker: RemoteMcpTracker | None = None
        if spec.use_tools:
            if use_remote_mcp:
                tracker = RemoteMcpTracker()
                kwargs["mcp_servers"] = {
                    REMOTE_SERVER_NAME: build_remote_tavily_config(
                        spec.tavily_api_key, spec.tavily_mcp_url
                    )
                }
                kwargs["hooks"] = build_remote_tavily_hooks(
                    spec.bus, spec.name, KIND[spec.name], tracker
                )
            else:
                factory = self._server_factory or build_sdk_server
                kwargs["mcp_servers"] = {"evidence": factory(spec)}
        options = options_cls(**kwargs)
        structured: Any = None
        subtype: str | None = None
        model_usage: Any = None
        cost: Any = None
        try:
            async for message in query(prompt=spec.prompt, options=options):
                await _forward_sdk_stream(message, spec.stream_emitter)
                msg_subtype = getattr(message, "subtype", None)
                if msg_subtype == "init" and tracker is not None:
                    data = getattr(message, "data", None)
                    servers = data.get("mcp_servers") if isinstance(data, dict) else None
                    if isinstance(servers, list):
                        for server in servers:
                            if (
                                isinstance(server, dict)
                                and server.get("name") == REMOTE_SERVER_NAME
                                and server.get("status") != "connected"
                            ):
                                tracker.remote_failed = True
                    continue
                if getattr(message, "structured_output", None) is not None:
                    structured = message.structured_output
                if msg_subtype:
                    subtype = msg_subtype
                    model_usage = getattr(message, "model_usage", None)
                    cost = getattr(message, "total_cost_usd", None)
        except Exception:
            logger.error("agent %s failed (remote_mcp=%s)", spec.name, use_remote_mcp)
            if tracker is not None:
                tracker.remote_failed = True
            return AgentResult(ok=False, error="provider_error", llm_call=True), tracker
        usage = usage_from_sdk(model_usage, cost)
        if isinstance(structured, str):
            try:
                structured = json.loads(structured)
            except json.JSONDecodeError:
                structured = None
        if subtype not in (None, "success") or not isinstance(structured, dict):
            return (
                AgentResult(
                    ok=False,
                    error=public_error(subtype or "no_structured_output"),
                    usage=usage,
                    llm_call=True,
                ),
                tracker,
            )
        return AgentResult(ok=True, output=structured, usage=usage, llm_call=True), tracker

    async def run(self, spec: AgentSpec) -> AgentResult:
        try:
            query = self._query or (self._query_loader or _load_query)()
            options_cls = self._options_cls or (self._options_loader or _load_options)()
        except ImportError:
            return AgentResult(ok=False, error="sdk_missing", llm_call=False)

        use_remote = self._use_remote_mcp(spec)
        primary, tracker = await self._run_once(spec, query, options_cls, use_remote_mcp=use_remote)
        if not use_remote:
            return primary
        needs_fallback = (not primary.ok) or (
            tracker is not None and tracker.remote_failed and not tracker.tool_succeeded
        )
        if not needs_fallback or spec.searcher is None:
            return primary
        logger.warning(
            "remote tavily mcp failed for %s; falling back to local tavily mcp", spec.name
        )
        if spec.bus is not None and hasattr(spec.bus, "reset_agent_if_empty"):
            await spec.bus.reset_agent_if_empty(spec.name)
        fallback, _ = await self._run_once(spec, query, options_cls, use_remote_mcp=False)
        combined = Usage()
        combined.add(primary.usage)
        combined.add(fallback.usage)
        fallback.usage = combined
        fallback.llm_call = fallback.llm_call or primary.llm_call
        return fallback


def _load_query() -> Any:
    from claude_agent_sdk import query

    return query


def _load_options() -> Any:
    from claude_agent_sdk import ClaudeAgentOptions

    return ClaudeAgentOptions
