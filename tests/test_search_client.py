from unittest.mock import Mock

import pytest
from azure.search.documents import SearchClient as AzureSearchClient
from azure.search.documents.models import IndexingResult

from claims_triage.services.search import search_client as search_client_module


def test_client_uploads_through_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    chunks = [{"id": "home_1", "content": "Policy clause"}]
    credential = Mock()
    expected_results = [Mock(spec=IndexingResult)]
    sdk_client = Mock(spec=AzureSearchClient)
    sdk_client.upload_documents.return_value = expected_results
    constructor_args: list[tuple[str, str, object]] = []

    def create_sdk_client(endpoint: str, index_name: str, credential_arg: object) -> Mock:
        constructor_args.append((endpoint, index_name, credential_arg))
        return sdk_client

    monkeypatch.setattr(search_client_module, "AzureSearchClient", create_sdk_client)
    client = search_client_module.SearchClient("https://search.test", "policies", credential)

    result = client.upload_documents(chunks)

    assert constructor_args == [("https://search.test", "policies", credential)]
    assert result is expected_results
    sdk_client.upload_documents.assert_called_once_with(documents=chunks)
