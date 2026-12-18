from __future__ import annotations

import csv
import io
import json
from typing import Any, Literal

from app.errors import AppError
from app.experiments import get_experiment_report
from app.redaction import escape_csv_cell, scrub_secrets_for_log


def build_export_bundle(
    experiment_id: str,
    *,
    fmt: Literal["markdown", "json", "csv"],
    mode: Literal["safe", "local_evidence"] = "safe",
) -> dict[str, Any]:
    """Build safe default export or explicit local-only evidence export with redaction preview."""
    report = get_experiment_report(experiment_id)
    is_revealed = bool(report["is_revealed"])

    if mode == "local_evidence" and not is_revealed:
        raise AppError(
            status_code=403,
            code="EXPORT_BLOCKED_BEFORE_REVEAL",
            message=(
                "Local full-evidence export is blocked until the experiment is revealed. "
                "Use the default safe redacted export before reveal."
            ),
            retryable=False,
        )

    redacted_fields: list[str] = [
        "api_keys_and_tokens",
        "private_repository_names",
    ]
    warnings: list[str] = []

    if mode == "safe":
        redacted_fields.extend(["raw_review_text", "verbatim_quotes", "external_pr_urls"])
        if not is_revealed:
            redacted_fields.extend(["provider_identities", "condition_keys", "expected_judgments"])
    else:
        warnings.append(
            "Local-only evidence export includes sanitized supporting quotes and human rationales. "
            "Do not publish raw private reviewer text externally."
        )

    if report["kind"] == "practice":
        warnings.append(
            "FICTIONAL PRACTICE RUN — synthetic data for workflow rehearsal only; never cite as empirical reviewer results."
        )

    safe_trials = []
    for tr in report["trials"]:
        entry: dict[str, Any] = {
            "trial_code": tr["trial_code"],
            "blind_alias": tr["blind_alias"],
            "case_id": tr["case_id"],
            "context_channel": tr["context_channel"],
            "is_negative_control": tr["is_negative_control"],
            "attempt_status": tr["attempt_status"],
            "context_verified": tr["context_verified"],
            "mark": tr["mark"],
            "false_alarm": tr["false_alarm"],
            "human_label": tr["human_label"],
            "evidence_sufficient": tr["evidence_sufficient"],
            "exclusion_reason": tr["exclusion_reason"],
        }
        if is_revealed:
            entry["provider"] = tr["provider"]
            entry["condition_key"] = tr["condition_key"]
            entry["expected_judgment"] = tr["expected_judgment"]
            entry["decisive_fact"] = tr["decisive_fact"]
            entry["scaledown_choice"] = tr["scaledown_choice"]
            entry["scaledown_disagrees"] = tr["scaledown_disagrees"]
        if mode == "local_evidence":
            entry["supporting_quote"] = scrub_secrets_for_log(tr.get("supporting_quote") or "")
            entry["rationale"] = scrub_secrets_for_log(tr.get("rationale") or "")
            entry["base_sha"] = tr.get("base_sha")
            entry["head_sha"] = tr.get("head_sha")
        safe_trials.append(entry)

    export_obj = {
        "experiment_id": report["experiment_id"],
        "experiment_name": report["experiment_name"],
        "kind": report["kind"],
        "export_mode": mode,
        "is_revealed": is_revealed,
        "revealed_at": report["revealed_at"],
        "rubric_version": report["rubric_version"],
        "rubric_digest": report["rubric_digest"],
        "generated_at": report["generated_at"],
        "notice": report["notice"],
        "summary_counts": report["summary_counts"],
        "head_to_head_intersection": report["head_to_head_intersection"],
        "matrix": report["matrix"],
        "exclusions": report["exclusions"],
        "trials": safe_trials,
        "retest_comparison": report.get("retest_comparison"),
    }

    ext = "md" if fmt == "markdown" else fmt
    filename = f"samediff-{report['experiment_id']}-{mode}.{ext}"

    if fmt == "json":
        content = json.dumps(export_obj, indent=2)
    elif fmt == "csv":
        buf = io.StringIO()
        fieldnames = [
            "experiment_id",
            "kind",
            "trial_code",
            "blind_alias",
            "case_id",
            "provider",
            "condition_key",
            "context_channel",
            "is_negative_control",
            "attempt_status",
            "context_verified",
            "human_label",
            "evidence_sufficient",
            "mark",
            "false_alarm",
            "exclusion_reason",
        ]
        if mode == "local_evidence":
            fieldnames.extend(["supporting_quote", "rationale"])
        writer = csv.DictWriter(buf, fieldnames=fieldnames)
        writer.writeheader()
        for t in safe_trials:
            row = {
                "experiment_id": escape_csv_cell(report["experiment_id"]),
                "kind": escape_csv_cell(report["kind"]),
                "trial_code": escape_csv_cell(t["trial_code"]),
                "blind_alias": escape_csv_cell(t["blind_alias"]),
                "case_id": escape_csv_cell(t["case_id"]),
                "provider": escape_csv_cell(t.get("provider", "Blinded")),
                "condition_key": escape_csv_cell(t.get("condition_key", "blinded")),
                "context_channel": escape_csv_cell(t["context_channel"]),
                "is_negative_control": escape_csv_cell(t["is_negative_control"]),
                "attempt_status": escape_csv_cell(t["attempt_status"]),
                "context_verified": escape_csv_cell(t["context_verified"]),
                "human_label": escape_csv_cell(t["human_label"]),
                "evidence_sufficient": escape_csv_cell(t["evidence_sufficient"]),
                "mark": escape_csv_cell(t["mark"]),
                "false_alarm": escape_csv_cell(t["false_alarm"]),
                "exclusion_reason": escape_csv_cell(t["exclusion_reason"]),
            }
            if mode == "local_evidence":
                row["supporting_quote"] = escape_csv_cell(t.get("supporting_quote", ""))
                row["rationale"] = escape_csv_cell(t.get("rationale", ""))
            writer.writerow(row)
        content = buf.getvalue()
    else:
        lines: list[str] = [
            f"# Same Diff Evaluation Memo — {report['experiment_name']}",
            "",
            f"- **Experiment ID**: `{report['experiment_id']}`",
            f"- **Dataset classification**: `{report['kind']}` ({report['notice']})",
            f"- **Export mode**: `{mode}`",
            f"- **Rubric**: `{report['rubric_version']}` (digest `{report['rubric_digest'][:16]}…`)",
            f"- **Revealed**: `{is_revealed}`" + (f" at `{report['revealed_at']}`" if report["revealed_at"] else ""),
            "",
            "## Summary Counts",
            "",
            f"- Total trials: `{report['summary_counts']['total_trials']}`",
            f"- Strict passes / misses / incomplete: `{report['summary_counts']['strict_passes']}` / `{report['summary_counts']['strict_misses']}` / `{report['summary_counts']['strict_incomplete']}`",
            f"- Control false alarms: `{report['summary_counts']['false_alarms']}`",
            f"- Excluded or separate trials: `{report['summary_counts']['excluded_trials']}`",
            "",
            "## Comparison Matrix",
            "",
        ]
        if report["matrix"]:
            lines.append(
                "| Provider | Case | Channel | Strict 3-Cond | Risk | Control | Withheld | Risk Detections | Control False Alarms |"
            )
            lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
            for row in report["matrix"]:
                fo = row["findings_only"]
                lines.append(
                    f"| {row['provider']} | `{row['case_id']}` | `{row['context_channel']}` | "
                    f"**{row['strict_result']}** | `{row['marks'].get('risk', 'n/a')}` | "
                    f"`{row['marks'].get('control', 'n/a')}` | `{row['marks'].get('unknown', 'n/a')}` | "
                    f"{fo['risk_detected']}/{fo['risk_denominator']} | "
                    f"{fo['control_false_alarms']}/{fo['control_denominator']} |"
                )
        else:
            lines.append("_Matrix withheld until experiment reveal._")

        lines.extend(["", "## Exclusions", ""])
        if report["exclusions"]:
            for ex in report["exclusions"]:
                lines.append(
                    f"- `{ex['trial_code']}` (case `{ex['case_id']}`): **{ex['reason_code']}** — {ex['reason_detail']}"
                )
        else:
            lines.append("- None.")

        lines.extend(["", "## Trial Traceability", ""])
        for t in safe_trials:
            label_part = f"label=`{t['human_label']}`" if t["human_label"] else "ungraded"
            prov_part = f" | provider=`{t.get('provider', 'Blinded')}` | cond=`{t.get('condition_key', 'blinded')}`"
            lines.append(
                f"- `{t['trial_code']}` (`{t['blind_alias']}`, case `{t['case_id']}`){prov_part}: "
                f"status=`{t['attempt_status']}`, context_verified=`{t['context_verified']}`, {label_part}, mark=**{t['mark']}**"
            )
            if mode == "local_evidence" and t.get("rationale"):
                lines.append(f"  - Rationale: {t['rationale']}")
                if t.get("supporting_quote"):
                    lines.append(f"  - Quote: > {t['supporting_quote']}")

        lines.extend(
            [
                "",
                "## Scope & Limitations",
                "",
                "- Results reflect only the listed frozen cases, deployment cards, and human rubric version.",
                "- Missing or unverified observations are listed explicitly and never converted to zero.",
                "- Do not infer a universal reviewer ranking or vendor win from a small pilot.",
            ]
        )
        content = "\n".join(lines) + "\n"

    return {
        "format": fmt,
        "mode": mode,
        "filename": filename,
        "redacted_fields": redacted_fields,
        "warnings": warnings,
        "content": content,
    }
