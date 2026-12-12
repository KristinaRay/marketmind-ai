from app.citations import build_citation_index, citation_title
from app.desk_render import evidence_html, meta


def test_build_citation_index_follows_evidence_order():
    evidence = [{"id": "source3"}, {"id": "source1"}, {"id": "source9"}]
    assert build_citation_index(evidence) == {"source3": 1, "source1": 2, "source9": 3}


def test_meta_without_citation_index_uses_by_id_insertion_order():
    by_id = {
        "source3": {"id": "source3", "title": "Third", "url": "https://a.test/3", "kind": "market"},
        "source1": {"id": "source1", "title": "First", "url": "https://a.test/1", "kind": "market"},
    }
    rendered = meta(["source1", "source3"], by_id)
    assert 'href="#reference-2"' in rendered
    assert 'href="#reference-1"' in rendered


def test_meta_links_to_reference_anchors_without_source_ids():
    by_id = {
        "source6": {
            "id": "source6",
            "title": "Cloud AI Consulting: AWS, Azure and Google Cloud",
            "url": "https://cloud.example.test/report",
            "kind": "competitor",
        },
        "source7": {
            "id": "source7",
            "title": "UAE AI Adoption Hits 72%",
            "url": "https://news.example.test/uae-ai",
            "kind": "market",
        },
    }
    index = build_citation_index([by_id["source6"], by_id["source7"]])
    rendered = meta(["source6", "source7"], by_id, index)
    assert "source6:" not in rendered
    assert 'href="#reference-1"' in rendered
    assert 'href="#reference-2"' in rendered
    assert "cloud.example.test · Competitor" in rendered
    assert "news.example.test · Market" in rendered
    assert 'class="reference-open"' in rendered
    assert '<div class="references-list">' in rendered
    assert '<span class="field-label">References:</span>' in rendered


def test_meta_collapses_when_more_than_three_refs():
    by_id = {
        f"source{i}": {"id": f"source{i}", "title": f"Title {i}", "kind": "market"}
        for i in range(1, 6)
    }
    evidence = [by_id[f"source{i}"] for i in range(1, 6)]
    index = build_citation_index(evidence)
    rendered = meta([f"source{i}" for i in range(1, 6)], by_id, index)
    assert '<details class="references-collapse">' in rendered
    assert "References (5)" in rendered


def test_evidence_html_assigns_reference_anchors():
    rows = [
        {
            "id": "source2",
            "source": "tavily",
            "title": "UAE AI data residency notice",
            "url": "https://example.test/residency",
            "snippet": "Residency rules apply.",
            "kind": "customer",
        }
    ]
    rendered = evidence_html(rows, build_citation_index(rows))
    assert 'id="reference-1"' in rendered
    assert "example.test · Customer" in rendered
    assert citation_title(rows[0]) in rendered
