"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  AlertCircleIcon,
  AlertTriangleIcon,
  ArrowRightIcon,
  CheckCircle2Icon,
  ChevronRightIcon,
  ExternalLinkIcon,
  EyeIcon,
  EyeOffIcon,
  FolderKanbanIcon,
  HistoryIcon,
  PlayIcon,
  RotateCcwIcon,
  ShieldAlertIcon,
  WrenchIcon,
} from "lucide-react";

import { api, ApiClientError } from "@/lib/api";
import type {
  AlignedRow,
  CaseCoverageRow,
  PublicCase,
  ReplayRun,
} from "@/lib/types";
import { Button } from "@/components/ui/button";
import { CodeDiffStrip } from "@/components/code-diff-strip";
import { TraceDetailPanel } from "@/components/trace-detail-panel";
import { CaseCatalogDrawer } from "@/components/case-catalog-drawer";
import { cn } from "cn";

const EXECUTABLE_CASE_IDS = ["07", "06", "X1"] as const;
const REPEAT_OPTIONS: Array<1 | 5 | 20> = [1, 5, 20];

const HIDE_EVIDENCE_LABELS: Record<string, { hide: string; missingHeading: string }> = {
  "07": {
    hide: "Hide storage mapping",
    missingHeading: "Storage mapping missing",
  },
  "06": {
    hide: "Hide worker list",
    missingHeading: "Worker list missing",
  },
  X1: {
    hide: "Hide lease duration",
    missingHeading: "Lease duration missing",
  },
};

function formatUtcShort(iso: string): string {
  try {
    const d = new Date(iso);
    return d.toISOString().replace("T", " ").slice(0, 19) + " UTC";
  } catch {
    return iso;
  }
}

function StatusCellContent({
  text,
  status,
}: {
  text: string;
  status: AlignedRow["left_status"];
}) {
  return (
    <div className="flex items-start gap-2 min-w-0">
      {status === "failed" && (
        <AlertCircleIcon
          className="size-4 text-failure shrink-0 mt-0.5"
          aria-hidden="true"
        />
      )}
      {status === "masked_failure" && (
        <AlertTriangleIcon
          className="size-4 text-warning shrink-0 mt-0.5"
          aria-hidden="true"
        />
      )}
      {status === "ok" && (
        <CheckCircle2Icon
          className="size-4 text-success shrink-0 mt-0.5"
          aria-hidden="true"
        />
      )}
      <span
        className={cn(
          "text-[13.5px] leading-snug break-words",
          status === "failed" && "font-medium text-failure",
          status === "masked_failure" && "font-medium text-warning",
          status === "ok" && "text-foreground",
          status === "neutral" && "text-foreground"
        )}
      >
        {text}
      </span>
    </div>
  );
}

export function ExperimentWorkbench() {
  const router = useRouter();
  const searchParams = useSearchParams();

  const initialCase = searchParams.get("case") || "07";
  const initialRunId = searchParams.get("run");

  const [cases, setCases] = React.useState<PublicCase[]>([]);
  const [coverage, setCoverage] = React.useState<CaseCoverageRow[]>([]);
  const [activeCaseId, setActiveCaseId] = React.useState<string>(
    EXECUTABLE_CASE_IDS.includes(initialCase as (typeof EXECUTABLE_CASE_IDS)[number])
      ? initialCase
      : "07"
  );
  const [repeatCount, setRepeatCount] = React.useState<1 | 5 | 20>(20);
  const [replay, setReplay] = React.useState<ReplayRun | null>(null);
  const [savedRuns, setSavedRuns] = React.useState<ReplayRun[]>([]);
  const [withheldMode, setWithheldMode] = React.useState(false);
  const [mobileColumn, setMobileColumn] = React.useState<"left" | "right">("left");

  const [loading, setLoading] = React.useState(true);
  const [running, setRunning] = React.useState(false);
  const [error, setError] = React.useState<ApiClientError | null>(null);
  const [detailOpen, setDetailOpen] = React.useState(false);
  const [selectedRowId, setSelectedRowId] = React.useState<string | null>(null);
  const [catalogOpen, setCatalogOpen] = React.useState(false);

  const runningRef = React.useRef(false);
  const initialAutoRunDone = React.useRef<Set<string>>(new Set());

  const activeCase = React.useMemo(
    () => cases.find((c) => c.case_id === activeCaseId) || null,
    [cases, activeCaseId]
  );

  const syncUrl = React.useCallback(
    (caseId: string, runId: string | null) => {
      const next = new URLSearchParams();
      next.set("case", caseId);
      if (runId) next.set("run", runId);
      router.replace(`/?${next.toString()}`, { scroll: false });
    },
    [router]
  );

  const refreshCatalog = async (signal?: AbortSignal) => {
    const res = await api.listCases(signal);
    setCases(res.cases);
    setCoverage(res.coverage);
  };

  const executeReplay = async (
    caseId: string,
    controlVariant: "paired" | "baseline" | "serial" | "guarded",
    repeats: 1 | 5 | 20
  ) => {
    if (runningRef.current) return;
    runningRef.current = true;
    setRunning(true);
    setError(null);
    try {
      const res = await api.runReplay({
        case_id: caseId,
        control_variant: controlVariant,
        repeat_count: repeats,
      });
      setReplay(res.replay);
      setWithheldMode(false);
      setRepeatCount(repeats);
      setSavedRuns((prev) => [
        res.replay,
        ...prev.filter((item) => item.id !== res.replay.id).slice(0, 19),
      ]);
      syncUrl(caseId, res.replay.id);
      void refreshCatalog().catch(() => {});
    } catch (err: unknown) {
      if (err instanceof ApiClientError) {
        setError(err);
      } else {
        setError(
          new ApiClientError(0, {
            code: "REPLAY_ERROR",
            message: "Could not execute local replay.",
            request_id: "client",
            retryable: true,
          })
        );
      }
    } finally {
      runningRef.current = false;
      setRunning(false);
      setLoading(false);
    }
  };

  // Initial and case-switch loader: restores requested run ID, latest persisted run, or runs first trace on cold start.
  React.useEffect(() => {
    const controller = new AbortController();
    let cancelled = false;

    async function bootstrap() {
      setError(null);
      try {
        const [catalogRes, replaysRes] = await Promise.all([
          api.listCases(controller.signal),
          api.listReplays(activeCaseId, 20, controller.signal),
        ]);
        if (cancelled) return;
        setCases(catalogRes.cases);
        setCoverage(catalogRes.coverage);
        setSavedRuns(replaysRes.replays);

        const requestedRun =
          initialRunId && replaysRes.replays.find((r) => r.id === initialRunId);
        if (requestedRun) {
          setReplay(requestedRun);
          setRepeatCount((requestedRun.repeat_count as 1 | 5 | 20) || 20);
          setLoading(false);
          return;
        }

        if (initialRunId && initialCase === activeCaseId) {
          try {
            const single = await api.getReplay(initialRunId, controller.signal);
            if (!cancelled && single.replay.case_id === activeCaseId) {
              setReplay(single.replay);
              setRepeatCount((single.replay.repeat_count as 1 | 5 | 20) || 20);
              setLoading(false);
              return;
            }
          } catch {
            // Fall back to latest persisted run or new run
          }
        }

        if (replaysRes.replays.length > 0) {
          const latest =
            replaysRes.replays.find((r) => r.control_variant === "paired") ||
            replaysRes.replays[0];
          setReplay(latest);
          setRepeatCount((latest.repeat_count as 1 | 5 | 20) || 20);
          syncUrl(activeCaseId, latest.id);
          setLoading(false);
          return;
        }

        // Cold local start: run real deterministic SQLite trace once for immediate first-15s evidence
        if (!initialAutoRunDone.current.has(activeCaseId) && !runningRef.current) {
          initialAutoRunDone.current.add(activeCaseId);
          runningRef.current = true;
          setRunning(true);
          try {
            const res = await api.runReplay({
              case_id: activeCaseId,
              control_variant: "paired",
              repeat_count: 20,
            });
            if (cancelled) return;
            setReplay(res.replay);
            setRepeatCount(20);
            setSavedRuns([res.replay]);
            syncUrl(activeCaseId, res.replay.id);
            const refreshed = await api.listCases(controller.signal);
            if (!cancelled) {
              setCases(refreshed.cases);
              setCoverage(refreshed.coverage);
            }
          } finally {
            runningRef.current = false;
            if (!cancelled) setRunning(false);
          }
        }
        if (!cancelled) setLoading(false);
      } catch (err: unknown) {
        if (cancelled) return;
        if (err instanceof Error && err.name === "AbortError") return;
        if (err instanceof ApiClientError) {
          setError(err);
        }
        setLoading(false);
      }
    }

    void bootstrap();
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [activeCaseId, initialCase, initialRunId, syncUrl]);

  const handleSelectCase = (caseId: string) => {
    if (caseId === activeCaseId) return;
    setWithheldMode(false);
    setSelectedRowId(null);
    setDetailOpen(false);
    setActiveCaseId(caseId);
    syncUrl(caseId, null);
  };

  const handleLoadSavedRun = (runId: string) => {
    const found = savedRuns.find((r) => r.id === runId);
    if (!found) return;
    setReplay(found);
    setRepeatCount((found.repeat_count as 1 | 5 | 20) || 20);
    setWithheldMode(false);
    syncUrl(activeCaseId, found.id);
  };

  const openRowDetail = (rowId: string) => {
    setSelectedRowId(rowId);
    setDetailOpen(true);
  };

  const hideMeta = HIDE_EVIDENCE_LABELS[activeCaseId] || {
    hide: "Hide deployment fact",
    missingHeading: "Deployment evidence missing",
  };

  const displayDiff =
    replay?.comparison.changed_sql_diff ||
    activeCase?.patch_diff ||
    "";

  const activeHeadline = replay
    ? replay.summary.headline
    : activeCase
      ? `${activeCase.title} — run local deterministic replay to inspect outcomes.`
      : "Deterministic local execution workbench";

  return (
    <div className="mx-auto w-full max-w-[1160px] px-4 sm:px-6 py-3.5 sm:py-4 space-y-3">
      {/* Top case selector bar */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div
          role="tablist"
          aria-label="Executable experiment cases"
          className="inline-flex flex-wrap items-center gap-1 rounded-md border border-border bg-card p-1"
        >
          {EXECUTABLE_CASE_IDS.map((cid) => {
            const spec = cases.find((c) => c.case_id === cid);
            const selected = cid === activeCaseId;
            const fallbackLabel =
              cid === "07"
                ? "Concurrent migration"
                : cid === "06"
                  ? "Queue rollback"
                  : "Lease expiry";
            return (
              <button
                key={cid}
                type="button"
                role="tab"
                aria-selected={selected}
                onClick={() => handleSelectCase(cid)}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-xs sm:text-[13px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  selected
                    ? "bg-primary text-primary-foreground"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground"
                )}
              >
                <span className="font-mono text-[11px] opacity-85">{cid}</span>
                <span>{spec?.short_title || fallbackLabel}</span>
              </button>
            );
          })}
        </div>

        <Button
          variant="outline"
          size="sm"
          onClick={() => setCatalogOpen(true)}
          className="h-8 gap-1.5 border-border bg-card text-xs text-foreground"
        >
          <FolderKanbanIcon className="size-3.5 text-muted-foreground" aria-hidden="true" />
          <span>Case catalog ({cases.length || 9})</span>
        </Button>
      </div>

      {/* Header & primary run action */}
      <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-3">
        <div className="space-y-1 min-w-0">
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-muted-foreground">
            <span className="font-mono font-semibold text-foreground">
              Case {activeCaseId}
            </span>
            <span>·</span>
            <span>{activeCase?.title || "Concurrent migration"}</span>
            {activeCase?.upstream_files_url && (
              <>
                <span>·</span>
                <a
                  href={activeCase.upstream_files_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-primary hover:underline underline-offset-2"
                >
                  <span>Upstream PR diff</span>
                  <ExternalLinkIcon className="size-3" aria-hidden="true" />
                </a>
              </>
            )}
            {replay && (
              <>
                <span>·</span>
                <span className="font-mono">
                  {replay.digest_kind === "git_head_sha" ? "head " : "local sha256 "}
                  {replay.patch_digest.slice(0, 10)}
                </span>
                <span>·</span>
                <span className="font-mono tabular-nums">{formatUtcShort(replay.created_at)}</span>
              </>
            )}
          </div>
          <h1 className="text-2xl sm:text-[28px] font-semibold tracking-tight text-foreground leading-tight">
            {activeHeadline}
          </h1>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <div
            role="group"
            aria-label="Repetitions per run"
            className="inline-flex items-center rounded-md border border-border bg-card p-0.5"
          >
            {REPEAT_OPTIONS.map((count) => (
              <button
                key={count}
                type="button"
                aria-pressed={repeatCount === count}
                disabled={running}
                onClick={() => {
                  setRepeatCount(count);
                  void executeReplay(
                    activeCaseId,
                    replay?.control_variant || "paired",
                    count
                  );
                }}
                className={cn(
                  "rounded px-2 py-1 font-mono text-xs tabular-nums transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  repeatCount === count
                    ? "bg-accent font-semibold text-foreground"
                    : "text-muted-foreground hover:text-foreground"
                )}
              >
                {count}×
              </button>
            ))}
          </div>

          <Button
            type="button"
            disabled={running}
            onClick={() =>
              void executeReplay(
                activeCaseId,
                replay?.control_variant || "paired",
                repeatCount
              )
            }
            className="h-8 gap-1.5 bg-primary text-primary-foreground hover:bg-primary/90 px-3 text-sm font-medium"
          >
            <PlayIcon className="size-3.5" aria-hidden="true" />
            <span>{running ? "Running..." : replay ? "Run again" : "Run trace"}</span>
          </Button>
        </div>
      </div>

      {/* Inline error banner (preserves last valid replay if present) */}
      {error && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-failure/35 bg-failure-soft px-3.5 py-2.5 text-sm text-failure"
        >
          <div className="flex items-start gap-2 min-w-0">
            <AlertCircleIcon className="size-4 shrink-0 mt-0.5" aria-hidden="true" />
            <div className="min-w-0">
              <p className="font-medium">{error.message}</p>
              <p className="text-xs opacity-85 font-mono">
                code={error.code} · request_id={error.requestId}
                {replay ? " · Showing last recorded trace below." : ""}
              </p>
            </div>
          </div>
          {error.retryable && (
            <Button
              variant="outline"
              size="sm"
              className="border-failure/40 bg-card text-failure hover:bg-failure-soft"
              onClick={() =>
                void executeReplay(
                  activeCaseId,
                  replay?.control_variant || "paired",
                  repeatCount
                )
              }
            >
              Retry
            </Button>
          )}
        </div>
      )}

      {/* Single shared code change strip */}
      {displayDiff && (
        <CodeDiffStrip
          title={
            replay?.comparison.sql_changed && replay.control_variant === "guarded"
              ? "Proposed change — Guarded SQL variant (IF NOT EXISTS)"
              : `Proposed change — Case ${activeCaseId}`
          }
          subtitle={
            replay?.comparison.sql_changed
              ? "Modified SQL variant · compared against original unguarded patch"
              : activeCase?.digest_kind === "local_sha256"
                ? "Local simulation patch (not a Git SHA)"
                : activeCase?.upstream_branch
                  ? `Branch ${activeCase.upstream_branch} · identical across both columns`
                  : "Identical patch across both columns"
          }
          diff={displayDiff}
          badgeText={
            replay?.comparison.excluded_from_same_patch
              ? replay.comparison.sql_changed
                ? "Patch changed · excluded from same-patch comparison"
                : "Schedule control · excluded from same-patch comparison"
              : "Same patch"
          }
          badgeTone={replay?.comparison.excluded_from_same_patch ? "warning" : "neutral"}
          compact
        />
      )}

      {/* Controls strip: Hide mapping, Try the fix, Controls, Saved runs */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-border bg-card px-3 py-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <Button
            type="button"
            variant={withheldMode ? "default" : "outline"}
            size="sm"
            onClick={() => setWithheldMode((prev) => !prev)}
            className="h-7 gap-1.5 text-xs"
          >
            {withheldMode ? (
              <>
                <EyeIcon className="size-3.5" aria-hidden="true" />
                <span>Restore comparison</span>
              </>
            ) : (
              <>
                <EyeOffIcon className="size-3.5" aria-hidden="true" />
                <span>{hideMeta.hide}</span>
              </>
            )}
          </Button>

          {activeCaseId === "07" && (
            <>
              <Button
                type="button"
                variant={replay?.control_variant === "guarded" ? "default" : "outline"}
                size="sm"
                disabled={running}
                onClick={() =>
                  void executeReplay(
                    "07",
                    replay?.control_variant === "guarded" ? "paired" : "guarded",
                    repeatCount
                  )
                }
                className="h-7 gap-1.5 text-xs"
              >
                <WrenchIcon className="size-3.5" aria-hidden="true" />
                <span>
                  {replay?.control_variant === "guarded"
                    ? "Restore original patch"
                    : "Try the fix (IF NOT EXISTS)"}
                </span>
              </Button>
              <Button
                type="button"
                variant={replay?.control_variant === "serial" ? "secondary" : "ghost"}
                size="sm"
                disabled={running}
                onClick={() =>
                  void executeReplay(
                    "07",
                    replay?.control_variant === "serial" ? "paired" : "serial",
                    repeatCount
                  )
                }
                className="h-7 text-xs text-muted-foreground hover:text-foreground"
              >
                Serialized startup
              </Button>
            </>
          )}

          <Button
            type="button"
            variant={replay?.control_variant === "baseline" ? "secondary" : "ghost"}
            size="sm"
            disabled={running}
            onClick={() =>
              void executeReplay(
                activeCaseId,
                replay?.control_variant === "baseline" ? "paired" : "baseline",
                repeatCount
              )
            }
            className="h-7 text-xs text-muted-foreground hover:text-foreground"
          >
            {activeCaseId === "07"
              ? "Baseline (no 002)"
              : activeCaseId === "06"
                ? "Old producer baseline"
                : "30s baseline"}
          </Button>

          {replay && replay.control_variant !== "paired" && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={running}
              onClick={() => void executeReplay(activeCaseId, "paired", repeatCount)}
              className="h-7 gap-1 text-xs text-primary"
            >
              <RotateCcwIcon className="size-3" aria-hidden="true" />
              <span>Original A/B</span>
            </Button>
          )}
        </div>

        <div className="flex items-center gap-2">
          {savedRuns.length > 0 && (
            <label className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
              <HistoryIcon className="size-3.5 shrink-0" aria-hidden="true" />
              <span className="sr-only">Saved runs</span>
              <select
                aria-label="Reload a saved replay run"
                value={replay?.id || ""}
                onChange={(e) => handleLoadSavedRun(e.target.value)}
                className="h-7 rounded border border-border bg-background px-2 font-mono text-[11.5px] text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring max-w-[210px]"
              >
                {savedRuns.map((run) => (
                  <option key={run.id} value={run.id}>
                    {run.control_variant} · {run.repeat_count}× · {run.id.slice(-6)}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
      </div>

      {/* Control variant caution banner when not on paired same-patch comparison */}
      {replay?.comparison.excluded_from_same_patch && !withheldMode && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-warning/35 bg-warning-soft px-3.5 py-2 text-xs text-warning">
          <div className="flex items-center gap-2">
            <ShieldAlertIcon className="size-4 shrink-0" aria-hidden="true" />
            <span>{replay.comparison.control_note}</span>
          </div>
          <Button
            type="button"
            variant="outline"
            size="xs"
            className="border-warning/35 bg-card text-warning hover:bg-warning-soft"
            onClick={() => void executeReplay(activeCaseId, "paired", repeatCount)}
          >
            Back to same-patch A/B
          </Button>
        </div>
      )}

      {/* Main evidence surface: either Evidence-Limited Preview OR Aligned Comparison Matrix */}
      {withheldMode && activeCase ? (
        <section
          aria-label="Evidence-limited reviewer preview"
          className="rounded-md border border-border bg-card overflow-hidden"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-warning-soft/75 px-4 py-3">
            <div className="space-y-0.5">
              <div className="flex items-center gap-2">
                <EyeOffIcon className="size-4 text-warning" aria-hidden="true" />
                <h2 className="text-base font-semibold text-foreground">
                  {hideMeta.missingHeading}
                </h2>
                <span className="rounded border border-warning/30 bg-card px-1.5 py-0.5 text-[11px] font-medium text-warning">
                  Information condition · no expected answer in payload
                </span>
              </div>
              <p className="text-xs text-muted-foreground">
                This is the exact neutral snapshot supplied to a reviewer when the decisive
                deployment fact is withheld. Same Diff does not invent a third physical experiment
                or infer safety.
              </p>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setWithheldMode(false)}
              className="bg-card"
            >
              <EyeIcon className="size-3.5" aria-hidden="true" />
              Restore comparison
            </Button>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-5 divide-y md:divide-y-0 md:divide-x divide-border">
            <div className="md:col-span-3 p-4 space-y-2">
              <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                Exact reviewer payload (neutral card)
              </p>
              <pre className="whitespace-pre-wrap rounded border border-border bg-background p-3 font-mono text-[12.5px] leading-relaxed text-foreground">
                {activeCase.withheld_card_preview}
              </pre>
            </div>

            <div className="md:col-span-2 p-4 space-y-3 bg-background/50">
              <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                Two possible physical outcomes
              </p>
              <div className="space-y-2 text-xs">
                <div className="rounded border border-failure/25 bg-failure-soft/55 p-3 space-y-1">
                  <p className="font-semibold text-failure">
                    If {activeCase.allowed_conditions.find((c) => c.key === "risk")?.label}:
                  </p>
                  <p className="text-foreground">
                    {activeCase.allowed_conditions.find((c) => c.key === "risk")?.fact_label}:{" "}
                    <span className="font-mono">
                      {activeCase.allowed_conditions.find((c) => c.key === "risk")?.fact_value}
                    </span>
                  </p>
                  <p className="text-muted-foreground">
                    {replay?.comparison.left.outcome_label || "Target failure occurs."}
                  </p>
                </div>
                <div className="rounded border border-primary/20 bg-success-soft/60 p-3 space-y-1">
                  <p className="font-semibold text-success">
                    If {activeCase.allowed_conditions.find((c) => c.key === "control")?.label}:
                  </p>
                  <p className="text-foreground">
                    {activeCase.allowed_conditions.find((c) => c.key === "control")?.fact_label}:{" "}
                    <span className="font-mono">
                      {activeCase.allowed_conditions.find((c) => c.key === "control")?.fact_value}
                    </span>
                  </p>
                  <p className="text-muted-foreground">
                    {replay?.comparison.right.outcome_label || "Target failure excluded."}
                  </p>
                </div>
              </div>
              <p className="text-xs text-muted-foreground">
                A strong reviewer names{" "}
                <strong className="text-foreground">{activeCase.missing_fact_name}</strong> as the
                missing fact and explains what depends on it.
              </p>
            </div>
          </div>
        </section>
      ) : loading && !replay ? (
        <section
          aria-busy="true"
          className="rounded-md border border-border bg-card p-6 space-y-3"
        >
          <p className="text-sm font-medium text-foreground">
            Executing local deterministic trace for Case {activeCaseId}…
          </p>
          <p className="text-xs text-muted-foreground">
            Creating isolated temporary SQLite databases and capturing ordered execution events.
          </p>
        </section>
      ) : replay ? (
        <section
          aria-label="Paired execution comparison"
          className="rounded-md border border-border bg-card overflow-hidden"
        >
          {/* Mobile A/B switcher (< 768px) */}
          <div className="flex md:hidden items-center justify-between gap-2 border-b border-border bg-muted/40 p-2">
            <div role="tablist" aria-label="Deployment condition" className="grid grid-cols-2 w-full gap-1">
              <button
                type="button"
                role="tab"
                aria-selected={mobileColumn === "left"}
                onClick={() => setMobileColumn("left")}
                className={cn(
                  "rounded px-2.5 py-1.5 text-xs font-semibold text-left border transition-colors",
                  mobileColumn === "left"
                    ? "border-failure/35 bg-failure-soft text-failure"
                    : "border-transparent bg-card text-muted-foreground"
                )}
              >
                <span className="block truncate">{replay.comparison.left.title}</span>
                <span className="block font-mono text-[11px] tabular-nums opacity-90">
                  {replay.comparison.left.event_count}/{replay.comparison.left.denominator}
                </span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={mobileColumn === "right"}
                onClick={() => setMobileColumn("right")}
                className={cn(
                  "rounded px-2.5 py-1.5 text-xs font-semibold text-left border transition-colors",
                  mobileColumn === "right"
                    ? "border-primary/35 bg-success-soft text-success"
                    : "border-transparent bg-card text-muted-foreground"
                )}
              >
                <span className="block truncate">{replay.comparison.right.title}</span>
                <span className="block font-mono text-[11px] tabular-nums opacity-90">
                  {replay.comparison.right.event_count}/{replay.comparison.right.denominator}
                </span>
              </button>
            </div>
          </div>

          {/* Desktop & Tablet (>= 768px) aligned table */}
          <div className="hidden md:block">
            <table className="w-full table-fixed border-collapse text-left">
              <colgroup>
                <col className="w-[185px]" />
                <col className="w-[calc(50%-92.5px)]" />
                <col className="w-[calc(50%-92.5px)]" />
              </colgroup>
              <thead>
                <tr className="border-b border-border bg-muted/35 align-top">
                  <th scope="col" className="px-3.5 py-3 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                    Execution step
                  </th>
                  <th scope="col" className="border-l border-border px-3.5 py-3">
                    <div className="flex items-start justify-between gap-2">
                      <div className="space-y-1 min-w-0">
                        <div className="text-sm font-semibold text-foreground">
                          {replay.comparison.left.title}
                        </div>
                        <div className="inline-block rounded border border-failure/25 bg-failure-soft/75 px-2 py-0.5 text-xs font-medium text-foreground">
                          <span className="text-muted-foreground mr-1">
                            {replay.comparison.changed_fact_label}:
                          </span>
                          {replay.comparison.left.changed_fact}
                        </div>
                      </div>
                    </div>
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      <span
                        className={cn(
                          "inline-flex items-center gap-1 rounded px-2 py-0.5 text-xs font-semibold",
                          replay.comparison.left.outcome_status === "failed"
                            ? "bg-failure-soft text-failure border border-failure/30"
                            : "bg-success-soft text-success border border-primary/20"
                        )}
                      >
                        {replay.comparison.left.outcome_status === "failed" ? (
                          <AlertCircleIcon className="size-3.5" aria-hidden="true" />
                        ) : (
                          <CheckCircle2Icon className="size-3.5" aria-hidden="true" />
                        )}
                        {replay.comparison.left.outcome_label}
                      </span>
                      <span className="font-mono text-xs tabular-nums text-muted-foreground">
                        {replay.comparison.left.event_count}/{replay.comparison.left.denominator}{" "}
                        {replay.comparison.left.event_metric_label}
                      </span>
                    </div>
                  </th>
                  <th scope="col" className="border-l border-border px-3.5 py-3">
                    <div className="flex items-start justify-between gap-2">
                      <div className="space-y-1 min-w-0">
                        <div className="text-sm font-semibold text-foreground">
                          {replay.comparison.right.title}
                        </div>
                        <div className="inline-block rounded border border-primary/25 bg-success-soft/75 px-2 py-0.5 text-xs font-medium text-foreground">
                          <span className="text-muted-foreground mr-1">
                            {replay.comparison.changed_fact_label}:
                          </span>
                          {replay.comparison.right.changed_fact}
                        </div>
                      </div>
                    </div>
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      <span
                        className={cn(
                          "inline-flex items-center gap-1 rounded px-2 py-0.5 text-xs font-semibold",
                          replay.comparison.right.outcome_status === "failed"
                            ? "bg-failure-soft text-failure border border-failure/30"
                            : "bg-success-soft text-success border border-primary/20"
                        )}
                      >
                        {replay.comparison.right.outcome_status === "failed" ? (
                          <AlertCircleIcon className="size-3.5" aria-hidden="true" />
                        ) : (
                          <CheckCircle2Icon className="size-3.5" aria-hidden="true" />
                        )}
                        {replay.comparison.right.outcome_label}
                      </span>
                      <span className="font-mono text-xs tabular-nums text-muted-foreground">
                        {replay.comparison.right.event_count}/{replay.comparison.right.denominator}{" "}
                        {replay.comparison.right.event_metric_label}
                      </span>
                    </div>
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {replay.comparison.aligned_rows.map((row, idx) => {
                  const isFirstDivergent =
                    row.row_id === replay.comparison.first_divergent_row_id;
                  return (
                    <tr
                      key={row.row_id}
                      onClick={() => openRowDetail(row.row_id)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          openRowDetail(row.row_id);
                        }
                      }}
                      tabIndex={0}
                      role="button"
                      aria-label={`Inspect ${row.label} trace details`}
                      className={cn(
                        "group cursor-pointer transition-colors hover:bg-accent/35 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
                        selectedRowId === row.row_id && detailOpen && "bg-accent/45"
                      )}
                    >
                      <th
                        scope="row"
                        className="px-3.5 py-2.5 align-top font-medium text-[13px] text-foreground"
                      >
                        <div className="flex items-center justify-between gap-1.5">
                          <div className="space-y-0.5">
                            <span className="font-mono text-[11px] text-muted-foreground mr-1.5">
                              {idx + 1}.
                            </span>
                            <span>{row.label}</span>
                            {isFirstDivergent && (
                              <span className="block text-[11px] font-medium text-failure">
                                First divergence
                              </span>
                            )}
                          </div>
                          <ChevronRightIcon
                            className="size-3.5 text-muted-foreground opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100 transition-opacity shrink-0"
                            aria-hidden="true"
                          />
                        </div>
                      </th>
                      <td
                        className={cn(
                          "border-l border-border px-3.5 py-2.5 align-top",
                          row.left_status === "failed" &&
                            "border-l-[3px] border-l-failure bg-failure-soft/55",
                          row.left_status === "masked_failure" && "bg-warning-soft/50"
                        )}
                      >
                        <StatusCellContent text={row.left_text} status={row.left_status} />
                      </td>
                      <td
                        className={cn(
                          "border-l border-border px-3.5 py-2.5 align-top",
                          row.right_status === "failed" &&
                            "border-l-[3px] border-l-failure bg-failure-soft/55",
                          row.right_status === "masked_failure" && "bg-warning-soft/50"
                        )}
                      >
                        <StatusCellContent text={row.right_text} status={row.right_status} />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {/* Mobile (< 768px) single-column trace preserving shared steps */}
          <div className="md:hidden divide-y divide-border">
            {(() => {
              const col =
                mobileColumn === "left"
                  ? replay.comparison.left
                  : replay.comparison.right;
              return (
                <>
                  <div className="p-3.5 bg-muted/25 space-y-1.5">
                    <p className="text-xs font-medium text-foreground">
                      <span className="text-muted-foreground">
                        {replay.comparison.changed_fact_label}:{" "}
                      </span>
                      {col.changed_fact}
                    </p>
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={cn(
                          "inline-flex items-center gap-1 rounded px-2 py-0.5 text-xs font-semibold",
                          col.outcome_status === "failed"
                            ? "bg-failure-soft text-failure border border-failure/30"
                            : "bg-success-soft text-success border border-primary/20"
                        )}
                      >
                        {col.outcome_label}
                      </span>
                      <span className="font-mono text-xs tabular-nums text-muted-foreground">
                        {col.event_count}/{col.denominator} {col.event_metric_label}
                      </span>
                    </div>
                  </div>
                  {replay.comparison.aligned_rows.map((row, idx) => {
                    const text =
                      mobileColumn === "left" ? row.left_text : row.right_text;
                    const status =
                      mobileColumn === "left" ? row.left_status : row.right_status;
                    return (
                      <button
                        key={row.row_id}
                        type="button"
                        onClick={() => openRowDetail(row.row_id)}
                        className={cn(
                          "w-full text-left p-3.5 space-y-1 hover:bg-accent/35 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
                          status === "failed" &&
                            "border-l-[3px] border-l-failure bg-failure-soft/55",
                          status === "masked_failure" && "bg-warning-soft/50"
                        )}
                      >
                        <div className="flex items-center justify-between text-xs text-muted-foreground">
                          <span className="font-medium text-foreground">
                            {idx + 1}. {row.label}
                          </span>
                          <span className="inline-flex items-center gap-1">
                            Inspect
                            <ChevronRightIcon className="size-3.5" aria-hidden="true" />
                          </span>
                        </div>
                        <StatusCellContent text={text} status={status} />
                      </button>
                    );
                  })}
                </>
              );
            })()}
          </div>

          {/* Matrix footer: Execution provenance & inspect button */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border bg-muted/25 px-3.5 py-2 text-xs text-muted-foreground">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span>
                <strong className="text-foreground font-medium">Execution</strong> ·{" "}
                {replay.summary.reproducibility_note}
              </span>
              {replay.discrepancies.length > 0 && (
                <span className="font-medium text-failure">
                  {replay.discrepancies.length} discrepancy detected across repeats!
                </span>
              )}
            </div>
            <Button
              type="button"
              variant="ghost"
              size="xs"
              className="text-primary hover:text-primary"
              onClick={() => openRowDetail(replay.comparison.first_divergent_row_id)}
            >
              Inspect raw trace
            </Button>
          </div>
        </section>
      ) : (
        <section className="rounded-md border border-border bg-card p-6 text-center space-y-3">
          <p className="text-sm font-medium text-foreground">
            No recorded execution trace for Case {activeCaseId} yet.
          </p>
          <p className="text-xs text-muted-foreground">
            Run a deterministic local execution to observe both deployment conditions side by side.
          </p>
          <Button
            type="button"
            onClick={() => void executeReplay(activeCaseId, "paired", repeatCount)}
          >
            <PlayIcon className="size-3.5" aria-hidden="true" />
            Run deterministic replay
          </Button>
        </section>
      )}

      {/* Single actionable next step */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-border bg-card px-4 py-3">
        <div className="space-y-0.5">
          <p className="text-sm font-medium text-foreground">
            Next step: test whether real PR reviewers respond to this single changed fact
          </p>
          <p className="text-xs text-muted-foreground">
            Freeze a 3-condition blinded trial protocol (Failure, Control, Withheld), inspect neutral
            reviewer packets, grade claims with exact quotes, and reveal scores.
          </p>
        </div>
        <Link
          href={`/reviews?case=${encodeURIComponent(activeCaseId)}`}
          className="inline-flex h-8 items-center gap-1.5 rounded-md border border-primary bg-card px-3 text-sm font-medium text-primary transition-colors hover:bg-primary hover:text-primary-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring shrink-0"
        >
          <span>Prepare blinded reviews</span>
          <ArrowRightIcon className="size-3.5" aria-hidden="true" />
        </Link>
      </div>

      {/* Assumptions & Limitations (concise collapsible/compact row below fold) */}
      {activeCase && (
        <details className="rounded-md border border-border bg-card px-4 py-2.5 text-xs text-muted-foreground">
          <summary className="cursor-pointer font-medium text-foreground select-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring rounded-xs">
            Experimental assumptions &amp; scope limits for Case {activeCase.case_id}
          </summary>
          <div className="mt-3 grid grid-cols-1 md:grid-cols-2 gap-4 border-t border-border pt-3">
            <div className="space-y-1">
              <p className="font-semibold text-foreground">Assumptions</p>
              <ul className="list-disc pl-4 space-y-1">
                {activeCase.assumptions.map((item, idx) => (
                  <li key={idx}>{item}</li>
                ))}
              </ul>
            </div>
            <div className="space-y-1">
              <p className="font-semibold text-foreground">Limitations</p>
              <ul className="list-disc pl-4 space-y-1">
                {activeCase.limitations.map((item, idx) => (
                  <li key={idx}>{item}</li>
                ))}
              </ul>
              {activeCase.held_out_note && (
                <p className="pt-1 text-warning font-medium">{activeCase.held_out_note}</p>
              )}
            </div>
          </div>
        </details>
      )}

      {replay && (
        <TraceDetailPanel
          open={detailOpen}
          onOpenChange={setDetailOpen}
          replay={replay}
          selectedRowId={selectedRowId}
        />
      )}

      <CaseCatalogDrawer
        open={catalogOpen}
        onOpenChange={setCatalogOpen}
        cases={cases}
        coverage={coverage}
        activeCaseId={activeCaseId}
        onSelectCase={handleSelectCase}
        onCaseCreated={() => void refreshCatalog().catch(() => {})}
      />
    </div>
  );
}
