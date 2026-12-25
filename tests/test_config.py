from pathlib import Path

import pytest

from claims_triage.config import Settings


def test_gemini_environment_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test")
    monkeypatch.setenv("POLICY_DOCS_DIR", "/tmp/policies")

    settings = Settings(_env_file=None)

    assert settings.gemini_api_key is not None
    assert settings.gemini_api_key.get_secret_value() == "test-key"
    assert settings.gemini_model == "gemini-test"
    assert settings.policy_docs_dir == Path("/tmp/policies")
