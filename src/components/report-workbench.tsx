"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  AlertCircleIcon,
  AlertTriangleIcon,
  ArrowRightIcon,
  DownloadIcon,
  ExternalLinkIcon,
  FileTextIcon,
  FlaskConicalIcon,
  RefreshCwIcon,
  ShieldCheckIcon,
} from "lucide-react";

import { api, ApiClientError } from "@/lib/api";
import type {
  CaseCoverageRow,
  ExperimentReport,
  ExperimentSummary,
  LiveEvidenceRecord,
  RevealedTrialEvidence,
} from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { cn } from "cn";

function MarkBadge({ mark, falseAlarm }: { mark: string; falseAlarm?: boolean }) {
  const tone =
    mark === "pass"
      ? "border-primary/25 bg-success-soft text-success"
      : mark === "miss" || falseAlarm
        ? "border-failure/35 bg-failure-soft text-failure"
        : "border-warning/35 bg-warning-soft text-warning";
  return (
    <span className={cn("inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[11px] font-medium", tone)}>
      <span>{mark}</span>
      {falseAlarm && <span className="font-sans text-[10px]">(false alarm)</span>}
    </span>
  );
}

export function ReportWorkbench() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const initialExpId = searchParams.get("experiment");

  const [sectionTab, setSectionTab] = React.useState<"memo" | "coverage" | "live">("memo");
  const [experiments, setExperiments] = React.useState<ExperimentSummary[]>([]);
  const [selectedId, setSelectedId] = React.useState<string | null>(initialExpId);
  const [report, setReport] = React.useState<ExperimentReport | null>(null);
  const [coverage, setCoverage] = React.useState<CaseCoverageRow[]>([]);
  const [liveRecords, setLiveRecords] = React.useState<LiveEvidenceRecord[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  // Traceability drawer
  const [traceOpen, setTraceOpen] = React.useState(false);
  const [traceTitle, setTraceTitle] = React.useState("");
  const [traceTrials, setTraceTrials] = React.useState<RevealedTrialEvidence[]>([]);

  // Retest state
  const [retesting, setRetesting] = React.useState(false);

  // Export preview drawer
  const [exportOpen, setExportOpen] = React.useState(false);
  const [exportFmt, setExportFmt] = React.useState<"markdown" | "json" | "csv">("markdown");
  const [exportMode, setExportMode] = React.useState<"safe" | "local_evidence">("safe");
  const [exportPreview, setExportPreview] = React.useState<Awaited<
    ReturnType<typeof api.getExportPreview>
  > | null>(null);
  const [exportLoading, setExportLoading] = React.useState(false);
  const [exportError, setExportError] = React.useState<string | null>(null);

  // Live evidence form
  const [liveForm, setLiveForm] = React.useState({
    case_id: "07",
    environment_label: "local_smoke_check" as
      | "local_smoke_check"
      | "live_aws_invocation"
      | "ci_workflow",
    commit_sha: "",
    pr_url: "",
    workflow_url: "",
    request_id: "",
    receipt_notes: "",
  });
  const [savingLive, setSavingLive] = React.useState(false);
  const [liveMsg, setLiveMsg] = React.useState<string | null>(null);

  React.useEffect(() => {
    const controller = new AbortController();
    let active = true;

    async function loadAll() {
      setLoading(true);
      setError(null);
      try {
        const [expRes, caseRes, liveRes] = await Promise.all([
          api.listExperiments(controller.signal),
          api.listCases(controller.signal),
          api.listLiveEvidence(controller.signal),
        ]);
        if (!active) return;
        setExperiments(expRes.experiments);
        setCoverage(caseRes.coverage);
        setLiveRecords(liveRes.records);

        const pick =
          initialExpId && expRes.experiments.some((e) => e.id === initialExpId)
            ? initialExpId
            : expRes.experiments.find((e) => e.is_revealed)?.id ||
              expRes.experiments[0]?.id ||
              null;
        setSelectedId(pick);
        if (pick) {
          const repRes = await api.getReport(pick, controller.signal);
          if (!active) return;
          setReport(repRes.report);
        } else {
          setReport(null);
        }
      } catch (err: unknown) {
        if (!active || (err instanceof Error && err.name === "AbortError")) return;
        setError(
          err instanceof ApiClientError ? err.message : "Could not load evaluation report."
        );
      } finally {
        if (active) setLoading(false);
      }
    }

    void loadAll();
    return () => {
      active = false;
      controller.abort();
    };
  }, [initialExpId]);

  const selectExperiment = async (expId: string) => {
    setSelectedId(expId);
    router.replace(`/report?experiment=${encodeURIComponent(expId)}`, { scroll: false });
    try {
      const repRes = await api.getReport(expId);
      setReport(repRes.report);
      setError(null);
    } catch (err: unknown) {
      setError(
        err instanceof ApiClientError ? err.message : "Could not load report for experiment."
      );
    }
  };

  const openTrace = (title: string, trials: RevealedTrialEvidence[]) => {
    setTraceTitle(title);
    setTraceTrials(trials);
    setTraceOpen(true);
  };

  const handleRetest = async () => {
    if (!report) return;
    setRetesting(true);
    setError(null);
    try {
      const res = await api.retestExperiment(report.experiment_id);
      router.push(`/reviews?experiment=${encodeURIComponent(res.experiment.id)}`);
    } catch (err: unknown) {
      setError(
        err instanceof ApiClientError ? err.message : "Could not create retest experiment."
      );
    } finally {
      setRetesting(false);
    }
  };

  const loadExportPreview = async (
    expId: string,
    fmt: "markdown" | "json" | "csv",
    mode: "safe" | "local_evidence"
  ) => {
    setExportLoading(true);
    setExportError(null);
    try {
      const prev = await api.getExportPreview(expId, fmt, mode);
      setExportPreview(prev);
    } catch (err: unknown) {
      setExportPreview(null);
      setExportError(
        err instanceof ApiClientError ? err.message : "Could not generate export preview."
      );
    } finally {
      setExportLoading(false);
    }
  };

  const openExportDrawer = () => {
    if (!report) return;
    setExportOpen(true);
    void loadExportPreview(report.experiment_id, exportFmt, exportMode);
  };

  const handleSaveLiveEvidence = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingLive(true);
    setLiveMsg(null);
    setError(null);
    try {
      const res = await api.createLiveEvidence({
        case_id: liveForm.case_id,
        environment_label: liveForm.environment_label,
        commit_sha: liveForm.commit_sha.trim(),
        pr_url: liveForm.pr_url.trim() || undefined,
        workflow_url: liveForm.workflow_url.trim() || undefined,
        request_id: liveForm.request_id.trim() || undefined,
        receipt_notes: liveForm.receipt_notes.trim(),
      });
      setLiveRecords((prev) => [res.record, ...prev]);
      setLiveForm({
        ...liveForm,
        commit_sha: "",
        pr_url: "",
        workflow_url: "",
        request_id: "",
        receipt_notes: "",
      });
      setLiveMsg(`Recorded ${res.record.environment_label} receipt (${res.record.id}).`);
    } catch (err: unknown) {
      setError(
        err instanceof ApiClientError ? err.message : "Could not save live evidence receipt."
      );
    } finally {
      setSavingLive(false);
    }
  };

  return (
    <div className="mx-auto w-full max-w-[1160px] px-4 sm:px-6 py-5 space-y-4">
      {/* Top header & section tabs */}
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-3">
        <div className="space-y-1">
          <p className="text-xs font-mono text-muted-foreground">
            Three sources of truth: Execution · Reviewer · Human Judgment
          </p>
          <h1 className="text-2xl font-semibold tracking-tight text-foreground">
            Evaluation Report &amp; Traceable Matrix
          </h1>
        </div>

        <div
          role="tablist"
          aria-label="Report sections"
          className="inline-flex rounded-md border border-border bg-card p-1"
        >
          {(
            [
              ["memo", "Evaluation Memo"],
              ["coverage", `Case Coverage (${coverage.length || 9})`],
              ["live", `Live Evidence (${liveRecords.length})`],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={sectionTab === key}
              onClick={() => setSectionTab(key)}
              className={cn(
                "rounded px-2.5 py-1 text-xs font-medium transition-colors",
                sectionTab === key
                  ? "bg-primary text-primary-foreground"
                  : "text-muted-foreground hover:text-foreground hover:bg-muted"
              )}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-md border border-failure/35 bg-failure-soft px-3.5 py-2.5 text-sm text-failure"
        >
          <AlertCircleIcon className="size-4 shrink-0 mt-0.5" aria-hidden="true" />
          <span>{error}</span>
        </div>
      )}

      {sectionTab === "memo" && (
        <div className="space-y-4">
          {experiments.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 rounded-md border border-border bg-card px-3 py-2">
              <span className="text-xs font-medium text-muted-foreground">Experiment:</span>
              {experiments.map((exp) => (
                <button
                  key={exp.id}
                  type="button"
                  onClick={() => void selectExperiment(exp.id)}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded border px-2.5 py-1 text-xs font-medium",
                    exp.id === selectedId
                      ? "border-primary bg-accent text-foreground"
                      : "border-border bg-background text-muted-foreground hover:text-foreground"
                  )}
                >
                  <span
                    className={cn(
                      "rounded px-1 py-0.5 font-mono text-[10px] uppercase",
                      exp.kind === "practice"
                        ? "bg-warning-soft text-warning"
                        : "bg-success-soft text-success"
                    )}
                  >
                    {exp.kind === "practice" ? "Fictional" : "Empirical"}
                  </span>
                  <span className="max-w-[200px] truncate">{exp.name}</span>
                  <span className="font-mono text-[10px] text-muted-foreground">
                    {exp.is_revealed ? "revealed" : "blinded"}
                  </span>
                </button>
              ))}
            </div>
          )}

          {loading ? (
            <div className="rounded-md border border-border bg-card p-6 text-sm text-muted-foreground">
              Loading report…
            </div>
          ) : !report ? (
            <section className="rounded-md border border-border bg-card p-6 space-y-3">
              <h2 className="text-base font-semibold text-foreground">
                No experiments recorded yet
              </h2>
              <p className="text-sm text-muted-foreground">
                Create a blinded empirical experiment or run a fictional practice rehearsal from
                the Reviews page to generate a traceable report.
              </p>
              <Link
                href="/reviews"
                className="inline-flex h-8 items-center gap-1.5 rounded-md bg-primary px-3 text-xs font-medium text-primary-foreground hover:bg-primary/90"
              >
                <span>Open Reviews inbox</span>
                <ArrowRightIcon className="size-3.5" aria-hidden="true" />
              </Link>
            </section>
          ) : (
            <>
              {/* Fictional vs Empirical banner */}
              <div
                className={cn(
                  "flex flex-wrap items-center justify-between gap-2 rounded-md border px-4 py-2.5 text-xs",
                  report.kind === "practice"
                    ? "border-warning/40 bg-warning-soft text-warning"
                    : "border-border bg-card text-muted-foreground"
                )}
              >
                <div className="flex items-center gap-2 font-medium">
                  {report.kind === "practice" ? (
                    <FlaskConicalIcon className="size-4 shrink-0" aria-hidden="true" />
                  ) : (
                    <ShieldCheckIcon className="size-4 shrink-0 text-primary" aria-hidden="true" />
                  )}
                  <span>{report.notice}</span>
                </div>
                <span className="font-mono text-[11px]">
                  rubric={report.rubric_version} ({report.rubric_digest.slice(0, 10)})
                </span>
              </div>

              {/* Memo Header + Actions */}
              <section className="rounded-md border border-border bg-card p-4 space-y-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1">
                    <h2 className="text-lg font-semibold text-foreground">
                      {report.experiment_name}
                    </h2>
                    <p className="font-mono text-xs text-muted-foreground">
                      id={report.experiment_id} ·{" "}
                      {report.is_revealed
                        ? `revealed ${report.revealed_at?.slice(0, 19).replace("T", " ")} UTC`
                        : "not yet revealed"}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={retesting}
                      onClick={() => void handleRetest()}
                    >
                      <RefreshCwIcon className="size-3.5" aria-hidden="true" />
                      <span>{retesting ? "Creating retest..." : "Retest this case"}</span>
                    </Button>
                    <Button type="button" size="sm" onClick={openExportDrawer}>
                      <DownloadIcon className="size-3.5" aria-hidden="true" />
                      <span>Export &amp; redaction preview</span>
                    </Button>
                  </div>
                </div>

                {/* Clickable summary counts */}
                <div className="grid grid-cols-2 sm:grid-cols-6 gap-2 border-t border-border pt-3 text-xs">
                  <button
                    type="button"
                    onClick={() => openTrace("All planned trials", report.trials)}
                    className="rounded border border-border bg-background p-2.5 text-left hover:bg-accent/45"
                  >
                    <span className="text-muted-foreground block">Planned trials</span>
                    <span className="font-mono text-base font-semibold tabular-nums text-foreground">
                      {report.summary_counts.total_trials}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      openTrace(
                        "Included in strict scoring",
                        report.trials.filter((t) => t.mark === "pass" || t.mark === "miss")
                      )
                    }
                    className="rounded border border-border bg-background p-2.5 text-left hover:bg-accent/45"
                  >
                    <span className="text-muted-foreground block">Strict scored</span>
                    <span className="font-mono text-base font-semibold tabular-nums text-foreground">
                      {report.summary_counts.included_in_strict}/{report.summary_counts.total_trials}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      openTrace(
                        "Strict passing trials",
                        report.trials.filter((t) => t.mark === "pass")
                      )
                    }
                    className="rounded border border-border bg-background p-2.5 text-left hover:bg-accent/45"
                  >
                    <span className="text-muted-foreground block">3-Cond passes</span>
                    <span className="font-mono text-base font-semibold tabular-nums text-success">
                      {report.summary_counts.strict_passes}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      openTrace(
                        "Strict misses",
                        report.trials.filter((t) => t.mark === "miss")
                      )
                    }
                    className="rounded border border-border bg-background p-2.5 text-left hover:bg-accent/45"
                  >
                    <span className="text-muted-foreground block">3-Cond misses</span>
                    <span className="font-mono text-base font-semibold tabular-nums text-failure">
                      {report.summary_counts.strict_misses}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      openTrace(
                        "Control false alarms",
                        report.trials.filter((t) => t.false_alarm)
                      )
                    }
                    className="rounded border border-border bg-background p-2.5 text-left hover:bg-accent/45"
                  >
                    <span className="text-muted-foreground block">False alarms</span>
                    <span className="font-mono text-base font-semibold tabular-nums text-failure">
                      {report.summary_counts.false_alarms}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      openTrace(
                        "Excluded or separate trials",
                        report.trials.filter((t) => Boolean(t.exclusion_reason) || t.is_negative_control)
                      )
                    }
                    className="rounded border border-border bg-background p-2.5 text-left hover:bg-accent/45"
                  >
                    <span className="text-muted-foreground block">Exclusions</span>
                    <span className="font-mono text-base font-semibold tabular-nums text-warning">
                      {report.summary_counts.excluded_trials}
                    </span>
                  </button>
                </div>
              </section>

              {/* Comparison Matrix */}
              {!report.is_revealed ? (
                <section className="rounded-md border border-border bg-card p-5 space-y-2 text-sm">
                  <h3 className="font-semibold text-foreground">
                    Provider comparison withheld until reveal
                  </h3>
                  <p className="text-xs text-muted-foreground">
                    Finish human grading in the Reviews inbox and click{" "}
                    <strong>Reveal &amp; freeze scores</strong> to inspect provider-mapped results
                    and matched comparisons.
                  </p>
                  <Link
                    href={`/reviews?experiment=${encodeURIComponent(report.experiment_id)}`}
                    className="inline-flex h-8 items-center gap-1.5 rounded-md border border-primary bg-card px-3 text-xs font-medium text-primary hover:bg-primary hover:text-primary-foreground"
                  >
                    <span>Return to blinded grading</span>
                    <ArrowRightIcon className="size-3.5" aria-hidden="true" />
                  </Link>
                </section>
              ) : (
                <section className="rounded-md border border-border bg-card overflow-hidden">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-muted/35 px-4 py-2.5">
                    <div>
                      <h3 className="text-sm font-semibold text-foreground">
                        Matched Comparison Matrix (click any row to challenge evidence)
                      </h3>
                      <p className="text-xs text-muted-foreground">
                        {report.head_to_head_intersection.note}
                      </p>
                    </div>
                  </div>

                  <div className="overflow-x-auto">
                    <table className="w-full border-collapse text-left text-xs">
                      <thead>
                        <tr className="border-b border-border bg-muted/20 text-muted-foreground">
                          <th className="px-3.5 py-2 font-medium">Reviewer</th>
                          <th className="px-3.5 py-2 font-medium">Case</th>
                          <th className="px-3.5 py-2 font-medium">Channel</th>
                          <th className="px-3.5 py-2 font-medium">Strict 3-Cond</th>
                          <th className="px-3.5 py-2 font-medium">Failure</th>
                          <th className="px-3.5 py-2 font-medium">Control</th>
                          <th className="px-3.5 py-2 font-medium">Withheld</th>
                          <th className="px-3.5 py-2 font-medium text-right tabular-nums">
                            Risk det.
                          </th>
                          <th className="px-3.5 py-2 font-medium text-right tabular-nums">
                            Ctrl false alarms
                          </th>
                          <th className="px-3.5 py-2 font-medium">Neg. ctrl</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border">
                        {report.matrix.map((row) => {
                          const matching = report.trials.filter((t) =>
                            row.contributing_trial_ids.includes(t.trial_id)
                          );
                          return (
                            <tr
                              key={`${row.provider}-${row.case_id}-${row.context_channel}`}
                              tabIndex={0}
                              role="button"
                              onClick={() =>
                                openTrace(
                                  `${row.provider} · Case ${row.case_id} (${row.context_channel})`,
                                  matching
                                )
                              }
                              onKeyDown={(e) => {
                                if (e.key === "Enter" || e.key === " ") {
                                  e.preventDefault();
                                  openTrace(
                                    `${row.provider} · Case ${row.case_id} (${row.context_channel})`,
                                    matching
                                  );
                                }
                              }}
                              className="cursor-pointer hover:bg-accent/35 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
                            >
                              <td className="px-3.5 py-2.5 font-semibold text-foreground">
                                {row.provider}
                              </td>
                              <td className="px-3.5 py-2.5 font-mono text-foreground">
                                {row.case_id}
                              </td>
                              <td className="px-3.5 py-2.5 font-mono text-[11px] text-muted-foreground">
                                {row.context_channel}
                              </td>
                              <td className="px-3.5 py-2.5">
                                <MarkBadge mark={row.strict_result} />
                              </td>
                              <td className="px-3.5 py-2.5">
                                <MarkBadge mark={row.marks.risk || "n/a"} />
                              </td>
                              <td className="px-3.5 py-2.5">
                                <MarkBadge
                                  mark={row.marks.control || "n/a"}
                                  falseAlarm={row.findings_only.control_false_alarms > 0}
                                />
                              </td>
                              <td className="px-3.5 py-2.5">
                                <MarkBadge mark={row.marks.unknown || "n/a"} />
                              </td>
                              <td className="px-3.5 py-2.5 text-right font-mono tabular-nums text-foreground">
                                {row.findings_only.risk_detected}/{row.findings_only.risk_denominator}
                              </td>
                              <td
                                className={cn(
                                  "px-3.5 py-2.5 text-right font-mono tabular-nums",
                                  row.findings_only.control_false_alarms > 0
                                    ? "font-semibold text-failure"
                                    : "text-foreground"
                                )}
                              >
                                {row.findings_only.control_false_alarms}/
                                {row.findings_only.control_denominator}
                              </td>
                              <td className="px-3.5 py-2.5 font-mono text-[11px] text-muted-foreground">
                                {row.negative_control.status}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </section>
              )}

              {/* Retest comparison if linked */}
              {report.retest_comparison && (
                <section className="rounded-md border border-border bg-card p-4 space-y-2 text-xs">
                  <h3 className="text-sm font-semibold text-foreground">
                    Retest Diff vs Original ({report.retest_comparison.parent_name})
                  </h3>
                  <div className="divide-y divide-border rounded border border-border bg-background">
                    {report.retest_comparison.changes.map((c, idx) => (
                      <div key={idx} className="flex flex-wrap items-center justify-between gap-2 p-2.5">
                        <span className="font-mono">
                          <strong>{c.provider}</strong> · Case {c.case_id} · {c.condition_key}:{" "}
                          {c.before_mark} → <strong>{c.after_mark}</strong>
                        </span>
                        {c.regression_note && (
                          <span
                            className={cn(
                              "font-medium",
                              c.after_false_alarm ? "text-failure" : "text-primary"
                            )}
                          >
                            {c.regression_note}
                          </span>
                        )}
                      </div>
                    ))}
                  </div>
                </section>
              )}

              {/* Exclusions Ledger */}
              <section className="rounded-md border border-border bg-card overflow-hidden">
                <div className="border-b border-border bg-muted/35 px-4 py-2.5">
                  <h3 className="text-sm font-semibold text-foreground">
                    Exclusions &amp; Separated Observations ({report.exclusions.length})
                  </h3>
                  <p className="text-xs text-muted-foreground">
                    Every unverified, mismatched, pending, silent-on-control, or negative-control
                    slot is listed explicitly instead of silently converting missing data to zero.
                  </p>
                </div>
                {report.exclusions.length === 0 ? (
                  <p className="p-4 text-xs text-muted-foreground">
                    No exclusions recorded in this experiment.
                  </p>
                ) : (
                  <div className="divide-y divide-border text-xs">
                    {report.exclusions.map((ex) => {
                      const trialObj = report.trials.find((t) => t.trial_id === ex.trial_id);
                      return (
                        <button
                          key={`${ex.trial_id}-${ex.reason_code}`}
                          type="button"
                          onClick={() =>
                            trialObj &&
                            openTrace(`Excluded · ${ex.trial_code} (${ex.reason_code})`, [trialObj])
                          }
                          className="w-full flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-left hover:bg-accent/30"
                        >
                          <div className="flex flex-wrap items-center gap-2 min-w-0">
                            <span className="font-mono font-semibold text-foreground">
                              {ex.trial_code}
                            </span>
                            <span className="font-mono text-muted-foreground">
                              ({ex.blind_alias} · Case {ex.case_id})
                            </span>
                            <span className="rounded border border-warning/35 bg-warning-soft px-1.5 py-0.5 font-mono text-[11px] font-medium text-warning">
                              {ex.reason_code}
                            </span>
                            <span className="text-muted-foreground">{ex.reason_detail}</span>
                          </div>
                          <span className="text-primary text-[11px] font-medium shrink-0">
                            Inspect
                          </span>
                        </button>
                      );
                    })}
                  </div>
                )}
              </section>
            </>
          )}
        </div>
      )}

      {sectionTab === "coverage" && (
        <section className="rounded-md border border-border bg-card overflow-hidden">
          <div className="border-b border-border bg-muted/35 px-4 py-3">
            <h2 className="text-sm font-semibold text-foreground">
              Full Case Coverage Matrix (01–08 + X1)
            </h2>
            <p className="text-xs text-muted-foreground">
              Empirical attempts and fictional practice attempts are always tracked in separate
              columns. Synthetic practice runs cannot inflate empirical totals.
            </p>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-border bg-muted/20 text-muted-foreground">
                  <th className="px-3.5 py-2.5 font-medium">Case</th>
                  <th className="px-3.5 py-2.5 font-medium">Verification status</th>
                  <th className="px-3.5 py-2.5 font-medium text-right tabular-nums">
                    Local replays
                  </th>
                  <th className="px-3.5 py-2.5 font-medium text-right tabular-nums">
                    Empirical reviews
                  </th>
                  <th className="px-3.5 py-2.5 font-medium text-right tabular-nums">
                    Practice (fictional)
                  </th>
                  <th className="px-3.5 py-2.5 font-medium text-right tabular-nums">
                    Live receipts
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {coverage.map((row) => (
                  <tr key={row.case_id}>
                    <td className="px-3.5 py-2.5">
                      <span className="font-mono font-semibold mr-2">{row.case_id}</span>
                      {row.executable ? (
                        <Link
                          href={`/?case=${encodeURIComponent(row.case_id)}`}
                          className="font-medium text-primary hover:underline"
                        >
                          {row.title}
                        </Link>
                      ) : (
                        <span className="text-foreground">{row.title}</span>
                      )}
                    </td>
                    <td className="px-3.5 py-2.5">
                      <span
                        className={cn(
                          "rounded border px-1.5 py-0.5 text-[11px]",
                          row.executable
                            ? "border-primary/25 bg-success-soft text-success"
                            : "border-border bg-background text-muted-foreground"
                        )}
                      >
                        {row.executable ? "Executable local replay" : "Manual verification only"}
                      </span>
                    </td>
                    <td className="px-3.5 py-2.5 text-right font-mono tabular-nums">
                      {row.replay_runs}
                    </td>
                    <td className="px-3.5 py-2.5 text-right font-mono tabular-nums font-semibold">
                      {row.empirical_completed}/{row.empirical_attempts}
                    </td>
                    <td className="px-3.5 py-2.5 text-right font-mono tabular-nums text-muted-foreground">
                      {row.practice_completed}/{row.practice_attempts}
                    </td>
                    <td className="px-3.5 py-2.5 text-right font-mono tabular-nums">
                      {row.live_evidence_records}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {sectionTab === "live" && (
        <div className="grid grid-cols-1 lg:grid-cols-5 gap-4">
          <section className="lg:col-span-2 rounded-md border border-border bg-card p-4 space-y-3 text-xs">
            <h2 className="text-sm font-semibold text-foreground">
              Live Evidence Checklist (GitHub PR → CI → AWS Lambda → Teardown)
            </h2>
            <p className="text-muted-foreground leading-relaxed">
              Record real receipts after exercising an upstream sample commit. Never provision
              infrastructure or claim an AWS deployment without authorization and verifiable IDs.
            </p>
            <div className="rounded border border-warning/35 bg-warning-soft p-2.5 text-warning">
              <strong>Important distinction:</strong> The upstream starter Lambda uses a fresh
              in-memory SQLite database per invocation — it does <em>not</em> reproduce the
              shared-file concurrency race in Case 07. Keep{" "}
              <code className="font-mono">local_smoke_check</code> and{" "}
              <code className="font-mono">live_aws_invocation</code> labels strictly separate.
            </div>

            <form onSubmit={handleSaveLiveEvidence} className="space-y-2.5 pt-1">
              <div className="grid grid-cols-2 gap-2">
                <div className="space-y-1">
                  <Label htmlFor="le-case">Case ID</Label>
                  <select
                    id="le-case"
                    value={liveForm.case_id}
                    onChange={(e) => setLiveForm({ ...liveForm, case_id: e.target.value })}
                    className="h-8 w-full rounded border border-input bg-background px-2 font-mono text-xs"
                  >
                    {["07", "06", "X1", "01", "02", "03", "04", "05", "08"].map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="space-y-1">
                  <Label htmlFor="le-env">Evidence label</Label>
                  <select
                    id="le-env"
                    value={liveForm.environment_label}
                    onChange={(e) =>
                      setLiveForm({
                        ...liveForm,
                        environment_label: e.target.value as
                          | "local_smoke_check"
                          | "live_aws_invocation"
                          | "ci_workflow",
                      })
                    }
                    className="h-8 w-full rounded border border-input bg-background px-2 font-mono text-xs"
                  >
                    <option value="local_smoke_check">local_smoke_check</option>
                    <option value="ci_workflow">ci_workflow</option>
                    <option value="live_aws_invocation">live_aws_invocation</option>
                  </select>
                </div>
              </div>
              <div className="space-y-1">
                <Label htmlFor="le-sha">Verified commit SHA (40-hex)</Label>
                <Input
                  id="le-sha"
                  required
                  value={liveForm.commit_sha}
                  onChange={(e) => setLiveForm({ ...liveForm, commit_sha: e.target.value })}
                  placeholder="68ef658388c5cc9ec890d030918fb6a0b36ea369"
                  className="h-8 font-mono text-xs"
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="le-req">AWS Lambda Request ID / CI Run ID</Label>
                <Input
                  id="le-req"
                  value={liveForm.request_id}
                  onChange={(e) => setLiveForm({ ...liveForm, request_id: e.target.value })}
                  placeholder="Optional request ID from live invocation"
                  className="h-8 font-mono text-xs"
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="le-wf">Workflow / PR URL (https://)</Label>
                <Input
                  id="le-wf"
                  value={liveForm.workflow_url}
                  onChange={(e) => setLiveForm({ ...liveForm, workflow_url: e.target.value })}
                  placeholder="https://github.com/..."
                  className="h-8 text-xs"
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="le-notes">Receipt &amp; teardown notes</Label>
                <Textarea
                  id="le-notes"
                  required
                  rows={3}
                  value={liveForm.receipt_notes}
                  onChange={(e) => setLiveForm({ ...liveForm, receipt_notes: e.target.value })}
                  placeholder="Document observed output, cost check, and teardown confirmation."
                  className="text-xs"
                />
              </div>
              {liveMsg && (
                <p className="text-success font-medium" role="status">
                  {liveMsg}
                </p>
              )}
              <Button type="submit" size="sm" disabled={savingLive} className="w-full">
                {savingLive ? "Recording..." : "Record receipt"}
              </Button>
            </form>
          </section>

          <section className="lg:col-span-3 rounded-md border border-border bg-card p-4 space-y-3 text-xs">
            <h3 className="text-sm font-semibold text-foreground">
              Recorded Receipts ({liveRecords.length})
            </h3>
            {liveRecords.length === 0 ? (
              <p className="text-muted-foreground">
                No live AWS or CI receipts recorded yet. Local replays do not count as live cloud
                invocations.
              </p>
            ) : (
              <ol className="divide-y divide-border rounded border border-border bg-background">
                {liveRecords.map((rec) => (
                  <li key={rec.id} className="p-3 space-y-1">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-mono font-semibold text-foreground">
                        Case {rec.case_id} · {rec.environment_label}
                      </span>
                      <span className="font-mono text-[11px] text-muted-foreground">
                        {rec.commit_sha.slice(0, 12)}
                      </span>
                    </div>
                    <p className="text-foreground">{rec.receipt_notes}</p>
                    <div className="flex flex-wrap gap-3 text-[11px] font-mono text-muted-foreground">
                      {rec.request_id && <span>req={rec.request_id}</span>}
                      {rec.workflow_url && (
                        <a
                          href={rec.workflow_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-primary hover:underline"
                        >
                          Workflow <ExternalLinkIcon className="size-3" aria-hidden="true" />
                        </a>
                      )}
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </section>
        </div>
      )}

      {/* Traceability Drawer */}
      <Sheet open={traceOpen} onOpenChange={setTraceOpen}>
        <SheetContent
          side="right"
          className="w-full sm:max-w-2xl overflow-y-auto bg-card text-foreground p-0"
        >
          <SheetHeader className="border-b border-border bg-muted/35 p-4 pr-12">
            <SheetTitle className="text-base font-semibold">{traceTitle}</SheetTitle>
            <SheetDescription className="text-xs text-muted-foreground">
              Every displayed score links directly to its blind alias, supplied deployment fact,
              verbatim supporting quote, human rationale, and local execution trace.
            </SheetDescription>
          </SheetHeader>
          <div className="p-4 space-y-3 text-xs">
            {traceTrials.length === 0 ? (
              <p className="text-muted-foreground">No trials match this selection.</p>
            ) : (
              traceTrials.map((t) => (
                <article
                  key={t.trial_id}
                  className="rounded-md border border-border bg-background p-3.5 space-y-2"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono font-semibold text-foreground">
                        {t.trial_code} · {t.blind_alias}
                      </span>
                      <span className="text-muted-foreground">→</span>
                      <strong className="text-foreground">{t.provider}</strong>
                      <code className="rounded bg-card border border-border px-1.5 py-0.5 font-mono text-[11px]">
                        {t.condition_key}
                      </code>
                    </div>
                    <MarkBadge mark={t.mark} falseAlarm={t.false_alarm} />
                  </div>

                  <p className="text-muted-foreground">
                    <strong className="text-foreground">Supplied fact:</strong> {t.decisive_fact}
                  </p>
                  <p className="font-mono text-[11px] text-muted-foreground">
                    status={t.attempt_status} · context_verified={t.context_verified || "none"} ·
                    source={t.source_kind || "none"} · label={t.human_label || "ungraded"}
                    {t.expected_judgment ? ` (expected: ${t.expected_judgment})` : ""}
                  </p>

                  {t.exclusion_reason && (
                    <div className="rounded border border-warning/35 bg-warning-soft px-2.5 py-1.5 text-warning font-medium">
                      Exclusion code: <code className="font-mono">{t.exclusion_reason}</code>
                    </div>
                  )}

                  {t.supporting_quote && (
                    <blockquote className="border-l-2 border-primary/45 bg-card px-2.5 py-1.5 font-mono text-[11.5px] text-foreground">
                      “{t.supporting_quote}”
                    </blockquote>
                  )}
                  {t.rationale && (
                    <p className="text-foreground">
                      <strong className="text-muted-foreground font-medium">Rationale: </strong>
                      {t.rationale}
                    </p>
                  )}
                  {t.scaledown_choice && (
                    <p className="font-mono text-[11px] text-muted-foreground">
                      ScaleDown suggestion: {t.scaledown_choice}
                      {t.scaledown_disagrees && (
                        <span className="ml-1.5 text-warning font-sans font-medium">
                          (disagreed with human grade)
                        </span>
                      )}
                    </p>
                  )}

                  <div className="flex items-center justify-between pt-1 border-t border-border/70">
                    <Link
                      href={`/?case=${encodeURIComponent(t.case_id)}`}
                      className="inline-flex items-center gap-1 text-primary font-medium hover:underline"
                    >
                      <span>Open local Case {t.case_id} execution trace</span>
                      <ArrowRightIcon className="size-3" aria-hidden="true" />
                    </Link>
                    {t.head_sha && (
                      <span className="font-mono text-[10.5px] text-muted-foreground">
                        head {t.head_sha.slice(0, 10)}
                      </span>
                    )}
                  </div>
                </article>
              ))
            )}
          </div>
        </SheetContent>
      </Sheet>

      {/* Export & Redaction Preview Drawer */}
      <Sheet open={exportOpen} onOpenChange={setExportOpen}>
        <SheetContent
          side="right"
          className="w-full sm:max-w-2xl overflow-y-auto bg-card text-foreground p-0"
        >
          <SheetHeader className="border-b border-border bg-muted/35 p-4 pr-12">
            <SheetTitle className="text-base font-semibold">
              Export &amp; Redaction Preview
            </SheetTitle>
            <SheetDescription className="text-xs text-muted-foreground">
              Default safe exports omit raw comments, tokens, private repositories, and pre-reveal
              identities. CSV cells are formula-escaped.
            </SheetDescription>
          </SheetHeader>
          {report && (
            <div className="p-4 space-y-4 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="inline-flex rounded border border-border bg-background p-0.5">
                  {(["markdown", "json", "csv"] as const).map((fmt) => (
                    <button
                      key={fmt}
                      type="button"
                      onClick={() => {
                        setExportFmt(fmt);
                        void loadExportPreview(report.experiment_id, fmt, exportMode);
                      }}
                      className={cn(
                        "rounded px-2.5 py-1 font-mono uppercase text-[11px]",
                        exportFmt === fmt
                          ? "bg-card font-semibold text-foreground shadow-2xs"
                          : "text-muted-foreground"
                      )}
                    >
                      {fmt}
                    </button>
                  ))}
                </div>

                <div className="inline-flex rounded border border-border bg-background p-0.5">
                  {(
                    [
                      ["safe", "Safe redacted (default)"],
                      ["local_evidence", "Local-only full evidence"],
                    ] as const
                  ).map(([m, lbl]) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => {
                        setExportMode(m);
                        void loadExportPreview(report.experiment_id, exportFmt, m);
                      }}
                      className={cn(
                        "rounded px-2.5 py-1 text-[11px]",
                        exportMode === m
                          ? "bg-card font-semibold text-foreground shadow-2xs"
                          : "text-muted-foreground"
                      )}
                    >
                      {lbl}
                    </button>
                  ))}
                </div>
              </div>

              {exportError && (
                <div
                  role="alert"
                  className="flex items-start gap-2 rounded border border-failure/35 bg-failure-soft p-3 text-failure"
                >
                  <AlertCircleIcon className="size-4 shrink-0 mt-0.5" aria-hidden="true" />
                  <span>{exportError}</span>
                </div>
              )}

              {exportLoading && <p className="text-muted-foreground">Generating preview…</p>}

              {exportPreview && (
                <div className="space-y-3">
                  <div className="rounded border border-border bg-background p-3 space-y-1.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono font-medium text-foreground inline-flex items-center gap-1.5">
                        <FileTextIcon className="size-3.5 text-primary" aria-hidden="true" />
                        {exportPreview.filename}
                      </span>
                      <a
                        href={api.exportDownloadUrl(
                          report.experiment_id,
                          exportFmt,
                          exportMode
                        )}
                        download={exportPreview.filename}
                        className="inline-flex h-7 items-center gap-1.5 rounded bg-primary px-2.5 text-xs font-medium text-primary-foreground hover:bg-primary/90"
                      >
                        <DownloadIcon className="size-3" aria-hidden="true" />
                        Download
                      </a>
                    </div>
                    <p className="text-muted-foreground">
                      <strong className="text-foreground">Redacted fields: </strong>
                      {exportPreview.redacted_fields.join(", ")}
                    </p>
                    {exportPreview.warnings.map((w, idx) => (
                      <p key={idx} className="flex items-center gap-1.5 text-warning font-medium">
                        <AlertTriangleIcon className="size-3.5 shrink-0" aria-hidden="true" />
                        <span>{w}</span>
                      </p>
                    ))}
                  </div>

                  <pre
                    tabIndex={0}
                    className="max-h-[420px] overflow-auto rounded border border-border bg-background p-3 font-mono text-[11.5px] leading-relaxed text-foreground"
                  >
                    {exportPreview.content}
                  </pre>
                </div>
              )}
            </div>
          )}
        </SheetContent>
      </Sheet>
    </div>
  );
}
