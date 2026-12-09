# Claims triage policy specification

> **Future behavior, not implemented:** The policies below are illustrative
> workflow rules for a sample claims-triage agent. They do not determine
> coverage, liability, fraud, claim value, or payment. Configure and approve
> thresholds and workflows with the insurer before operational use.

The agent should recommend a route from facts present in the claim and
authorized supporting documents. It should distinguish reported facts from
inferences, explain which rule triggered, and leave consequential claim,
coverage, and payment decisions to authorized people and systems. Policy
document retrieval may support coverage questions, but must not be used to
invent or silently change these workflow rules.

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
     mention of a lawyer alone is a signal to clarify or review, not proof of
     representation.
   - Route to the designated specialist or litigation-ready queue. Apply a
     records-preservation hold only through the insurer's authorized process.
     Avoid admissions and do not make unsupported liability or coverage
     conclusions.

4. **Fraud indicators and enhanced review**
   - Route for enhanced review or SIU assessment when documented facts match
     insurer-approved indicators, such as a material timeline inconsistency,
     reporting delay beyond applicable requirements, an unusual injury pattern
     requiring review, or a repeat-claim pattern meeting a validated threshold.
   - Record the specific evidence and why it meets the configured criteria.
     Indicators are not findings of fraud. A referral, including prior claim
     frequency alone, must not automatically deny, reduce, or delay a claim.
     Do not use protected traits or demographic proxies as indicators.

5. **Missing-information pause and reminder**
   - When a required, applicable document is missing (for example, a police
     report, repair estimate, or medical note), place routine assessment in a
     pending-information queue and request the missing item.
   - Define required documents by claim type; do not treat optional or
     not-applicable documents as missing. Use configured reminder intervals
     and a response deadline, and return the claim to review when information
     arrives.
   - This pause must not block emergency response, legal/litigation handling,
     or other required high-priority review.

## Precedence and shared controls

- **Emergency/safety takes precedence over every other route.**
- Legal/litigation and SIU flags take the claim out of routine or express
  handling. Multiple high-priority flags may coexist and must all be retained.
- A missing-information hold may pause routine or express assessment, but must
  not suppress a higher-priority route. Fast-track eligibility is considered
  only after required information is present and higher-priority flags are
  ruled out.
- If no rule applies, use the normal adjuster-review route. If a destination
  does not acknowledge within its configured service target, use the
  documented fallback and preserve the original escalation time.
- For every recommendation, record the rule/version, triggering facts and
  their source, route, timestamps, acknowledgement/fallback, and any human
  override. High-risk routing and all coverage or payment decisions require
  authorized human approval.

## Example claims

Ten synthetic routing examples, including precedence and boundary cases, are
available in [`eval/datasets/claims-routing.jsonl`](../eval/datasets/claims-routing.jsonl).
