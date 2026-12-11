from types import TracebackType
from typing import Any, Self

from azure.identity import DefaultAzureCredential
from azure.search.documents import SearchClient as AzureSearchClient
from azure.search.documents.models import IndexingResult


class SearchClient:
    def __init__(self, endpoint: str, index_name: str, credential: DefaultAzureCredential) -> None:
        self.search_client = AzureSearchClient(endpoint, index_name, credential)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def search(self, query: str, filter: str | None = None, top: int = 5):
        return self.search_client.search(search_text=query, filter=filter, top=top)

    def upload_documents(self, chunks: list[dict[str, Any]]) -> list[IndexingResult]:
        return self.search_client.upload_documents(documents=chunks)

    def close(self) -> None:
        self.search_client.close()
