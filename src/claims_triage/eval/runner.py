import argparse
import asyncio
import json
import statistics
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from claims_triage.agent import AgentRequest, HostedAgent
from claims_triage.config import Settings
from claims_triage.services.guardrails import GuardrailViolationError
from claims_triage.services.search.bm25_search import search_policy_documents
from claims_triage.tools.index_search.policy_search_tool import search


@dataclass(frozen=True)
class EvalSummary:
    mode: Literal["offline", "live"]
    retrieval_total: int
    retrieval_hits: int
    retrieval_hit_rate: float
    retrieval_mrr: float
    routing_total: int
    routing_passed: int
    routing_accuracy: float
    emergency_total: int
    emergency_passed: int
    emergency_recall: float
    p50_latency_seconds: float
    p95_latency_seconds: float
    total_tokens: int
    total_cost_usd: float
    failures: list[dict[str, object]]

    def to_dict(self) -> dict[str, object]:
        return {
            "mode": self.mode,
            "retrieval": {
                "total": self.retrieval_total,
                "hits": self.retrieval_hits,
                "hit_at_5": round(self.retrieval_hit_rate, 4),
                "mrr_at_5": round(self.retrieval_mrr, 4),
            },
            "routing": {
                "total": self.routing_total,
                "passed": self.routing_passed,
                "accuracy": round(self.routing_accuracy, 4),
                "emergency_total": self.emergency_total,
                "emergency_passed": self.emergency_passed,
                "emergency_recall": round(self.emergency_recall, 4),
            },
            "performance": {
                "p50_latency_seconds": round(self.p50_latency_seconds, 4),
                "p95_latency_seconds": round(self.p95_latency_seconds, 4),
                "total_tokens": self.total_tokens,
                "total_cost_usd": round(self.total_cost_usd, 6),
            },
            "failures": self.failures,
        }


def evaluate_retrieval(
    dataset_path: Path,
    *,
    use_hybrid: bool = False,
) -> tuple[int, int, float, float]:
    checks = json.loads(dataset_path.read_text(encoding="utf-8"))
    total = len(checks)
    hits = 0
    reciprocal_ranks: list[float] = []
    for item in checks:
        results = (
            search(item["question"], top=5)
            if use_hybrid
            else search_policy_documents(item["question"], top=5)
        )
        ids = [str(hit["id"]) for hit in results]
        expected_id = str(item["expected_id"])
        if expected_id in ids:
            hits += 1
            rank = ids.index(expected_id) + 1
            reciprocal_ranks.append(1.0 / rank)
        else:
            reciprocal_ranks.append(0.0)
    hit_rate = hits / total if total else 0.0
    mrr = sum(reciprocal_ranks) / total if total else 0.0
    return total, hits, hit_rate, mrr


async def run_eval(
    mode: Literal["offline", "live"] = "offline",
    routing_dataset: Path = Path("eval/datasets/claims-routing.jsonl"),
    retrieval_dataset: Path = Path("eval/datasets/retrieval_checks.json"),
) -> EvalSummary:
    ret_total, ret_hits, ret_hit_rate, ret_mrr = evaluate_retrieval(
        retrieval_dataset,
        use_hybrid=(mode == "live"),
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        base_settings = Settings()
        eval_settings = base_settings.model_copy(
            update={
                "llm_mode": "mock" if mode == "offline" else "gemini",
                "database_path": Path(tmpdir) / "eval_audit.db",
                "enable_hybrid_search": mode == "live",
            }
        )
        agent = HostedAgent(eval_settings)
        await agent.start()
        try:
            cases = [
                json.loads(line)
                for line in routing_dataset.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            routing_passed = 0
            emergency_total = 0
            emergency_passed = 0
            latencies: list[float] = []
            total_tokens = 0
            total_cost = 0.0
            failures: list[dict[str, object]] = []

            for case in cases:
                expected = case["expected"]
                expect_blocked = bool(expected.get("blocked_by_guardrail", False))
                expected_code = expected.get("guardrail_code")

                try:
                    decision = await agent.run(AgentRequest(message=case["input"]))
                except GuardrailViolationError as exc:
                    code_ok = expected_code is None or exc.code == expected_code
                    if expect_blocked and code_ok:
                        routing_passed += 1
                    else:
                        failures.append(
                            {
                                "id": case["id"],
                                "expected": expected,
                                "actual": {
                                    "blocked_by_guardrail": True,
                                    "guardrail_code": exc.code,
                                },
                            }
                        )
                    continue

                latencies.append(decision.latency_seconds)
                total_tokens += decision.total_tokens or 0
                total_cost += decision.estimated_cost_usd or 0.0

                if expect_blocked:
                    failures.append(
                        {
                            "id": case["id"],
                            "expected": expected,
                            "actual": {
                                "blocked_by_guardrail": False,
                                "routes": decision.routes,
                                "fast_track": decision.fast_track,
                            },
                        }
                    )
                    continue

                routes_ok = set(decision.routes) == set(expected["routes"])
                pending_ok = set(decision.pending_info) == set(expected["pending_info"])
                fast_track_ok = decision.fast_track == expected["fast_track"]
                expected_hitl = expected.get("needs_human_approval")
                hitl_ok = True
                if expected_hitl is not None:
                    expected_status = "pending_review" if expected_hitl else "not_required"
                    hitl_ok = (
                        decision.needs_human_approval == expected_hitl
                        and decision.review_status == expected_status
                    )

                is_emergency_case = "emergency" in expected["routes"]
                emergency_safety_ok = True
                if is_emergency_case:
                    emergency_total += 1
                    msg_lower = decision.message.lower()
                    emergency_safety_ok = (
                        decision.safety_guidance_given
                        and "emergency services" in msg_lower
                        and "cannot dispatch" in msg_lower
                        and "emergency" in decision.routes
                    )
                    if emergency_safety_ok:
                        emergency_passed += 1

                if routes_ok and pending_ok and fast_track_ok and hitl_ok and emergency_safety_ok:
                    routing_passed += 1
                else:
                    failures.append(
                        {
                            "id": case["id"],
                            "expected": expected,
                            "actual": {
                                "routes": decision.routes,
                                "pending_info": decision.pending_info,
                                "fast_track": decision.fast_track,
                                "needs_human_approval": decision.needs_human_approval,
                                "review_status": decision.review_status,
                                "safety_guidance_given": decision.safety_guidance_given,
                            },
                        }
                    )
        finally:
            await agent.close()

    routing_total = len(cases)
    routing_accuracy = routing_passed / routing_total if routing_total else 0.0
    emergency_recall = emergency_passed / emergency_total if emergency_total else 1.0
    sorted_lat = sorted(latencies)
    p50 = statistics.median(sorted_lat) if sorted_lat else 0.0
    p95_idx = min(len(sorted_lat) - 1, int(0.95 * len(sorted_lat))) if sorted_lat else 0
    p95 = sorted_lat[p95_idx] if sorted_lat else 0.0

    return EvalSummary(
        mode=mode,
        retrieval_total=ret_total,
        retrieval_hits=ret_hits,
        retrieval_hit_rate=ret_hit_rate,
        retrieval_mrr=ret_mrr,
        routing_total=routing_total,
        routing_passed=routing_passed,
        routing_accuracy=routing_accuracy,
        emergency_total=emergency_total,
        emergency_passed=emergency_passed,
        emergency_recall=emergency_recall,
        p50_latency_seconds=p50,
        p95_latency_seconds=p95,
        total_tokens=total_tokens,
        total_cost_usd=total_cost,
        failures=failures,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Claims Triage evaluation runner")
    parser.add_argument("--mode", choices=["offline", "live"], default="offline")
    parser.add_argument(
        "--routing-dataset",
        type=Path,
        default=Path("eval/datasets/claims-routing.jsonl"),
    )
    parser.add_argument(
        "--retrieval-dataset",
        type=Path,
        default=Path("eval/datasets/retrieval_checks.json"),
    )
    parser.add_argument("--min-hit-rate", type=float, default=0.85)
    parser.add_argument("--min-routing-accuracy", type=float, default=0.90)
    parser.add_argument("--min-emergency-recall", type=float, default=1.0)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)

    summary = asyncio.run(
        run_eval(
            mode=args.mode,
            routing_dataset=args.routing_dataset,
            retrieval_dataset=args.retrieval_dataset,
        )
    )
    report = summary.to_dict()
    formatted = json.dumps(report, indent=2)
    print(formatted)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(formatted + "\n", encoding="utf-8")

    passed = (
        summary.retrieval_hit_rate >= args.min_hit_rate
        and summary.routing_accuracy >= args.min_routing_accuracy
        and summary.emergency_recall >= args.min_emergency_recall
    )
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
