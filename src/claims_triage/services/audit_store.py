import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite

from claims_triage.schemas import TriageDecision


class AuditStore:
    """Async SQLite persistence for claims triage audit logs and metrics."""

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path
        self._conn: aiosqlite.Connection | None = None

    async def initialize(self) -> None:
        if self._conn is not None:
            return
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.database_path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS triage_runs (
                trace_id TEXT PRIMARY KEY,
                conversation_id TEXT,
                created_at TEXT NOT NULL,
                claim_input TEXT NOT NULL,
                routes_json TEXT NOT NULL,
                pending_info_json TEXT NOT NULL,
                fast_track INTEGER NOT NULL,
                rules_triggered_json TEXT NOT NULL,
                needs_human_approval INTEGER NOT NULL,
                safety_guidance_given INTEGER NOT NULL,
                citations_json TEXT NOT NULL,
                config_version TEXT NOT NULL,
                latency_seconds REAL NOT NULL,
                input_tokens INTEGER,
                output_tokens INTEGER,
                total_tokens INTEGER,
                estimated_cost_usd REAL,
                decision_json TEXT NOT NULL
            )
            """
        )
        await self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_triage_runs_created_at ON triage_runs(created_at DESC)"
        )
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    def is_ready(self) -> bool:
        return self._conn is not None

    async def save_run(self, decision: TriageDecision, claim_input: str) -> None:
        if self._conn is None:
            await self.initialize()
        assert self._conn is not None
        now = datetime.now(UTC).isoformat()
        await self._conn.execute(
            """
            INSERT OR REPLACE INTO triage_runs (
                trace_id,
                conversation_id,
                created_at,
                claim_input,
                routes_json,
                pending_info_json,
                fast_track,
                rules_triggered_json,
                needs_human_approval,
                safety_guidance_given,
                citations_json,
                config_version,
                latency_seconds,
                input_tokens,
                output_tokens,
                total_tokens,
                estimated_cost_usd,
                decision_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                decision.trace_id,
                decision.conversation_id,
                now,
                claim_input,
                json.dumps(decision.routes),
                json.dumps(decision.pending_info),
                int(decision.fast_track),
                json.dumps(decision.rules_triggered),
                int(decision.needs_human_approval),
                int(decision.safety_guidance_given),
                json.dumps(decision.citations),
                decision.config_version,
                decision.latency_seconds,
                decision.input_tokens,
                decision.output_tokens,
                decision.total_tokens,
                decision.estimated_cost_usd,
                decision.model_dump_json(),
            ),
        )
        await self._conn.commit()

    async def get_run(self, trace_id: str) -> dict[str, Any] | None:
        if self._conn is None:
            await self.initialize()
        assert self._conn is not None
        async with self._conn.execute(
            "SELECT * FROM triage_runs WHERE trace_id = ?",
            (trace_id,),
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            return None
        return self._row_to_dict(row)

    async def list_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        if self._conn is None:
            await self.initialize()
        assert self._conn is not None
        async with self._conn.execute(
            "SELECT * FROM triage_runs ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ) as cursor:
            rows = await cursor.fetchall()
        return [self._row_to_dict(row) for row in rows]

    @staticmethod
    def _row_to_dict(row: aiosqlite.Row) -> dict[str, Any]:
        return {
            "trace_id": row["trace_id"],
            "conversation_id": row["conversation_id"],
            "created_at": row["created_at"],
            "claim_input": row["claim_input"],
            "routes": json.loads(row["routes_json"]),
            "pending_info": json.loads(row["pending_info_json"]),
            "fast_track": bool(row["fast_track"]),
            "rules_triggered": json.loads(row["rules_triggered_json"]),
            "needs_human_approval": bool(row["needs_human_approval"]),
            "safety_guidance_given": bool(row["safety_guidance_given"]),
            "citations": json.loads(row["citations_json"]),
            "config_version": row["config_version"],
            "latency_seconds": row["latency_seconds"],
            "input_tokens": row["input_tokens"],
            "output_tokens": row["output_tokens"],
            "total_tokens": row["total_tokens"],
            "estimated_cost_usd": row["estimated_cost_usd"],
            "decision": json.loads(row["decision_json"]),
        }
