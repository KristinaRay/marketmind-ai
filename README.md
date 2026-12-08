# MarketMind

Market-intelligence desk with a fixed five-agent pipeline. One briefing starts the run without further prompts; the orchestrator does not replan or spawn agents. Live runs use the Claude Agent SDK over Tavily pages. Demo runs use labeled fixtures and call no model.

## Agent architecture

`POST /api/runs` stores a brief and starts the orchestrator. A brief has a market, an industry, a mode (`idea` or `discover`), and an execution (`live` or `demo`). Idea mode requires an idea. Discover mode looks for opportunities with no idea.

Research runs first, in parallel on a live run. Synthesis runs only after that phase has stored evidence. The opportunity analyst and the strategy director both read that evidence. Neither sees the other's output. Grounding then keeps a claim only when it cites that evidence.

```mermaid
flowchart TD
  brief["Brief: market, industry, idea or discover, live or demo"] --> orch[Orchestrator]
  orch --> research

  subgraph research [Research, parallel on live]
    mr["market-research · Haiku"]
    ci["competitor-intel · Haiku"]
    cu["customer-intel · Haiku"]
  end

  research --> bus[Evidence bus]
  bus --> pages["Tavily search, map, and extract, or demo fixtures"]
  bus --> store[(SQLite evidence)]

  store --> synth
  subgraph synth [Synthesis, sequential]
    oa["opportunity-analyst · Sonnet"]
    sd["strategy-director · Sonnet"]
  end

  synth --> ground[Grounding]
  ground --> report[Report and SSE events]
```

| Agent | Default model | Job | Tools |
| --- | --- | --- | --- |
| market-research | `ANTHROPIC_RESEARCH_MODEL` (`claude-haiku-5-5`) | Demand and trends | `Skill` (`market-intelligence`), `tavily_search` twice, `tavily_map` once, `tavily_extract` once |
| competitor-intel | same | Names, positioning, pricing, weaknesses | same |
| customer-intel | same | Complaints and unmet needs | same |
| opportunity-analyst | `ANTHROPIC_SYNTH_MODEL` (`claude-sonnet-5-5`) | One-sentence gaps that cite the stored evidence | `Skill` (`market-intelligence`) |
| strategy-director | same as analyst | One product, the customer, up to three MVP steps, plus challenges | `Skill` (`market-intelligence`) |

Live research agents share one evidence bus (12 items, `source1`–`source12`). By default all five live agents use the Claude Agent SDK. The project skill in `.claude/skills/market-intelligence/SKILL.md` is copied into each run's temp workspace.

Research uses `ANTHROPIC_RESEARCH_MODEL` against Tavily's remote HTTP MCP (`TAVILY_MCP_URL`, default `https://mcp.tavily.com/mcp/`). SDK hooks record evidence into SQLite. If that remote call fails, the specialist retries once on the local in-process Tavily REST server. Set `MARKETMIND_TAVILY_MCP_MODE=local` to use the local server directly.

Nebius is optional. Set `MARKETMIND_USE_NEBIUS_RESEARCH=true` and `NEBIUS_API_KEY` to send only the three research specialists to Token Factory (`NEBIUS_RESEARCH_MODEL`). A Nebius error retries that specialist on `ANTHROPIC_RESEARCH_MODEL`. Synthesis stays on `ANTHROPIC_SYNTH_MODEL`.

Demo research writes fixture pages into the same store and calls no model. Each live agent counts toward a five-call budget. A research agent that returns nothing usable is recorded. When no evidence lands, both synthesizers are skipped.

Grounding drops dollar amounts and percentages that are absent from the cited snippets. An opportunity needs a grounded one-sentence summary of demand, customer pain, and competitive gap. Opportunities are ranked by evidence breadth: pillars, then distinct domains, then source count. The run is marked `complete`, `partial`, or `failed`.

## Run (local)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[ui,dev]"
```

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. The form defaults to idea mode on **Live web**: UAE, cloud AI infrastructure, “Nebius competitors in the UAE.” **Run sample briefing** uses that same brief.

Prometheus metrics stay on http://127.0.0.1:8000/metrics.

## Docker Compose

```bash
cp .env.example .env   # add keys for live runs
docker compose up --build
```

- Desk: http://127.0.0.1:8000
- Optional Streamlit UI: http://127.0.0.1:8501

SQLite is stored in the `market_data` volume at `/app/data/marketmind.sqlite`. The API creates the file and tables on startup.

## Live web

Copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY` and `TAVILY_API_KEY`. Live execution returns 409 when either key is missing. Demo is a separate choice and uses fixture evidence.

Model names, the Tavily MCP mode, and the optional Nebius research toggle are in `.env.example`. Optional LangSmith tracing uses `LANGSMITH_API_KEY` and `LANGSMITH_TRACING=true`.

A report keeps a claim only when it cites stored evidence. Dollar amounts and percentages that are absent from those pages are dropped. Each opportunity is a one-sentence summary, ranked by how many pillars, domains, and sources it cites.

## Tests

```bash
pytest
```

## Debug CLI

Simulate a **demo** briefing (fixtures and grounding, no API or models):

```bash
python scripts/debug_brief.py "Your idea here"
python scripts/debug_brief.py --mode discover
python scripts/debug_brief.py --run-id <id>   # reload from SQLite
```

## Pre-commit

After `pip install -e ".[ui,dev]"` (requires a git repo in this directory):

```bash
pre-commit install          # registers the git pre-commit hook
pre-commit run --all-files  # optional: check the whole tree once
```

Hooks run Ruff (lint + format), basic file checks, and `pytest` on each commit.
