from __future__ import annotations

from typing import Any

from app.types import Brief


def demo_evidence(market: str) -> list[dict[str, Any]]:
    place = market
    rows = [
        (
            "source1",
            "market",
            f"{place} enterprise AI workload growth",
            "https://trade.demo.marketmind.test/ai-workloads",
            f"A trade-board briefing for {place} says enterprise AI training and inference spend is rising fastest in finance and telecom, and buyers ask for reserved GPU blocks.",
        ),
        (
            "source2",
            "market",
            f"{place} AI data residency notice",
            "https://regulator.demo.marketmind.test/residency",
            f"A regulator bulletin for {place} says customer model weights and fine-tuning datasets must stay in-country for several public-sector workloads.",
        ),
        (
            "source3",
            "competitor",
            "VoltStack regional GPU page",
            "https://voltstack.demo.marketmind.test/gpu",
            f"VoltStack's {place} page lists H100-class clusters for rent and publishes a per-GPU-hour list price.",
        ),
        (
            "source4",
            "competitor",
            "CoreRail sovereign cloud",
            "https://corerail.demo.marketmind.test/sovereign",
            f"CoreRail's {place} site markets a sovereign cloud with local support but shows no self-serve inference API.",
        ),
        (
            "source5",
            "competitor",
            "NebulaGrid operator reviews",
            "https://nebulagrid.demo.marketmind.test/reviews",
            f"NebulaGrid reviews in {place} cite slow support tickets on multi-node training and no published uptime for inference endpoints.",
        ),
        (
            "source6",
            "customer",
            f"{place} residency forum thread",
            "https://forum.demo.marketmind.test/residency",
            f"A forum thread about {place} asks which clouds keep fine-tuning data in-country. Replies say most global regions default to cross-border replication.",
        ),
        (
            "source7",
            "customer",
            "CoreRail operator review",
            "https://reviews.demo.marketmind.test/corerail",
            f"A CoreRail review in {place} says quota approvals take weeks and the console hides GPU telemetry during training jobs.",
        ),
    ]
    return [
        {
            "id": eid,
            "kind": kind,
            "title": title,
            "url": url,
            "snippet": snippet,
            "source": "demo",
        }
        for eid, kind, title, url, snippet in rows
    ]


def demo_buckets(evidence: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    by_id = {item["id"]: item for item in evidence}
    return {
        "market-research": [by_id["source1"], by_id["source2"]],
        "competitor-intel": [by_id["source3"], by_id["source4"], by_id["source5"]],
        "customer-intel": [by_id["source6"], by_id["source7"]],
    }


def demo_payload(name: str, brief: Brief, evidence: list[dict[str, Any]]) -> dict[str, Any]:
    by_id = {item["id"]: item for item in evidence}
    place = brief.market

    def snip(eid: str) -> str:
        item = by_id.get(eid)
        return item["snippet"] if item else ""

    if name == "market-research":
        return {
            "findings": [
                {"claim": snip("source1"), "evidence_ids": ["source1"]},
                {"claim": snip("source2"), "evidence_ids": ["source2"]},
            ]
        }
    if name == "competitor-intel":
        return {
            "competitors": [
                {
                    "name": "VoltStack",
                    "positioning": f"Rents H100-class GPU clusters in {place}.",
                    "pricing": "Publishes a per-GPU-hour list price.",
                    "weakness": "Marketing emphasizes raw compute, not residency guarantees.",
                    "evidence_ids": ["source3"],
                },
                {
                    "name": "CoreRail",
                    "positioning": f"Sovereign cloud with local support in {place}.",
                    "pricing": "",
                    "weakness": "The public site shows no self-serve inference API.",
                    "evidence_ids": ["source4"],
                },
                {
                    "name": "NebulaGrid",
                    "positioning": f"Multi-tenant GPU cloud reviewed in {place}.",
                    "pricing": "",
                    "weakness": "Reviews cite slow support on multi-node training.",
                    "evidence_ids": ["source5"],
                },
            ]
        }
    if name == "customer-intel":
        return {
            "pain_points": [
                {"summary": snip("source5"), "evidence_ids": ["source5"]},
                {"summary": snip("source6"), "evidence_ids": ["source6"]},
                {"summary": snip("source7"), "evidence_ids": ["source7"]},
            ]
        }
    if name == "opportunity-analyst":
        return {
            "opportunities": [
                {
                    "title": f"In-country AI fine-tuning for public sector in {place}",
                    "segment": "Teams blocked by cross-border replication defaults",
                    "summary": "Public-sector residency rules require in-country model weights and fine-tuning data, while buyers report global regions default to cross-border replication.",
                    "evidence_ids": ["source2", "source6"],
                },
                {
                    "title": f"Reserved GPU blocks for finance and telecom in {place}",
                    "segment": "Enterprises buying reserved accelerator capacity",
                    "summary": "Rising enterprise AI spend in finance and telecom meets weeks-long quota approvals and hidden GPU telemetry, leaving an opening where sovereign incumbents lack a self-serve inference API.",
                    "evidence_ids": ["source1", "source4", "source7"],
                },
            ]
        }
    if brief.mode == "idea" and brief.idea:
        product = (
            f"Aim {brief.idea} at reserved sovereign GPU inference for regulated buyers in {place}."
        )
    else:
        product = f"Reserved sovereign GPU inference for regulated buyers in {place}."
    return {
        "product": product,
        "customers": "Regulated enterprises in finance and telecom that need in-country training and predictable GPU capacity.",
        "mvp": [
            "List GPU regions and residency attestations operators publish for the market.",
            "Show which competitors lack self-serve inference or published inference uptime.",
            "Expose quota and telemetry gaps buyers describe in reviews.",
        ],
        "challenges": [
            "No cited page gives a market size or revenue figure.",
            "Public-sector residency is a second gap, with fewer sources than enterprise GPU demand.",
        ],
        "evidence_ids": ["source1", "source4", "source5"],
    }
