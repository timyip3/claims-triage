from claims_triage.tools.index_search import policy_search_tool as search_module


class FakeCredential:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeSearchClient:
    def __init__(self) -> None:
        self.call: tuple[str, str | None, int] | None = None
        self.closed = False

    def search(self, query: str, *, filter: str | None, top: int) -> list[dict[str, object]]:
        self.call = (query, filter, top)
        return [{"id": "home_1", "@search.score": 4.2, "content": "Policy clause"}]

    def __enter__(self) -> "FakeSearchClient":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()

    def close(self) -> None:
        self.closed = True


def test_search_uses_search_client_and_closes_resources(monkeypatch) -> None:
    credential = FakeCredential()
    client = FakeSearchClient()
    monkeypatch.setenv("AZURE_SEARCH_ENDPOINT", "https://search.test")
    monkeypatch.setattr(search_module, "load_dotenv", lambda: None)
    monkeypatch.setattr(search_module, "DefaultAzureCredential", lambda: credential)
    monkeypatch.setattr(
        search_module,
        "SearchClient",
        lambda endpoint, index_name, received_credential: client,
    )

    result = search_module.search("hail damage", doc_id="home", top=3)

    assert result == [{"id": "home_1", "score": 4.2, "content": "Policy clause"}]
    assert client.call == ("hail damage", "doc_id eq 'home'", 3)
    assert client.closed
    assert credential.closed
