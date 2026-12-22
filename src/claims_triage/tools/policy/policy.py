from claims_triage.tools.index_search.policy_search_tool import search


def lookup_policy(question: str) -> dict[str, object]:
    hits = search(question, top=5)
    ids = [h["id"] for h in hits]
    return {
        "answerable": bool(hits),
        "citations": ids,
        "clauses": [{"id": hit["id"], "content": hit["content"]} for hit in hits],
    }