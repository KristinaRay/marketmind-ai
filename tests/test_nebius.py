import json

import httpx
import pytest
from app.agents import SdkAgentRunner, research_specs
from app.nebius import (
    NebiusClient,
    NebiusError,
    NebiusResearchRunner,
    SplitRunner,
    chat_url,
    verify_vendor_names,
)
from app.tools import EvidenceBus
from app.types import AgentResult, Brief, Usage


def brief() -> Brief:
    return Brief("Harbor City", "meal logistics", None, "discover", "live")


class FakeSearch:
    def __init__(self) -> None:
        self.queries: list[str] = []
        self.mapped: list[str] = []

    async def search(self, query, limit=3):
        self.queries.append(query)
        return [
            {"title": "Desk", "url": "https://demo.marketmind.test/a", "snippet": "office towers"}
        ]

    async def extract(self, url):
        return "office towers stay open"

    async def map(self, url, instructions="", max_depth=1, limit=6):
        self.mapped.append(url)
        return ["https://demo.marketmind.test/pricing"]


def _completion(message, prompt_tokens=10, completion_tokens=4):
    return {
        "choices": [{"message": message, "finish_reason": "stop"}],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    }


@pytest.mark.asyncio
async def test_research_request_disables_thinking_so_the_json_is_in_content():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content.decode()))
        return httpx.Response(
            200,
            json=_completion(
                {
                    "role": "assistant",
                    "content": json.dumps(
                        {"findings": [{"claim": "office towers", "evidence_ids": ["source1"]}]}
                    ),
                }
            ),
        )

    client = NebiusClient(
        "nebius-test",
        "https://api.tokenfactory.nebius.com/v1/",
        transport=httpx.MockTransport(handler),
    )
    spec = research_specs(
        brief(),
        None,
        use_tools=True,
        bus=EvidenceBus(),
        searcher=FakeSearch(),
        model="deepseek-ai/DeepSeek-V4.1-Flash-1017-fast",
    )[0]
    result = await NebiusResearchRunner(client).run(spec)
    assert result.ok
    assert result.output["findings"][0]["claim"] == "office towers"
    assert bodies[0]["chat_template_kwargs"] == {"thinking": False}
    assert result.usage.cost_usd == pytest.approx((10 * 0.1 + 4 * 0.3) / 1_000_000)


@pytest.mark.asyncio
async def test_research_runner_searches_then_returns_json():
    bodies = []

    def handler(request):
        assert request.headers["authorization"] == "Bearer nebius-test"
        bodies.append(json.loads(request.content.decode()))
        if len(bodies) == 1:
            return httpx.Response(
                200,
                json=_completion(
                    {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "tavily_search",
                                    "arguments": json.dumps({"query": "office lunch"}),
                                },
                            }
                        ],
                    }
                ),
            )
        return httpx.Response(
            200,
            json=_completion(
                {
                    "role": "assistant",
                    "content": json.dumps(
                        {"findings": [{"claim": "office towers", "evidence_ids": ["source1"]}]}
                    ),
                },
                prompt_tokens=12,
                completion_tokens=6,
            ),
        )

    client = NebiusClient(
        "nebius-test",
        "https://api.tokenfactory.nebius.com/v1/",
        transport=httpx.MockTransport(handler),
    )
    spec = research_specs(
        brief(),
        None,
        use_tools=True,
        bus=EvidenceBus(),
        searcher=FakeSearch(),
        model="Qwen/Qwen3-30B-A3B-Instruct-2507",
    )[0]
    result = await NebiusResearchRunner(client).run(spec)
    assert result.ok
    assert result.llm_call is True
    assert result.output["findings"][0]["claim"] == "office towers"
    assert result.usage.input_tokens == 22
    assert result.usage.output_tokens == 10
    assert result.usage.cost_usd == 0.0
    assert bodies[0]["model"] == "Qwen/Qwen3-30B-A3B-Instruct-2507"
    assert bodies[0]["tools"][0]["function"]["name"] == "tavily_search"
    assert bodies[1]["messages"][-1]["role"] == "tool"
    assert "source1" in bodies[1]["messages"][-1]["content"]
    assert (
        chat_url("https://api.tokenfactory.nebius.com/v1/")
        == "https://api.tokenfactory.nebius.com/v1/chat/completions"
    )


@pytest.mark.asyncio
async def test_client_does_not_retry_client_errors_or_leak_the_key():
    calls = {"n": 0}

    def handler(_request):
        calls["n"] += 1
        return httpx.Response(401, json={"error": "no"})

    client = NebiusClient(
        "nebius-secret",
        "https://api.tokenfactory.nebius.com/v1/",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(NebiusError) as caught:
        await client.complete({"model": "Qwen/Qwen3-30B-A3B-Instruct-2507", "messages": []})
    assert caught.value.code == "http_401"
    assert calls["n"] == 1
    assert "nebius-secret" not in str(caught.value)


@pytest.mark.asyncio
async def test_split_runner_keeps_synthesis_on_the_sdk():
    seen = {"research": 0, "synth": 0}

    class Research:
        async def run(self, spec):
            seen["research"] += 1
            return AgentResult(ok=True, output={"findings": []}, llm_call=True)

    class Options:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    async def query(*, prompt, options):
        seen["synth"] += 1
        yield type(
            "M",
            (),
            {
                "structured_output": {
                    "product": "x",
                    "customers": "y",
                    "evidence_ids": ["source1"],
                },
                "subtype": "success",
                "model_usage": None,
                "total_cost_usd": 0,
            },
        )()

    sdk = SdkAgentRunner(query_fn=query, options_cls=Options)
    runner = SplitRunner(sdk, Research(), "haiku")
    research = research_specs(
        brief(), None, use_tools=True, bus=EvidenceBus(), searcher=FakeSearch()
    )[0]
    from app.agents import synth_specs
    from app.demo_data import demo_evidence

    synth = synth_specs(brief(), demo_evidence("Harbor City"), None)[1]
    assert (await runner.run(research)).ok
    assert (await runner.run(synth)).ok
    assert seen == {"research": 1, "synth": 1}


@pytest.mark.asyncio
async def test_split_runner_falls_back_to_anthropic_when_nebius_errors():
    seen = {}

    class Research:
        async def run(self, spec):
            return AgentResult(
                ok=False,
                error="provider_error",
                usage=Usage(input_tokens=3, output_tokens=1, cost_usd=0.01),
                llm_call=True,
            )

    class Options:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    async def query(*, prompt, options):
        seen["model"] = options.kwargs["model"]
        yield type(
            "M",
            (),
            {
                "structured_output": {
                    "findings": [{"claim": "office towers", "evidence_ids": ["source1"]}]
                },
                "subtype": "success",
                "model_usage": {"input_tokens": 4, "output_tokens": 2},
                "total_cost_usd": 0.02,
            },
        )()

    spec = research_specs(
        brief(),
        None,
        use_tools=True,
        bus=EvidenceBus(),
        searcher=FakeSearch(),
        model="Qwen/Qwen3-30B-A3B-Instruct-2507",
    )[0]
    runner = SplitRunner(SdkAgentRunner(query_fn=query, options_cls=Options), Research(), "haiku")
    result = await runner.run(spec)
    assert result.ok
    assert seen["model"] == "haiku"
    assert result.usage.input_tokens == 7
    assert result.usage.output_tokens == 3
    assert result.usage.cost_usd == pytest.approx(0.03)
    assert result.llm_call is True


@pytest.mark.asyncio
async def test_nebius_runner_supports_tavily_map_tool():
    from app.nebius import TOOLS

    tool_names = [row["function"]["name"] for row in TOOLS]
    assert "tavily_map" in tool_names

    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content.decode()))
        if len(bodies) == 1:
            return httpx.Response(
                200,
                json=_completion(
                    {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "tavily_search",
                                    "arguments": json.dumps({"query": "office lunch"}),
                                },
                            }
                        ],
                    }
                ),
            )
        if len(bodies) == 2:
            return httpx.Response(
                200,
                json=_completion(
                    {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_2",
                                "type": "function",
                                "function": {
                                    "name": "tavily_map",
                                    "arguments": json.dumps(
                                        {
                                            "url": "https://demo.marketmind.test/a",
                                            "instructions": "pricing",
                                        }
                                    ),
                                },
                            }
                        ],
                    }
                ),
            )
        return httpx.Response(
            200,
            json=_completion(
                {
                    "role": "assistant",
                    "content": json.dumps(
                        {"findings": [{"claim": "office towers", "evidence_ids": ["source1"]}]}
                    ),
                }
            ),
        )

    searcher = FakeSearch()
    client = NebiusClient(
        "nebius-test",
        "https://api.tokenfactory.nebius.com/v1/",
        transport=httpx.MockTransport(handler),
    )
    spec = research_specs(brief(), None, use_tools=True, bus=EvidenceBus(), searcher=searcher)[0]
    result = await NebiusResearchRunner(client).run(spec)
    assert result.ok
    assert searcher.mapped == ["https://demo.marketmind.test/a"]
    assert "https://demo.marketmind.test/pricing" in bodies[2]["messages"][-1]["content"]


@pytest.mark.asyncio
async def test_verify_vendor_names_drops_article_title_fragments():
    def handler(request):
        body = json.loads(request.content.decode())
        asked = body["messages"][1]["content"]
        assert "Complete List" in asked
        assert "Crusoe" in asked
        return httpx.Response(
            200,
            json=_completion(
                {"role": "assistant", "content": json.dumps({"vendors": ["Crusoe", "CoreWeave"]})}
            ),
        )

    client = NebiusClient(
        "nebius-test",
        "https://api.tokenfactory.nebius.com/v1/",
        transport=httpx.MockTransport(handler),
    )
    confirmed, usage = await verify_vendor_names(
        client,
        "Qwen/Qwen3-30B-A3B-Instruct-2507",
        [("Nebius Competitors: Complete List & Market Landscape", "### Crusoe ### CoreWeave")],
        ["Complete List", "Market Landscape", "Crusoe", "CoreWeave"],
    )
    assert confirmed == ["Crusoe", "CoreWeave"]
    assert usage.input_tokens == 10
