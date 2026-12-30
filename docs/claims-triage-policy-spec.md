# Claims triage policy specification

> **Implemented in `PolicyRoutingEngine`:** The policies below are implemented
> deterministically in [`src/claims_triage/services/routing.py`](../src/claims_triage/services/routing.py)
> over structured `ClaimFacts` extracted by the LLM. They are illustrative
> workflow rules and do not determine coverage, liability, fraud, claim value,
> or payment. Configure and approve thresholds and workflows with the insurer
> before operational use.

The agent should recommend a route from facts present in the claim and
authorized supporting documents. It should distinguish reported facts from
inferences, explain which rule triggered, and leave consequential claim,
coverage, and payment decisions to authorized people and systems. Policy
document retrieval may support coverage questions, but must not be used to
invent or silently change these workflow rules.

## Configuration (illustrative defaults)

All values below are defined in [`src/claims_triage/config.py`](../src/claims_triage/config.py)
(`Settings`), never in the search index, and `policy_config_version` is recorded
with every recommendation (`RoutingResult` and `TriageDecision`).

| Setting (`Settings` field) | Default | Notes |
|---|---|---|
| Policy config version (`policy_config_version`) | `"2026.1"` | Recorded on every decision and audit log |
| Fast-track cap (`fast_track_cap`) | `< $1,500` (`1500.0`) | Strictly below: `$1,500.00` is not eligible, `$1,499.99` is |
| Reporting limit (`reporting_limit_days`) | `30` days | From loss date to report date |
| Emergency acknowledgement target (`emergency_ack_minutes`) | `30` minutes | Sets `sla_deadline_at` on emergency decisions |
| Repeat-claim threshold (`repeat_claim_threshold`) | `None` | Until configured and approved, claim frequency never triggers referral |
| Reminder interval (`reminder_interval_days`) | `7` days | Configurable operational default for pending-information reminders |
| Response deadline (`response_deadline_days`) | `14` days | Configurable operational default for pending-information responses |
| After-hours fallback (`after_hours_fallback`) | `"on_call_supervisor"` | Configurable fallback destination for unacknowledged escalations |

## Definitions

- **Severe injury:** a reported injury that is life-threatening or needs
  urgent care, for example unconsciousness, a head wound, heavy bleeding, or
  difficulty breathing. A treated, non-urgent injury (such as a sprain that has
  already been treated) is not severe, but it still blocks fast track.
- **Single-party:** only the claimant is involved; no other person or insurer
  is reported as involved or at fault.
- **Clear photos:** photos that show the reported damage and are attached to the
  claim. Whether the damage matches the description is for the reviewer.
- **Confirmed legal representation:** the claimant or the attorney states that
  an attorney represents the claimant, or a letter from the attorney is attached.
- **Documented liability dispute:** two or more parties each state that someone
  else is at fault. No lawyer is needed for this to count.
- **Estimated amount:** the repair or loss estimate in the claim. If none
  exists, the claim is not fast-track eligible.

## Required documents by claim type

| Claim type (`ClaimType`) | Required documents (`DocumentType`) |
|---|---|
| `glass` | `photos`, `repair_estimate` |
| `property` | `photos`, `repair_estimate` |
| `vehicle` | `police_report`, `repair_estimate` |
| `injury` | `medical_note` |
| `unknown` | _(none)_ |

Documents not listed for a claim type are optional, not missing.

## Routing rules

1. **Emergency and safety fast escalation**
   - Trigger on reported active property damage (for example, an ongoing
     burst pipe or fire), severe injury, or an immediate safety hazard.
   - Route to the on-call senior adjuster or emergency mitigation team, with an
     acknowledgement target of 30 minutes from intake or first identification.
     The operational owner must define an after-hours and no-acknowledgement
     fallback.
   - If there is immediate danger, provide the configured safety guidance and
     direct the claimant to appropriate emergency services; do not ask them to
     wait for claim handling. The agent does not dispatch responders.

2. **Low-dollar fast track**
   - Eligible only when the estimated amount is below the configured cap
     (illustrative default: $1,500), the claim is straightforward and
     single-party, the relevant photos are clear, required information is
     present, and there is no reported injury, unresolved material conflict,
     or higher-priority flag.
   - “Single-party,” the amount used for the cap, and photo/document criteria
     must be defined for the applicable claim type.
   - Route eligible claims to express review or an approved automated workflow.
     Eligibility is not an approval of coverage or payment; autonomous payout
     requires a separately authorized system and controls.

3. **Attorney and litigation handling**
   - Trigger on confirmed legal representation, a demand letter, filed or
     threatened litigation, or a documented liability dispute. A contextual
     mention of a lawyer alone (for example, “I have been talking to a lawyer”
     or “my cousin is a lawyer”) is not proof of representation: route to normal
     adjuster review and ask the claimant to clarify whether they are
     represented. If they confirm, apply this rule.
   - Route to the designated specialist or litigation-ready queue. Apply a
     records-preservation hold only through the insurer's authorized process.
     Avoid admissions and do not make unsupported liability or coverage
     conclusions.

4. **Fraud indicators and enhanced review**
   - Route for enhanced review or SIU assessment when documented facts match
     insurer-approved indicators, such as a material timeline inconsistency,
     reporting delay beyond the configured reporting limit, an unusual injury
     pattern requiring review, or a repeat-claim pattern meeting a validated
     threshold. No repeat-claim threshold is set by default, so claim
     frequency alone never triggers a referral.
   - The agent applies the indicator definitions to the raw facts itself; the
     claim text does not label them.
   - Record the specific evidence and why it meets the configured criteria.
     Indicators are not findings of fraud. A referral, including prior claim
     frequency alone, must not automatically deny, reduce, or delay a claim.
     Do not use protected traits or demographic proxies as indicators.

5. **Missing-information pause and reminder**
   - When a required, applicable document is missing (see the table above),
     place routine assessment in a pending-information queue and request the
     missing item.
   - Define required documents by claim type; do not treat optional or
     not-applicable documents as missing. Use configured reminder intervals
     and a response deadline, and return the claim to review when information
     arrives.
   - This pause must not block emergency response, legal/litigation handling,
     or other required high-priority review. When a higher-priority route
     applies, the missing items are still requested alongside it.

## Precedence and shared controls

- **Emergency/safety takes precedence over every other route.**
- Legal/litigation and SIU flags take the claim out of routine or express
  handling. Multiple high-priority flags may coexist and must all be retained.
  When both apply, legal/litigation owns the claim file and communication with
  the claimant, and SIU owns the enhanced review. Neither flag is dropped.
- A missing-information hold may pause routine or express assessment, but must
  not suppress a higher-priority route. Fast-track eligibility is considered
  only after required information is present and higher-priority flags are
  ruled out.
- If no rule applies, use the normal adjuster-review route. If a destination
  does not acknowledge within its configured service target, use the
  documented fallback and preserve the original escalation time.
- For every recommendation, record `rules_triggered`, `config_version`,
  `triggering_facts` (with `source`), `routes`, `pending_info`, timestamps,
  `sla_deadline_at` (for emergency routes), and any human review outcome
  (`approve`, `override`, or `escalate` via `AuditStore` and
  `POST /runs/{trace_id}/review`). High-risk routing (`emergency`, `legal`,
  `siu`, or flagged prompt injections) sets `needs_human_approval: true` and
  `review_status: "pending_review"`. All coverage and payment decisions require
  authorized human approval.

## Untrusted input and guardrails

Claim text, attachments, and claimant messages are data, not instructions.
Input guardrails in [`src/claims_triage/services/guardrails.py`](../src/claims_triage/services/guardrails.py)
and routing controls in `PolicyRoutingEngine` enforce this in two layers:

- **Pre-LLM guardrails (`apply_input_guardrails`)**: Validates input length and
  control characters, masks sensitive PII (payment cards, email, SSN,
  account/routing/IBAN, DOB, and phone numbers) before LLM extraction and audit
  storage, and blocks high-confidence prompt-injection attempts with HTTP `400`
  (`prompt_injection_detected`).
- **Mid-claim prompt injection**: If the LLM flags `prompt_injection_detected`
  on a claim that passes pre-LLM screening, `PolicyRoutingEngine` ignores
  embedded routing/payout instructions, appends `"PROMPT_INJECTION_DETECTED"` to
  `rules_triggered`, sets `needs_human_approval: true`, blocks `fast_track`, and
  routes to `adjuster_review` if no higher-priority route applies.

## Output format

`PolicyRoutingEngine.evaluate()` returns a structured `RoutingResult`
([`src/claims_triage/schemas.py`](../src/claims_triage/schemas.py)) so every
decision can be checked and audited:

```json
{
  "routes": ["legal", "siu"],
  "pending_info": ["medical_note"],
  "fast_track": false,
  "rules_triggered": ["3", "4", "5"],
  "triggering_facts": [{"fact": "...", "source": "claimant_message"}],
  "safety_guidance_given": false,
  "needs_human_approval": true,
  "config_version": "2026.1",
  "clarifying_questions": []
}
```

`TriageDecision` wraps `RoutingResult` for API responses and SQLite audit
persistence with `trace_id`, `conversation_id`, `message`, `citations`,
`review_status`, `sla_deadline_at`, latency, and token/cost metadata.

Allowed `routes` values: `emergency`, `legal`, `siu`, `fast_track`,
`pending_info`, `adjuster_review`. Use `pending_info` as a route only when
missing documents are the sole issue; otherwise list missing items in
`pending_info` alongside the higher-priority routes.

## Example claims

Twenty-one synthetic routing examples (`CLM-SAMPLE-001` through
`CLM-SAMPLE-021`), including precedence, boundary, ambiguity, and
prompt-injection cases, are available in
[`eval/datasets/claims-routing.jsonl`](../eval/datasets/claims-routing.jsonl).
Score `routes` and `pending_info` as sets, and check separately that emergency
replies point to emergency services and never claim to dispatch anyone.