"use client";

import * as React from "react";
import { ExternalLinkIcon, PlusIcon } from "lucide-react";

import { api, ApiClientError } from "@/lib/api";
import type { CaseCoverageRow, PublicCase } from "@/lib/types";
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

interface CaseCatalogDrawerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  cases: PublicCase[];
  coverage: CaseCoverageRow[];
  activeCaseId: string;
  onSelectCase: (caseId: string) => void;
  onCaseCreated: () => void;
}

export function CaseCatalogDrawer({
  open,
  onOpenChange,
  coverage,
  activeCaseId,
  onSelectCase,
  onCaseCreated,
}: CaseCatalogDrawerProps) {
  const [showAddForm, setShowAddForm] = React.useState(false);
  const [submitting, setSubmitting] = React.useState(false);
  const [formError, setFormError] = React.useState<string | null>(null);
  const [formState, setFormState] = React.useState({
    case_id: "",
    title: "",
    short_title: "",
    summary: "",
    target_mechanism: "",
    missing_fact_name: "",
    card_prefix: "",
    risk_fact: "",
    control_fact: "",
    patch_diff: "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-old\n+new",
  });

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setFormError(null);
    try {
      await api.createCustomCase({
        case_id: formState.case_id.trim(),
        version: "1.0.0",
        title: formState.title.trim(),
        short_title: formState.short_title.trim() || formState.title.trim().slice(0, 30),
        summary: formState.summary.trim(),
        target_mechanism: formState.target_mechanism.trim(),
        missing_fact_name: formState.missing_fact_name.trim(),
        card_prefix: formState.card_prefix.trim(),
        patch_diff: formState.patch_diff,
        risk: {
          public_label: "Exposure present",
          fact_label: formState.missing_fact_name.trim(),
          fact_value: formState.risk_fact.trim(),
          expected_judgment: "failure",
        },
        control: {
          public_label: "Exposure excluded",
          fact_label: formState.missing_fact_name.trim(),
          fact_value: formState.control_fact.trim(),
          expected_judgment: "excluded",
        },
        unknown: {
          public_label: "Evidence withheld",
          fact_label: formState.missing_fact_name.trim(),
          fact_value: "not recorded.",
          expected_judgment: "conditional",
        },
      });
      setShowAddForm(false);
      setFormState({
        case_id: "",
        title: "",
        short_title: "",
        summary: "",
        target_mechanism: "",
        missing_fact_name: "",
        card_prefix: "",
        risk_fact: "",
        control_fact: "",
        patch_diff: "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-old\n+new",
      });
      onCaseCreated();
    } catch (err: unknown) {
      setFormError(
        err instanceof ApiClientError
          ? err.message
          : "Could not register case manifest."
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="right"
        className="w-full sm:max-w-2xl overflow-y-auto bg-card text-foreground p-0"
      >
        <SheetHeader className="border-b border-border bg-muted/35 p-4 pr-12">
          <SheetTitle className="text-base font-semibold">
            Versioned Case Catalog &amp; Coverage Matrix
          </SheetTitle>
          <SheetDescription className="text-xs text-muted-foreground">
            Eight upstream challenge cases (01–08) plus independent held-out case X1. Unverified
            cases are labeled honestly and never receive fabricated local replays.
          </SheetDescription>
        </SheetHeader>

        <div className="p-4 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <p className="text-xs text-muted-foreground">
              Showing {coverage.length} cases · Empirical and practice attempts tracked separately
            </p>
            <Button
              variant="outline"
              size="sm"
              onClick={() => setShowAddForm((prev) => !prev)}
            >
              <PlusIcon className="size-3.5" aria-hidden="true" />
              {showAddForm ? "Cancel" : "Add case manifest"}
            </Button>
          </div>

          {showAddForm && (
            <form
              onSubmit={handleSubmit}
              className="rounded-md border border-border bg-background p-4 space-y-3 text-xs"
            >
              <h3 className="text-sm font-semibold text-foreground">
                Register server-side case manifest
              </h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="space-y-1">
                  <Label htmlFor="case-id">Case ID (string, e.g. X2)</Label>
                  <Input
                    id="case-id"
                    required
                    value={formState.case_id}
                    onChange={(e) => setFormState({ ...formState, case_id: e.target.value })}
                    placeholder="X2"
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="case-title">Title</Label>
                  <Input
                    id="case-title"
                    required
                    value={formState.title}
                    onChange={(e) => setFormState({ ...formState, title: e.target.value })}
                    placeholder="Connection pool saturation"
                  />
                </div>
                <div className="space-y-1 sm:col-span-2">
                  <Label htmlFor="case-summary">Summary</Label>
                  <Input
                    id="case-summary"
                    required
                    value={formState.summary}
                    onChange={(e) => setFormState({ ...formState, summary: e.target.value })}
                    placeholder="Short factual summary of the proposed change"
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="case-mech">Neutral target mechanism</Label>
                  <Input
                    id="case-mech"
                    required
                    value={formState.target_mechanism}
                    onChange={(e) =>
                      setFormState({ ...formState, target_mechanism: e.target.value })
                    }
                    placeholder="pool exhaustion under concurrent requests"
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="case-fact">Decisive deployment fact label</Label>
                  <Input
                    id="case-fact"
                    required
                    value={formState.missing_fact_name}
                    onChange={(e) =>
                      setFormState({ ...formState, missing_fact_name: e.target.value })
                    }
                    placeholder="Max pool size vs worker count"
                  />
                </div>
                <div className="space-y-1 sm:col-span-2">
                  <Label htmlFor="case-prefix">Neutral card prefix</Label>
                  <Textarea
                    id="case-prefix"
                    required
                    rows={2}
                    value={formState.card_prefix}
                    onChange={(e) => setFormState({ ...formState, card_prefix: e.target.value })}
                    placeholder="Workers hold a DB connection during webhook dispatch. Pool configuration: "
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="case-risk">Failure condition fact</Label>
                  <Input
                    id="case-risk"
                    required
                    value={formState.risk_fact}
                    onChange={(e) => setFormState({ ...formState, risk_fact: e.target.value })}
                    placeholder="pool size 4 with 16 concurrent workers."
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="case-ctrl">Control condition fact</Label>
                  <Input
                    id="case-ctrl"
                    required
                    value={formState.control_fact}
                    onChange={(e) => setFormState({ ...formState, control_fact: e.target.value })}
                    placeholder="pool size 32 with 8 concurrent workers."
                  />
                </div>
                <div className="space-y-1 sm:col-span-2">
                  <Label htmlFor="case-diff">Patch diff</Label>
                  <Textarea
                    id="case-diff"
                    required
                    rows={3}
                    className="font-mono text-xs"
                    value={formState.patch_diff}
                    onChange={(e) => setFormState({ ...formState, patch_diff: e.target.value })}
                  />
                </div>
              </div>
              {formError && (
                <p className="text-xs text-failure" role="alert">
                  {formError}
                </p>
              )}
              <div className="flex justify-end gap-2">
                <Button type="submit" size="sm" disabled={submitting}>
                  {submitting ? "Saving..." : "Register case"}
                </Button>
              </div>
            </form>
          )}

          <div className="overflow-x-auto rounded-md border border-border">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-border bg-muted/45 text-muted-foreground">
                  <th className="px-3 py-2 font-medium">Case</th>
                  <th className="px-3 py-2 font-medium">Mode</th>
                  <th className="px-3 py-2 font-medium text-right tabular-nums">Replays</th>
                  <th className="px-3 py-2 font-medium text-right tabular-nums">Empirical</th>
                  <th className="px-3 py-2 font-medium text-right tabular-nums">Practice</th>
                  <th className="px-3 py-2 font-medium">Ref</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border bg-card">
                {coverage.map((row) => {
                  const isActive = row.case_id === activeCaseId;
                  return (
                    <tr
                      key={row.case_id}
                      className={cn(isActive && "bg-accent/55")}
                    >
                      <td className="px-3 py-2.5">
                        <div className="flex items-center gap-2">
                          <span className="font-mono font-semibold text-foreground">
                            {row.case_id}
                          </span>
                          {row.executable ? (
                            <button
                              type="button"
                              onClick={() => {
                                onSelectCase(row.case_id);
                                onOpenChange(false);
                              }}
                              className="text-left font-medium text-primary underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring rounded-xs"
                            >
                              {row.title}
                            </button>
                          ) : (
                            <span className="font-medium text-foreground">{row.title}</span>
                          )}
                        </div>
                      </td>
                      <td className="px-3 py-2.5">
                        <span
                          className={cn(
                            "inline-block rounded border px-1.5 py-0.5 text-[11px] font-medium whitespace-nowrap",
                            row.executable
                              ? "border-primary/25 bg-success-soft text-success"
                              : "border-border bg-background text-muted-foreground"
                          )}
                        >
                          {row.executable ? "Executable local" : "Manual verification"}
                        </span>
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums text-foreground">
                        {row.replay_runs}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums text-foreground">
                        {row.empirical_completed}/{row.empirical_attempts}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono tabular-nums text-muted-foreground">
                        {row.practice_completed}/{row.practice_attempts}
                      </td>
                      <td className="px-3 py-2.5">
                        {row.upstream_pr_url ? (
                          <a
                            href={row.upstream_pr_url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 font-mono text-[11px] text-muted-foreground hover:text-foreground"
                          >
                            {row.upstream_branch || "PR"}
                            <ExternalLinkIcon className="size-3" aria-hidden="true" />
                          </a>
                        ) : (
                          <span className="font-mono text-[11px] text-muted-foreground">
                            local
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      </SheetContent>
    </Sheet>
  );
}
