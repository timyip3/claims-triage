import re
from functools import lru_cache
from pathlib import Path

import snowballstemmer
from rank_bm25 import BM25Okapi

from claims_triage.config import get_settings
from claims_triage.tools.index_search.chunker import chunk_folder

DEFAULT_POLICY_FOLDER = Path(__file__).resolve().parents[4] / "docs"
POLICY_FOLDER = DEFAULT_POLICY_FOLDER
DEFAULT_MIN_SCORE = 1.0
DEFAULT_MIN_SCORE_RATIO = 0.3
TOKEN_PATTERN = re.compile(r"[^\W_]+(?:['’][^\W_]+)?", re.UNICODE)
STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "did",
        "do",
        "does",
        "for",
        "from",
        "have",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "my",
        "of",
        "on",
        "or",
        "our",
        "the",
        "to",
        "under",
        "was",
        "what",
        "when",
        "which",
        "while",
        "with",
        "you",
        "your",
    }
)
STEMMER = snowballstemmer.stemmer("english")


def tokenize(text: str) -> list[str]:
    words = [word for word in TOKEN_PATTERN.findall(text.casefold()) if word not in STOP_WORDS]
    stemmed: list[str] = STEMMER.stemWords(words)
    return stemmed


class BM25SearchIndex:
    def __init__(self, chunks: list[dict[str, str]]) -> None:
        if not chunks:
            raise RuntimeError(f"No policy clauses found in {POLICY_FOLDER}.")
        self.chunks = chunks
        self.ranker = BM25Okapi([tokenize(chunk["content"]) for chunk in chunks])

    def search(
        self,
        query: str,
        doc_id: str | None = None,
        top: int = 5,
        min_score: float = 0.0,
        min_score_ratio: float = 0.0,
    ) -> list[dict[str, str | float]]:
        if top < 1:
            raise ValueError("top must be positive.")
        if min_score < 0:
            raise ValueError("min_score must be non-negative.")
        if not 0.0 <= min_score_ratio <= 1.0:
            raise ValueError("min_score_ratio must be between 0.0 and 1.0.")
        query_terms = tokenize(query)
        if not query_terms:
            return []

        scores = self.ranker.get_scores(query_terms)
        ranked = [
            (index, float(score))
            for index, score in enumerate(scores)
            if score > 0 and (doc_id is None or self.chunks[index]["doc_id"] == doc_id)
        ]
        if not ranked:
            return []

        ranked.sort(key=lambda result: (-result[1], self.chunks[result[0]]["id"]))
        score_floor = max(min_score, ranked[0][1] * min_score_ratio)
        filtered = [(index, score) for index, score in ranked if score >= score_floor]
        return [
            {
                "id": self.chunks[index]["id"],
                "score": score,
                "content": self.chunks[index]["content"],
            }
            for index, score in filtered[:top]
        ]

    def doc_ids(self) -> tuple[str, ...]:
        return tuple(sorted({chunk["doc_id"] for chunk in self.chunks}))


def resolve_policy_folder(policy_folder: Path | None = None) -> Path:
    """Resolve the policy markdown folder for repo checkouts and installed wheels."""
    configured = policy_folder or get_settings().policy_docs_dir
    if configured is not None:
        resolved = configured.expanduser().resolve()
        if not resolved.is_dir():
            raise RuntimeError(f"Configured POLICY_DOCS_DIR does not exist: {resolved}")
        return resolved

    cwd_docs = (Path.cwd() / "docs").resolve()
    if cwd_docs.is_dir() and any(cwd_docs.glob("*_policy.md")):
        return cwd_docs

    if DEFAULT_POLICY_FOLDER.is_dir():
        return DEFAULT_POLICY_FOLDER

    raise RuntimeError(
        "Policy documents directory not found. Set POLICY_DOCS_DIR to a folder "
        "containing *_policy.md files."
    )


@lru_cache(maxsize=4)
def _load_policy_index(folder_path: str) -> BM25SearchIndex:
    return BM25SearchIndex(chunk_folder(folder_path))


def _policy_index() -> BM25SearchIndex:
    return _load_policy_index(str(resolve_policy_folder()))


def warm_policy_index() -> None:
    """Build and cache the local policy BM25 index."""
    _policy_index()


def available_policy_doc_ids() -> tuple[str, ...]:
    return _policy_index().doc_ids()


def search_policy_documents(
    query: str,
    doc_id: str | None = None,
    top: int = 5,
    min_score: float = DEFAULT_MIN_SCORE,
    min_score_ratio: float = DEFAULT_MIN_SCORE_RATIO,
) -> list[dict[str, str | float]]:
    return _policy_index().search(
        query,
        doc_id=doc_id,
        top=top,
        min_score=min_score,
        min_score_ratio=min_score_ratio,
    )
