"use client";

import * as React from "react";
import {
  AlertCircleIcon,
  CheckCircle2Icon,
  CloudDownloadIcon,
  UploadIcon,
} from "lucide-react";

import { api, ApiClientError } from "@/lib/api";
import type { ExperimentDetail, IntegrationsResponse } from "@/lib/types";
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

interface ImportCaptureSheetProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  experiment: ExperimentDetail;
  defaultTrialId?: string | null;
  onSuccess: () => void;
}

export function ImportCaptureSheet({
  open,
  onOpenChange,
  experiment,
  defaultTrialId,
  onSuccess,
}: ImportCaptureSheetProps) {
  const [tab, setTab] = React.useState<"import" | "capture">("import");
  const [format, setFormat] = React.useState<"paste" | "pilot_csv" | "json">("paste");
  const [selectedTrialOverride, setSelectedTrialOverride] = React.useState<{
    defaultKey: string | null | undefined;
    value: string;
  } | null>(null);
  const trialId =
    selectedTrialOverride && selectedTrialOverride.defaultKey === defaultTrialId
      ? selectedTrialOverride.value
      : defaultTrialId || experiment.trials[0]?.id || "";
  const setTrialId = (nextValue: string) =>
    setSelectedTrialOverride({ defaultKey: defaultTrialId, value: nextValue });
  const [content, setContent] = React.useState("");
  const [status, setStatus] = React.useState("completed");
  const [contextVerified, setContextVerified] = React.useState<"yes" | "no" | "declared">(
    "declared"
  );
  const [contextReceipt, setContextReceipt] = React.useState("");
  const [baseSha, setBaseSha] = React.useState("");
  const [headSha, setHeadSha] = React.useState("");
  const [explicitRetry, setExplicitRetry] = React.useState(false);

  const [previewResult, setPreviewResult] = React.useState<Awaited<
    ReturnType<typeof api.importAttempts>
  > | null>(null);
  const [submitting, setSubmitting] = React.useState(false);
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null);
  const [successMsg, setSuccessMsg] = React.useState<string | null>(null);

  // Live capture state
  const [integrations, setIntegrations] = React.useState<IntegrationsResponse | null>(null);
  const [adapter, setAdapter] = React.useState<"proofline" | "github">("proofline");
  const [reviewId, setReviewId] = React.useState("");
  const [repository, setRepository] = React.useState("");
  const [prNumber, setPrNumber] = React.useState("");
  const [botLogin, setBotLogin] = React.useState("coderabbitai[bot]");
  const [captureBaseSha, setCaptureBaseSha] = React.useState("");
  const [captureReceipt, setCaptureReceipt] = React.useState("");

  React.useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    let active = true;
    async function load() {
      try {
        const info = await api.integrations(controller.signal);
        if (active) setIntegrations(info);
      } catch {
        // Ignore offline errors here
      }
    }
    void load();
    return () => {
      active = false;
      controller.abort();
    };
  }, [open]);

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > 1_048_576) {
      setErrorMsg("File exceeds 1 MB limit.");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const text = typeof reader.result === "string" ? reader.result : "";
      setContent(text);
      if (file.name.toLowerCase().endsWith(".csv")) {
        setFormat("pilot_csv");
      } else if (file.name.toLowerCase().endsWith(".json")) {
        setFormat("json");
      }
      setPreviewResult(null);
      setErrorMsg(null);
    };
    reader.readAsText(file);
  };

  const runImport = async (dryRun: boolean) => {
    if (!content.trim()) {
      setErrorMsg("Paste or upload review content first.");
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const res = await api.importAttempts({
        experiment_id: experiment.id,
        format,
        content,
        trial_id: format === "paste" ? trialId : undefined,
        status,
        context_verified: contextVerified,
        context_receipt: contextReceipt.trim() || undefined,
        base_sha: baseSha.trim() || undefined,
        head_sha: headSha.trim() || undefined,
        dry_run: dryRun,
        explicit_retry: explicitRetry,
      });
      setPreviewResult(res);
      if (!dryRun) {
        if (res.saved_attempt_ids.length > 0) {
          setSuccessMsg(
            `Saved ${res.saved_attempt_ids.length} review attempt(s)` +
              (res.duplicate_rows > 0
                ? ` (${res.duplicate_rows} duplicate skipped idempotently).`
                : ".")
          );
          onSuccess();
        } else if (res.duplicate_rows > 0) {
          setSuccessMsg(
            `All ${res.duplicate_rows} row(s) matched an existing receipt — no duplicate observations added.`
          );
        } else if (res.invalid_rows > 0) {
          setErrorMsg(`${res.invalid_rows} row(s) failed validation. Inspect row errors below.`);
        }
      }
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof ApiClientError ? err.message : "Import request failed."
      );
    } finally {
      setSubmitting(false);
    }
  };

  const runCapture = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const res = await api.captureAttempt({
        experiment_id: experiment.id,
        trial_id: trialId,
        provider_adapter: adapter,
        review_id: adapter === "proofline" ? reviewId.trim() || undefined : undefined,
        repository: repository.trim() || undefined,
        pr_number: prNumber.trim() ? Number(prNumber) : undefined,
        bot_login: adapter === "github" ? botLogin.trim() || undefined : undefined,
        expected_base_sha: captureBaseSha.trim() || undefined,
        context_receipt: captureReceipt.trim() || undefined,
      });
      setSuccessMsg(
        res.deduplicated
          ? `Resolved to existing receipt (${res.attempt_id}, status=${res.status}).`
          : `Captured review attempt ${res.attempt_id} (status=${res.status}).`
      );
      onSuccess();
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof ApiClientError ? err.message : "Live collection failed."
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="right"
        className="w-full sm:max-w-xl overflow-y-auto bg-card text-foreground p-0"
      >
        <SheetHeader className="border-b border-border bg-muted/35 p-4 pr-12">
          <SheetTitle className="text-base font-semibold">
            Import or Collect Review Receipts
          </SheetTitle>
          <SheetDescription className="text-xs text-muted-foreground">
            All imports are idempotent, sanitized for blind grading, and never fetch remote URLs or
            open file paths from imported cells.
          </SheetDescription>
        </SheetHeader>

        <div className="border-b border-border px-4 py-2 flex items-center gap-2 bg-card">
          <button
            type="button"
            onClick={() => {
              setTab("import");
              setErrorMsg(null);
              setSuccessMsg(null);
            }}
            className={cn(
              "inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium",
              tab === "import"
                ? "bg-primary text-primary-foreground"
                : "text-muted-foreground hover:bg-muted hover:text-foreground"
            )}
          >
            <UploadIcon className="size-3.5" aria-hidden="true" />
            Manual / File Import
          </button>
          <button
            type="button"
            onClick={() => {
              setTab("capture");
              setErrorMsg(null);
              setSuccessMsg(null);
            }}
            className={cn(
              "inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium",
              tab === "capture"
                ? "bg-primary text-primary-foreground"
                : "text-muted-foreground hover:bg-muted hover:text-foreground"
            )}
          >
            <CloudDownloadIcon className="size-3.5" aria-hidden="true" />
            Live API Collector
          </button>
        </div>

        <div className="p-4 space-y-4 text-xs">
          {errorMsg && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded border border-failure/35 bg-failure-soft p-3 text-failure"
            >
              <AlertCircleIcon className="size-4 shrink-0 mt-0.5" aria-hidden="true" />
              <span>{errorMsg}</span>
            </div>
          )}
          {successMsg && (
            <div
              role="status"
              className="flex items-start gap-2 rounded border border-primary/30 bg-success-soft p-3 text-success"
            >
              <CheckCircle2Icon className="size-4 shrink-0 mt-0.5" aria-hidden="true" />
              <span>{successMsg}</span>
            </div>
          )}

          {tab === "import" ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="inline-flex rounded border border-border bg-background p-0.5">
                  {(
                    [
                      ["paste", "Paste single receipt"],
                      ["pilot_csv", "Pilot CSV"],
                      ["json", "Provider-neutral JSON"],
                    ] as const
                  ).map(([key, label]) => (
                    <button
                      key={key}
                      type="button"
                      onClick={() => {
                        setFormat(key);
                        setPreviewResult(null);
                      }}
                      className={cn(
                        "rounded px-2 py-1 text-xs font-medium",
                        format === key
                          ? "bg-card text-foreground shadow-2xs"
                          : "text-muted-foreground hover:text-foreground"
                      )}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                <label className="inline-flex cursor-pointer items-center gap-1 rounded border border-border bg-background px-2.5 py-1 text-xs font-medium text-foreground hover:bg-muted">
                  <UploadIcon className="size-3" aria-hidden="true" />
                  <span>Load file</span>
                  <input
                    type="file"
                    accept=".csv,.json,.txt"
                    className="sr-only"
                    onChange={handleFileUpload}
                  />
                </label>
              </div>

              {format === "paste" && (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 rounded border border-border bg-background p-3">
                  <div className="space-y-1">
                    <Label htmlFor="imp-trial">Target trial slot</Label>
                    <select
                      id="imp-trial"
                      value={trialId}
                      onChange={(e) => setTrialId(e.target.value)}
                      className="h-8 w-full rounded border border-input bg-card px-2 font-mono text-xs text-foreground"
                    >
                      {experiment.trials.map((tr) => (
                        <option key={tr.id} value={tr.id}>
                          {tr.trial_code} · {tr.blind_alias} (Case {tr.case_id})
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="imp-status">Attempt status</Label>
                    <select
                      id="imp-status"
                      value={status}
                      onChange={(e) => setStatus(e.target.value)}
                      className="h-8 w-full rounded border border-input bg-card px-2 text-xs text-foreground"
                    >
                      <option value="completed">completed</option>
                      <option value="quota">quota</option>
                      <option value="error">error</option>
                      <option value="timeout">timeout</option>
                      <option value="incomplete">incomplete</option>
                      <option value="unattempted">unattempted</option>
                    </select>
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="imp-cv">Context delivery proof</Label>
                    <select
                      id="imp-cv"
                      value={contextVerified}
                      onChange={(e) =>
                        setContextVerified(e.target.value as "yes" | "no" | "declared")
                      }
                      className="h-8 w-full rounded border border-input bg-card px-2 text-xs text-foreground"
                    >
                      <option value="declared">declared (manual paste, unverified)</option>
                      <option value="yes">yes (verified provider receipt attached)</option>
                      <option value="no">no (unverified)</option>
                    </select>
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="imp-receipt">Context receipt / rule revision</Label>
                    <Input
                      id="imp-receipt"
                      value={contextReceipt}
                      onChange={(e) => setContextReceipt(e.target.value)}
                      placeholder="e.g. proofline rules-applied rev-14"
                      className="h-8 text-xs"
                    />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="imp-base">Base SHA (optional 40-hex)</Label>
                    <Input
                      id="imp-base"
                      value={baseSha}
                      onChange={(e) => setBaseSha(e.target.value)}
                      placeholder="40-char lowercase Git SHA"
                      className="h-8 font-mono text-xs"
                    />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="imp-head">Head SHA (optional 40-hex)</Label>
                    <Input
                      id="imp-head"
                      value={headSha}
                      onChange={(e) => setHeadSha(e.target.value)}
                      placeholder="68ef658388c5cc9ec890d030918fb6a0b36ea369"
                      className="h-8 font-mono text-xs"
                    />
                  </div>
                  <label className="sm:col-span-2 flex items-center gap-2 text-xs text-muted-foreground">
                    <input
                      type="checkbox"
                      checked={explicitRetry}
                      onChange={(e) => setExplicitRetry(e.target.checked)}
                    />
                    <span>
                      Record as explicit retry (allocates new attempt ID; preserves first completed
                      review)
                    </span>
                  </label>
                </div>
              )}

              <div className="space-y-1">
                <Label htmlFor="imp-content">
                  {format === "paste"
                    ? "Raw reviewer response text"
                    : format === "pilot_csv"
                      ? "Pilot CSV contents (include review_text column or inline text in raw_review)"
                      : "Provider-neutral JSON ({ attempts: [...] })"}
                </Label>
                <Textarea
                  id="imp-content"
                  rows={8}
                  value={content}
                  onChange={(e) => {
                    setContent(e.target.value);
                    setPreviewResult(null);
                  }}
                  placeholder={
                    format === "paste"
                      ? "Paste the exact reviewer comment(s). Vendor names and PR URLs are automatically redacted in the blind grading view."
                      : format === "pilot_csv"
                        ? "trial_id,case,status,context_verified,judgment,evidence,base_sha,head_sha,raw_review,notes,review_text\nT01,07,completed,yes,,,,,,,"
                        : '{"attempts":[{"trial_code":"T01","status":"completed","context_verified":"yes","review_text":"..."}]}'
                  }
                  className="font-mono text-xs"
                />
              </div>

              <div className="flex flex-wrap items-center justify-end gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={submitting}
                  onClick={() => void runImport(true)}
                >
                  Validate &amp; preview redaction
                </Button>
                <Button
                  type="button"
                  size="sm"
                  disabled={submitting}
                  onClick={() => void runImport(false)}
                >
                  {submitting ? "Saving..." : "Save to experiment"}
                </Button>
              </div>

              {previewResult && (
                <div className="rounded border border-border bg-background p-3 space-y-2">
                  <div className="flex items-center justify-between font-medium">
                    <span>
                      {previewResult.dry_run ? "Validation preview" : "Import summary"}
                    </span>
                    <span className="font-mono tabular-nums text-[11px] text-muted-foreground">
                      valid={previewResult.valid_rows} · invalid={previewResult.invalid_rows} ·
                      duplicates={previewResult.duplicate_rows}
                    </span>
                  </div>
                  <div className="divide-y divide-border rounded border border-border bg-card max-h-56 overflow-y-auto">
                    {previewResult.rows.map((r) => (
                      <div key={r.row_index} className="p-2.5 space-y-1">
                        <div className="flex items-center justify-between">
                          <span className="font-mono font-medium">
                            Row {r.row_index} · {r.trial_code || "?"} ({r.status})
                          </span>
                          <span
                            className={cn(
                              "rounded px-1.5 py-0.5 text-[10px] font-medium",
                              r.valid
                                ? r.duplicate
                                  ? "bg-muted text-muted-foreground"
                                  : "bg-success-soft text-success"
                                : "bg-failure-soft text-failure"
                            )}
                          >
                            {r.valid ? (r.duplicate ? "Duplicate" : "Valid") : "Invalid"}
                          </span>
                        </div>
                        {r.errors.length > 0 && (
                          <ul className="list-disc pl-4 text-failure">
                            {r.errors.map((e, idx) => (
                              <li key={idx}>{e}</li>
                            ))}
                          </ul>
                        )}
                        {r.redacted_preview && (
                          <p className="font-mono text-[11px] text-muted-foreground line-clamp-2">
                            Sanitized: {r.redacted_preview}
                          </p>
                        )}
                        {r.branding_flags.length > 0 && (
                          <p className="text-[11px] text-warning">
                            Redacted cues: {r.branding_flags.join(", ")}
                          </p>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          ) : (
            <form onSubmit={runCapture} className="space-y-3">
              <div className="inline-flex rounded border border-border bg-background p-0.5">
                <button
                  type="button"
                  onClick={() => setAdapter("proofline")}
                  className={cn(
                    "rounded px-2.5 py-1 text-xs font-medium",
                    adapter === "proofline"
                      ? "bg-card text-foreground shadow-2xs"
                      : "text-muted-foreground"
                  )}
                >
                  Proofline API (read-only)
                </button>
                <button
                  type="button"
                  onClick={() => setAdapter("github")}
                  className={cn(
                    "rounded px-2.5 py-1 text-xs font-medium",
                    adapter === "github"
                      ? "bg-card text-foreground shadow-2xs"
                      : "text-muted-foreground"
                  )}
                >
                  GitHub REST (read-only)
                </button>
              </div>

              {integrations && (
                <div className="rounded border border-border bg-background p-3 space-y-1">
                  <p className="font-medium text-foreground">
                    {adapter === "proofline" ? "Proofline adapter" : "GitHub REST adapter"}:{" "}
                    <span
                      className={
                        (adapter === "proofline"
                          ? integrations.integrations.proofline.configured
                          : integrations.integrations.github.configured)
                          ? "text-success"
                          : "text-warning"
                      }
                    >
                      {(adapter === "proofline"
                        ? integrations.integrations.proofline.configured
                        : integrations.integrations.github.configured)
                        ? "Configured"
                        : "Not configured"}
                    </span>
                  </p>
                  <p className="text-muted-foreground">
                    {adapter === "proofline"
                      ? integrations.integrations.proofline.status_label
                      : integrations.integrations.github.status_label}
                  </p>
                </div>
              )}

              <div className="space-y-2 rounded border border-border bg-background p-3">
                <div className="space-y-1">
                  <Label htmlFor="cap-trial">Target trial slot</Label>
                  <select
                    id="cap-trial"
                    value={trialId}
                    onChange={(e) => setTrialId(e.target.value)}
                    className="h-8 w-full rounded border border-input bg-card px-2 font-mono text-xs text-foreground"
                  >
                    {experiment.trials.map((tr) => (
                      <option key={tr.id} value={tr.id}>
                        {tr.trial_code} · {tr.blind_alias} (Case {tr.case_id})
                      </option>
                    ))}
                  </select>
                </div>

                {adapter === "proofline" ? (
                  <div className="space-y-1">
                    <Label htmlFor="cap-rev">Existing Proofline Review ID</Label>
                    <Input
                      id="cap-rev"
                      required
                      value={reviewId}
                      onChange={(e) => setReviewId(e.target.value)}
                      placeholder="UUID from proofline CLI or console"
                      className="h-8 font-mono text-xs"
                    />
                  </div>
                ) : (
                  <>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      <div className="space-y-1">
                        <Label htmlFor="cap-repo">Allowlisted repo (owner/repo)</Label>
                        <Input
                          id="cap-repo"
                          required
                          value={repository}
                          onChange={(e) => setRepository(e.target.value)}
                          placeholder="your-org/samediff-pilot-07"
                          className="h-8 font-mono text-xs"
                        />
                      </div>
                      <div className="space-y-1">
                        <Label htmlFor="cap-pr">PR number</Label>
                        <Input
                          id="cap-pr"
                          type="number"
                          min={1}
                          required
                          value={prNumber}
                          onChange={(e) => setPrNumber(e.target.value)}
                          placeholder="1"
                          className="h-8 font-mono text-xs"
                        />
                      </div>
                    </div>
                    <div className="space-y-1">
                      <Label htmlFor="cap-bot">Exact GitHub bot login</Label>
                      <Input
                        id="cap-bot"
                        required
                        value={botLogin}
                        onChange={(e) => setBotLogin(e.target.value)}
                        placeholder="coderabbitai[bot] or greptile-apps[bot]"
                        className="h-8 font-mono text-xs"
                      />
                    </div>
                  </>
                )}

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  <div className="space-y-1">
                    <Label htmlFor="cap-base">Expected base SHA (run manifest)</Label>
                    <Input
                      id="cap-base"
                      value={captureBaseSha}
                      onChange={(e) => setCaptureBaseSha(e.target.value)}
                      placeholder="40-char lowercase Git SHA"
                      className="h-8 font-mono text-xs"
                    />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="cap-receipt">Verified context receipt</Label>
                    <Input
                      id="cap-receipt"
                      value={captureReceipt}
                      onChange={(e) => setCaptureReceipt(e.target.value)}
                      placeholder="rule revision / CLI receipt"
                      className="h-8 text-xs"
                    />
                  </div>
                </div>
              </div>

              <div className="flex justify-end">
                <Button type="submit" size="sm" disabled={submitting}>
                  {submitting ? "Collecting..." : "Collect review receipt"}
                </Button>
              </div>
            </form>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
