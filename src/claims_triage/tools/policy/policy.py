from claims_triage.services.search.bm25_search import available_policy_doc_ids
from claims_triage.tools.index_search.policy_search_tool import search


def lookup_policy(question: str, doc_id: str | None = None) -> dict[str, object]:
    if doc_id is not None:
        valid_doc_ids = available_policy_doc_ids()
        if doc_id not in valid_doc_ids:
            raise ValueError(
                f"Unsupported doc_id {doc_id!r}. Expected one of: {', '.join(valid_doc_ids)}."
            )
    hits = search(question, doc_id=doc_id, top=5)
    ids = [h["id"] for h in hits]
    return {
        "answerable": bool(hits),
        "citations": ids,
        "clauses": [{"id": hit["id"], "content": hit["content"]} for hit in hits],
    }