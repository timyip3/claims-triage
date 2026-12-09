import pytest

from claims_triage.config import Settings


@pytest.mark.parametrize(
    "variable",
    ["AZURE_AI_PROJECT_ENDPOINT", "PROJECT_ENDPOINT"],
)
def test_project_endpoint_environment_aliases(
    monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    monkeypatch.setenv(variable, "https://example.test")

    settings = Settings(_env_file=None)

    assert settings.project_endpoint == "https://example.test"
