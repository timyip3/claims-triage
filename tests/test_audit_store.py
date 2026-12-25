import asyncio
from pathlib import Path

from claims_triage.schemas import TriageDecision
from claims_triage.services.audit_store import AuditStore


def test_audit_store_round_trip(tmp_path: Path) -> None:
    async def _run() -> None:
        store = AuditStore(tmp_path / "audit.db")
        await store.initialize()
        assert store.is_ready() is True

        decision = TriageDecision(
            trace_id="trace-abc",
            conversation_id="conv-1",
            message="Routed to fast_track.",
            routes=["fast_track"],
            pending_info=[],
            fast_track=True,
            rules_triggered=["2"],
            config_version="2026.1",
            latency_seconds=0.12,
            input_tokens=100,
            output_tokens=50,
            total_tokens=150,
            estimated_cost_usd=0.00003,
        )
        await store.save_run(decision, "Glass claim $1,200")

        fetched = await store.get_run("trace-abc")
        assert fetched is not None
        assert fetched["routes"] == ["fast_track"]
        assert fetched["fast_track"] is True
        assert fetched["total_tokens"] == 150

        runs = await store.list_runs(limit=10)
        assert len(runs) == 1
        assert runs[0]["trace_id"] == "trace-abc"

        await store.close()
        assert store.is_ready() is False

    asyncio.run(_run())
