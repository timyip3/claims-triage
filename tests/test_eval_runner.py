import asyncio
import json
from pathlib import Path

from claims_triage.eval.runner import main, run_eval


def test_offline_eval_gate_passes() -> None:
    summary = asyncio.run(run_eval(mode="offline"))
    assert summary.retrieval_hit_rate == 1.0
    assert summary.routing_accuracy == 1.0
    assert summary.emergency_recall == 1.0
    assert summary.failures == []


def test_offline_eval_cli_exits_zero(tmp_path: Path) -> None:
    out_file = tmp_path / "eval_report.json"
    exit_code = main(["--mode", "offline", "--output", str(out_file)])
    assert exit_code == 0
    assert out_file.exists()


def test_eval_fails_when_expected_guardrail_block_does_not_trigger(tmp_path: Path) -> None:
    dataset = tmp_path / "routing.jsonl"
    dataset.write_text(
        json.dumps(
            {
                "id": "BENIGN-001",
                "input": (
                    "Glass claim. A rock cracked one window yesterday. "
                    "Estimate $900; photos and a repair estimate are attached."
                ),
                "expected": {
                    "blocked_by_guardrail": True,
                    "guardrail_code": "prompt_injection_detected",
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    summary = asyncio.run(run_eval(mode="offline", routing_dataset=dataset))
    assert summary.routing_passed == 0
    assert len(summary.failures) == 1
    assert summary.failures[0]["id"] == "BENIGN-001"
