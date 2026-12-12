from __future__ import annotations

import time

import httpx

from app.metrics import record_tavily

SEARCH_URL = "https://api.tavily.com/search"
EXTRACT_URL = "https://api.tavily.com/extract"
MAP_URL = "https://api.tavily.com/map"


def _operation(url: str) -> str:
    if url == SEARCH_URL:
        return "search"
    if url == EXTRACT_URL:
        return "extract"
    if url == MAP_URL:
        return "map"
    return "http"


class TavilyError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class TavilyClient:
    def __init__(self, api_key: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._api_key = api_key
        self._transport = transport

    async def search(self, query: str, limit: int = 3) -> list[dict[str, str]]:
        data = await self._post(
            SEARCH_URL,
            {
                "query": query,
                "max_results": limit,
                "include_answer": False,
                "search_depth": "basic",
            },
        )
        hits: list[dict[str, str]] = []
        for row in (data.get("results") or [])[:limit]:
            if not isinstance(row, dict):
                continue
            hits.append(
                {
                    "title": str(row.get("title") or ""),
                    "url": str(row.get("url") or ""),
                    "snippet": str(row.get("content") or "")[:480],
                }
            )
        return hits

    async def extract(self, url: str) -> str:
        data = await self._post(EXTRACT_URL, {"urls": [url]})
        results = data.get("results") or []
        if not results or not isinstance(results[0], dict):
            return ""
        return str(results[0].get("raw_content") or "")[:480]

    async def map(
        self, url: str, instructions: str = "", max_depth: int = 1, limit: int = 6
    ) -> list[str]:
        cap = max(1, min(10, int(limit)))
        payload: dict[str, object] = {
            "url": url,
            "max_depth": max(1, min(2, int(max_depth))),
            "limit": cap,
        }
        cleaned_instructions = " ".join(str(instructions or "").split())[:200]
        if cleaned_instructions:
            payload["instructions"] = cleaned_instructions
        data = await self._post(MAP_URL, payload)
        urls: list[str] = []
        for row in data.get("results") or []:
            value = str(row or "").strip()
            if (value.startswith(("https://", "http://"))) and value not in urls:
                urls.append(value[:300])
            if len(urls) >= cap:
                break
        return urls

    async def _post(self, url: str, payload: dict) -> dict:
        operation = _operation(url)
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        last = TavilyError("http")
        async with httpx.AsyncClient(timeout=10, transport=self._transport) as client:
            for _ in range(2):
                start = time.perf_counter()
                try:
                    response = await client.post(url, json=payload, headers=headers)
                except httpx.TimeoutException:
                    last = TavilyError("timeout")
                    record_tavily(operation, "timeout", time.perf_counter() - start)
                    continue
                except httpx.HTTPError:
                    last = TavilyError("http")
                    record_tavily(operation, "error", time.perf_counter() - start)
                    continue
                elapsed = time.perf_counter() - start
                if response.status_code >= 500:
                    last = TavilyError(f"http_{response.status_code}")
                    record_tavily(operation, "server_error", elapsed)
                    continue
                if response.status_code >= 400:
                    record_tavily(operation, "client_error", elapsed)
                    raise TavilyError(f"http_{response.status_code}")
                data = response.json()
                if not isinstance(data, dict):
                    record_tavily(operation, "error", elapsed)
                    raise TavilyError("http")
                record_tavily(operation, "success", elapsed)
                return data
        record_tavily(operation, "error", 0.0)
        raise last
