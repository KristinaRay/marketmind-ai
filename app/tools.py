from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

MAX_SEARCHES = 2
MAX_EXTRACTS = 1
MAX_MAPS = 1
MAX_RESULTS = 3
MAX_MAP_URLS = 6
MAX_EVIDENCE = 24


class CapReached:
    pass


CAP_REACHED = CapReached()

OnAdd = Callable[[dict[str, Any]], Awaitable[None]]
OnTool = Callable[[str, str, str], Awaitable[None]]


def safe_url(url: str) -> str:
    value = (url or "").strip()
    if value.startswith(("https://", "http://")):
        return value[:300]
    return ""


class EvidenceBus:
    def __init__(
        self,
        limit: int = MAX_EVIDENCE,
        on_add: OnAdd | None = None,
        on_tool: OnTool | None = None,
    ) -> None:
        self.limit = limit
        self.items: list[dict[str, Any]] = []
        self._searches: dict[str, int] = {}
        self._extracts: dict[str, int] = {}
        self._maps: dict[str, int] = {}
        self._known_urls: set[str] = set()
        self._agent_items: dict[str, int] = {}
        self._on_add = on_add
        self._on_tool = on_tool
        self._lock = asyncio.Lock()

    async def emit_tool(self, agent: str, tool: str, detail: str) -> None:
        if self._on_tool:
            await self._on_tool(agent, tool, detail)

    async def try_search(self, agent: str) -> bool:
        async with self._lock:
            count = self._searches.get(agent, 0)
            if count >= MAX_SEARCHES:
                return False
            self._searches[agent] = count + 1
            return True

    async def try_extract(self, agent: str) -> bool:
        async with self._lock:
            count = self._extracts.get(agent, 0)
            if count >= MAX_EXTRACTS:
                return False
            self._extracts[agent] = count + 1
            return True

    async def try_map(self, agent: str) -> bool:
        async with self._lock:
            count = self._maps.get(agent, 0)
            if count >= MAX_MAPS:
                return False
            self._maps[agent] = count + 1
            return True

    async def reset_agent_if_empty(self, agent: str) -> None:
        async with self._lock:
            if self._agent_items.get(agent, 0) == 0:
                self._searches.pop(agent, None)
                self._extracts.pop(agent, None)
                self._maps.pop(agent, None)

    def known_url(self, url: str) -> bool:
        return url in self._known_urls or any(item["url"] == url for item in self.items)

    async def register_urls(self, urls: list[str], limit: int = MAX_MAP_URLS) -> list[str]:
        accepted: list[str] = []
        async with self._lock:
            for raw in urls:
                cleaned = safe_url(str(raw or ""))
                if not cleaned or cleaned in accepted:
                    continue
                self._known_urls.add(cleaned)
                accepted.append(cleaned)
                if len(accepted) >= limit:
                    break
        return accepted

    async def add(
        self, kind: str, hit: dict[str, str], agent: str
    ) -> dict[str, Any] | CapReached | None:
        async with self._lock:
            if len(self.items) >= self.limit:
                return CAP_REACHED
            url = safe_url(str(hit.get("url") or ""))
            if not url:
                return None
            self._known_urls.add(url)
            item = {
                "id": f"source{len(self.items) + 1}",
                "kind": kind,
                "title": " ".join(str(hit.get("title") or "Untitled").split())[:140] or "Untitled",
                "url": url,
                "snippet": " ".join(str(hit.get("snippet") or "").split())[:480],
                "source": "tavily",
            }
            self.items.append(item)
            self._agent_items[agent] = self._agent_items.get(agent, 0) + 1
            stored = dict(item)
            stored["agent"] = agent
        if self._on_add:
            await self._on_add(stored)
        return stored

    async def enrich(self, url: str, text: str) -> dict[str, Any] | None:
        async with self._lock:
            found = None
            extra = " ".join((text or "").split())[:480]
            for item in self.items:
                if item["url"] == url and extra:
                    item["snippet"] = extra
                    found = dict(item)
                    break
        if found and self._on_add:
            await self._on_add(found)
        return found

    async def enrich_or_add(
        self,
        url: str,
        text: str,
        kind: str,
        agent: str,
        title: str = "",
    ) -> dict[str, Any] | CapReached | None:
        extra = " ".join((text or "").split())[:480]
        if not extra:
            return None
        existing = await self.enrich(url, extra)
        if existing is not None:
            return existing
        return await self.add(
            kind,
            {
                "title": title or url,
                "url": url,
                "snippet": extra,
            },
            agent,
        )


def _ok(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}


def _err(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": True}


async def run_search(
    bus: EvidenceBus, searcher: Any, agent: str, query: str, kind: str
) -> dict[str, Any]:
    text = " ".join(str(query or "").split())[:200]
    if not text:
        return _err("query is empty")
    if not await bus.try_search(agent):
        return _err("search budget reached")
    await bus.emit_tool(agent, "tavily_search", text)
    try:
        hits = await searcher.search(text, limit=MAX_RESULTS)
    except Exception as exc:
        code = getattr(exc, "code", "http")
        return _err(f"search failed ({code})")
    if not hits:
        return _ok("no results")
    lines = []
    for hit in hits:
        item = await bus.add(kind, hit, agent)
        if item is CAP_REACHED:
            lines.append("evidence cap reached")
            break
        if not isinstance(item, dict):
            continue
        lines.append(f"{item['id']} | {item['title']} | {item['url']} | {item['snippet']}")
    return _ok("\n".join(lines) or "no results")


async def run_map(
    bus: EvidenceBus,
    searcher: Any,
    agent: str,
    url: str,
    instructions: str = "",
) -> dict[str, Any]:
    target = safe_url(str(url or ""))
    if not target or not bus.known_url(target):
        return _err("map only works on a URL already returned by search")
    if not await bus.try_map(agent):
        return _err("map budget reached")
    await bus.emit_tool(agent, "tavily_map", target)
    try:
        raw_urls = await searcher.map(
            target,
            instructions=" ".join(str(instructions or "").split())[:200],
            max_depth=1,
            limit=MAX_MAP_URLS,
        )
    except Exception as exc:
        code = getattr(exc, "code", "http")
        return _err(f"map failed ({code})")
    urls = await bus.register_urls(list(raw_urls or []), limit=MAX_MAP_URLS)
    if not urls:
        return _ok("no urls found")
    return _ok("\n".join(urls))


async def run_extract(
    bus: EvidenceBus,
    searcher: Any,
    agent: str,
    url: str,
    kind: str = "market",
) -> dict[str, Any]:
    target = safe_url(str(url or ""))
    if not target or not bus.known_url(target):
        return _err("extract only works on a URL already returned by search or map")
    if not await bus.try_extract(agent):
        return _err("extract budget reached")
    await bus.emit_tool(agent, "tavily_extract", target)
    try:
        text = await searcher.extract(target)
    except Exception as exc:
        code = getattr(exc, "code", "http")
        return _err(f"extract failed ({code})")
    item = await bus.enrich_or_add(target, text, kind, agent)
    if item is CAP_REACHED:
        return _ok("evidence cap reached")
    if not isinstance(item, dict):
        return _ok("no page text")
    return _ok(f"{item['id']} | {item['snippet']}")
