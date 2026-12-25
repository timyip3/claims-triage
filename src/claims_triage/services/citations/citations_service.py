import re
from typing import Any

NOT_SURE_POLICY_MESSAGE = (
    "I'm not sure based on the available policy documents, because I couldn't "
    "verify the answer with valid policy citations."
)
EMERGENCY_SAFETY_NOTICE = (
    "If you or anyone else is in immediate danger, contact emergency services right away "
    "and do not wait for claim handling (this assistant cannot dispatch responders). "
    "If it is safe to do so, take reasonable steps to prevent further damage and seek "
    "urgent adjuster review."
)
DEFAULT_POLICY_PREFIXES = frozenset({"home", "auto", "glass"})
BRACKETED_CITATION = re.compile(r"\[([a-z][a-z0-9]*_\d+_\d+(?:\s*,\s*[a-z][a-z0-9]*_\d+_\d+)*)\]")
CLAUSE_TOKEN = re.compile(r"\b[a-z][a-z0-9]*_\d+_\d+\b")
EMERGENCY_CUE_PATTERN = re.compile(
    r"(?:"
    r"\b(?:my|our|the)\s+pipes?\s+(?:just\s+|has\s+)?burst\b"
    r"|\b(?:water|smoke|flames?)\s+(?:is|are)\s+"
    r"(?:pouring|flooding|gushing|coming\s+in|filling|leaking\s+everywhere)\b"
    r"|\b(?:active|ongoing)\s+(?:fire|flood|flooding|leak|burst\s+pipe|water\s+damage)\b"
    r"|\b(?:house|home|kitchen|garage|car|vehicle|building|apartment|room|basement)\s+"
    r"is\s+(?:on\s+fire|burning|flooding)\b"
    r"|\b(?:there\s+is|there's|i\s+see|we\s+see|i\s+smell|we\s+smell)\s+"
    r"(?:a\s+)?(?:fire|flames?|smoke|gas\s+leak|downed\s+power\s+line|live\s+wire)\b"
    r"|\b(?:immediate\s+danger|gas\s+leak|downed\s+power\s+line|live\s+wire|carbon\s+monoxide)\b"
    r"|\b(?:unconscious|unresponsive|passed\s+out|not\s+breathing|can't\s+breathe|"
    r"cannot\s+breathe|difficulty\s+breathing|trouble\s+breathing|shortness\s+of\s+breath|"
    r"heavy\s+bleeding|bleeding\s+heavily|head\s+wound|chest\s+pain|call\s+911)\b"
    r")",
    re.IGNORECASE,
)
UNANSWERABLE_ERROR = "unanswerable policy lookup"


def has_emergency_cues(user_message: str) -> bool:
    return bool(EMERGENCY_CUE_PATTERN.search(user_message))


def build_not_sure_response(user_message: str) -> str:
    if has_emergency_cues(user_message):
        return f"{EMERGENCY_SAFETY_NOTICE}\n\n{NOT_SURE_POLICY_MESSAGE}"
    return NOT_SURE_POLICY_MESSAGE


def _extract_citations(text: str, known_prefixes: set[str]) -> tuple[set[str], set[str]]:
    bracketed: set[str] = set()
    for group in BRACKETED_CITATION.findall(text):
        bracketed.update(CLAUSE_TOKEN.findall(group))

    all_ids = set(bracketed)
    for token in CLAUSE_TOKEN.findall(text):
        prefix = token.split("_", 1)[0]
        if prefix in known_prefixes:
            all_ids.add(token)
    return bracketed, all_ids


def validate_citations(text: str, tool_results: list[dict[str, Any]]) -> str | None:
    """Return an error string, or None if the reply is acceptable."""
    allowed = {c for r in tool_results for c in r.get("citations", [])}
    known_prefixes = set(DEFAULT_POLICY_PREFIXES) | {cid.split("_", 1)[0] for cid in allowed}
    bracketed_cited, all_cited = _extract_citations(text, known_prefixes)

    if tool_results:
        if all_cited - allowed:
            return f"unknown citations: {sorted(all_cited - allowed)}"
        if text.strip() == NOT_SURE_POLICY_MESSAGE:
            return None
        if not any(r.get("answerable") for r in tool_results):
            return UNANSWERABLE_ERROR
        if not bracketed_cited:
            return "missing citations"
    elif all_cited:
        return "citations without a tool call"
    return None


def is_retryable_citation_error(citation_error: str) -> bool:
    return citation_error != UNANSWERABLE_ERROR


def build_citation_retry_prompt(citation_error: str) -> str:
    if citation_error == "citations without a tool call":
        return (
            "Your previous reply cited policy clauses without calling lookup_policy in this turn. "
            "Call lookup_policy now to verify the policy details and cite only the returned "
            f"[clause_id] values, or reply with exactly: {NOT_SURE_POLICY_MESSAGE}"
        )
    return (
        f"Your previous reply failed citation verification ({citation_error}). "
        "Revise your reply so every policy statement ends with one or more exact [clause_id] "
        "citations returned by lookup_policy in this turn, without inventing or reusing IDs. "
        f"If you are not sure the returned clauses answer the question, reply with exactly: "
        f"{NOT_SURE_POLICY_MESSAGE}"
    )