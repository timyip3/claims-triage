from pathlib import Path

from claims_triage.services.search.hybrid_search import HybridSearchIndex


class FakeEmbeddingProvider:
    def __init__(self) -> None:
        self.calls = 0

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        vectors: list[list[float]] = []
        for text in texts:
            lower = text.lower()
            if "hail" in lower or "storm" in lower:
                vectors.append([1.0, 0.0, 0.0])
            elif "windshield" in lower or "glass" in lower:
                vectors.append([0.0, 1.0, 0.0])
            else:
                vectors.append([0.0, 0.0, 1.0])
        return vectors


def test_hybrid_search_caches_embeddings_by_hash(tmp_path: Path) -> None:
    chunks = [
        {"id": "home_4_2", "doc_id": "home", "content": "Home | Deductibles 4.2: Hail deductible."},
        {"id": "glass_2_1", "doc_id": "glass", "content": "Glass | Coverage 2.1: Windshield chip."},
    ]
    provider = FakeEmbeddingProvider()
    cache_path = tmp_path / "embeddings.npz"

    idx1 = HybridSearchIndex(
        chunks=chunks,
        embedding_provider=provider,
        cache_path=cache_path,
    )
    assert idx1.has_dense_index is True
    assert provider.calls == 1

    # Second load with identical chunks should hit disk cache, not embed_texts
    idx2 = HybridSearchIndex(
        chunks=chunks,
        embedding_provider=provider,
        cache_path=cache_path,
    )
    assert idx2.has_dense_index is True
    assert provider.calls == 1

    hits = idx2.search("storm damage deductible", top=2)
    assert hits[0]["id"] == "home_4_2"
