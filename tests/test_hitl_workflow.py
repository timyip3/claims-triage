import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import aiosqlite
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from claims_triage.agent import create_agent
from claims_triage.app import create_app
from claims_triage.config import Settings
from claims_triage.schemas import ReviewRequest, TriageDecision
from claims_triage.services.audit_store import (
    AuditStore,
    ReviewAlreadyCompletedError,
    ReviewNotFoundError,
    ReviewNotRequiredError,
)


def _make_decision(
    *,
    trace_id: str,
    routes: list[str],
    needs_human_approval: bool = False,
    fast_track: bool = False,
    sla_deadline_at: str | None = None,
) -> TriageDecision:
    return TriageDecision(
        trace_id=trace_id,
        conversation_id=f"conv-{trace_id}",
        message=f"Routed to {', '.join(routes)}",
        routes=routes,  # type: ignore[arg-type]
        pending_info=[],
        fast_track=fast_track,
        rules_triggered=["1"] if "emergency" in routes else ["3"],
        needs_human_approval=needs_human_approval,
        config_version="2026.1",
        latency_seconds=0.1,
        review_status="pending_review" if needs_human_approval else "not_required",
        sla_deadline_at=sla_deadline_at,
    )


def test_review_request_validation() -> None:
    with pytest.raises(ValidationError):
        ReviewRequest(action="approve", reviewer_id="   ")

    with pytest.raises(ValidationError):
        ReviewRequest(action="override", reviewer_id="rev-1", notes="Reason", routes=[])

    with pytest.raises(ValidationError):
        ReviewRequest(action="override", reviewer_id="rev-1", notes=" ", routes=["fast_track"])

    with pytest.raises(ValidationError):
        ReviewRequest(action="escalate", reviewer_id="rev-1", notes=None)

    valid_override = ReviewRequest(
        action="override",
        reviewer_id=" rev-1 ",
        notes=" Verified single-party glass claim ",
        routes=["fast_track"],
    )
    assert valid_override.reviewer_id == "rev-1"
    assert valid_override.notes == "Verified single-party glass claim"


def test_audit_store_review_lifecycle_and_priority_sorting(tmp_path: Path) -> None:
    async def _run() -> None:
        store = AuditStore(tmp_path / "audit.db")
        await store.initialize()

        past_deadline = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
        future_deadline = (datetime.now(UTC) + timedelta(minutes=25)).isoformat()

        await store.save_run(
            _make_decision(
                trace_id="fast-1",
                routes=["fast_track"],
                needs_human_approval=False,
                fast_track=True,
            ),
            "Glass claim",
        )
        await store.save_run(
            _make_decision(
                trace_id="legal-1",
                routes=["legal"],
                needs_human_approval=True,
            ),
            "Attorney represents me",
        )
        await store.save_run(
            _make_decision(
                trace_id="emerg-1",
                routes=["emergency"],
                needs_human_approval=True,
                sla_deadline_at=past_deadline,
            ),
            "Active roof leak and live wire",
        )
        await store.save_run(
            _make_decision(
                trace_id="siu-1",
                routes=["siu"],
                needs_human_approval=True,
                sla_deadline_at=future_deadline,
            ),
            "Reported 45 days late",
        )

        pending = await store.list_reviews(status="pending_review")
        assert [item["trace_id"] for item in pending] == ["emerg-1", "legal-1", "siu-1"]
        assert pending[0]["sla_breached"] is True
        assert pending[2]["sla_breached"] is False

        # Approve emergency
        approved = await store.submit_review(
            "emerg-1",
            ReviewRequest(action="approve", reviewer_id="adj-1", notes="Dispatched crew"),
        )
        assert approved["review_status"] == "approved"
        assert approved["reviewed_by"] == "adj-1"
        assert approved["review_latency_seconds"] is not None

        # Override SIU -> fast_track
        overridden = await store.submit_review(
            "siu-1",
            ReviewRequest(
                action="override",
                reviewer_id="adj-2",
                notes="Confirmed typo in incident date",
                routes=["fast_track", "fast_track"],
            ),
        )
        assert overridden["review_status"] == "overridden"
        assert overridden["routes"] == ["fast_track"]
        assert overridden["fast_track"] is True
        assert overridden["original_routes"] == ["siu"]
        assert overridden["rules_triggered"] == ["3"]
        assert overridden["decision"]["routes"] == ["fast_track"]

        # Escalate legal
        escalated = await store.submit_review(
            "legal-1",
            ReviewRequest(
                action="escalate",
                reviewer_id="adj-3",
                notes="Forwarding to senior litigation counsel",
            ),
        )
        assert escalated["review_status"] == "escalated"

        # Error cases
        with pytest.raises(ReviewAlreadyCompletedError):
            await store.submit_review(
                "emerg-1",
                ReviewRequest(action="approve", reviewer_id="adj-1"),
            )
        with pytest.raises(ReviewNotRequiredError):
            await store.submit_review(
                "fast-1",
                ReviewRequest(action="approve", reviewer_id="adj-1"),
            )
        with pytest.raises(ReviewNotFoundError):
            await store.submit_review(
                "missing-trace",
                ReviewRequest(action="approve", reviewer_id="adj-1"),
            )

        assert await store.list_reviews(status="pending_review") == []
        all_reviewed = await store.list_reviews(status=None)
        assert len(all_reviewed) == 3

        await store.close()

    asyncio.run(_run())


def test_audit_store_migrates_legacy_schema(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"

    async def _run() -> None:
        async with aiosqlite.connect(db_path) as conn:
            await conn.execute(
                """
                CREATE TABLE triage_runs (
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
            await conn.commit()

        store = AuditStore(db_path)
        await store.initialize()
        await store.save_run(
            _make_decision(trace_id="mig-1", routes=["legal"], needs_human_approval=True),
            "Lawyer involved",
        )
        pending = await store.list_reviews()
        assert len(pending) == 1
        assert pending[0]["trace_id"] == "mig-1"
        await store.close()

    asyncio.run(_run())


def test_review_endpoints_auth_and_end_to_end(tmp_path: Path) -> None:
    cfg = Settings(
        _env_file=None,
        llm_mode="mock",
        enable_hybrid_search=False,
        database_path=tmp_path / "audit.db",
        api_key="client-secret",
        reviewer_api_key="reviewer-secret",
    )
    test_app = create_app(custom_settings=cfg, custom_agent=create_agent(cfg))
    client_headers = {"X-API-Key": "client-secret"}
    reviewer_headers = {"Authorization": "Bearer reviewer-secret"}

    with TestClient(test_app) as client:
        # Submit an emergency claim via /chat
        chat_resp = client.post(
            "/chat",
            json={"message": "There is a fire and gas leak in my kitchen right now."},
            headers=client_headers,
        )
        assert chat_resp.status_code == 200
        decision = chat_resp.json()
        trace_id = decision["trace_id"]
        assert decision["needs_human_approval"] is True
        assert decision["review_status"] == "pending_review"
        assert decision["sla_deadline_at"] is not None

        # Client API key cannot access reviewer endpoints when reviewer_api_key is set
        assert client.get("/reviews", headers=client_headers).status_code == 401
        assert (
            client.post(
                f"/runs/{trace_id}/review",
                json={"action": "approve", "reviewer_id": "rev-1"},
                headers=client_headers,
            ).status_code
            == 401
        )

        # Reviewer lists queue
        queue_resp = client.get("/reviews", headers=reviewer_headers)
        assert queue_resp.status_code == 200
        queue = queue_resp.json()
        assert len(queue) == 1
        assert queue[0]["trace_id"] == trace_id
        assert queue[0]["sla_breached"] is False

        # Reviewer overrides route
        review_resp = client.post(
            f"/runs/{trace_id}/review",
            json={
                "action": "override",
                "reviewer_id": "supervisor-1",
                "routes": ["adjuster_review"],
                "notes": "False alarm on electrical hazard; standard adjuster review.",
            },
            headers=reviewer_headers,
        )
        assert review_resp.status_code == 200
        reviewed = review_resp.json()
        assert reviewed["review_status"] == "overridden"
        assert reviewed["routes"] == ["adjuster_review"]
        assert reviewed["original_routes"] == decision["routes"]

        # Duplicate review returns 409
        dup_resp = client.post(
            f"/runs/{trace_id}/review",
            json={"action": "approve", "reviewer_id": "supervisor-1"},
            headers=reviewer_headers,
        )
        assert dup_resp.status_code == 409

        # Unknown trace returns 404
        missing_resp = client.post(
            "/runs/does-not-exist/review",
            json={"action": "approve", "reviewer_id": "supervisor-1"},
            headers=reviewer_headers,
        )
        assert missing_resp.status_code == 404

        # Fast-track claim returns 400 if reviewed
        fast_resp = client.post(
            "/chat",
            json={
                "message": (
                    "Glass claim. Estimate $900; clear photos and repair estimate "
                    "are attached. Nobody else was involved."
                )
            },
            headers=client_headers,
        )
        assert fast_resp.status_code == 200
        fast_trace_id = fast_resp.json()["trace_id"]
        assert fast_resp.json()["review_status"] == "not_required"

        bad_review = client.post(
            f"/runs/{fast_trace_id}/review",
            json={"action": "approve", "reviewer_id": "supervisor-1"},
            headers=reviewer_headers,
        )
        assert bad_review.status_code == 400


def test_reviewer_auth_falls_back_to_api_key(tmp_path: Path) -> None:
    cfg = Settings(
        _env_file=None,
        llm_mode="mock",
        enable_hybrid_search=False,
        database_path=tmp_path / "audit.db",
        api_key="shared-secret",
        reviewer_api_key=None,
    )
    test_app = create_app(custom_settings=cfg, custom_agent=create_agent(cfg))
    with TestClient(test_app) as client:
        assert client.get("/reviews").status_code == 401
        assert client.get("/reviews", headers={"X-API-Key": "shared-secret"}).status_code == 200
