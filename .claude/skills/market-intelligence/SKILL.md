---
name: market-intelligence
description: Use when conducting grounded market research, competitor or customer analysis, opportunity scoring, or strategy synthesis with Tavily search, map, and extract tools and evidence citations.
---

# Market intelligence

## Tools (per research specialist)

1. `tavily_search` — start with the brief query; broaden only if needed (**max 2**).
2. `tavily_map` — optional on a vendor URL when pricing/product/docs paths are missing (**max 1**).
3. `tavily_extract` — on the single best URL from search or map (**max 1**).

Return **structured JSON for your role** (see below). The host supplies the schema; do not invent extra keys.

## Evidence rules

- Cite only tool-assigned ids (`source1`, `source2`, …) in JSON `evidence_ids`. **Never** write `sourceN` in user-facing text.
- Paraphrase cited snippets; do not add facts, market size, share, or dollar/% figures unless the **same digits** appear in the cited snippet.
- Prefer keeping supported detail; drop **unsupported clauses**, not whole rows, when a field mixes good and bad claims.
- Empty role output (`[]`) only when tools returned **no** usable ids for that specialist.

## Role outputs (what the desk expects)

**Market research** — `findings[]`: `{ "claim", "evidence_ids" }`

**Competitor intel** — `competitors[]`: `{ "name", "positioning", "pricing", "weakness", "evidence_ids" }`
- One row per vendor the snippets name. `name` is that vendor, never the article title. A comparison or alternatives page becomes one row per vendor it names.
- **`pricing`:** qualitative themes when supported; end with *No specific figures appear in the sources.* when pricing is discussed but unnumbered; `""` if silent.
- **`weakness`:** documented limitations only; `""` if silent. No "N/A" or "not cited".

**Customer intel** — `pain_points[]`: `{ "summary", "evidence_ids" }`
- Explicit complaints and unmet needs; do not generalize one anecdote into a market-wide claim.

**Opportunity analyst** — `opportunities[]`: `{ "title", "segment", "summary", "evidence_ids" }`
- One grounded **summary** sentence: demand (market), pain (customer), and/or gap (competitor) — only dimensions backed by cited ids. Empty list if nothing is supportable.

**Strategy director** — `{ "product", "customers", "mvp" (≤3 steps), "challenges", "evidence_ids" }`
- One concrete product and target customers tied to evidence; challenges must flag thin or single-source assumptions.

## Quality bar

- Distinguish vendor marketing from independent sources when snippets allow.
- Do not treat missing copy as proof a capability does not exist.
- If competitor output is empty but competitor-kind evidence exists, re-read snippets and populate `competitors[]` before finishing.
