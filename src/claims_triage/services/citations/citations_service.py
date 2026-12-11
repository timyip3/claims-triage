import re

CLAUSE_ID = re.compile(r"\b(?:home|auto|glass)_\d+_\d+\b")


def validate_citations(text: str, tool_results: list[dict]) -> str | None:
    """Return an error string, or None if the reply is acceptable."""
    cited = set(CLAUSE_ID.findall(text))
    allowed = {c for r in tool_results for c in r["citations"]}
    if tool_results:
        if any(r["answerable"] for r in tool_results) and not cited:
            return "missing citations"
        if cited - allowed:
            return f"unknown citations: {sorted(cited - allowed)}"
    elif cited:
        return "citations without a tool call"
    return None


def handle_citation_omission(
    final_message: str,
    tool_results: list[dict],
) -> tuple[str, str | None]:
    citation_error = validate_citations(final_message, tool_results)
    if citation_error == "missing citations":
        citations = list(
            dict.fromkeys(
                citation
                for result in tool_results
                if result["answerable"]
                for citation in result["citations"]
            )
        )
        if citations:
            citation_text = " ".join(f"[{citation}]" for citation in citations)
            final_message = f"{final_message.rstrip()} {citation_text}"
            citation_error = validate_citations(final_message, tool_results)
    return final_message, citation_error