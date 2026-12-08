import json

import httpx
import pytest
from app.tavily import TavilyClient, TavilyError
from app.tools import EvidenceBus, run_extract, run_map, run_search


class FakeSearch:
    def __init__(self, hits=None, error=None, page="kitchens near office towers", mapped=None):
        self.hits = hits or []
        self.error = error
        self.page = page
        self.mapped = mapped or []
        self.calls = 0
        self.extracts = 0
        self.maps = 0

    async def search(self, query, limit=3):
        self.calls += 1
        if self.error:
            raise self.error
        return self.hits[:limit]

    async def extract(self, url):
        self.extracts += 1
        return self.page

    async def map(self, url, instructions="", max_depth=1, limit=6):
        self.maps += 1
        if self.error:
            raise self.error
        return self.mapped[:limit]


def script(responses):
    pending = list(responses)

    def handler(_request):
        item = pending.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    return handler


@pytest.mark.asyncio
async def test_search_retries_server_error_and_maps_hits():
    calls = []

    def handler(request):
        calls.append(json.loads(request.content.decode()))
        if len(calls) == 1:
            return httpx.Response(500, json={"error": "down"})
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Desk",
                        "url": "https://demo.marketmind.test/a",
                        "content": "office towers",
                    }
                ]
            },
        )

    client = TavilyClient("secret-key", transport=httpx.MockTransport(handler))
    hits = await client.search("meal logistics", limit=3)
    assert hits[0]["snippet"] == "office towers"
    assert calls[1]["include_answer"] is False
    assert calls[1]["max_results"] == 3
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_search_does_not_retry_unauthorized():
    calls = {"n": 0}

    def handler(_request):
        calls["n"] += 1
        return httpx.Response(401, json={"error": "no"})

    client = TavilyClient("secret-key", transport=httpx.MockTransport(handler))
    with pytest.raises(TavilyError) as caught:
        await client.search("meal logistics")
    assert caught.value.code == "http_401"
    assert calls["n"] == 1
    assert "secret-key" not in str(caught.value)


@pytest.mark.asyncio
async def test_search_retries_timeout():
    calls = {"n": 0}

    def handler(_request):
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.TimeoutException("slow")
        return httpx.Response(200, json={"results": []})

    client = TavilyClient("secret-key", transport=httpx.MockTransport(handler))
    assert await client.search("meal logistics") == []
    assert calls["n"] == 2


@pytest.mark.asyncio
async def test_search_budget_and_empty_query():
    searcher = FakeSearch(
        hits=[{"title": "A", "url": "https://demo.marketmind.test/a", "snippet": "one"}]
    )
    bus = EvidenceBus()
    empty = await run_search(bus, searcher, "market-research", "  ", "market")
    assert empty["isError"] is True
    assert searcher.calls == 0
    for _ in range(2):
        result = await run_search(bus, searcher, "market-research", "office lunch", "market")
        assert result.get("isError") is not True
    blocked = await run_search(bus, searcher, "market-research", "again", "market")
    assert blocked["isError"] is True
    assert searcher.calls == 2


@pytest.mark.asyncio
async def test_extract_rejects_unknown_urls_and_caps_at_one():
    searcher = FakeSearch(
        hits=[{"title": "A", "url": "https://demo.marketmind.test/a", "snippet": "one"}]
    )
    bus = EvidenceBus()
    missing = await run_extract(
        bus, searcher, "market-research", "https://demo.marketmind.test/missing"
    )
    assert missing["isError"] is True
    assert searcher.extracts == 0
    await run_search(bus, searcher, "market-research", "office lunch", "market")
    first = await run_extract(bus, searcher, "market-research", "https://demo.marketmind.test/a")
    assert first.get("isError") is not True
    assert "kitchens" in first["content"][0]["text"]
    second = await run_extract(bus, searcher, "market-research", "https://demo.marketmind.test/a")
    assert second["isError"] is True
    assert searcher.extracts == 1


@pytest.mark.asyncio
async def test_unsafe_url_is_not_stored_and_cap_stops_the_list():
    unsafe = FakeSearch(hits=[{"title": "Bad", "url": "javascript:alert(1)", "snippet": "nope"}])
    bus = EvidenceBus()
    await run_search(bus, unsafe, "market-research", "office", "market")
    assert bus.items == []
    capped = EvidenceBus(limit=1)
    searcher = FakeSearch(
        hits=[
            {"title": "A", "url": "https://demo.marketmind.test/a", "snippet": "one"},
            {"title": "B", "url": "https://demo.marketmind.test/b", "snippet": "two"},
        ]
    )
    result = await run_search(capped, searcher, "market-research", "office", "market")
    assert len(capped.items) == 1
    assert "evidence cap reached" in result["content"][0]["text"]


@pytest.mark.asyncio
async def test_tavily_uses_bearer_header_and_supports_map():
    seen = []

    def handler(request):
        seen.append(
            (
                str(request.url),
                request.headers.get("authorization"),
                json.loads(request.content.decode()),
            )
        )
        if str(request.url).endswith("/map"):
            if len(seen) == 2:
                return httpx.Response(500, json={"error": "retry"})
            return httpx.Response(
                200,
                json={
                    "results": [
                        "https://demo.marketmind.test/pricing",
                        "javascript:bad",
                        "https://demo.marketmind.test/docs",
                    ]
                },
            )
        return httpx.Response(200, json={"results": []})

    client = TavilyClient("tvly-secret", transport=httpx.MockTransport(handler))
    await client.search("meal logistics")
    urls = await client.map("https://demo.marketmind.test", instructions="pricing", limit=6)
    assert seen[0][1] == "Bearer tvly-secret"
    assert "api_key" not in seen[0][2]
    assert seen[1][0] == "https://api.tavily.com/map"
    assert seen[1][1] == "Bearer tvly-secret"
    assert "api_key" not in seen[1][2]
    assert urls == ["https://demo.marketmind.test/pricing", "https://demo.marketmind.test/docs"]


@pytest.mark.asyncio
async def test_map_unlocks_extract_and_creates_new_evidence_item():
    searcher = FakeSearch(
        hits=[{"title": "Home", "url": "https://demo.marketmind.test", "snippet": "main page"}],
        mapped=["https://demo.marketmind.test/pricing", "https://demo.marketmind.test/about"],
        page="Starter plan costs $49 per seat",
    )
    bus = EvidenceBus()
    rejected = await run_map(bus, searcher, "competitor-intel", "https://demo.marketmind.test")
    assert rejected["isError"] is True
    assert searcher.maps == 0

    await run_search(bus, searcher, "competitor-intel", "demo pricing", "competitor")
    mapped = await run_map(
        bus, searcher, "competitor-intel", "https://demo.marketmind.test", "find pricing"
    )
    assert mapped.get("isError") is not True
    assert "https://demo.marketmind.test/pricing" in mapped["content"][0]["text"]
    assert len(bus.items) == 1  # map does not consume snippet cap

    second_map = await run_map(bus, searcher, "competitor-intel", "https://demo.marketmind.test")
    assert second_map["isError"] is True
    assert searcher.maps == 1

    extracted = await run_extract(
        bus, searcher, "competitor-intel", "https://demo.marketmind.test/pricing", "competitor"
    )
    assert extracted.get("isError") is not True
    assert "source2 |" in extracted["content"][0]["text"]
    assert "$49" in extracted["content"][0]["text"]
    assert len(bus.items) == 2
    assert bus.items[0]["id"] == "source1"
    assert bus.items[1]["id"] == "source2"
    assert bus.items[1]["url"] == "https://demo.marketmind.test/pricing"


@pytest.mark.asyncio
async def test_reset_agent_if_empty_only_resets_when_agent_has_no_evidence():
    bus = EvidenceBus()
    assert await bus.try_search("market-research") is True
    assert await bus.try_search("market-research") is True
    assert await bus.try_search("market-research") is False
    await bus.reset_agent_if_empty("market-research")
    assert await bus.try_search("market-research") is True

    await bus.add(
        "market",
        {"title": "A", "url": "https://demo.marketmind.test/a", "snippet": "one"},
        "market-research",
    )
    assert await bus.try_search("market-research") is True
    await bus.reset_agent_if_empty("market-research")
    assert await bus.try_search("market-research") is False
