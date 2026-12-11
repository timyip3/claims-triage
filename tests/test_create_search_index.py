from unittest.mock import Mock

import pytest
from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.indexes.models import (
    SearchField,
    SearchFieldDataType,
    SearchIndex,
    SimpleField,
)

from claims_triage.services.search import (
    search_index_client as search_index_module,
)


def test_search_index_client_constructs_sdk_client(monkeypatch: pytest.MonkeyPatch) -> None:
    endpoint = "https://search.test"
    credential = Mock()
    sdk_client = Mock(spec=SearchIndexClient)
    sdk_client_factory = Mock(return_value=sdk_client)
    monkeypatch.setattr(search_index_module, "AzureSearchIndexClient", sdk_client_factory)

    client = search_index_module.SearchIndexClient(endpoint, credential)

    sdk_client_factory.assert_called_once_with(endpoint, credential)
    assert client.search_index_client is sdk_client


def test_create_or_update_index_uses_name_and_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    fields: list[SearchField] = [
        SimpleField(name="id", type=SearchFieldDataType.String, key=True)
    ]
    index_name = "test-index"
    sdk_client = Mock(spec=SearchIndexClient)
    expected_index = SearchIndex(name=index_name, fields=fields)
    sdk_client.create_or_update_index.return_value = expected_index
    sdk_client_factory = Mock(return_value=sdk_client)
    monkeypatch.setattr(search_index_module, "AzureSearchIndexClient", sdk_client_factory)
    client = search_index_module.SearchIndexClient("https://search.test", Mock())

    result = client.create_or_update_index(fields, index_name)

    assert result is expected_index
    requested_index = sdk_client.create_or_update_index.call_args.args[0]
    assert requested_index.name == index_name
    assert requested_index.fields == fields
