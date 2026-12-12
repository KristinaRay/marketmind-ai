from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from app.config import DEFAULT_TAVILY_MCP_URL
from app.metrics import record_tavily
from app.tools import CAP_REACHED, MAX_MAP_URLS, MAX_RESULTS, EvidenceBus, safe_url

REMOTE_SERVER_NAME = "tavily"
REMOTE_SEARCH_TOOL = f"mcp__{REMOTE_SERVER_NAME}__tavily_search"
REMOTE_EXTRACT_TOOL = f"mcp__{REMOTE_SERVER_NAME}__tavily_extract"
REMOTE_MAP_TOOL = f"mcp__{REMOTE_SERVER_NAME}__tavily_map"
REMOTE_TOOL_NAMES = [REMOTE_SEARCH_TOOL, REMOTE_EXTRACT_TOOL, REMOTE_MAP_TOOL]
REMOTE_HOOK_MATCHER = "|".join(REMOTE_TOOL_NAMES)

_URL_RE = re.compile(r"https?://[^\s<>'\"\)\]]+")
_TEXT_HIT_RE = re.compile(
    r"Title:\s*(?P<title>.+?)\s*\n\s*URL:\s*(?P<url>https?://\S+)\s*\n\s*(?:Content|Raw Content|Snippet):\s*(?P<snippet>.*?)(?=\n\s*Title:|\Z)",
    re.DOTALL | re.IGNORECASE,
)


@dataclass
class RemoteMcpTracker:
    tool_succeeded: bool = False
    remote_failed: bool = False


def build_remote_tavily_config(api_key: str, url: str = DEFAULT_TAVILY_MCP_URL) -> dict[str, Any]:
    defaults = {
        "include_answer": False,
        "include_images": False,
        "max_results": MAX_RESULTS,
        "search_depth": "basic",
    }
    headers: dict[str, str] = {"DEFAULT_PARAMETERS": json.dumps(defaults)}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return {
        "type": "http",
        "url": (url or DEFAULT_TAVILY_MCP_URL).strip() or DEFAULT_TAVILY_MCP_URL,
        "headers": headers,
    }


def _extract_text(tool_response: Any) -> str:
    if isinstance(tool_response, str):
        return tool_response
    if isinstance(tool_response, dict):
        content = tool_response.get("content")
        if isinstance(content, list):
            return _extract_text(content)
        return ""
    if isinstance(tool_response, list):
        parts: list[str] = []
        for item in tool_response:
            if isinstance(item, dict) and item.get("text"):
                parts.append(str(item["text"]))
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)
    return ""


def _parse_json_payload(tool_response: Any) -> dict[str, Any] | list[Any] | None:
    if isinstance(tool_response, dict) and "content" not in tool_response:
        return tool_response
    text = _extract_text(tool_response).strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, dict | list):
        return parsed
    return None


def parse_tavily_search_response(tool_response: Any) -> list[dict[str, str]]:
    payload = _parse_json_payload(tool_response)
    rows: list[Any] = []
    if isinstance(payload, dict) and isinstance(payload.get("results"), list):
        rows = payload["results"]
    elif isinstance(payload, list):
        rows = payload

    hits: list[dict[str, str]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        url = safe_url(str(row.get("url") or ""))
        if not url:
            continue
        hits.append(
            {
                "title": " ".join(str(row.get("title") or "Untitled").split())[:140] or "Untitled",
                "url": url,
                "snippet": " ".join(str(row.get("content") or row.get("snippet") or "").split())[
                    :480
                ],
            }
        )
        if len(hits) >= MAX_RESULTS:
            return hits
    if hits:
        return hits

    text = _extract_text(tool_response)
    for match in _TEXT_HIT_RE.finditer(text):
        url = safe_url(match.group("url"))
        if not url:
            continue
        hits.append(
            {
                "title": " ".join(match.group("title").split())[:140] or "Untitled",
                "url": url,
                "snippet": " ".join(match.group("snippet").split())[:480],
            }
        )
        if len(hits) >= MAX_RESULTS:
            break
    return hits


def parse_tavily_map_response(tool_response: Any) -> list[str]:
    payload = _parse_json_payload(tool_response)
    raw_urls: list[str] = []
    if isinstance(payload, dict) and isinstance(payload.get("results"), list):
        raw_urls = [str(item) for item in payload["results"]]
    elif isinstance(payload, list):
        raw_urls = [str(item) for item in payload]
    else:
        raw_urls = _URL_RE.findall(_extract_text(tool_response))

    urls: list[str] = []
    for raw in raw_urls:
        cleaned = safe_url(raw.rstrip(".,;:"))
        if cleaned and cleaned not in urls:
            urls.append(cleaned)
        if len(urls) >= MAX_MAP_URLS:
            break
    return urls


def parse_tavily_extract_response(tool_response: Any, fallback_url: str = "") -> tuple[str, str]:
    payload = _parse_json_payload(tool_response)
    if (
        isinstance(payload, dict)
        and isinstance(payload.get("results"), list)
        and payload["results"]
    ):
        first = payload["results"][0]
        if isinstance(first, dict):
            url = safe_url(str(first.get("url") or fallback_url))
            text = str(first.get("raw_content") or first.get("content") or "")
            return url, " ".join(text.split())[:480]

    text = _extract_text(tool_response).strip()
    target = safe_url(fallback_url)
    if not target:
        found = _URL_RE.search(text)
        if found:
            target = safe_url(found.group(0))
    return target, " ".join(text.split())[:480]


def _extract_target_url(tool_input: dict[str, Any]) -> str:
    urls = tool_input.get("urls")
    if isinstance(urls, list) and urls:
        return safe_url(str(urls[0] or ""))
    if isinstance(urls, str) and urls.strip():
        return safe_url(urls)
    return safe_url(str(tool_input.get("url") or ""))


def _operation_for_tool(tool_name: str) -> str:
    if tool_name == REMOTE_SEARCH_TOOL:
        return "search"
    if tool_name == REMOTE_EXTRACT_TOOL:
        return "extract"
    if tool_name == REMOTE_MAP_TOOL:
        return "map"
    return "mcp"


def _deny(reason: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def _allow(updated_input: dict[str, Any]) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "updatedInput": updated_input,
        }
    }


def _make_matcher(matcher: str, hooks: list[Any]) -> Any:
    try:
        from claude_agent_sdk import HookMatcher

        return HookMatcher(matcher=matcher, hooks=hooks)
    except ImportError:

        @dataclass
        class _FallbackMatcher:
            matcher: str | None = None
            hooks: list[Any] = None  # type: ignore[assignment]

        return _FallbackMatcher(matcher=matcher, hooks=hooks)


def build_remote_tavily_hooks(
    bus: EvidenceBus,
    agent: str,
    kind: str,
    tracker: RemoteMcpTracker,
) -> dict[str, list[Any]]:
    async def pre_tool_use(
        hook_input: dict[str, Any], _tool_use_id: str | None, _ctx: Any
    ) -> dict[str, Any]:
        tool_name = str(hook_input.get("tool_name") or "")
        tool_input = dict(hook_input.get("tool_input") or {})

        if tool_name == REMOTE_SEARCH_TOOL:
            query = " ".join(str(tool_input.get("query") or "").split())[:200]
            if not query:
                return _deny("query is empty")
            if not await bus.try_search(agent):
                return _deny("search budget reached")
            await bus.emit_tool(agent, "tavily_search", query)
            updated = dict(tool_input)
            updated["query"] = query
            updated["max_results"] = min(
                MAX_RESULTS, max(1, int(tool_input.get("max_results") or MAX_RESULTS))
            )
            updated["include_answer"] = False
            updated["search_depth"] = "basic"
            return _allow(updated)

        if tool_name == REMOTE_MAP_TOOL:
            target = safe_url(str(tool_input.get("url") or ""))
            if not target or not bus.known_url(target):
                return _deny("map only works on a URL already returned by search")
            if not await bus.try_map(agent):
                return _deny("map budget reached")
            await bus.emit_tool(agent, "tavily_map", target)
            updated = dict(tool_input)
            updated["url"] = target
            updated["max_depth"] = 1
            updated["limit"] = min(
                MAX_MAP_URLS, max(1, int(tool_input.get("limit") or MAX_MAP_URLS))
            )
            if "instructions" in updated:
                updated["instructions"] = " ".join(str(updated.get("instructions") or "").split())[
                    :200
                ]
            return _allow(updated)

        if tool_name == REMOTE_EXTRACT_TOOL:
            target = _extract_target_url(tool_input)
            if not target or not bus.known_url(target):
                return _deny("extract only works on a URL already returned by search or map")
            if not await bus.try_extract(agent):
                return _deny("extract budget reached")
            await bus.emit_tool(agent, "tavily_extract", target)
            updated = dict(tool_input)
            updated.pop("url", None)
            updated["urls"] = [target]
            return _allow(updated)

        return {}

    async def post_tool_use(
        hook_input: dict[str, Any], _tool_use_id: str | None, _ctx: Any
    ) -> dict[str, Any]:
        tool_name = str(hook_input.get("tool_name") or "")
        tool_input = dict(hook_input.get("tool_input") or {})
        tool_response = hook_input.get("tool_response")
        duration_s = max(0.0, float(hook_input.get("duration_ms") or 0) / 1000.0)
        operation = _operation_for_tool(tool_name)

        if tool_name == REMOTE_SEARCH_TOOL:
            hits = parse_tavily_search_response(tool_response)
            record_tavily(operation, "success", duration_s)
            tracker.tool_succeeded = True
            lines: list[str] = []
            for hit in hits:
                item = await bus.add(kind, hit, agent)
                if item is CAP_REACHED:
                    lines.append("evidence cap reached")
                    break
                if not isinstance(item, dict):
                    continue
                lines.append(f"{item['id']} | {item['title']} | {item['url']} | {item['snippet']}")
            summary = "\n".join(lines) or "no results"
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "updatedToolOutput": summary,
                    "additionalContext": f"Stored evidence IDs (cite these):\n{summary}",
                }
            }

        if tool_name == REMOTE_MAP_TOOL:
            urls = await bus.register_urls(
                parse_tavily_map_response(tool_response), limit=MAX_MAP_URLS
            )
            record_tavily(operation, "success", duration_s)
            tracker.tool_succeeded = True
            summary = "\n".join(urls) or "no urls found"
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "updatedToolOutput": summary,
                    "additionalContext": f"Mapped URLs eligible for tavily_extract:\n{summary}",
                }
            }

        if tool_name == REMOTE_EXTRACT_TOOL:
            fallback_url = _extract_target_url(tool_input)
            target, text = parse_tavily_extract_response(tool_response, fallback_url=fallback_url)
            record_tavily(operation, "success", duration_s)
            tracker.tool_succeeded = True
            if not target or not text:
                summary = "no page text"
            else:
                item = await bus.enrich_or_add(target, text, kind, agent)
                if item is CAP_REACHED:
                    summary = "evidence cap reached"
                elif not isinstance(item, dict):
                    summary = "no page text"
                else:
                    summary = f"{item['id']} | {item['snippet']}"
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "updatedToolOutput": summary,
                    "additionalContext": f"Extracted evidence (cite this ID):\n{summary}",
                }
            }

        return {}

    async def post_tool_use_failure(
        hook_input: dict[str, Any], _tool_use_id: str | None, _ctx: Any
    ) -> dict[str, Any]:
        tool_name = str(hook_input.get("tool_name") or "")
        duration_s = max(0.0, float(hook_input.get("duration_ms") or 0) / 1000.0)
        tracker.remote_failed = True
        record_tavily(_operation_for_tool(tool_name), "error", duration_s)
        return {}

    return {
        "PreToolUse": [_make_matcher(REMOTE_HOOK_MATCHER, [pre_tool_use])],
        "PostToolUse": [_make_matcher(REMOTE_HOOK_MATCHER, [post_tool_use])],
        "PostToolUseFailure": [_make_matcher(REMOTE_HOOK_MATCHER, [post_tool_use_failure])],
    }
