import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite

from claims_triage.schemas import (
    ReviewAction,
    ReviewRequest,
    ReviewStatus,
    RouteName,
    TriageDecision,
)

_ACTION_TO_STATUS: dict[ReviewAction, ReviewStatus] = {
    "approve": "approved",
    "override": "overridden",
    "escalate": "escalated",
}

_MIGRATION_COLUMNS: tuple[tuple[str, str], ...] = (
    ("review_status", "TEXT NOT NULL DEFAULT 'not_required'"),
    ("original_routes_json", "TEXT"),
    ("reviewed_by", "TEXT"),
    ("reviewed_at", "TEXT"),
    ("review_notes", "TEXT"),
    ("sla_deadline_at", "TEXT"),
    ("review_latency_seconds", "REAL"),
)


class ReviewError(Exception):
    """Base error for human-in-the-loop review operations."""


class ReviewNotFoundError(ReviewError):
    """Raised when the target triage run does not exist."""


class ReviewNotRequiredError(ReviewError):
    """Raised when attempting to review a run that does not require human approval."""


class ReviewAlreadyCompletedError(ReviewError):
    """Raised when attempting to review a run that has already been finalized."""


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
                decision_json TEXT NOT NULL,
                review_status TEXT NOT NULL DEFAULT 'not_required',
                original_routes_json TEXT,
                reviewed_by TEXT,
                reviewed_at TEXT,
                review_notes TEXT,
                sla_deadline_at TEXT,
                review_latency_seconds REAL
            )
            """
        )
        await self._ensure_columns()
        await self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_triage_runs_created_at ON triage_runs(created_at DESC)"
        )
        await self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_triage_runs_review_status "
            "ON triage_runs(review_status, created_at ASC)"
        )
        await self._conn.commit()

    async def _ensure_columns(self) -> None:
        assert self._conn is not None
        async with self._conn.execute("PRAGMA table_info(triage_runs)") as cursor:
            existing = {row["name"] for row in await cursor.fetchall()}
        for col_name, col_def in _MIGRATION_COLUMNS:
            if col_name not in existing:
                await self._conn.execute(
                    f"ALTER TABLE triage_runs ADD COLUMN {col_name} {col_def}"
                )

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
        review_status: ReviewStatus = decision.review_status
        if decision.needs_human_approval and review_status == "not_required":
            review_status = "pending_review"
        stored_decision = decision.model_copy(update={"review_status": review_status})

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
                decision_json,
                review_status,
                original_routes_json,
                reviewed_by,
                reviewed_at,
                review_notes,
                sla_deadline_at,
                review_latency_seconds
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                stored_decision.trace_id,
                stored_decision.conversation_id,
                now,
                claim_input,
                json.dumps(stored_decision.routes),
                json.dumps(stored_decision.pending_info),
                int(stored_decision.fast_track),
                json.dumps(stored_decision.rules_triggered),
                int(stored_decision.needs_human_approval),
                int(stored_decision.safety_guidance_given),
                json.dumps(stored_decision.citations),
                stored_decision.config_version,
                stored_decision.latency_seconds,
                stored_decision.input_tokens,
                stored_decision.output_tokens,
                stored_decision.total_tokens,
                stored_decision.estimated_cost_usd,
                stored_decision.model_dump_json(),
                stored_decision.review_status,
                (
                    json.dumps(stored_decision.original_routes)
                    if stored_decision.original_routes is not None
                    else None
                ),
                stored_decision.reviewed_by,
                stored_decision.reviewed_at,
                stored_decision.review_notes,
                stored_decision.sla_deadline_at,
                stored_decision.review_latency_seconds,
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

    async def list_reviews(
        self,
        status: ReviewStatus | None = "pending_review",
        route: RouteName | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        if self._conn is None:
            await self.initialize()
        assert self._conn is not None
        if status is None:
            query = (
                "SELECT * FROM triage_runs "
                "WHERE review_status != 'not_required' ORDER BY created_at ASC"
            )
            params: tuple[Any, ...] = ()
        else:
            query = "SELECT * FROM triage_runs WHERE review_status = ? ORDER BY created_at ASC"
            params = (status,)

        async with self._conn.execute(query, params) as cursor:
            rows = await cursor.fetchall()

        now = datetime.now(UTC)
        items = [self._row_to_dict(row, now=now) for row in rows]
        if route is not None:
            items = [item for item in items if route in item["routes"]]
        items.sort(key=lambda item: (0 if "emergency" in item["routes"] else 1, item["created_at"]))
        return items[:limit]

    async def submit_review(self, trace_id: str, request: ReviewRequest) -> dict[str, Any]:
        if self._conn is None:
            await self.initialize()
        assert self._conn is not None

        async with self._conn.execute(
            "SELECT * FROM triage_runs WHERE trace_id = ?",
            (trace_id,),
        ) as cursor:
            row = await cursor.fetchone()

        if row is None:
            raise ReviewNotFoundError(f"Triage run '{trace_id}' not found.")

        current_status: str = row["review_status"]
        if current_status == "not_required":
            raise ReviewNotRequiredError(
                f"Triage run '{trace_id}' does not require human review."
            )
        if current_status != "pending_review":
            raise ReviewAlreadyCompletedError(
                f"Triage run '{trace_id}' has already been reviewed ({current_status})."
            )

        reviewed_at_dt = datetime.now(UTC)
        reviewed_at = reviewed_at_dt.isoformat()
        created_at_dt = datetime.fromisoformat(row["created_at"])
        review_latency_seconds = round(
            max(0.0, (reviewed_at_dt - created_at_dt).total_seconds()),
            3,
        )

        new_status = _ACTION_TO_STATUS[request.action]
        existing_routes: list[RouteName] = json.loads(row["routes_json"])
        original_routes: list[RouteName] | None = None
        updated_routes = existing_routes
        fast_track = bool(row["fast_track"])

        if request.action == "override":
            assert request.routes is not None
            original_routes = existing_routes
            updated_routes = list(dict.fromkeys(request.routes))
            fast_track = "fast_track" in updated_routes

        decision_data = json.loads(row["decision_json"])
        decision_data.update(
            {
                "routes": updated_routes,
                "fast_track": fast_track,
                "review_status": new_status,
                "original_routes": original_routes,
                "reviewed_by": request.reviewer_id,
                "reviewed_at": reviewed_at,
                "review_notes": request.notes,
                "review_latency_seconds": review_latency_seconds,
            }
        )

        await self._conn.execute(
            """
            UPDATE triage_runs
            SET routes_json = ?,
                fast_track = ?,
                review_status = ?,
                original_routes_json = ?,
                reviewed_by = ?,
                reviewed_at = ?,
                review_notes = ?,
                review_latency_seconds = ?,
                decision_json = ?
            WHERE trace_id = ? AND review_status = 'pending_review'
            """,
            (
                json.dumps(updated_routes),
                int(fast_track),
                new_status,
                json.dumps(original_routes) if original_routes is not None else None,
                request.reviewer_id,
                reviewed_at,
                request.notes,
                review_latency_seconds,
                json.dumps(decision_data),
                trace_id,
            ),
        )
        await self._conn.commit()

        updated = await self.get_run(trace_id)
        assert updated is not None
        return updated

    @staticmethod
    def _compute_sla_breached(
        *,
        review_status: str,
        sla_deadline_at: str | None,
        reviewed_at: str | None,
        now: datetime,
    ) -> bool:
        if not sla_deadline_at:
            return False
        deadline_dt = datetime.fromisoformat(sla_deadline_at)
        if review_status == "pending_review":
            return now > deadline_dt
        if reviewed_at:
            return datetime.fromisoformat(reviewed_at) > deadline_dt
        return False

    @classmethod
    def _row_to_dict(cls, row: aiosqlite.Row, now: datetime | None = None) -> dict[str, Any]:
        current_time = now or datetime.now(UTC)
        review_status = row["review_status"]
        sla_deadline_at = row["sla_deadline_at"]
        reviewed_at = row["reviewed_at"]
        original_routes_raw = row["original_routes_json"]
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
            "review_status": review_status,
            "original_routes": json.loads(original_routes_raw) if original_routes_raw else None,
            "reviewed_by": row["reviewed_by"],
            "reviewed_at": reviewed_at,
            "review_notes": row["review_notes"],
            "sla_deadline_at": sla_deadline_at,
            "sla_breached": cls._compute_sla_breached(
                review_status=review_status,
                sla_deadline_at=sla_deadline_at,
                reviewed_at=reviewed_at,
                now=current_time,
            ),
            "review_latency_seconds": row["review_latency_seconds"],
            "decision": json.loads(row["decision_json"]),
        }
