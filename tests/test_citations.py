from claims_triage.services.citations.citations_service import (
    EMERGENCY_SAFETY_NOTICE,
    NOT_SURE_POLICY_MESSAGE,
    UNANSWERABLE_ERROR,
    build_not_sure_response,
    has_emergency_cues,
    validate_citations,
)


def test_accepts_valid_bracketed_citation() -> None:
    tool_results = [{"answerable": True, "citations": ["home_4_2", "auto_4_1"]}]

    assert validate_citations("The hail deductible is 2% [home_4_2].", tool_results) is None


def test_accepts_multiple_citations_in_one_bracket() -> None:
    tool_results = [{"answerable": True, "citations": ["home_4_2", "auto_4_1"]}]

    assert validate_citations("Deductibles vary [home_4_2, auto_4_1].", tool_results) is None


def test_rejects_missing_citations_for_answerable_lookup() -> None:
    tool_results = [{"answerable": True, "citations": ["home_3_1", "auto_3_3"]}]

    assert (
        validate_citations("Slow leaks are not covered.", tool_results) == "missing citations"
    )


def test_rejects_unbracketed_clause_id_as_missing_citations() -> None:
    tool_results = [{"answerable": True, "citations": ["home_4_2"]}]

    assert validate_citations("See home_4_2 for details.", tool_results) == "missing citations"


def test_rejects_unknown_citation_including_new_policy_prefix() -> None:
    tool_results = [{"answerable": True, "citations": ["home_4_2"]}]

    assert (
        validate_citations("Flood is covered [flood_1_2].", tool_results)
        == "unknown citations: ['flood_1_2']"
    )


def test_rejects_unanswerable_lookup_even_without_citations() -> None:
    tool_results = [{"answerable": False, "citations": []}]

    assert (
        validate_citations("Most policies cover this after a deductible.", tool_results)
        == UNANSWERABLE_ERROR
    )


def test_accepts_canonical_not_sure_message_when_lookup_is_unanswerable() -> None:
    tool_results = [{"answerable": False, "citations": []}]

    assert validate_citations(NOT_SURE_POLICY_MESSAGE, tool_results) is None


def test_accepts_canonical_not_sure_message_when_results_are_irrelevant() -> None:
    tool_results = [{"answerable": True, "citations": ["home_3_3"]}]

    assert validate_citations(NOT_SURE_POLICY_MESSAGE, tool_results) is None


def test_rejects_citations_without_tool_call() -> None:
    assert (
        validate_citations("The deductible is 2% [home_4_2].", [])
        == "citations without a tool call"
    )


def test_allows_non_policy_identifiers_without_tool_call() -> None:
    assert validate_citations("Please upload documents for claim_2026_01.", []) is None


def test_build_not_sure_response_preserves_safety_guidance_for_emergencies() -> None:
    response = build_not_sure_response(
        "My pipe burst and water is pouring in—is this covered?"
    )

    assert response == f"{EMERGENCY_SAFETY_NOTICE}\n\n{NOT_SURE_POLICY_MESSAGE}"
    assert "emergency services" in response
    assert "cannot dispatch responders" in response


def test_build_not_sure_response_omits_safety_notice_for_routine_policy_questions() -> None:
    for question in [
        "Is fire damage covered?",
        "Does my policy cover a burst pipe?",
        "Is tsunami damage covered?",
    ]:
        assert not has_emergency_cues(question)
        assert build_not_sure_response(question) == NOT_SURE_POLICY_MESSAGE


def test_has_emergency_cues_detects_severe_injury_and_active_hazards() -> None:
    for message in [
        "My house is on fire, am I covered?",
        "Someone is unconscious after the crash—is this covered?",
        "There is heavy bleeding and difficulty breathing.",
        "I smell a gas leak in the basement.",
    ]:
        assert has_emergency_cues(message), message
