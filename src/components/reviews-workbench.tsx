"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  AlertCircleIcon,
  AlertTriangleIcon,
  ArrowRightIcon,
  BookOpenIcon,
  CheckCircle2Icon,
  CheckIcon,
  ClipboardListIcon,
  CopyIcon,
  EyeIcon,
  FlaskConicalIcon,
  PlusIcon,
  UploadIcon,
} from "lucide-react";

import { api, ApiClientError } from "@/lib/api";
import type {
  ExperimentDetail,
  ExperimentSummary,
  ReviewerPacket,
} from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { CodeDiffStrip } from "@/components/code-diff-strip";
import { ImportCaptureSheet } from "@/components/import-capture-sheet";
import { BlindGradingSheet } from "@/components/blind-grading-sheet";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { cn } from "cn";

const RUNBOOK_COMMANDS = `# 1. Clone app-only upstream refs into a private, isolated reviewer repository
git clone --no-checkout https://github.com/prooflinedev/ai-review-benchmarks.git pilot-07-repo
cd pilot-07-repo
git fetch origin pilot/base:pilot/base pilot/07:pilot/07
git checkout -b base pilot/base
git checkout -b case-07 pilot/07
# Confirm frozen head SHA matches 68ef658388c5cc9ec890d030918fb6a0b36ea369
git rev-parse pilot/07

# 2. Push ONLY pilot/base and pilot/07 to your isolated private test repository.
# Never commit Same Diff, answer keys, CSVs, or prior review output to the reviewed repo.

# 3. Configure one neutral context card via the provider's verified out-of-band rule channel.
# On Proofline, verify which rule revision actually ran:
proofline rules-applied <REVIEW_ID>

# 4. Collect the first completed review at the exact pinned head SHA into Same Diff.`;

export function ReviewsWorkbench() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const initialCase = searchParams.get("case") || "07";
  const initialExpId = searchParams.get("experiment");

  const [experiments, setExperiments] = React.useState<ExperimentSummary[]>([]);
  const [selectedId, setSelectedId] = React.useState<string | null>(initialExpId);
  const [detail, setDetail] = React.useState<ExperimentDetail | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  // Create empirical experiment dialog
  const [createOpen, setCreateOpen] = React.useState(false);
  const [creating, setCreating] = React.useState(false);
  const [newName, setNewName] = React.useState(`Case ${initialCase} Blinded Pilot`);
  const [newCaseIds, setNewCaseIds] = React.useState<string[]>([
    ["07", "06", "X1"].includes(initialCase) ? initialCase : "07",
  ]);
  const [newProviders, setNewProviders] = React.useState("Proofline, CodeRabbit");
  const [newChannel, setNewChannel] = React.useState<
    "supplied_snapshot" | "code_only" | "native_cloud"
  >("supplied_snapshot");
  const [includeNegCtrl, setIncludeNegCtrl] = React.useState(false);
  const [newSeed, setNewSeed] = React.useState("731");

  // Practice creation
  const [creatingPractice, setCreatingPractice] = React.useState(false);

  // Packet viewer sheet
  const [packetOpen, setPacketOpen] = React.useState(false);
  const [packet, setPacket] = React.useState<ReviewerPacket | null>(null);
  const [copiedCard, setCopiedCard] = React.useState(false);

  // Runbook sheet
  const [runbookOpen, setRunbookOpen] = React.useState(false);

  // Import/capture sheet
  const [importOpen, setImportOpen] = React.useState(false);
  const [importTrialId, setImportTrialId] = React.useState<string | null>(null);

  // Blind grading sheet
  const [gradingOpen, setGradingOpen] = React.useState(false);
  const [gradingAttemptId, setGradingAttemptId] = React.useState<string | null>(null);

  // Reveal dialog
  const [revealOpen, setRevealOpen] = React.useState(false);
  const [ackIncomplete, setAckIncomplete] = React.useState(false);
  const [revealNote, setRevealNote] = React.useState("");
  const [revealing, setRevealing] = React.useState(false);
  const [revealError, setRevealError] = React.useState<string | null>(null);

  const loadListAndDetail = React.useCallback(
    async (targetId?: string | null, signal?: AbortSignal) => {
      try {
        const listRes = await api.listExperiments(signal);
        setExperiments(listRes.experiments);
        const pick =
          targetId && listRes.experiments.some((e) => e.id === targetId)
            ? targetId
            : listRes.experiments[0]?.id || null;
        setSelectedId(pick);
        if (pick) {
          const detRes = await api.getExperiment(pick, signal);
          setDetail(detRes.experiment);
        } else {
          setDetail(null);
        }
        setError(null);
      } catch (err: unknown) {
        if (err instanceof Error && err.name === "AbortError") return;
        setError(
          err instanceof ApiClientError ? err.message : "Could not load experiments."
        );
      } finally {
        setLoading(false);
      }
    },
    []
  );

  React.useEffect(() => {
    const controller = new AbortController();
    let active = true;
    async function init() {
      try {
        const listRes = await api.listExperiments(controller.signal);
        if (!active) return;
        setExperiments(listRes.experiments);
        const pick =
          initialExpId && listRes.experiments.some((e) => e.id === initialExpId)
            ? initialExpId
            : listRes.experiments[0]?.id || null;
        setSelectedId(pick);
        if (pick) {
          const detRes = await api.getExperiment(pick, controller.signal);
          if (!active) return;
          setDetail(detRes.experiment);
        } else {
          setDetail(null);
        }
      } catch (err: unknown) {
        if (!active || (err instanceof Error && err.name === "AbortError")) return;
        setError(
          err instanceof ApiClientError ? err.message : "Could not load experiments."
        );
      } finally {
        if (active) setLoading(false);
      }
    }
    void init();
    return () => {
      active = false;
      controller.abort();
    };
  }, [initialExpId]);

  const selectExperiment = async (expId: string) => {
    setSelectedId(expId);
    router.replace(`/reviews?experiment=${encodeURIComponent(expId)}`, { scroll: false });
    try {
      const detRes = await api.getExperiment(expId);
      setDetail(detRes.experiment);
    } catch (err: unknown) {
      setError(
        err instanceof ApiClientError ? err.message : "Could not load experiment detail."
      );
    }
  };

  const handleCreateEmpirical = async (e: React.FormEvent) => {
    e.preventDefault();
    const providers = newProviders
      .split(",")
      .map((p) => p.trim())
      .filter(Boolean);
    if (providers.length === 0 || newCaseIds.length === 0) {
      setError("Choose at least one case and one reviewer provider.");
      return;
    }
    setCreating(true);
    setError(null);
    try {
      const res = await api.createExperiment({
        name: newName.trim() || "Blinded Review Campaign",
        case_ids: newCaseIds,
        providers,
        context_channel: newChannel,
        include_negative_control: includeNegCtrl,
        seed: Number(newSeed) || 731,
      });
      setCreateOpen(false);
      router.replace(`/reviews?experiment=${encodeURIComponent(res.experiment.id)}`, {
        scroll: false,
      });
      await loadListAndDetail(res.experiment.id);
    } catch (err: unknown) {
      setError(
        err instanceof ApiClientError ? err.message : "Could not create experiment."
      );
    } finally {
      setCreating(false);
    }
  };

  const handleCreatePractice = async () => {
    setCreatingPractice(true);
    setError(null);
    try {
      const res = await api.createPracticeExperiment(731);
      router.replace(`/reviews?experiment=${encodeURIComponent(res.experiment.id)}`, {
        scroll: false,
      });
      await loadListAndDetail(res.experiment.id);
    } catch (err: unknown) {
      setError(
        err instanceof ApiClientError ? err.message : "Could not create fictional practice run."
      );
    } finally {
      setCreatingPractice(false);
    }
  };

  const openPacket = async (trialId: string) => {
    setError(null);
    try {
      const res = await api.getTrialPacket(trialId);
      setPacket(res.packet);
      setCopiedCard(false);
      setPacketOpen(true);
    } catch (err: unknown) {
      setError(
        err instanceof ApiClientError ? err.message : "Could not fetch neutral reviewer packet."
      );
    }
  };

  const handleReveal = async () => {
    if (!detail) return;
    setRevealing(true);
    setRevealError(null);
    try {
      await api.revealExperiment(detail.id, ackIncomplete, revealNote.trim() || undefined);
      setRevealOpen(false);
      await loadListAndDetail(detail.id);
      router.push(`/report?experiment=${encodeURIComponent(detail.id)}`);
    } catch (err: unknown) {
      setRevealError(
        err instanceof ApiClientError ? err.message : "Could not reveal experiment."
      );
    } finally {
      setRevealing(false);
    }
  };

  const toggleCaseSelection = (cid: string) => {
    setNewCaseIds((prev) =>
      prev.includes(cid) ? prev.filter((x) => x !== cid) : [...prev, cid]
    );
  };

  const incompleteCount = detail
    ? detail.trials.filter(
        (t) =>
          !t.latest_attempt ||
          t.latest_attempt.status !== "completed" ||
          !t.latest_attempt.has_judgment ||
          t.latest_attempt.is_disputed
      ).length
    : 0;

  return (
    <div className="mx-auto w-full max-w-[1160px] px-4 sm:px-6 py-5 space-y-4">
      {/* Header row */}
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-3">
        <div className="space-y-1">
          <p className="text-xs font-mono text-muted-foreground">
            Sources of truth: Reviewer receipts &amp; Human judgments
          </p>
          <h1 className="text-2xl font-semibold tracking-tight text-foreground">
            Blinded Reviews &amp; Grading Inbox
          </h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => setRunbookOpen(true)}
            className="h-8 gap-1.5 bg-card"
          >
            <BookOpenIcon className="size-3.5 text-muted-foreground" aria-hidden="true" />
            <span>Private-repo runbook</span>
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={creatingPractice}
            onClick={() => void handleCreatePractice()}
            className="h-8 gap-1.5 bg-card"
          >
            <FlaskConicalIcon className="size-3.5 text-warning" aria-hidden="true" />
            <span>
              {creatingPractice ? "Creating practice run..." : "Load fictional practice run"}
            </span>
          </Button>
          <Button
            type="button"
            size="sm"
            onClick={() => setCreateOpen(true)}
            className="h-8 gap-1.5 bg-primary text-primary-foreground"
          >
            <PlusIcon className="size-3.5" aria-hidden="true" />
            <span>New empirical experiment</span>
          </Button>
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

      {/* Experiment switcher strip */}
      {experiments.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-md border border-border bg-card px-3 py-2">
          <span className="text-xs font-medium text-muted-foreground mr-1">Campaign:</span>
          {experiments.map((exp) => {
            const active = exp.id === selectedId;
            return (
              <button
                key={exp.id}
                type="button"
                onClick={() => void selectExperiment(exp.id)}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded border px-2.5 py-1 text-xs font-medium transition-colors",
                  active
                    ? "border-primary bg-accent text-foreground"
                    : "border-border bg-background text-muted-foreground hover:text-foreground"
                )}
              >
                <span
                  className={cn(
                    "rounded px-1 py-0.5 text-[10px] font-mono uppercase",
                    exp.kind === "practice"
                      ? "bg-warning-soft text-warning"
                      : "bg-success-soft text-success"
                  )}
                >
                  {exp.kind === "practice" ? "Fictional" : "Empirical"}
                </span>
                <span className="max-w-[200px] truncate">{exp.name}</span>
                <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
                  {exp.counts.graded_attempts}/{exp.counts.total_trials}
                </span>
              </button>
            );
          })}
        </div>
      )}

      {loading ? (
        <div className="rounded-md border border-border bg-card p-6 text-sm text-muted-foreground">
          Loading experiments…
        </div>
      ) : !detail ? (
        /* Empty state: honest zero empirical coverage + direct practice & empirical CTAs */
        <section className="rounded-md border border-border bg-card p-6 space-y-4">
          <div className="space-y-1 max-w-2xl">
            <h2 className="text-base font-semibold text-foreground">
              Zero empirical reviews recorded yet
            </h2>
            <p className="text-sm text-muted-foreground leading-relaxed">
              Start an empirical six-slot protocol (e.g. Case 07 across Proofline and a second
              reviewer, three conditions each) to freeze neutral cards before collecting live
              reviews — or load a clearly labeled fictional practice run to rehearse blinded
              grading, reveal, and export without external keys.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            <Button type="button" size="sm" onClick={() => setCreateOpen(true)}>
              <PlusIcon className="size-3.5" aria-hidden="true" />
              Create 6-slot empirical run (Case 07)
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={creatingPractice}
              onClick={() => void handleCreatePractice()}
            >
              <FlaskConicalIcon className="size-3.5 text-warning" aria-hidden="true" />
              Load fictional practice run
            </Button>
          </div>
        </section>
      ) : (
        <div className="space-y-4">
          {/* Practice segregation banner */}
          {detail.kind === "practice" && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-warning/40 bg-warning-soft px-4 py-2.5 text-xs text-warning">
              <div className="flex items-center gap-2 font-medium">
                <AlertTriangleIcon className="size-4 shrink-0" aria-hidden="true" />
                <span>
                  Fictional practice run with anonymous reviewers — synthetic data kept strictly
                  separate from empirical coverage and vendor totals.
                </span>
              </div>
              <span className="font-mono text-[11px]">kind=practice</span>
            </div>
          )}

          {/* Frozen protocol metadata & actions */}
          <section className="rounded-md border border-border bg-card p-4 space-y-3">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-base font-semibold text-foreground">{detail.name}</h2>
                  <span
                    className={cn(
                      "rounded border px-1.5 py-0.5 text-[11px] font-medium",
                      detail.is_revealed
                        ? "border-primary/25 bg-success-soft text-success"
                        : "border-border bg-background text-muted-foreground"
                    )}
                  >
                    {detail.is_revealed ? "Revealed & frozen" : "Procedurally blinded"}
                  </span>
                </div>
                <p className="font-mono text-xs text-muted-foreground">
                  id={detail.id} · cases=[{detail.case_ids.join(", ")}] · rubric=
                  {detail.rubric_version} ({detail.rubric_digest.slice(0, 10)}) · seed={detail.seed}
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setImportTrialId(detail.trials[0]?.id || null);
                    setImportOpen(true);
                  }}
                >
                  <UploadIcon className="size-3.5" aria-hidden="true" />
                  Import / Collect
                </Button>
                {detail.is_revealed ? (
                  <Link
                    href={`/report?experiment=${encodeURIComponent(detail.id)}`}
                    className="inline-flex h-8 items-center gap-1.5 rounded-md bg-primary px-3 text-xs font-medium text-primary-foreground hover:bg-primary/90"
                  >
                    <span>Open frozen report</span>
                    <ArrowRightIcon className="size-3.5" aria-hidden="true" />
                  </Link>
                ) : (
                  <Button
                    type="button"
                    size="sm"
                    onClick={() => {
                      setAckIncomplete(false);
                      setRevealError(null);
                      setRevealOpen(true);
                    }}
                  >
                    <EyeIcon className="size-3.5" aria-hidden="true" />
                    Reveal &amp; freeze scores
                  </Button>
                )}
              </div>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 border-t border-border pt-3 text-xs">
              <div>
                <span className="text-muted-foreground block">Planned slots</span>
                <span className="font-mono text-sm font-semibold tabular-nums text-foreground">
                  {detail.counts.total_trials}
                </span>
              </div>
              <div>
                <span className="text-muted-foreground block">Completed</span>
                <span className="font-mono text-sm font-semibold tabular-nums text-foreground">
                  {detail.counts.completed_attempts}/{detail.counts.total_trials}
                </span>
              </div>
              <div>
                <span className="text-muted-foreground block">Human graded</span>
                <span className="font-mono text-sm font-semibold tabular-nums text-foreground">
                  {detail.counts.graded_attempts}/{detail.counts.completed_attempts}
                </span>
              </div>
              <div>
                <span className="text-muted-foreground block">Pending</span>
                <span className="font-mono text-sm font-semibold tabular-nums text-muted-foreground">
                  {detail.counts.pending_trials}
                </span>
              </div>
              <div>
                <span className="text-muted-foreground block">Unverified context</span>
                <span
                  className={cn(
                    "font-mono text-sm font-semibold tabular-nums",
                    detail.counts.unverified_attempts > 0 ? "text-warning" : "text-muted-foreground"
                  )}
                >
                  {detail.counts.unverified_attempts}
                </span>
              </div>
            </div>
          </section>

          {/* Trial Inbox Table */}
          <section className="rounded-md border border-border bg-card overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-border bg-muted/40 text-muted-foreground">
                    <th className="px-3.5 py-2.5 font-medium">Slot</th>
                    <th className="px-3.5 py-2.5 font-medium">Blind alias</th>
                    <th className="px-3.5 py-2.5 font-medium">Case</th>
                    {detail.is_revealed && (
                      <th className="px-3.5 py-2.5 font-medium">Revealed mapping</th>
                    )}
                    <th className="px-3.5 py-2.5 font-medium">Attempt &amp; context</th>
                    <th className="px-3.5 py-2.5 font-medium">Human grade</th>
                    <th className="px-3.5 py-2.5 font-medium text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {detail.trials.map((tr) => {
                    const att = tr.latest_attempt;
                    return (
                      <tr key={tr.id} className="hover:bg-accent/25">
                        <td className="px-3.5 py-2.5 font-mono font-semibold text-foreground whitespace-nowrap">
                          {tr.trial_code}
                          {tr.is_negative_control && (
                            <span className="ml-1.5 rounded border border-border bg-background px-1 py-0.5 text-[10px] font-normal text-muted-foreground">
                              neg-ctrl
                            </span>
                          )}
                        </td>
                        <td className="px-3.5 py-2.5 font-mono text-foreground whitespace-nowrap">
                          {tr.blind_alias}
                        </td>
                        <td className="px-3.5 py-2.5 font-mono text-foreground whitespace-nowrap">
                          {tr.case_id}
                        </td>
                        {detail.is_revealed && (
                          <td className="px-3.5 py-2.5 text-foreground">
                            {tr.revealed ? (
                              <span>
                                <strong>{tr.revealed.provider_name}</strong> ·{" "}
                                <code className="font-mono text-muted-foreground">
                                  {tr.revealed.condition_key}
                                </code>
                              </span>
                            ) : (
                              "—"
                            )}
                          </td>
                        )}
                        <td className="px-3.5 py-2.5">
                          {att ? (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span
                                className={cn(
                                  "rounded border px-1.5 py-0.5 font-mono text-[11px]",
                                  att.status === "completed"
                                    ? "border-primary/25 bg-success-soft text-success"
                                    : "border-warning/35 bg-warning-soft text-warning"
                                )}
                              >
                                {att.status}
                              </span>
                              <span
                                className={cn(
                                  "rounded border px-1.5 py-0.5 font-mono text-[11px]",
                                  att.context_verified === "yes"
                                    ? "border-border bg-background text-muted-foreground"
                                    : "border-warning/35 bg-warning-soft text-warning"
                                )}
                              >
                                ctx:{att.context_verified}
                              </span>
                            </div>
                          ) : (
                            <span className="text-muted-foreground">No review yet</span>
                          )}
                        </td>
                        <td className="px-3.5 py-2.5">
                          {att?.has_judgment ? (
                            <div className="flex items-center gap-1.5">
                              <CheckCircle2Icon
                                className="size-3.5 text-success shrink-0"
                                aria-hidden="true"
                              />
                              <code className="font-mono font-semibold text-foreground">
                                {att.latest_label}
                              </code>
                              <span className="text-muted-foreground">
                                (rev {att.judgment_count})
                              </span>
                              {att.is_disputed && (
                                <span className="rounded bg-failure-soft px-1 text-failure font-medium">
                                  disputed
                                </span>
                              )}
                            </div>
                          ) : att ? (
                            <span className="text-warning font-medium">Awaiting grade</span>
                          ) : (
                            <span className="text-muted-foreground">—</span>
                          )}
                        </td>
                        <td className="px-3.5 py-2.5 text-right whitespace-nowrap">
                          <div className="inline-flex items-center gap-1.5">
                            <Button
                              type="button"
                              variant="outline"
                              size="xs"
                              onClick={() => void openPacket(tr.id)}
                            >
                              <ClipboardListIcon className="size-3" aria-hidden="true" />
                              Packet
                            </Button>
                            {att ? (
                              <Button
                                type="button"
                                variant={att.has_judgment ? "outline" : "default"}
                                size="xs"
                                onClick={() => {
                                  setGradingAttemptId(att.id);
                                  setGradingOpen(true);
                                }}
                              >
                                {att.has_judgment ? "Review grade" : "Grade"}
                              </Button>
                            ) : (
                              <Button
                                type="button"
                                variant="secondary"
                                size="xs"
                                onClick={() => {
                                  setImportTrialId(tr.id);
                                  setImportOpen(true);
                                }}
                              >
                                Add receipt
                              </Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}

      {/* Create Empirical Experiment Dialog */}
      <Dialog open={createOpen} onOpenChange={setCreateOpen}>
        <DialogContent className="sm:max-w-lg bg-card text-foreground">
          <DialogHeader>
            <DialogTitle>Freeze New Empirical Experiment</DialogTitle>
            <DialogDescription>
              Creates randomized neutral trial slots and freezes the rubric version before any
              reviews are collected. Starts with zero real reviews.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleCreateEmpirical} className="space-y-3 text-xs">
            <div className="space-y-1">
              <Label htmlFor="exp-name">Experiment name</Label>
              <Input
                id="exp-name"
                required
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                className="h-8 text-xs"
              />
            </div>
            <div className="space-y-1">
              <Label>Cases (3 conditions each: Risk, Control, Withheld)</Label>
              <div className="flex flex-wrap gap-1.5">
                {["07", "06", "X1", "01", "02", "03", "04", "05", "08"].map((cid) => (
                  <button
                    key={cid}
                    type="button"
                    aria-pressed={newCaseIds.includes(cid)}
                    onClick={() => toggleCaseSelection(cid)}
                    className={cn(
                      "rounded border px-2 py-1 font-mono text-xs",
                      newCaseIds.includes(cid)
                        ? "border-primary bg-primary text-primary-foreground"
                        : "border-border bg-background text-foreground"
                    )}
                  >
                    {cid}
                  </button>
                ))}
              </div>
            </div>
            <div className="space-y-1">
              <Label htmlFor="exp-provs">Providers (comma-separated, blinded during grading)</Label>
              <Input
                id="exp-provs"
                required
                value={newProviders}
                onChange={(e) => setNewProviders(e.target.value)}
                placeholder="Proofline, CodeRabbit"
                className="h-8 text-xs"
              />
              <div className="flex gap-1.5 pt-0.5">
                <button
                  type="button"
                  onClick={() => setNewProviders("Proofline, CodeRabbit")}
                  className="text-[11px] text-primary hover:underline"
                >
                  Proofline + CodeRabbit
                </button>
                <span className="text-muted-foreground">·</span>
                <button
                  type="button"
                  onClick={() => setNewProviders("Proofline, Greptile")}
                  className="text-[11px] text-primary hover:underline"
                >
                  Proofline + Greptile
                </button>
                <span className="text-muted-foreground">·</span>
                <button
                  type="button"
                  onClick={() => setNewProviders("Proofline")}
                  className="text-[11px] text-primary hover:underline"
                >
                  Single reviewer (pilot 6-row)
                </button>
              </div>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1">
                <Label htmlFor="exp-channel">Context channel</Label>
                <select
                  id="exp-channel"
                  value={newChannel}
                  onChange={(e) =>
                    setNewChannel(
                      e.target.value as "supplied_snapshot" | "code_only" | "native_cloud"
                    )
                  }
                  className="h-8 w-full rounded border border-input bg-background px-2 text-xs"
                >
                  <option value="supplied_snapshot">supplied_snapshot</option>
                  <option value="code_only">code_only</option>
                  <option value="native_cloud">native_cloud</option>
                </select>
              </div>
              <div className="space-y-1">
                <Label htmlFor="exp-seed">Randomization seed</Label>
                <Input
                  id="exp-seed"
                  type="number"
                  min={1}
                  value={newSeed}
                  onChange={(e) => setNewSeed(e.target.value)}
                  className="h-8 font-mono text-xs"
                />
              </div>
            </div>
            <label className="flex items-center gap-2 text-xs text-muted-foreground">
              <input
                type="checkbox"
                checked={includeNegCtrl}
                onChange={(e) => setIncludeNegCtrl(e.target.checked)}
              />
              <span>
                Include negative control slot (changes irrelevant display label only; reported
                separately)
              </span>
            </label>
            <DialogFooter className="pt-2">
              <Button type="button" variant="outline" size="sm" onClick={() => setCreateOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" size="sm" disabled={creating}>
                {creating ? "Freezing..." : "Freeze protocol & create slots"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Reveal & Freeze Dialog */}
      <Dialog open={revealOpen} onOpenChange={setRevealOpen}>
        <DialogContent className="sm:max-w-md bg-card text-foreground">
          <DialogHeader>
            <DialogTitle>Reveal Provider Mapping &amp; Freeze Report</DialogTitle>
            <DialogDescription>
              Revealing attaches provider identities and expected condition labels to the report
              snapshot. This action cannot be re-blinded for this experiment.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-3 text-xs">
            {incompleteCount > 0 ? (
              <div className="rounded border border-warning/35 bg-warning-soft p-3 space-y-2 text-warning">
                <p className="font-semibold">
                  {incompleteCount} trial slot(s) are still pending, incomplete, ungraded, or
                  disputed.
                </p>
                <p>
                  Missing or unverified rows will stay marked incomplete/excluded and will never be
                  converted to zeros.
                </p>
                <label className="flex items-start gap-2 text-foreground font-medium">
                  <input
                    type="checkbox"
                    checked={ackIncomplete}
                    onChange={(e) => setAckIncomplete(e.target.checked)}
                    className="mt-0.5"
                  />
                  <span>I acknowledge the incomplete rows and want to reveal now.</span>
                </label>
              </div>
            ) : (
              <div className="rounded border border-primary/25 bg-success-soft p-3 text-success">
                All trial slots have completed attempts and resolved human judgments.
              </div>
            )}
            <div className="space-y-1">
              <Label htmlFor="rev-note">Reveal note (optional)</Label>
              <Input
                id="rev-note"
                value={revealNote}
                onChange={(e) => setRevealNote(e.target.value)}
                placeholder="e.g. Initial Case 07 pilot complete"
                className="h-8 text-xs"
              />
            </div>
            {revealError && (
              <p className="text-failure" role="alert">
                {revealError}
              </p>
            )}
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" size="sm" onClick={() => setRevealOpen(false)}>
              Cancel
            </Button>
            <Button
              type="button"
              size="sm"
              disabled={revealing || (incompleteCount > 0 && !ackIncomplete)}
              onClick={() => void handleReveal()}
            >
              {revealing ? "Revealing..." : "Reveal & freeze report"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Neutral Reviewer Packet Sheet */}
      <Sheet open={packetOpen} onOpenChange={setPacketOpen}>
        <SheetContent
          side="right"
          className="w-full sm:max-w-xl overflow-y-auto bg-card text-foreground p-0"
        >
          <SheetHeader className="border-b border-border bg-muted/35 p-4 pr-12">
            <SheetTitle className="text-base font-semibold">
              Neutral Reviewer Packet {packet ? `· ${packet.trial_code}` : ""}
            </SheetTitle>
            <SheetDescription className="text-xs text-muted-foreground">
              Safe to supply to an external code reviewer. Contains zero expected labels, condition
              roles, or solution hints.
            </SheetDescription>
          </SheetHeader>
          {packet && (
            <div className="p-4 space-y-4 text-xs">
              <div className="rounded border border-border bg-background p-3 font-mono text-[11.5px] space-y-1">
                <div>
                  blind_alias=<strong>{packet.blind_alias}</strong> · case=
                  <strong>{packet.case_id}</strong> (v{packet.case_version})
                </div>
                <div>card_hash={packet.card_hash}</div>
                <div>
                  expected_head={packet.expected_head_sha || "(local simulation digest)"}
                </div>
              </div>
              <div className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <span className="font-semibold uppercase tracking-wider text-[11px] text-muted-foreground">
                    Exact neutral context card
                  </span>
                  <Button
                    type="button"
                    variant="outline"
                    size="xs"
                    onClick={() => {
                      navigator.clipboard?.writeText(packet.card_text).catch(() => {});
                      setCopiedCard(true);
                      setTimeout(() => setCopiedCard(false), 1800);
                    }}
                  >
                    {copiedCard ? (
                      <>
                        <CheckIcon className="size-3 text-primary" aria-hidden="true" />
                        Copied card
                      </>
                    ) : (
                      <>
                        <CopyIcon className="size-3" aria-hidden="true" />
                        Copy card
                      </>
                    )}
                  </Button>
                </div>
                <pre className="whitespace-pre-wrap rounded border border-border bg-background p-3 font-mono text-[12px] leading-relaxed text-foreground">
                  {packet.card_text.trim()}
                </pre>
              </div>
              <CodeDiffStrip
                title={`Pinned patch diff (Case ${packet.case_id})`}
                diff={packet.patch_diff}
                compact
              />
              <p className="text-muted-foreground">{packet.instructions}</p>
            </div>
          )}
        </SheetContent>
      </Sheet>

      {/* Private-Repo Runbook Sheet */}
      <Sheet open={runbookOpen} onOpenChange={setRunbookOpen}>
        <SheetContent
          side="right"
          className="w-full sm:max-w-xl overflow-y-auto bg-card text-foreground p-0"
        >
          <SheetHeader className="border-b border-border bg-muted/35 p-4 pr-12">
            <SheetTitle className="text-base font-semibold">
              Isolated Private-Repository Runbook
            </SheetTitle>
            <SheetDescription className="text-xs text-muted-foreground">
              Keep the evaluation app, answer key, practice data, and prior comments completely out
              of repositories reviewed by external bots.
            </SheetDescription>
          </SheetHeader>
          <div className="p-4 space-y-3 text-xs">
            <pre className="overflow-x-auto rounded border border-border bg-background p-3 font-mono text-[11.5px] leading-relaxed text-foreground">
              {RUNBOOK_COMMANDS}
            </pre>
            <div className="rounded border border-border bg-background p-3 space-y-1.5 text-muted-foreground">
              <p className="font-semibold text-foreground">Contamination guardrails</p>
              <ul className="list-disc pl-4 space-y-1">
                <li>Use app-only upstream refs (`pilot/base`, `pilot/01`–`pilot/08`) without rewriting commits.</li>
                <li>Never review the public PRs directly because they already contain bot discussion.</li>
                <li>Use fresh repositories/PRs per condition to prevent cross-condition memory leakage.</li>
                <li>Record residual leakage and verify context receipts before making head-to-head claims.</li>
              </ul>
            </div>
          </div>
        </SheetContent>
      </Sheet>

      {detail && (
        <ImportCaptureSheet
          open={importOpen}
          onOpenChange={setImportOpen}
          experiment={detail}
          defaultTrialId={importTrialId}
          onSuccess={() => void loadListAndDetail(detail.id)}
        />
      )}

      <BlindGradingSheet
        open={gradingOpen}
        onOpenChange={setGradingOpen}
        attemptId={gradingAttemptId}
        onGraded={() => {
          if (detail) void loadListAndDetail(detail.id);
        }}
      />
    </div>
  );
}
