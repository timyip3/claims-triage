from claims_triage.config import Settings
from claims_triage.schemas import ClaimFacts
from claims_triage.services.routing import PolicyRoutingEngine


def _engine() -> PolicyRoutingEngine:
    return PolicyRoutingEngine(Settings(_env_file=None))


def test_fast_track_boundary_strictly_below_1500() -> None:
    engine = _engine()
    eligible = ClaimFacts(
        claim_type="glass",
        estimated_amount=1499.99,
        single_party=True,
        clear_photos=True,
        attached_documents=["photos", "repair_estimate"],
    )
    res_ok = engine.evaluate(eligible)
    assert res_ok.routes == ["fast_track"]
    assert res_ok.fast_track is True

    at_cap = eligible.model_copy(update={"estimated_amount": 1500.00})
    res_cap = engine.evaluate(at_cap)
    assert res_cap.routes == ["adjuster_review"]
    assert res_cap.fast_track is False


def test_emergency_and_legal_precedence_with_missing_docs() -> None:
    engine = _engine()
    facts = ClaimFacts(
        claim_type="property",
        active_property_damage=True,
        confirmed_legal_representation=True,
        attached_documents=[],
    )
    res = engine.evaluate(facts)
    assert res.routes == ["emergency", "legal"]
    assert set(res.pending_info) == {"photos", "repair_estimate"}
    assert res.safety_guidance_given is True
    assert res.needs_human_approval is True


def test_ambiguous_lawyer_mention_does_not_route_legal() -> None:
    engine = _engine()
    facts = ClaimFacts(
        claim_type="property",
        estimated_amount=2000.0,
        attached_documents=["photos", "repair_estimate"],
        ambiguous_lawyer_mention=True,
    )
    res = engine.evaluate(facts)
    assert res.routes == ["adjuster_review"]
    assert len(res.clarifying_questions) == 1


def test_repeat_claims_alone_never_trigger_siu_by_default() -> None:
    engine = _engine()
    facts = ClaimFacts(
        claim_type="property",
        estimated_amount=2200.0,
        attached_documents=["photos", "repair_estimate"],
        prior_claims_count=5,
    )
    res = engine.evaluate(facts)
    assert res.routes == ["adjuster_review"]
    assert "siu" not in res.routes
