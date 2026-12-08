from __future__ import annotations

import json
import logging
from dataclasses import replace
from typing import Any

import httpx

from app.agents import KIND, SdkAgentRunner
from app.tools import run_extract, run_map, run_search
from app.types import AgentResult, AgentSpec, Usage

logger = logging.getLogger("marketmind")

DEFAULT_MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017-fast"
# Published Token Factory rates for the default research model, USD per token.
_INPUT_USD = 0.1 / 1_000_000
_OUTPUT_USD = 0.3 / 1_000_000

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "tavily_search",
            "description": "Search the web. Returns evidence ids, titles, urls, and snippets.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "tavily_map",
            "description": "Discover subpage URLs (such as pricing or docs) on a URL already returned by search.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "instructions": {"type": "string"},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "tavily_extract",
            "description": "Read one page that search or map already returned. Pass its url.",
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
        },
    },
]


class NebiusError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def chat_url(base: str) -> str:
    root = (base or "").strip().rstrip("/")
    if not root:
        root = "https://api.tokenfactory.nebius.com/v1"
    if root.endswith("/chat/completions"):
        return root
    return root + "/chat/completions"


def _tool_text(result: dict[str, Any]) -> str:
    parts = []
    for block in result.get("content") or []:
        if isinstance(block, dict) and block.get("text"):
            parts.append(str(block["text"]))
    return "\n".join(parts) or "no results"


def _arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _json_object(text: str) -> dict[str, Any] | None:
    raw = (text or "").strip()
    if raw.startswith("```"):
        lines = raw.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        raw = "\n".join(lines).strip()
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _add_usage(usage: Usage, payload: dict[str, Any], model: str) -> None:
    row = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
    incoming = _int(row.get("prompt_tokens"))
    outgoing = _int(row.get("completion_tokens"))
    usage.input_tokens += incoming
    usage.output_tokens += outgoing
    if model == DEFAULT_MODEL:
        usage.cost_usd += incoming * _INPUT_USD + outgoing * _OUTPUT_USD


def _int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


class NebiusClient:
    def __init__(
        self, api_key: str, base_url: str, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._api_key = api_key
        self._url = chat_url(base_url)
        self._transport = transport

    async def complete(self, payload: dict[str, Any]) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self._api_key}"}
        last = NebiusError("http")
        async with httpx.AsyncClient(timeout=20, transport=self._transport) as client:
            for _ in range(2):
                try:
                    response = await client.post(self._url, json=payload, headers=headers)
                except httpx.TimeoutException:
                    last = NebiusError("timeout")
                    continue
                except httpx.HTTPError:
                    last = NebiusError("http")
                    continue
                if response.status_code >= 500:
                    last = NebiusError(f"http_{response.status_code}")
                    continue
                if response.status_code >= 400:
                    raise NebiusError(f"http_{response.status_code}")
                data = response.json()
                if not isinstance(data, dict):
                    raise NebiusError("http")
                return data
        raise last


class NebiusResearchRunner:
    def __init__(self, client: NebiusClient) -> None:
        self._client = client

    async def run(self, spec: AgentSpec) -> AgentResult:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": spec.system},
            {"role": "user", "content": spec.prompt},
        ]
        usage = Usage()
        try:
            for turn in range(max(1, spec.max_turns)):
                final = turn == spec.max_turns - 1
                payload: dict[str, Any] = {
                    "model": spec.model,
                    "messages": messages,
                    "temperature": 0.2,
                    "max_tokens": 900,
                    # DeepSeek counts hidden reasoning against max_tokens. Once that
                    # budget is gone, content is empty and there is no JSON to parse.
                    "chat_template_kwargs": {"thinking": False},
                }
                if final:
                    payload["tool_choice"] = "none"
                    payload["response_format"] = {
                        "type": "json_schema",
                        "json_schema": {
                            "name": "specialist",
                            "schema": spec.schema,
                            "strict": False,
                        },
                    }
                else:
                    payload["tools"] = TOOLS
                    payload["tool_choice"] = "auto"
                data = await self._client.complete(payload)
                _add_usage(usage, data, spec.model)
                choice = (data.get("choices") or [{}])[0]
                message = choice.get("message") if isinstance(choice, dict) else None
                if not isinstance(message, dict):
                    return AgentResult(
                        ok=False, error="no_structured_output", usage=usage, llm_call=True
                    )
                kept = {"role": message.get("role") or "assistant"}
                if message.get("content"):
                    kept["content"] = message["content"]
                calls = (
                    message.get("tool_calls") if isinstance(message.get("tool_calls"), list) else []
                )
                if calls:
                    kept["tool_calls"] = calls
                messages.append(kept)
                if calls and not final:
                    for call in calls:
                        messages.append(await _tool_message(spec, call))
                    continue
                parsed = _json_object(str(message.get("content") or ""))
                if parsed is not None:
                    return AgentResult(ok=True, output=parsed, usage=usage, llm_call=True)
                if final:
                    logger.error(
                        "nebius agent %s returned no JSON finish=%s content_len=%s",
                        spec.name,
                        choice.get("finish_reason"),
                        len(str(message.get("content") or "")),
                    )
                    break
        except NebiusError:
            logger.error("nebius agent %s failed", spec.name)
            return AgentResult(ok=False, error="provider_error", usage=usage, llm_call=True)
        except Exception:
            logger.error("nebius agent %s failed", spec.name)
            return AgentResult(ok=False, error="provider_error", usage=usage, llm_call=True)
        return AgentResult(ok=False, error="no_structured_output", usage=usage, llm_call=True)


async def _tool_message(spec: AgentSpec, call: Any) -> dict[str, str]:
    if not isinstance(call, dict):
        return {"role": "tool", "tool_call_id": "call", "content": "tool call was empty"}
    function = call.get("function") if isinstance(call.get("function"), dict) else {}
    name = str(function.get("name") or "")
    args = _arguments(function.get("arguments"))
    call_id = str(call.get("id") or "call")
    if name == "tavily_search":
        result = await run_search(
            spec.bus, spec.searcher, spec.name, str(args.get("query") or ""), KIND[spec.name]
        )
    elif name == "tavily_map":
        result = await run_map(
            spec.bus,
            spec.searcher,
            spec.name,
            str(args.get("url") or ""),
            str(args.get("instructions") or ""),
        )
    elif name == "tavily_extract":
        result = await run_extract(
            spec.bus, spec.searcher, spec.name, str(args.get("url") or ""), KIND[spec.name]
        )
    else:
        result = {"content": [{"type": "text", "text": "unknown tool"}]}
    return {"role": "tool", "tool_call_id": call_id, "content": _tool_text(result)}


class SplitRunner:
    """Research specialists use Nebius, then Anthropic if that call fails. Synthesis stays on the Claude Agent SDK."""

    def __init__(
        self, sdk: SdkAgentRunner, research: NebiusResearchRunner, fallback_model: str
    ) -> None:
        self._sdk = sdk
        self._research = research
        self._fallback_model = fallback_model

    async def run(self, spec: AgentSpec) -> AgentResult:
        if not spec.use_tools:
            return await self._sdk.run(spec)
        result = await self._research.run(spec)
        if result.ok:
            return result
        logger.error(
            "nebius agent %s failed (%s); falling back to %s",
            spec.name,
            result.error,
            self._fallback_model,
        )
        fallback = await self._sdk.run(replace(spec, model=self._fallback_model))
        fallback.usage.input_tokens += result.usage.input_tokens
        fallback.usage.output_tokens += result.usage.output_tokens
        fallback.usage.cost_usd += result.usage.cost_usd
        fallback.llm_call = fallback.llm_call or result.llm_call
        return fallback
