import json
from pathlib import Path

import pytest

from claims_triage.services.search.bm25_search import BM25SearchIndex
from claims_triage.tools.index_search.policy_search_tool import search


@pytest.fixture
def index() -> BM25SearchIndex:
    return BM25SearchIndex(
        [
            {
                "id": "home_1",
                "doc_id": "home",
                "content": "Home water damage from a leaking pipe.",
            },
            {
                "id": "auto_1",
                "doc_id": "auto",
                "content": "Auto collision coverage and repair estimates.",
            },
            {
                "id": "glass_1",
                "doc_id": "glass",
                "content": "Windshield chip repair and glass replacement.",
            },
        ]
    )


def test_bm25_ranks_matching_clause_and_filters_by_document(index: BM25SearchIndex) -> None:
    results = index.search("windshield chip repair", doc_id="glass", top=2)

    assert [result["id"] for result in results] == ["glass_1"]
    assert results[0]["score"] > 0


def test_bm25_returns_no_results_without_matching_terms(index: BM25SearchIndex) -> None:
    assert index.search("earthquake", top=5) == []


def test_bm25_requires_positive_top(index: BM25SearchIndex) -> None:
    with pytest.raises(ValueError, match="top must be positive"):
        index.search("pipe", top=0)


def test_policy_search_uses_local_policy_documents() -> None:
    results = search("Is a windshield chip repair covered?", doc_id="glass", top=5)

    assert results
    assert results[0]["id"] == "glass_2_1"


def test_policy_search_passes_retrieval_evaluation() -> None:
    checks_path = Path(__file__).resolve().parents[1] / "eval/datasets/retrieval_checks.json"
    checks = json.loads(checks_path.read_text(encoding="utf-8"))

    for check in checks:
        results = search(check["question"], top=5)
        assert check["expected_id"] in [result["id"] for result in results]
