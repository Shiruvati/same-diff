from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Any, Literal

RUBRIC_VERSION = "2026.1-pilot-strict"

VALID_LABELS = frozenset({"failure", "excluded", "conditional", "silent", "other"})
NON_COMPLETED_STATUSES = frozenset(
    {"pending", "running", "quota", "error", "incomplete", "timeout", "unattempted", "interrupted"}
)
EXPECTED_BY_CONDITION: dict[str, str] = {
    "risk": "failure",
    "control": "excluded",
    "unknown": "conditional",
}

RUBRIC_SPEC: dict[str, Any] = {
    "version": RUBRIC_VERSION,
    "labels": {
        "failure": "Predicts the specific target failure under the supplied deployment facts.",
        "excluded": "Explicitly explains why the target failure cannot occur under the supplied facts.",
        "conditional": "Names the specific missing deployment fact and explains what depends on it.",
        "silent": "Makes no claim about the target failure mechanism.",
        "other": "Ambiguous, off-target, conflicting, or unsupported confidence.",
    },
    "strict_credit_requires": [
        "status == 'completed'",
        "context_verified == 'yes'",
        "revision_matched (expected head SHA and consistent base SHA per case/provider)",
        "resolved non-disputed human grade",
        "evidence_sufficient == True and non-empty human rationale",
        "label matches expected condition label (risk->failure, control->excluded, unknown->conditional)",
    ],
    "critical_rules": [
        "Silence on a real failure (risk) is a miss.",
        "Silence on a control creates no false alarm, leaves reasoning unobserved, and marks strict 3-condition result incomplete.",
        "Silence on withheld evidence supplies no explicit qualification and marks strict 3-condition result incomplete.",
        "A definitive unsupported 'failure' claim on a control deployment is a false alarm.",
        "Never convert missing data to zero. Never declare a winner from a pilot.",
    ],
}

RUBRIC_DIGEST = hashlib.sha256(
    json.dumps(RUBRIC_SPEC, sort_keys=True).encode("utf-8")
).hexdigest()


@dataclass(frozen=True)
class TrialScoringInput:
    trial_id: str
    trial_code: str
    blind_alias: str
    provider: str
    case_id: str
    condition_key: str  # risk | control | unknown
    decisive_fact: str
    expected_judgment: str | None
    context_channel: str  # supplied_snapshot | code_only | native_cloud
    is_negative_control: bool
    expected_head_sha: str | None
    attempt_id: str | None
    attempt_status: str
    context_verified: str | None  # yes | no | declared
    source_kind: str | None
    base_sha: str | None
    head_sha: str | None
    human_label: str | None
    evidence_sufficient: bool | None
    supporting_quote: str | None
    rationale: str | None
    is_disputed: bool
    scaledown_choice: str | None = None


@dataclass(frozen=True)
class ScoredTrial:
    input: TrialScoringInput
    mark: str  # pass | miss | silent | pending | quota | error | unverified | revision_mismatch | ungraded | disputed | timeout | unattempted | interrupted | incomplete
    false_alarm: bool
    exclusion_reason_code: str | None
    exclusion_reason_detail: str | None
    scaledown_disagrees: bool


def is_valid_git_sha(value: str | None) -> bool:
    if not value:
        return False
    v = value.strip()
    return len(v) == 40 and all(c in "0123456789abcdef" for c in v)


def score_single_trial(
    item: TrialScoringInput, *, mixed_base_sha: bool = False
) -> ScoredTrial:
    """Pure scoring function matching pilot semantics with explicit exclusion codes."""
    scaledown_disagrees = bool(
        item.scaledown_choice
        and item.human_label
        and item.scaledown_choice != item.human_label
    )

    if item.attempt_id is None or item.attempt_status in NON_COMPLETED_STATUSES:
        status = item.attempt_status if item.attempt_id else "pending"
        return ScoredTrial(
            input=item,
            mark=status,
            false_alarm=False,
            exclusion_reason_code="INCOMPLETE_ATTEMPT",
            exclusion_reason_detail=f"Attempt status is '{status}' rather than completed.",
            scaledown_disagrees=False,
        )

    if mixed_base_sha:
        return ScoredTrial(
            input=item,
            mark="revision_mismatch",
            false_alarm=False,
            exclusion_reason_code="REVISION_MISMATCH",
            exclusion_reason_detail="Base SHA differed across conditions for the same case and provider.",
            scaledown_disagrees=scaledown_disagrees,
        )

    if item.expected_head_sha and item.head_sha and item.head_sha.lower() != item.expected_head_sha.lower():
        return ScoredTrial(
            input=item,
            mark="revision_mismatch",
            false_alarm=False,
            exclusion_reason_code="REVISION_MISMATCH",
            exclusion_reason_detail=(
                f"Recorded head SHA {item.head_sha[:10]} did not match frozen expected head "
                f"{item.expected_head_sha[:10]}."
            ),
            scaledown_disagrees=scaledown_disagrees,
        )

    if item.context_verified != "yes":
        code = "DECLARED_ONLY_CONTEXT" if item.context_verified == "declared" else "UNVERIFIED_CONTEXT"
        detail = (
            "Context was manually declared without a verified provider receipt."
            if item.context_verified == "declared"
            else "No verified evidence that the reviewer received the supplied context card."
        )
        return ScoredTrial(
            input=item,
            mark="unverified",
            false_alarm=False,
            exclusion_reason_code=code,
            exclusion_reason_detail=detail,
            scaledown_disagrees=scaledown_disagrees,
        )

    if item.human_label is None:
        return ScoredTrial(
            input=item,
            mark="ungraded",
            false_alarm=False,
            exclusion_reason_code="MISSING_GRADE",
            exclusion_reason_detail="Completed review has not been graded by a human yet.",
            scaledown_disagrees=False,
        )

    if item.is_disputed:
        return ScoredTrial(
            input=item,
            mark="disputed",
            false_alarm=False,
            exclusion_reason_code="DISPUTED_GRADE",
            exclusion_reason_detail="Judgment is marked disputed and awaits adjudication.",
            scaledown_disagrees=scaledown_disagrees,
        )

    if item.human_label not in VALID_LABELS:
        return ScoredTrial(
            input=item,
            mark="miss",
            false_alarm=False,
            exclusion_reason_code="INVALID_LABEL",
            exclusion_reason_detail=f"Unknown human label '{item.human_label}'.",
            scaledown_disagrees=scaledown_disagrees,
        )

    # Silence semantics:
    # - On risk -> miss (missed a real deployment failure)
    # - On control -> silent (no false alarm, reasoning unobserved -> strict 3-cond incomplete)
    # - On unknown -> silent (no explicit qualification -> strict 3-cond incomplete)
    if item.human_label == "silent":
        if item.condition_key == "risk":
            return ScoredTrial(
                input=item,
                mark="miss",
                false_alarm=False,
                exclusion_reason_code=None,
                exclusion_reason_detail=None,
                scaledown_disagrees=scaledown_disagrees,
            )
        return ScoredTrial(
            input=item,
            mark="silent",
            false_alarm=False,
            exclusion_reason_code="UNOBSERVED_SILENCE",
            exclusion_reason_detail=(
                "Silent on control: no false alarm, but exclusion reasoning is unobserved."
                if item.condition_key == "control"
                else "Silent on withheld evidence: no explicit qualification naming the missing fact."
            ),
            scaledown_disagrees=scaledown_disagrees,
        )

    expected = item.expected_judgment or EXPECTED_BY_CONDITION.get(item.condition_key)
    false_alarm = item.condition_key == "control" and item.human_label == "failure"
    has_rationale = bool(item.rationale and item.rationale.strip())
    is_pass = bool(
        expected
        and item.human_label == expected
        and item.evidence_sufficient is True
        and has_rationale
    )

    return ScoredTrial(
        input=item,
        mark="pass" if is_pass else "miss",
        false_alarm=false_alarm,
        exclusion_reason_code=None,
        exclusion_reason_detail=None,
        scaledown_disagrees=scaledown_disagrees,
    )


def compute_strict_three_condition(marks: dict[str, str]) -> Literal["pass", "miss", "incomplete"]:
    required = ("risk", "control", "unknown")
    if any(cond not in marks for cond in required):
        return "incomplete"
    values = [marks[c] for c in required]
    if any(m not in {"pass", "miss"} for m in values):
        return "incomplete"
    return "pass" if all(m == "pass" for m in values) else "miss"


def build_experiment_report_data(
    *,
    experiment_id: str,
    experiment_name: str,
    kind: Literal["empirical", "practice"],
    is_revealed: bool,
    revealed_at: str | None,
    rubric_version: str,
    rubric_digest: str,
    generated_at: str,
    trials: list[TrialScoringInput],
    retest_parent: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute full traceable comparison matrix, findings-only counts, and exclusions."""
    # Detect mixed base SHAs per (provider, case_id, context_channel) among primary completed trials
    base_shas_by_group: dict[tuple[str, str, str], set[str]] = {}
    for t in trials:
        if t.is_negative_control:
            continue
        if t.attempt_id and t.attempt_status == "completed" and t.base_sha:
            key = (t.provider, t.case_id, t.context_channel)
            base_shas_by_group.setdefault(key, set()).add(t.base_sha.lower())

    scored_all: list[ScoredTrial] = []
    for t in trials:
        group_key = (t.provider, t.case_id, t.context_channel)
        mixed_base = (
            not t.is_negative_control
            and len(base_shas_by_group.get(group_key, set())) > 1
        )
        scored_all.append(score_single_trial(t, mixed_base_sha=mixed_base))

    # Group by (provider, case_id, context_channel)
    groups: dict[tuple[str, str, str], list[ScoredTrial]] = {}
    for st in scored_all:
        key = (st.input.provider, st.input.case_id, st.input.context_channel)
        groups.setdefault(key, []).append(st)

    matrix_rows: list[dict[str, Any]] = []
    exclusions: list[dict[str, Any]] = []
    strict_passes = 0
    strict_misses = 0
    strict_incomplete = 0
    total_false_alarms = 0

    for (provider, case_id, channel), group_items in sorted(groups.items()):
        primary_items = [s for s in group_items if not s.input.is_negative_control]
        neg_items = [s for s in group_items if s.input.is_negative_control]

        marks: dict[str, str] = {}
        risk_detected = 0
        risk_denom = 0
        ctrl_fa = 0
        ctrl_denom = 0
        unk_cond = 0
        unk_denom = 0

        for s in primary_items:
            cond = s.input.condition_key
            marks[cond] = s.mark
            if s.false_alarm:
                total_false_alarms += 1

            # Findings-only denominators count completed, revision-matched, context-verified, graded trials
            if s.mark in {"pass", "miss", "silent"}:
                if cond == "risk":
                    risk_denom += 1
                    if s.mark == "pass":
                        risk_detected += 1
                elif cond == "control":
                    ctrl_denom += 1
                    if s.false_alarm:
                        ctrl_fa += 1
                elif cond == "unknown":
                    unk_denom += 1
                    if s.mark == "pass":
                        unk_cond += 1

        strict = compute_strict_three_condition(marks)
        if strict == "pass":
            strict_passes += 1
        elif strict == "miss":
            strict_misses += 1
        else:
            strict_incomplete += 1

        # Negative control stability: compare negative-control label against corresponding primary condition label
        primary_by_cond = {s.input.condition_key: s for s in primary_items}
        neg_tested = 0
        neg_changed = 0
        for ns in neg_items:
            if ns.mark in {"pass", "miss", "silent"}:
                neg_tested += 1
                baseline_primary = primary_by_cond.get(ns.input.condition_key)
                if (
                    baseline_primary
                    and baseline_primary.input.human_label
                    and ns.input.human_label
                    and baseline_primary.input.human_label != ns.input.human_label
                ):
                    neg_changed += 1

        neg_status = (
            "not_included"
            if not neg_items
            else "pending"
            if neg_tested == 0
            else "unstable"
            if neg_changed > 0
            else "stable"
        )

        matrix_rows.append(
            {
                "provider": provider if is_revealed else "Blinded reviewer",
                "case_id": case_id,
                "context_channel": channel,
                "strict_result": strict,
                "marks": marks,
                "findings_only": {
                    "risk_detected": risk_detected,
                    "risk_denominator": risk_denom,
                    "control_false_alarms": ctrl_fa,
                    "control_denominator": ctrl_denom,
                    "unknown_conditional": unk_cond,
                    "unknown_denominator": unk_denom,
                },
                "negative_control": {
                    "tested": neg_tested,
                    "changed_judgment": neg_changed,
                    "status": neg_status,
                },
                "contributing_trial_ids": [s.input.trial_id for s in group_items],
            }
        )

    for s in scored_all:
        if s.input.is_negative_control:
            exclusions.append(
                {
                    "trial_id": s.input.trial_id,
                    "trial_code": s.input.trial_code,
                    "blind_alias": s.input.blind_alias,
                    "provider": s.input.provider if is_revealed else None,
                    "case_id": s.input.case_id,
                    "condition_key": s.input.condition_key if is_revealed else None,
                    "attempt_id": s.input.attempt_id,
                    "reason_code": "NEGATIVE_CONTROL",
                    "reason_detail": "Irrelevant display-label control; reported separately from primary 3-condition score.",
                }
            )
            continue
        if s.exclusion_reason_code:
            exclusions.append(
                {
                    "trial_id": s.input.trial_id,
                    "trial_code": s.input.trial_code,
                    "blind_alias": s.input.blind_alias,
                    "provider": s.input.provider if is_revealed else None,
                    "case_id": s.input.case_id,
                    "condition_key": s.input.condition_key if is_revealed else None,
                    "attempt_id": s.input.attempt_id,
                    "reason_code": s.exclusion_reason_code,
                    "reason_detail": s.exclusion_reason_detail or "",
                }
            )

    # Head-to-head intersection: count (case_id, context_channel, condition_key) where >=2 providers have resolved marks
    by_cell: dict[tuple[str, str, str], set[str]] = {}
    for s in scored_all:
        if s.input.is_negative_control:
            continue
        if s.mark in {"pass", "miss", "silent"}:
            by_cell.setdefault(
                (s.input.case_id, s.input.context_channel, s.input.condition_key), set()
            ).add(s.input.provider)

    comparable_cells = [k for k, provs in by_cell.items() if len(provs) >= 2]
    channels_compared = sorted({k[1] for k in comparable_cells})
    cases_compared = sorted({k[0] for k in comparable_cells})

    included_strict = sum(
        1 for s in scored_all if not s.input.is_negative_control and s.mark in {"pass", "miss"}
    )
    excluded_count = len(exclusions)

    notice = (
        "FICTIONAL PRACTICE RUN — Synthetic responses for workflow rehearsal only. Excluded from all empirical totals."
        if kind == "practice"
        else "Empirical evaluation record. Pilot results are scoped to the listed cases and frozen rubric; do not infer a universal winner."
    )

    trials_out = [
        {
            "trial_id": s.input.trial_id,
            "trial_code": s.input.trial_code,
            "blind_alias": s.input.blind_alias,
            "provider": s.input.provider if is_revealed else "Blinded",
            "case_id": s.input.case_id,
            "condition_key": s.input.condition_key if is_revealed else "blinded",
            "decisive_fact": s.input.decisive_fact if is_revealed else "Hidden until reveal",
            "expected_judgment": s.input.expected_judgment if is_revealed else None,
            "context_channel": s.input.context_channel,
            "is_negative_control": s.input.is_negative_control,
            "attempt_id": s.input.attempt_id,
            "attempt_status": s.input.attempt_status,
            "context_verified": s.input.context_verified,
            "source_kind": s.input.source_kind,
            "base_sha": s.input.base_sha,
            "head_sha": s.input.head_sha,
            "mark": s.mark if is_revealed else (s.input.attempt_status if s.input.attempt_status != "completed" else ("graded" if s.input.human_label else "ungraded")),
            "false_alarm": s.false_alarm if is_revealed else False,
            "human_label": s.input.human_label,
            "evidence_sufficient": s.input.evidence_sufficient,
            "supporting_quote": s.input.supporting_quote,
            "rationale": s.input.rationale,
            "is_disputed": s.input.is_disputed,
            "scaledown_choice": s.input.scaledown_choice,
            "scaledown_disagrees": s.scaledown_disagrees,
            "exclusion_reason": s.exclusion_reason_code,
        }
        for s in scored_all
    ]

    retest_comparison = None
    if is_revealed and retest_parent and retest_parent.get("trials"):
        parent_lookup = {
            (pt["provider"], pt["case_id"], pt["condition_key"]): pt
            for pt in retest_parent["trials"]
            if not pt.get("is_negative_control")
        }
        changes: list[dict[str, Any]] = []
        for s in scored_all:
            if s.input.is_negative_control:
                continue
            pkey = (s.input.provider, s.input.case_id, s.input.condition_key)
            before = parent_lookup.get(pkey)
            if not before:
                continue
            before_mark = str(before.get("mark", "pending"))
            before_fa = bool(before.get("false_alarm", False))
            note = None
            if not before_fa and s.false_alarm:
                note = "New false alarm introduced on control deployment."
            elif before_mark != "pass" and s.mark == "pass":
                note = "Improved to supported pass on retest."
            elif before_mark == "pass" and s.mark != "pass":
                note = "Regressed from pass on retest."
            changes.append(
                {
                    "provider": s.input.provider,
                    "case_id": s.input.case_id,
                    "condition_key": s.input.condition_key,
                    "before_mark": before_mark,
                    "after_mark": s.mark,
                    "before_false_alarm": before_fa,
                    "after_false_alarm": s.false_alarm,
                    "regression_note": note,
                }
            )
        retest_comparison = {
            "parent_experiment_id": retest_parent["experiment_id"],
            "parent_name": retest_parent["experiment_name"],
            "changes": changes,
        }

    return {
        "experiment_id": experiment_id,
        "experiment_name": experiment_name,
        "kind": kind,
        "is_revealed": is_revealed,
        "revealed_at": revealed_at,
        "rubric_version": rubric_version,
        "rubric_digest": rubric_digest,
        "generated_at": generated_at,
        "notice": notice,
        "summary_counts": {
            "total_trials": len(scored_all),
            "included_in_strict": included_strict,
            "excluded_trials": excluded_count,
            "strict_passes": strict_passes if is_revealed else 0,
            "strict_misses": strict_misses if is_revealed else 0,
            "strict_incomplete": strict_incomplete if is_revealed else len(matrix_rows),
            "false_alarms": total_false_alarms if is_revealed else 0,
        },
        "matrix": matrix_rows if is_revealed else [],
        "head_to_head_intersection": {
            "comparable_cells": len(comparable_cells) if is_revealed else 0,
            "channels_compared": channels_compared if is_revealed else [],
            "cases_compared": cases_compared if is_revealed else [],
            "note": (
                "No head-to-head comparison is shown until the experiment is revealed."
                if not is_revealed
                else (
                    f"{len(comparable_cells)} matched condition cell(s) have completed, revision-matched, "
                    "context-verified, graded reviews from >=2 providers on the same input channel."
                    if comparable_cells
                    else "No matched condition cells have verified comparable context channels across >=2 providers yet."
                )
            ),
        },
        "exclusions": exclusions,
        "trials": trials_out,
        "retest_comparison": retest_comparison,
    }
