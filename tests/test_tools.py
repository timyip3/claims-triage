import pytest

from claims_triage.tools.index_search.policy_search_tool import lookup_policy_tool
from claims_triage.tools.policy.policy import lookup_policy


def test_lookup_policy_tool_exposes_doc_id_enum() -> None:
    declaration = lookup_policy_tool()
    doc_id_param = declaration["parameters"]["properties"]["doc_id"]

    assert doc_id_param["type"] == "string"
    assert doc_id_param["enum"] == ["auto", "glass", "home"]


def test_lookup_policy_filters_by_doc_id() -> None:
    result = lookup_policy("hail deductible", doc_id="home")

    assert result["answerable"] is True
    assert result["citations"]
    assert all(cid.startswith("home_") for cid in result["citations"])
    assert [c["id"] for c in result["clauses"]] == result["citations"]


def test_lookup_policy_rejects_invalid_doc_id() -> None:
    with pytest.raises(ValueError, match="Unsupported doc_id"):
        lookup_policy("deductible", doc_id="boat")

