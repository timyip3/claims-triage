from claims_triage.tools.example import echo


def test_echo_tool() -> None:
    assert echo("hello") == "hello"

