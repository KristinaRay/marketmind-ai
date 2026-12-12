# MarketMind

Market-intelligence desk with a fixed five-agent pipeline. One briefing starts the run without further prompts; the orchestrator does not replan or spawn agents. On live runs the three research specialists call Tavily (search, map, extract) and write evidence to SQLite; they use **Token Factory** (`NEBIUS_RESEARCH_MODEL`) when Nebius research is on, otherwise the **Claude Agent SDK** (`ANTHROPIC_RESEARCH_MODEL`). Synthesis always uses the SDK (`ANTHROPIC_SYNTH_MODEL`). Demo runs use labeled fixtures and call no model.

## Agent architecture

`POST /api/runs` stores a brief and starts the orchestrator. `GET /api/runs` lists recent runs (newest first) for the desk history panel. A brief has a market, an industry, a mode (`idea` or `discover`), and an execution (`live` or `demo`). Idea mode requires an idea. Discover mode looks for opportunities with no idea.

Research runs first, in parallel on a live run. Synthesis runs only after that phase has stored evidence. The opportunity analyst and the strategy director both read that evidence. Neither sees the other's output. Grounding then keeps a claim only when it cites that evidence.

```mermaid
flowchart TD
  brief["Brief: market, industry, idea or discover, live or demo"] --> orch[Orchestrator]
  orch --> research

  subgraph research ["Research · parallel on live · specialist_model()"]
    mr["market-research"]
    ci["competitor-intel"]
    cu["customer-intel"]
  end

  research --> bus[Evidence bus]
  bus --> pages["Tavily search, map, and extract, or demo fixtures"]
  bus --> store[(SQLite evidence)]

  store --> synth
  subgraph synth ["Synthesis · ANTHROPIC_SYNTH_MODEL, sequential"]
    oa["opportunity-analyst · claude-sonnet-5-5"]
    sd["strategy-director · claude-sonnet-5-5"]
  end

  synth --> ground[Grounding]
  ground --> report[Report and SSE events]
```

| Agent | Live model | Job | Tools |
| --- | --- | --- | --- |
| market-research | `specialist_model()` — see below | Demand and trends | `Skill` (`market-intelligence`), `tavily_search` twice, `tavily_map` once, `tavily_extract` once |
| competitor-intel | same | Names, positioning, pricing, weaknesses | same |
| customer-intel | same | Complaints and unmet needs | same |
| opportunity-analyst | `ANTHROPIC_SYNTH_MODEL` (`claude-sonnet-5-5`) | One-sentence gaps that cite the stored evidence | `Skill` (`market-intelligence`) via Claude Agent SDK |
| strategy-director | same as analyst | One product, the customer, up to three MVP steps, plus challenges | same |

`specialist_model()` (in `app/config.py`): when `MARKETMIND_USE_NEBIUS_RESEARCH=true` and `NEBIUS_API_KEY` is set, the three research agents use `NEBIUS_RESEARCH_MODEL` (default `deepseek-ai/DeepSeek-V4.1-Flash-1017-fast`) on Token Factory chat-completions. Otherwise they use `ANTHROPIC_RESEARCH_MODEL` (default `claude-haiku-5-5`) through the Claude Agent SDK. A Nebius failure retries that specialist on the Anthropic research model.

Live research agents share one evidence bus (default 24 items, `source1`–`source24`; override with `MARKETMIND_MAX_EVIDENCE`, max 48). For SDK agents, `.claude/skills/market-intelligence/SKILL.md` is staged into each run workspace. Nebius research uses `RESEARCH_SYSTEM` and role prompts in `app/agents.py` (same Tavily caps; it does not load the skill file into the Nebius request).

Tavily defaults to remote HTTP MCP (`TAVILY_MCP_URL`, `https://mcp.tavily.com/mcp/`). Evidence is recorded into SQLite from SDK hooks (Anthropic path) or from the Nebius tool loop. If remote MCP fails, the specialist retries once on the local in-process Tavily REST server. Set `MARKETMIND_TAVILY_MCP_MODE=local` to use the local server directly.

Synthesis (opportunity analyst and strategy director) always stays on `ANTHROPIC_SYNTH_MODEL` via the Claude Agent SDK, independent of the Nebius toggle.

Demo research writes fixture pages into the same store and calls no model. Each live agent counts toward a five-call budget. A research agent that returns nothing usable is recorded. When no evidence lands, both synthesizers are skipped.

Grounding drops dollar amounts and percentages that are absent from the cited snippets. An opportunity needs a grounded one-sentence summary of demand, customer pain, and competitive gap. Opportunities are ranked by evidence breadth: pillars, then distinct domains, then source count. The run is marked `complete`, `partial`, or `failed`.

### Competitor map

Competitor intel is supposed to return one `competitors[]` row per **vendor** (`name`, `positioning`, optional `pricing` / `weakness`, `evidence_ids`). The `name` is the company or product, not the article title. A comparison or alternatives page should become one row per vendor that page names.

When structured competitor JSON is empty but competitor-kind sources exist, grounding builds the map from those pages: vendor lists after colons, bullet/heading lines, and similar patterns—not headline fragments such as “Complete List” / “Market Landscape” from a single title.

If that fallback runs on a **live** Nebius research path (`MARKETMIND_USE_NEBIUS_RESEARCH=true`), the orchestrator asks the research model once more which candidate names the sources actually present as vendors and drops the rest. The report caveat notes when that check ran.

Pricing and weakness lines are omitted when there is no cited text (empty fields are not shown as placeholders).

## Model versions

Defaults match `app/config.py` and `.env.example`. Override any model with the env var; empty values fall back to the default.

| Role | Agents | Env var | Default |
| --- | --- | --- | --- |
| Research (Anthropic) | market-research, competitor-intel, customer-intel | `ANTHROPIC_RESEARCH_MODEL` | `claude-haiku-5-5` |
| Research (Nebius) | same three when Nebius is on | `NEBIUS_RESEARCH_MODEL` | `deepseek-ai/DeepSeek-V4.1-Flash-1017-fast` |
| Turn on Nebius research | same three specialists | `MARKETMIND_USE_NEBIUS_RESEARCH` | `false` (`true` + `NEBIUS_API_KEY` enables Token Factory) |
| Desk tool stream | Tavily MCP / local tools → `tool_use` events | (always on live research) | — |
| Fallback vendor check | After heuristic competitor map, Nebius only | (needs Nebius research + fallback caveat) | `NEBIUS_RESEARCH_MODEL` |
| Synthesis | opportunity-analyst, strategy-director | `ANTHROPIC_SYNTH_MODEL` | `claude-sonnet-5-5` |

With Nebius research enabled, the three specialists call `NEBIUS_RESEARCH_MODEL` on Token Factory (`NEBIUS_BASE_URL`, default `https://api.tokenfactory.nebius.com/v1/`). A common alternative id is `Qwen/Qwen3.8-27B`.

Live synthesis and Anthropic-only research use the [Claude Agent SDK](https://pypi.org/project/claude-agent-sdk/) (`claude-agent-sdk>=0.1.19` in `pyproject.toml`). Anthropic-only research uses the same SDK. Nebius research uses Token Factory chat-completions directly (`app/nebius.py`).

## Run (local)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[ui,dev]"
```

**API and static desk** (briefing form, roster, activity feed, report panels):

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. Defaults: idea mode, **Live web**, UAE, cloud AI infrastructure, “Nebius competitors in the UAE.”

**Streamlit desk** (same layout; polls the API for events):

```bash
# terminal 1
uvicorn app.main:app --host 127.0.0.1 --port 8000

# terminal 2
streamlit run ui/streamlit_app.py
```

Open http://127.0.0.1:8501. Set `MARKETMIND_API_URL` if the API is not on `http://127.0.0.1:8000`.

During a live run, the activity feed shows agent **Finished** lines, Tavily **tool_use** events (`tavily_search`, `tavily_map`, `tavily_extract`), and **Filed …** lines when evidence lands. Roster chips show token usage (`12.3k in · 4.1k out`); the three research agents use a two-line chip (tokens, then duration). Wall-clock duration is not repeated on feed lines.

Prometheus metrics: http://127.0.0.1:8000/metrics.

## Docker Compose

```bash
cp .env.example .env   # add keys for live runs
docker compose up --build
```

- API + static desk: http://127.0.0.1:8000
- Streamlit desk: http://127.0.0.1:8501 (depends on `api`)

**SQLite (default):** data lives in the `market_data` volume at `/app/data/marketmind.sqlite`. The API creates the file and tables on startup.

**PostgreSQL (production):** set `MARKETMIND_DATABASE_URL` and start Compose with the `postgres` profile:

```bash
# in .env
MARKETMIND_DATABASE_URL=postgresql://marketmind:marketmind@db:5432/marketmind

docker compose --profile postgres up --build
```

Install the driver locally with `pip install -e ".[postgres]"`. When `MARKETMIND_DATABASE_URL` is set, `MARKETMIND_DB` is ignored.

## Live web

Copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY` and `TAVILY_API_KEY`. Live execution returns 409 when either key is missing. Demo is a separate choice and uses fixture evidence.

**Optional — Nebius for the three research agents** (Anthropic fallback per specialist, synthesis unchanged):

```bash
MARKETMIND_USE_NEBIUS_RESEARCH=true
NEBIUS_API_KEY=...
NEBIUS_RESEARCH_MODEL=deepseek-ai/DeepSeek-V4.1-Flash-1017-fast   # optional override
```

Restart `uvicorn` (and Streamlit if you use it) after changing `.env` so `Settings.from_env()` picks up the toggle.

Model defaults are in [Model versions](#model-versions); full env keys are in `.env.example`. Optional LangSmith tracing uses `LANGSMITH_API_KEY` and `LANGSMITH_TRACING=true`.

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
