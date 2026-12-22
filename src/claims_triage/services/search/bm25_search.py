import re
from functools import lru_cache
from pathlib import Path

import snowballstemmer
from rank_bm25 import BM25Okapi

from claims_triage.tools.index_search.chunker import chunk_folder

POLICY_FOLDER = Path(__file__).resolve().parents[4] / "docs"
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
    return STEMMER.stemWords(words)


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
    ) -> list[dict[str, str | float]]:
        if top < 1:
            raise ValueError("top must be positive.")
        query_terms = tokenize(query)
        if not query_terms:
            return []

        scores = self.ranker.get_scores(query_terms)
        ranked = [
            (index, float(score))
            for index, score in enumerate(scores)
            if score > 0 and (doc_id is None or self.chunks[index]["doc_id"] == doc_id)
        ]
        ranked.sort(key=lambda result: (-result[1], self.chunks[result[0]]["id"]))
        return [
            {
                "id": self.chunks[index]["id"],
                "score": score,
                "content": self.chunks[index]["content"],
            }
            for index, score in ranked[:top]
        ]


@lru_cache(maxsize=1)
def _policy_index() -> BM25SearchIndex:
    return BM25SearchIndex(chunk_folder(str(POLICY_FOLDER)))


def search_policy_documents(
    query: str,
    doc_id: str | None = None,
    top: int = 5,
) -> list[dict[str, str | float]]:
    return _policy_index().search(query, doc_id=doc_id, top=top)
