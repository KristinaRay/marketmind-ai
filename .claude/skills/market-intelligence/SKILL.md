---
name: market-intelligence
description: Use when conducting grounded market research, competitor or customer analysis, opportunity scoring, or strategy synthesis with Tavily search/map/extract tools and evidence citations.
---

# Market Intelligence

## Research Workflow

1. Start with `tavily_search` using the brief's target query before broadening (max 2 searches per specialist).
2. If search returns a high-value vendor or official site whose `/pricing`, `/product`, or `/docs` URL was not in the snippet, run `tavily_map` (max 1) on that discovered URL.
3. Run `tavily_extract` (max 1) on the single highest-signal URL returned by `tavily_search` or `tavily_map`.

## Grounding & Citation Rules

- Every finding, competitor attribute, pain point, opportunity, and strategy item MUST cite one or more `source1..source12` evidence IDs returned in tool output or prompt evidence.
- Never invent statistics, market sizes, shares, pricing, or company facts.
- Never include a `$` amount or `%` figure unless that exact number appears in the cited evidence snippets.
- If evidence is thin, omit unsupported claims or return an empty list rather than guessing.

## Synthesis Discipline

- **Opportunity Analyst:** For each opportunity, cite every distinct supporting evidence ID across pillars and write one concise, grounded `summary` sentence covering:
  - buyer demand, spend, or regulatory pull in cited `[market]` evidence,
  - explicit customer complaints or unmet needs in cited `[customer]` evidence, and
  - incumbent weaknesses, pricing friction, or missing features in cited `[competitor]` evidence.
  - Omit any dimension not backed by cited evidence rather than guessing.
- **Strategy Director:** Recommend one concrete product, clearly defined target customers, and up to three MVP steps tied to cited evidence. Add concrete challenges that call out thin, single-source, or risky assumptions.
