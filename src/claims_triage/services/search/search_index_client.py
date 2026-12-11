"""Create the Azure AI Search index and upload the policy chunks.

Needs AZURE_SEARCH_ENDPOINT in .env and credentials available to
DefaultAzureCredential.
"""
import os

from azure.identity import DefaultAzureCredential
from azure.search.documents.indexes import SearchIndexClient as AzureSearchIndexClient
from azure.search.documents.indexes.models import (
    SearchableField,
    SearchField,
    SearchFieldDataType,
    SearchIndex,
    SimpleField,
)
from dotenv import load_dotenv

from claims_triage.services.search.search_client import SearchClient
from claims_triage.tools.index_search.chunker import chunk_folder

INDEX_NAME = "policies"


class SearchIndexClient:
    def __init__(self, endpoint: str, credential: DefaultAzureCredential) -> None:
        self.search_index_client = AzureSearchIndexClient(endpoint, credential)

    def create_or_update_index(self, fields: list[SearchField], index_name: str) -> SearchIndex:
        return self.search_index_client.create_or_update_index(
            SearchIndex(name=index_name, fields=fields)
        )


def main():
    load_dotenv()
    endpoint = os.environ["AZURE_SEARCH_ENDPOINT"]
    cred = DefaultAzureCredential()

    fields = [
        SimpleField(name="id", type=SearchFieldDataType.String, key=True),
        SimpleField(
            name="doc_id",
            type=SearchFieldDataType.String,
            filterable=True,
            facetable=True,
        ),
        SearchableField(name="policy_title", type=SearchFieldDataType.String),
        SearchableField(name="section_title", type=SearchFieldDataType.String),
        SimpleField(name="section_number", type=SearchFieldDataType.String, filterable=True),
        SimpleField(name="clause_number", type=SearchFieldDataType.String, filterable=True),
        SearchableField(
            name="content",
            type=SearchFieldDataType.String,
            analyzer_name="en.microsoft",
        ),
    ]
    search_index_client = SearchIndexClient(endpoint, cred)
    search_index_client.create_or_update_index(fields, INDEX_NAME)

    chunks = chunk_folder("docs")
    search_client = SearchClient(endpoint, INDEX_NAME, cred)
    result = search_client.upload_documents(chunks)
    ok = sum(1 for r in result if r.succeeded)
    print(f"Uploaded {ok}/{len(chunks)} chunks to index '{INDEX_NAME}'")


if __name__ == "__main__":
    main()
