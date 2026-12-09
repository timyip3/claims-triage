"""Create the Azure AI Search index and upload the policy chunks.

Needs AZURE_SEARCH_ENDPOINT in .env and credentials available to
DefaultAzureCredential.
"""
import os

from azure.identity import DefaultAzureCredential
from azure.search.documents import SearchClient
from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.indexes.models import (
    SearchableField,
    SearchFieldDataType,
    SearchIndex,
    SimpleField,
)
from dotenv import load_dotenv

from claims_triage.tools.chunker import chunk_folder

INDEX_NAME = "policies"


def main():
    load_dotenv()
    endpoint = os.environ["AZURE_SEARCH_ENDPOINT"]
    cred = DefaultAzureCredential()

    fields = [
        SimpleField(name="id", type=SearchFieldDataType.String, key=True),
        SimpleField(name="doc_id", type=SearchFieldDataType.String, filterable=True, facetable=True),
        SearchableField(name="policy_title", type=SearchFieldDataType.String),
        SearchableField(name="section_title", type=SearchFieldDataType.String),
        SimpleField(name="section_number", type=SearchFieldDataType.String, filterable=True),
        SimpleField(name="clause_number", type=SearchFieldDataType.String, filterable=True),
        SearchableField(name="content", type=SearchFieldDataType.String, analyzer_name="en.microsoft"),
    ]
    SearchIndexClient(endpoint, cred).create_or_update_index(SearchIndex(name=INDEX_NAME, fields=fields))

    chunks = chunk_folder("docs")
    result = SearchClient(endpoint, INDEX_NAME, cred).upload_documents(chunks)
    ok = sum(1 for r in result if r.succeeded)
    print(f"Uploaded {ok}/{len(chunks)} chunks to index '{INDEX_NAME}'")


if __name__ == "__main__":
    main()
