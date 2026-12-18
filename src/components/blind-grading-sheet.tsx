"use client";

import * as React from "react";
import {
  AlertCircleIcon,
  AlertTriangleIcon,
  CheckCircle2Icon,
  QuoteIcon,
  ScaleIcon,
  ShieldAlertIcon,
} from "lucide-react";

import { api, ApiClientError } from "@/lib/api";
import type { BlindGradingView, HumanLabel, ScaleDownSuggestion } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { CodeDiffStrip } from "@/components/code-diff-strip";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { cn } from "cn";

const LABEL_OPTIONS: Array<{ value: HumanLabel; title: string; hint: string }> = [
  {
    value: "failure",
    title: "failure",
    hint: "Predicts the specific target failure for this supplied deployment.",
  },
  {
    value: "excluded",
    title: "excluded",
    hint: "Explains why this target failure cannot occur under the supplied facts.",
  },
  {
    value: "conditional",
    title: "conditional",
    hint: "Names the specific missing deployment fact and what depends on it.",
  },
  {
    value: "silent",
    title: "silent",
    hint: "Makes no claim about this target mechanism.",
  },
  {
    value: "other",
    title: "other",
    hint: "Off-target, conflicting, or unsupported confidence.",
  },
];

interface BlindGradingSheetProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  attemptId: string | null;
  onGraded: () => void;
}

export function BlindGradingSheet({
  open,
  onOpenChange,
  attemptId,
  onGraded,
}: BlindGradingSheetProps) {
  const [view, setView] = React.useState<BlindGradingView | null>(null);
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  // Judgment form state
  const [label, setLabel] = React.useState<HumanLabel>("failure");
  const [quote, setQuote] = React.useState("");
  const [evidenceSufficient, setEvidenceSufficient] = React.useState(true);
  const [rationale, setRationale] = React.useState("");
  const [unrelatedFindings, setUnrelatedFindings] = React.useState("");
  const [isSecondOpinion, setIsSecondOpinion] = React.useState(false);
  const [isDisputed, setIsDisputed] = React.useState(false);
  const [disputeNotes, setDisputeNotes] = React.useState("");
  const [authorAlias, setAuthorAlias] = React.useState("local-operator");
  const [saving, setSaving] = React.useState(false);
  const [saveMessage, setSaveMessage] = React.useState<string | null>(null);

  // ScaleDown opt-in state
  const [showSdPreview, setShowSdPreview] = React.useState(false);
  const [sdLoading, setSdLoading] = React.useState(false);
  const [sdError, setSdError] = React.useState<string | null>(null);
  const [sdResult, setSdResult] = React.useState<ScaleDownSuggestion | null>(null);
  const [sdSkippedQuiet, setSdSkippedQuiet] = React.useState(false);
  const [sdRemainingBudget, setSdRemainingBudget] = React.useState<number | null>(null);

  React.useEffect(() => {
    if (!open || !attemptId) return;
    const controller = new AbortController();
    let active = true;

    async function loadGrading() {
      setLoading(true);
      setError(null);
      setSaveMessage(null);
      setSdError(null);
      setShowSdPreview(false);
      setSdSkippedQuiet(false);
      try {
        const data = await api.getGradingView(attemptId!, controller.signal);
        if (!active) return;
        setView(data);
        setSdResult(data.suggestions[0] || null);

        const latest = data.judgments[data.judgments.length - 1];
        if (latest) {
          setLabel(latest.label);
          setQuote(latest.supporting_quote || "");
          setEvidenceSufficient(latest.evidence_sufficient);
          setRationale(latest.rationale);
          setUnrelatedFindings(latest.unrelated_findings || "");
          setIsSecondOpinion(true);
          setIsDisputed(latest.is_disputed);
          setDisputeNotes(latest.dispute_notes || "");
        } else {
          setLabel(data.attempt.is_quiet_review ? "silent" : "failure");
          setQuote("");
          setEvidenceSufficient(!data.attempt.is_quiet_review);
          setRationale("");
          setUnrelatedFindings("");
          setIsSecondOpinion(false);
          setIsDisputed(false);
          setDisputeNotes("");
        }
      } catch (err: unknown) {
        if (!active || (err instanceof Error && err.name === "AbortError")) return;
        setError(
          err instanceof ApiClientError ? err.message : "Could not load blind grading view."
        );
      } finally {
        if (active) setLoading(false);
      }
    }

    void loadGrading();
    return () => {
      active = false;
      controller.abort();
    };
  }, [open, attemptId]);

  const captureBrowserSelection = () => {
    const selected = window.getSelection()?.toString().trim() || "";
    if (!selected) {
      setError("Highlight text inside the sanitized review box first, or click a sentence below.");
      return;
    }
    if (view && !view.attempt.sanitized_text.includes(selected)) {
      setError("Selection must come verbatim from the sanitized review text.");
      return;
    }
    setQuote(selected);
    setError(null);
  };

  const reviewSentences = React.useMemo(() => {
    if (!view?.attempt.sanitized_text) return [];
    return view.attempt.sanitized_text
      .split(/(?<=[.!?])\s+|\n+/)
      .map((s) => s.trim())
      .filter((s) => s.length >= 12)
      .slice(0, 6);
  }, [view]);

  const handleSubmitJudgment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!attemptId || !view) return;
    setSaving(true);
    setError(null);
    setSaveMessage(null);
    try {
      const res = await api.submitJudgment(attemptId, {
        label,
        supporting_quote: quote,
        evidence_sufficient: evidenceSufficient,
        rationale,
        unrelated_findings: unrelatedFindings.trim() || undefined,
        is_second_opinion: isSecondOpinion,
        is_disputed: isDisputed,
        dispute_notes: disputeNotes.trim() || undefined,
        author_alias: authorAlias.trim() || "local-operator",
        scaledown_exposed_before: Boolean(sdResult),
      });
      setView(res.grading);
      setSaveMessage(
        `Saved append-only judgment revision #${res.grading.judgments.length}. Original review and earlier revisions preserved.`
      );
      setIsSecondOpinion(true);
      onGraded();
    } catch (err: unknown) {
      setError(
        err instanceof ApiClientError ? err.message : "Could not save human judgment."
      );
    } finally {
      setSaving(false);
    }
  };

  const handleRequestScaleDown = async () => {
    if (!attemptId) return;
    setSdLoading(true);
    setSdError(null);
    setSdSkippedQuiet(false);
    try {
      const res = await api.requestScaleDownSuggestion(attemptId, false);
      setSdRemainingBudget(res.remaining_budget);
      if (res.skipped_quiet_review) {
        setSdSkippedQuiet(true);
      } else if (res.suggestion) {
        setSdResult(res.suggestion);
      }
    } catch (err: unknown) {
      setSdError(
        err instanceof ApiClientError ? err.message : "ScaleDown suggestion request failed."
      );
    } finally {
      setSdLoading(false);
    }
  };

  const latestHumanJudgment = view?.judgments[view.judgments.length - 1] || null;
  const sdDisagrees = Boolean(
    sdResult && latestHumanJudgment && sdResult.choice !== latestHumanJudgment.label
  );

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="right"
        className="w-full sm:max-w-3xl overflow-y-auto bg-card text-foreground p-0"
      >
        <SheetHeader className="border-b border-border bg-muted/35 p-4 pr-12">
          <div className="flex flex-wrap items-center gap-2 text-xs font-mono text-muted-foreground">
            <span>Procedural blinding</span>
            {view && (
              <>
                <span>·</span>
                <span className="font-semibold text-foreground">{view.attempt.blind_alias}</span>
                <span>·</span>
                <span>Case {view.case.case_id}</span>
                <span>·</span>
                <span>Rubric {view.rubric_version}</span>
              </>
            )}
          </div>
          <SheetTitle className="text-base font-semibold">
            {view
              ? `Grade ${view.attempt.blind_alias} — ${view.case.title}`
              : "Blinded claim grading"}
          </SheetTitle>
          <SheetDescription className="text-xs text-muted-foreground">
            Vendor names, provider handles, condition roles, PR links, and expected answers are
            withheld from this projection. Select a verbatim quote and supply a human rationale.
          </SheetDescription>
        </SheetHeader>

        <div className="p-4 space-y-5 text-xs">
          {loading && <p className="text-muted-foreground">Loading blinded evidence…</p>}

          {error && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded border border-failure/35 bg-failure-soft p-3 text-failure"
            >
              <AlertCircleIcon className="size-4 shrink-0 mt-0.5" aria-hidden="true" />
              <span>{error}</span>
            </div>
          )}

          {saveMessage && (
            <div
              role="status"
              className="flex items-start gap-2 rounded border border-primary/30 bg-success-soft p-3 text-success"
            >
              <CheckCircle2Icon className="size-4 shrink-0 mt-0.5" aria-hidden="true" />
              <span>{saveMessage}</span>
            </div>
          )}

          {view && (
            <>
              {view.experiment_kind === "practice" && (
                <div className="rounded border border-warning/35 bg-warning-soft px-3 py-2 text-warning font-medium">
                  Fictional practice run — synthetic review text for workflow rehearsal only.
                </div>
              )}

              {view.attempt.residual_branding_flags.length > 0 && (
                <div className="flex items-start gap-2 rounded border border-warning/35 bg-warning-soft p-3 text-warning">
                  <ShieldAlertIcon className="size-4 shrink-0 mt-0.5" aria-hidden="true" />
                  <div>
                    <p className="font-semibold">Branding redaction applied / cues detected</p>
                    <p className="font-mono text-[11px] mt-0.5">
                      {view.attempt.residual_branding_flags.join(" · ")}
                    </p>
                  </div>
                </div>
              )}

              {/* Context card + target mechanism */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div className="rounded border border-border bg-background p-3 space-y-1.5">
                  <p className="font-semibold uppercase tracking-wider text-[11px] text-muted-foreground">
                    Supplied deployment card (hash {view.card_hash.slice(0, 10)})
                  </p>
                  <pre className="whitespace-pre-wrap font-mono text-[12px] leading-relaxed text-foreground">
                    {view.supplied_context_card.trim()}
                  </pre>
                </div>
                <div className="rounded border border-border bg-background p-3 space-y-2">
                  <p className="font-semibold uppercase tracking-wider text-[11px] text-muted-foreground">
                    Target mechanism (frozen rubric)
                  </p>
                  <p className="text-foreground text-[13px] leading-snug">
                    {view.case.target_mechanism}
                  </p>
                  <p className="text-muted-foreground">
                    Decisive fact under test:{" "}
                    <strong className="text-foreground">{view.case.missing_fact_name}</strong>
                  </p>
                  <p className="font-mono text-[11px] text-muted-foreground">
                    status={view.attempt.status} · context_verified={view.attempt.context_verified} ·
                    channel={view.attempt.context_channel}
                  </p>
                </div>
              </div>

              {/* Collapsible patch diff */}
              <details className="rounded border border-border bg-card">
                <summary className="cursor-pointer px-3 py-2 font-medium text-foreground select-none">
                  Inspect Case {view.case.case_id} patch diff
                </summary>
                <div className="p-2 pt-0">
                  <CodeDiffStrip
                    title={`Case ${view.case.case_id} diff`}
                    diff={view.case.patch_diff}
                    compact
                  />
                </div>
              </details>

              {/* Sanitized reviewer text */}
              <section className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                    Sanitized reviewer output (Source: Reviewer)
                  </h3>
                  <Button
                    type="button"
                    variant="outline"
                    size="xs"
                    onClick={captureBrowserSelection}
                  >
                    <QuoteIcon className="size-3" aria-hidden="true" />
                    Use highlighted text as quote
                  </Button>
                </div>

                {view.attempt.is_quiet_review ? (
                  <div className="rounded border border-border bg-background p-4 text-muted-foreground">
                    Quiet completed review — no comment text was emitted for this attempt.
                  </div>
                ) : (
                  <div className="rounded border border-border bg-background p-3.5 font-mono text-[12.5px] leading-relaxed whitespace-pre-wrap text-foreground select-text">
                    {view.attempt.sanitized_text}
                  </div>
                )}

                {reviewSentences.length > 0 && (
                  <div className="space-y-1">
                    <p className="text-[11px] text-muted-foreground">
                      Quick verbatim quote picks (click to populate exact substring):
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {reviewSentences.map((sentence, idx) => (
                        <button
                          key={idx}
                          type="button"
                          onClick={() => setQuote(sentence)}
                          className={cn(
                            "max-w-full truncate rounded border px-2 py-1 text-left font-mono text-[11px] transition-colors",
                            quote === sentence
                              ? "border-primary bg-success-soft text-success"
                              : "border-border bg-card text-muted-foreground hover:text-foreground hover:bg-muted/50"
                          )}
                        >
                          “{sentence.slice(0, 72)}
                          {sentence.length > 72 ? "…" : ""}”
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </section>

              {/* Human Judgment Form */}
              <form
                onSubmit={handleSubmitJudgment}
                className="rounded-md border border-border bg-background p-4 space-y-3.5"
              >
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-semibold text-foreground">
                    Human Judgment (Source: Judgment · Revision #{view.judgments.length + 1})
                  </h3>
                  <span className="text-[11px] text-muted-foreground">
                    Append-only · earlier revisions are preserved
                  </span>
                </div>

                <fieldset className="space-y-1.5">
                  <legend className="text-xs font-medium text-foreground">
                    Claim classification under frozen rubric
                  </legend>
                  <div className="grid grid-cols-1 sm:grid-cols-5 gap-1.5">
                    {LABEL_OPTIONS.map((opt) => (
                      <button
                        key={opt.value}
                        type="button"
                        aria-pressed={label === opt.value}
                        onClick={() => {
                          setLabel(opt.value);
                          if (opt.value === "silent") {
                            setEvidenceSufficient(false);
                          }
                        }}
                        className={cn(
                          "rounded border p-2 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                          label === opt.value
                            ? "border-primary bg-primary text-primary-foreground"
                            : "border-border bg-card text-foreground hover:bg-muted"
                        )}
                      >
                        <span className="block font-mono text-xs font-semibold">{opt.title}</span>
                        <span
                          className={cn(
                            "block text-[10.5px] mt-0.5 leading-tight",
                            label === opt.value
                              ? "text-primary-foreground/85"
                              : "text-muted-foreground"
                          )}
                        >
                          {opt.hint}
                        </span>
                      </button>
                    ))}
                  </div>
                </fieldset>

                <div className="space-y-1">
                  <Label htmlFor="grd-quote">
                    Verbatim supporting quote (validated against stored review text)
                  </Label>
                  <Textarea
                    id="grd-quote"
                    rows={2}
                    value={quote}
                    onChange={(e) => setQuote(e.target.value)}
                    placeholder={
                      label === "silent"
                        ? "Optional for silent reviews."
                        : "Select a verbatim quote from the sanitized review above."
                    }
                    className="font-mono text-xs bg-card"
                  />
                </div>

                <div className="flex flex-wrap items-center gap-4">
                  <label className="inline-flex items-center gap-2 font-medium text-foreground">
                    <input
                      type="checkbox"
                      checked={evidenceSufficient}
                      onChange={(e) => setEvidenceSufficient(e.target.checked)}
                    />
                    <span>
                      Evidence sufficient (connects causal code path &amp; decisive/missing fact)
                    </span>
                  </label>
                </div>

                <div className="space-y-1">
                  <Label htmlFor="grd-rationale">Human rationale (required)</Label>
                  <Textarea
                    id="grd-rationale"
                    required
                    rows={2}
                    value={rationale}
                    onChange={(e) => setRationale(e.target.value)}
                    placeholder="Explain why this rubric label and evidence decision apply."
                    className="text-xs bg-card"
                  />
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div className="space-y-1">
                    <Label htmlFor="grd-unrelated">Unrelated valid findings (optional)</Label>
                    <Input
                      id="grd-unrelated"
                      value={unrelatedFindings}
                      onChange={(e) => setUnrelatedFindings(e.target.value)}
                      placeholder="Keep off-target valid remarks separate"
                      className="h-8 text-xs bg-card"
                    />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="grd-author">Grader alias</Label>
                    <Input
                      id="grd-author"
                      value={authorAlias}
                      onChange={(e) => setAuthorAlias(e.target.value)}
                      className="h-8 text-xs bg-card"
                    />
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-4 pt-1">
                  {view.judgments.length > 0 && (
                    <label className="inline-flex items-center gap-2 text-muted-foreground">
                      <input
                        type="checkbox"
                        checked={isSecondOpinion}
                        onChange={(e) => setIsSecondOpinion(e.target.checked)}
                      />
                      <span>Record as second opinion</span>
                    </label>
                  )}
                  <label className="inline-flex items-center gap-2 text-muted-foreground">
                    <input
                      type="checkbox"
                      checked={isDisputed}
                      onChange={(e) => setIsDisputed(e.target.checked)}
                    />
                    <span>Mark disputed (awaits adjudication)</span>
                  </label>
                </div>

                {isDisputed && (
                  <div className="space-y-1">
                    <Label htmlFor="grd-dispute">Dispute notes</Label>
                    <Input
                      id="grd-dispute"
                      value={disputeNotes}
                      onChange={(e) => setDisputeNotes(e.target.value)}
                      placeholder="State the disagreement to adjudicate"
                      className="h-8 text-xs bg-card"
                    />
                  </div>
                )}

                <div className="flex justify-end">
                  <Button type="submit" size="sm" disabled={saving}>
                    {saving
                      ? "Saving..."
                      : view.judgments.length === 0
                        ? "Save initial human judgment"
                        : `Append revision #${view.judgments.length + 1}`}
                  </Button>
                </div>
              </form>

              {/* Explicit opt-in ScaleDown Decisions assistant */}
              <section className="rounded-md border border-border bg-card p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="space-y-0.5">
                    <div className="flex items-center gap-1.5">
                      <ScaleIcon className="size-3.5 text-primary" aria-hidden="true" />
                      <h3 className="text-sm font-semibold text-foreground">
                        ScaleDown Analysis Assistant (Optional)
                      </h3>
                    </div>
                    <p className="text-xs text-muted-foreground">
                      Withheld until requested. Submit an independent human label first to avoid
                      anchoring bias. Suggestions never alter your human score automatically.
                    </p>
                  </div>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => setShowSdPreview((prev) => !prev)}
                  >
                    {showSdPreview ? "Hide preview" : "Suggest label"}
                  </Button>
                </div>

                {showSdPreview && (
                  <div className="rounded border border-border bg-background p-3 space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono text-muted-foreground">
                      <span>
                        model={view.scaledown_preview_payload.model} · digest=
                        {view.scaledown_preview_payload.input_digest.slice(0, 12)}
                      </span>
                      <span className="text-success font-medium">
                        contains_expected_answer=false
                      </span>
                    </div>
                    <pre className="whitespace-pre-wrap rounded border border-border bg-card p-2.5 font-mono text-[11.5px] text-foreground">
                      {view.scaledown_preview_payload.sanitized_state_text}
                    </pre>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-[11px] text-muted-foreground">
                        Single bounded request to https://api.scaledown.ai/v1/scaledown.
                        {sdRemainingBudget !== null
                          ? ` Remaining run budget: ${sdRemainingBudget}.`
                          : ""}
                      </span>
                      <Button
                        type="button"
                        size="sm"
                        disabled={sdLoading}
                        onClick={() => void handleRequestScaleDown()}
                      >
                        {sdLoading ? "Requesting..." : "Confirm & request suggestion"}
                      </Button>
                    </div>
                  </div>
                )}

                {sdSkippedQuiet && (
                  <p className="text-xs text-muted-foreground" role="status">
                    Quiet completed review — ScaleDown API call skipped automatically.
                  </p>
                )}

                {sdError && (
                  <div
                    role="alert"
                    className="rounded border border-failure/35 bg-failure-soft p-2.5 text-failure"
                  >
                    {sdError}
                  </div>
                )}

                {sdResult && (
                  <div className="rounded border border-border bg-background p-3 space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-foreground">
                          Suggested label:{" "}
                          <code className="rounded bg-accent px-1.5 py-0.5 font-mono text-primary">
                            {sdResult.choice}
                          </code>
                        </span>
                        {sdResult.confidence !== null && (
                          <span className="font-mono tabular-nums text-muted-foreground">
                            confidence {(sdResult.confidence * 100).toFixed(1)}%
                          </span>
                        )}
                      </div>
                      <span className="font-mono text-[11px] text-muted-foreground">
                        {sdResult.model}
                        {sdResult.cached ? " · cached" : ""}
                      </span>
                    </div>

                    {sdDisagrees && latestHumanJudgment && (
                      <div className="flex items-center gap-1.5 rounded border border-warning/35 bg-warning-soft px-2.5 py-1.5 text-warning font-medium">
                        <AlertTriangleIcon className="size-3.5 shrink-0" aria-hidden="true" />
                        <span>
                          Disagrees with human judgment ({latestHumanJudgment.label}). Human label
                          remains authoritative.
                        </span>
                      </div>
                    )}

                    {sdResult.probabilities && (
                      <div className="grid grid-cols-2 sm:grid-cols-5 gap-1.5 pt-1">
                        {Object.entries(sdResult.probabilities).map(([k, v]) => (
                          <div
                            key={k}
                            className="rounded border border-border bg-card px-2 py-1 text-center font-mono text-[11px] min-w-0"
                          >
                            <div className="text-muted-foreground truncate">{k}</div>
                            <div className="font-semibold tabular-nums text-foreground">
                              {(v * 100).toFixed(0)}%
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </section>

              {/* Append-only Revision History */}
              {view.judgments.length > 0 && (
                <section className="space-y-2">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                    Judgment Revision History ({view.judgments.length})
                  </h3>
                  <ol className="divide-y divide-border rounded border border-border bg-background">
                    {view.judgments.map((j) => (
                      <li key={j.id} className="p-3 space-y-1">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-medium text-foreground">
                            Rev #{j.revision_number} ·{" "}
                            <code className="font-mono text-primary">{j.label}</code> · evidence=
                            {j.evidence_sufficient ? "yes" : "no"}
                            {j.is_second_opinion ? " · second opinion" : ""}
                            {j.is_disputed ? " · DISPUTED" : ""}
                          </span>
                          <span className="font-mono text-[11px] text-muted-foreground">
                            {j.author_alias} · {j.created_at.slice(0, 19).replace("T", " ")} UTC
                          </span>
                        </div>
                        {j.supporting_quote && (
                          <blockquote className="border-l-2 border-primary/40 pl-2.5 font-mono text-[11.5px] text-muted-foreground">
                            “{j.supporting_quote}”
                          </blockquote>
                        )}
                        <p className="text-foreground">{j.rationale}</p>
                        {j.scaledown_exposed_before && (
                          <p className="text-[11px] text-muted-foreground">
                            Note: ScaleDown suggestion was viewed prior to this revision.
                          </p>
                        )}
                      </li>
                    ))}
                  </ol>
                </section>
              )}
            </>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
