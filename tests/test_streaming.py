import asyncio

import pytest
from app.streaming import AgentStreamEmitter


@pytest.mark.asyncio
async def test_emitter_throttles_thinking_snapshots():
    published: list[dict] = []

    async def publish(payload: dict) -> None:
        published.append(payload)

    emitter = AgentStreamEmitter(publish, interval_s=0.05)
    await emitter.thinking_delta("a")
    await emitter.thinking_delta("b")
    await asyncio.sleep(0.07)
    await emitter.thinking_delta("c")
    await emitter.flush(done=True)
    assert published
    assert published[-1]["channel"] == "thinking"
    assert published[-1]["done"] is True
    assert "abc" in published[-1]["text"]
