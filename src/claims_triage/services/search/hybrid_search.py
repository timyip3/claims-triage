import hashlib
import json
from pathlib import Path
from typing import Protocol

import numpy as np
from google import genai

from claims_triage.config import Settings, get_settings
from claims_triage.services.observability import get_logger
from claims_triage.services.search.bm25_search import (
    DEFAULT_MIN_SCORE,
    DEFAULT_MIN_SCORE_RATIO,
    BM25SearchIndex,
    resolve_policy_folder,
)
from claims_triage.tools.index_search.chunker import chunk_folder

logger = get_logger(__name__)

RRF_K = 60
MIN_DENSE_COSINE_SCORE = 0.25


class EmbeddingProvider(Protocol):
    """Protocol for text embedding providers."""

    def embed_texts(self, texts: list[str]) -> list[list[float]]: ...


class GeminiEmbeddingProvider:
    """Gemini text embedding provider."""

    def __init__(self, api_key: str, model: str) -> None:
        self.client = genai.Client(api_key=api_key)
        self.model = model

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        response = self.client.models.embed_content(
            model=self.model,
            contents=texts,
        )
        embeddings = getattr(response, "embeddings", None) or []
        vectors: list[list[float]] = []
        for item in embeddings:
            values = getattr(item, "values", None)
            if values is None:
                raise RuntimeError("Gemini embedding response missing values.")
            vectors.append([float(v) for v in values])
        if len(vectors) != len(texts):
            raise RuntimeError(
                f"Expected {len(texts)} embeddings, received {len(vectors)}."
            )
        return vectors


def _compute_corpus_hash(chunks: list[dict[str, str]], model: str) -> str:
    payload = json.dumps(
        {
            "model": model,
            "chunks": [[c["id"], c["content"]] for c in chunks],
        },
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _normalize_matrix(vectors: list[list[float]]) -> np.ndarray:
    matrix = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms = np.where(norms == 0.0, 1.0, norms)
    return matrix / norms


class HybridSearchIndex:
    """Zero-infra hybrid search combining BM25 + dense embeddings via RRF."""

    def __init__(
        self,
        chunks: list[dict[str, str]],
        embedding_provider: EmbeddingProvider | None = None,
        cache_path: Path | None = None,
        embedding_model: str = "gemini-embedding-001",
    ) -> None:
        self.chunks = chunks
        self.bm25 = BM25SearchIndex(chunks)
        self.embedding_provider = embedding_provider
        self.cache_path = cache_path
        self.embedding_model = embedding_model
        self._chunk_index_by_id = {c["id"]: idx for idx, c in enumerate(chunks)}
        self._embeddings: np.ndarray | None = None
        self._init_embeddings()

    @property
    def has_dense_index(self) -> bool:
        return self._embeddings is not None

    def _meta_path(self) -> Path | None:
        if self.cache_path is None:
            return None
        return self.cache_path.with_suffix(".meta.json")

    def _init_embeddings(self) -> None:
        corpus_hash = _compute_corpus_hash(self.chunks, self.embedding_model)
        meta_path = self._meta_path()

        if (
            self.cache_path is not None
            and meta_path is not None
            and self.cache_path.is_file()
            and meta_path.is_file()
        ):
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if meta.get("corpus_hash") == corpus_hash:
                    loaded = np.load(self.cache_path)["embeddings"]
                    if loaded.shape[0] == len(self.chunks):
                        self._embeddings = loaded
                        logger.info(
                            "hybrid_embeddings_loaded_from_cache",
                            chunks=len(self.chunks),
                            cache_path=str(self.cache_path),
                        )
                        return
            except Exception as exc:
                logger.warning("hybrid_embedding_cache_read_failed", error=str(exc))

        if self.embedding_provider is None:
            return

        try:
            texts = [c["content"] for c in self.chunks]
            vectors = self.embedding_provider.embed_texts(texts)
            self._embeddings = _normalize_matrix(vectors)
            if self.cache_path is not None and meta_path is not None:
                self.cache_path.parent.mkdir(parents=True, exist_ok=True)
                np.savez_compressed(self.cache_path, embeddings=self._embeddings)
                meta_path.write_text(
                    json.dumps(
                        {
                            "corpus_hash": corpus_hash,
                            "embedding_model": self.embedding_model,
                            "chunk_count": len(self.chunks),
                        }
                    ),
                    encoding="utf-8",
                )
            logger.info(
                "hybrid_embeddings_built",
                chunks=len(self.chunks),
                model=self.embedding_model,
            )
        except Exception as exc:
            logger.warning("hybrid_embedding_build_failed_using_bm25", error=str(exc))
            self._embeddings = None

    def doc_ids(self) -> tuple[str, ...]:
        return self.bm25.doc_ids()

    def search(
        self,
        query: str,
        doc_id: str | None = None,
        top: int = 5,
    ) -> list[dict[str, str | float]]:
        if top < 1:
            raise ValueError("top must be positive.")

        if self._embeddings is None or self.embedding_provider is None:
            return self.bm25.search(
                query,
                doc_id=doc_id,
                top=top,
                min_score=DEFAULT_MIN_SCORE,
                min_score_ratio=DEFAULT_MIN_SCORE_RATIO,
            )

        candidate_k = max(top * 3, 15)
        bm25_hits = self.bm25.search(
            query,
            doc_id=doc_id,
            top=candidate_k,
            min_score=DEFAULT_MIN_SCORE,
            min_score_ratio=DEFAULT_MIN_SCORE_RATIO,
        )

        dense_hits: list[tuple[str, float]] = []
        try:
            q_vec = _normalize_matrix(self.embedding_provider.embed_texts([query]))[0]
            sims = self._embeddings @ q_vec
            scored: list[tuple[str, float]] = []
            for idx, sim in enumerate(sims):
                chunk = self.chunks[idx]
                if doc_id is not None and chunk["doc_id"] != doc_id:
                    continue
                if float(sim) >= MIN_DENSE_COSINE_SCORE:
                    scored.append((chunk["id"], float(sim)))
            scored.sort(key=lambda item: (-item[1], item[0]))
            dense_hits = scored[:candidate_k]
        except Exception as exc:
            logger.warning("hybrid_dense_query_failed_using_bm25", error=str(exc))
            return bm25_hits[:top]

        if not bm25_hits and not dense_hits:
            return []

        rrf_scores: dict[str, float] = {}
        for rank, hit in enumerate(bm25_hits, start=1):
            cid = str(hit["id"])
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + (1.0 / (RRF_K + rank))
        for rank, (cid, _sim) in enumerate(dense_hits, start=1):
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + (1.0 / (RRF_K + rank))

        ordered = sorted(rrf_scores.items(), key=lambda item: (-item[1], item[0]))[:top]
        return [
            {
                "id": cid,
                "score": round(score, 6),
                "content": self.chunks[self._chunk_index_by_id[cid]]["content"],
            }
            for cid, score in ordered
        ]


_cached_hybrid_index: tuple[str, HybridSearchIndex] | None = None


def _build_hybrid_index(settings: Settings) -> HybridSearchIndex:
    folder = str(resolve_policy_folder(settings.policy_docs_dir))
    chunks = chunk_folder(folder)
    provider: EmbeddingProvider | None = None
    if (
        settings.enable_hybrid_search
        and settings.llm_mode == "gemini"
        and settings.gemini_api_key is not None
        and settings.gemini_api_key.get_secret_value().strip()
    ):
        provider = GeminiEmbeddingProvider(
            api_key=settings.gemini_api_key.get_secret_value(),
            model=settings.gemini_embedding_model,
        )
    return HybridSearchIndex(
        chunks=chunks,
        embedding_provider=provider,
        cache_path=settings.embedding_cache_path,
        embedding_model=settings.gemini_embedding_model,
    )


def get_hybrid_policy_index(settings: Settings | None = None) -> HybridSearchIndex:
    global _cached_hybrid_index
    resolved_settings = settings or get_settings()
    folder = str(resolve_policy_folder(resolved_settings.policy_docs_dir))
    cache_key = f"{folder}:{resolved_settings.llm_mode}:{resolved_settings.enable_hybrid_search}"
    if _cached_hybrid_index is None or _cached_hybrid_index[0] != cache_key:
        _cached_hybrid_index = (cache_key, _build_hybrid_index(resolved_settings))
    return _cached_hybrid_index[1]


def warm_hybrid_policy_index(settings: Settings | None = None) -> None:
    get_hybrid_policy_index(settings)


def search_policy_hybrid(
    query: str,
    doc_id: str | None = None,
    top: int = 5,
    settings: Settings | None = None,
) -> list[dict[str, str | float]]:
    return get_hybrid_policy_index(settings).search(query, doc_id=doc_id, top=top)
