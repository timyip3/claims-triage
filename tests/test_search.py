import json
from pathlib import Path

import pytest

from claims_triage.services.search.bm25_search import BM25SearchIndex, resolve_policy_folder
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


def test_bm25_validates_score_thresholds(index: BM25SearchIndex) -> None:
    with pytest.raises(ValueError, match="min_score must be non-negative"):
        index.search("pipe", min_score=-0.1)
    with pytest.raises(ValueError, match="min_score_ratio must be between 0.0 and 1.0"):
        index.search("pipe", min_score_ratio=1.5)


def test_bm25_filters_by_min_score_ratio() -> None:
    index = BM25SearchIndex(
        [
            {"id": "a", "doc_id": "home", "content": "burst pipe water damage pipe repair"},
            {"id": "b", "doc_id": "auto", "content": "car damage estimate collision"},
            {"id": "c", "doc_id": "glass", "content": "windshield chip glass crack"},
            {"id": "d", "doc_id": "home", "content": "earthquake flood hail exclusion"},
        ]
    )

    assert [r["id"] for r in index.search("burst pipe damage", min_score_ratio=0.5)] == ["a"]


def test_policy_search_uses_local_policy_documents() -> None:
    results = search("Is a windshield chip repair covered?", doc_id="glass", top=5)

    assert results
    assert results[0]["id"] == "glass_2_1"


def test_policy_search_filters_out_low_score_noise() -> None:
    assert search("Is tsunami damage covered?", top=5) == []
    assert search("Is volcanic eruption covered?", top=5) == []
    slow_leak_ids = [r["id"] for r in search("Is a slow leak under the sink covered?", top=5)]
    assert slow_leak_ids == ["home_3_1"]


def test_policy_search_passes_retrieval_evaluation() -> None:
    checks_path = Path(__file__).resolve().parents[1] / "eval/datasets/retrieval_checks.json"
    checks = json.loads(checks_path.read_text(encoding="utf-8"))

    for check in checks:
        results = search(check["question"], top=5)
        assert check["expected_id"] in [result["id"] for result in results]


def test_resolve_policy_folder_prefers_configured_path_and_fails_if_missing(
    tmp_path: Path,
) -> None:
    docs_dir = tmp_path / "custom_docs"
    docs_dir.mkdir()

    assert resolve_policy_folder(docs_dir) == docs_dir.resolve()

    missing_dir = tmp_path / "missing_docs"
    with pytest.raises(RuntimeError, match="POLICY_DOCS_DIR"):
        resolve_policy_folder(missing_dir)
