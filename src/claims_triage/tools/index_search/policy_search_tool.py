"""Search local policy clauses.

Run with a query and optional --doc filter, for example:
python -m claims_triage.tools.index_search.policy_search_tool "is hail damage covered?"
"""
import argparse

from claims_triage.config import get_settings
from claims_triage.services.search.bm25_search import (
    available_policy_doc_ids,
    search_policy_documents,
)
from claims_triage.services.search.hybrid_search import search_policy_hybrid


def lookup_policy_tool() -> dict[str, object]:
    doc_ids = list(available_policy_doc_ids())
    return {
        "type": "function",
        "name": "lookup_policy",
        "description": (
            "Retrieve relevant insurance policy clauses for a policy question. "
            "Use the returned clause IDs as citations; do not make coverage decisions."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "The policy question, in the user's words.",
                },
                "doc_id": {
                    "type": "string",
                    "enum": doc_ids,
                    "description": (
                        "Optional policy document filter when the question clearly applies "
                        f"to a single policy ({', '.join(doc_ids)})."
                    ),
                },
            },
            "required": ["question"],
        },
    }


def search(query: str, doc_id: str | None = None, top: int = 5) -> list[dict[str, str | float]]:
    settings = get_settings()
    if settings.enable_hybrid_search:
        return search_policy_hybrid(query, doc_id=doc_id, top=top, settings=settings)
    return search_policy_documents(query, doc_id=doc_id, top=top)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("--doc", choices=list(available_policy_doc_ids()))
    args = ap.parse_args()
    for hit in search(args.query, args.doc):
        print(f"{hit['id']}  (score {hit['score']:.2f})\n  {hit['content']}\n")
