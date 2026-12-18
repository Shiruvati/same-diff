"use client";

import * as React from "react";
import {
  AlertCircleIcon,
  AlertTriangleIcon,
  CheckCircle2Icon,
  CheckIcon,
  CopyIcon,
} from "lucide-react";

import type { OrderedEvent, ReplayRun } from "@/lib/types";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Button } from "@/components/ui/button";
import { cn } from "cn";

interface TraceDetailPanelProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  replay: ReplayRun;
  selectedRowId: string | null;
}

function EventStatusBadge({ status }: { status: OrderedEvent["status"] }) {
  if (status === "error") {
    return (
      <span className="inline-flex items-center gap-1 rounded border border-failure/30 bg-failure-soft px-1.5 py-0.5 text-[11px] font-medium text-failure">
        <AlertCircleIcon className="size-3" aria-hidden="true" />
        Failed
      </span>
    );
  }
  if (status === "warning") {
    return (
      <span className="inline-flex items-center gap-1 rounded border border-warning/30 bg-warning-soft px-1.5 py-0.5 text-[11px] font-medium text-warning">
        <AlertTriangleIcon className="size-3" aria-hidden="true" />
        Caution
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded border border-primary/20 bg-success-soft px-1.5 py-0.5 text-[11px] font-medium text-success">
      <CheckCircle2Icon className="size-3" aria-hidden="true" />
      OK
    </span>
  );
}

export function TraceDetailPanel({
  open,
  onOpenChange,
  replay,
  selectedRowId,
}: TraceDetailPanelProps) {
  const [tab, setTab] = React.useState<"ordered" | "raw">("ordered");
  const [copiedRaw, setCopiedRaw] = React.useState(false);

  const selectedRow = replay.comparison.aligned_rows.find(
    (r) => r.row_id === selectedRowId
  );
  const rawJson = React.useMemo(
    () =>
      JSON.stringify(
        {
          id: replay.id,
          case_id: replay.case_id,
          control_variant: replay.control_variant,
          repeat_count: replay.repeat_count,
          environment: replay.environment,
          discrepancies: replay.discrepancies,
          raw_traces: replay.raw_traces,
        },
        null,
        2
      ),
    [replay]
  );

  const copyRaw = () => {
    navigator.clipboard
      ?.writeText(rawJson)
      .then(() => {
        setCopiedRaw(true);
        setTimeout(() => setCopiedRaw(false), 1800);
      })
      .catch(() => {});
  };

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="right"
        className="w-full sm:max-w-xl overflow-y-auto bg-card text-foreground p-0"
      >
        <SheetHeader className="border-b border-border bg-muted/35 p-4 pr-12">
          <div className="flex items-center gap-2 text-xs font-mono text-muted-foreground">
            <span>Execution trace</span>
            <span>·</span>
            <span>{replay.id}</span>
          </div>
          <SheetTitle className="text-base font-semibold text-foreground">
            {selectedRow ? selectedRow.label : "Ordered execution events"}
          </SheetTitle>
          <SheetDescription className="text-xs text-muted-foreground">
            Deterministic local execution ({replay.environment.python_version}, SQLite{" "}
            {replay.environment.sqlite_version}). Discrepancies across {replay.repeat_count}{" "}
            repeat{replay.repeat_count === 1 ? "" : "s"}:{" "}
            <strong className="font-mono text-foreground">{replay.discrepancies.length}</strong>.
          </SheetDescription>
        </SheetHeader>

        <div className="flex items-center justify-between border-b border-border px-4 py-2 bg-card">
          <div className="inline-flex rounded border border-border bg-background p-0.5">
            <button
              type="button"
              onClick={() => setTab("ordered")}
              className={cn(
                "rounded px-2.5 py-1 text-xs font-medium transition-colors",
                tab === "ordered"
                  ? "bg-card text-foreground shadow-2xs"
                  : "text-muted-foreground hover:text-foreground"
              )}
            >
              Ordered events
            </button>
            <button
              type="button"
              onClick={() => setTab("raw")}
              className={cn(
                "rounded px-2.5 py-1 text-xs font-medium transition-colors",
                tab === "raw"
                  ? "bg-card text-foreground shadow-2xs"
                  : "text-muted-foreground hover:text-foreground"
              )}
            >
              Raw trace JSON
            </button>
          </div>
          {tab === "raw" && (
            <Button variant="outline" size="xs" onClick={copyRaw}>
              {copiedRaw ? (
                <>
                  <CheckIcon className="size-3 text-primary" aria-hidden="true" />
                  Copied
                </>
              ) : (
                <>
                  <CopyIcon className="size-3" aria-hidden="true" />
                  Copy JSON
                </>
              )}
            </Button>
          )}
        </div>

        <div className="p-4 space-y-5">
          {tab === "ordered" ? (
            <>
              {(
                [
                  ["left", replay.comparison.left],
                  ["right", replay.comparison.right],
                ] as const
              ).map(([side, col]) => (
                <section key={side} className="space-y-2">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-semibold text-foreground">{col.title}</h3>
                      <p className="text-xs text-muted-foreground">{col.changed_fact}</p>
                    </div>
                    <span
                      className={cn(
                        "rounded border px-2 py-0.5 font-mono text-xs tabular-nums",
                        col.outcome_status === "failed"
                          ? "border-failure/30 bg-failure-soft text-failure"
                          : "border-primary/20 bg-success-soft text-success"
                      )}
                    >
                      {col.event_count}/{col.denominator} {col.event_metric_label}
                    </span>
                  </div>

                  <ol className="divide-y divide-border rounded-md border border-border bg-background">
                    {col.ordered_events.map((ev) => {
                      const highlighted = selectedRowId === ev.step_id;
                      return (
                        <li
                          key={`${side}-${ev.seq}`}
                          className={cn(
                            "p-3 text-xs space-y-1.5",
                            highlighted && "bg-accent/55",
                            ev.status === "error" && "border-l-[3px] border-l-failure bg-failure-soft/45"
                          )}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-medium text-foreground">
                              <span className="font-mono text-muted-foreground mr-1.5">
                                {String(ev.seq).padStart(2, "0")}
                              </span>
                              {ev.actor}
                            </span>
                            <EventStatusBadge status={ev.status} />
                          </div>
                          <pre className="overflow-x-auto rounded border border-border/80 bg-card px-2 py-1 font-mono text-[11.5px] text-foreground whitespace-pre-wrap break-words">
                            {ev.operation}
                          </pre>
                          <p
                            className={cn(
                              "font-mono text-[12px]",
                              ev.status === "error"
                                ? "text-failure font-medium"
                                : "text-muted-foreground"
                            )}
                          >
                            {ev.result}
                          </p>
                          {ev.exception_message && (
                            <div className="rounded border border-failure/30 bg-failure-soft px-2.5 py-1.5 font-mono text-[11.5px] text-failure">
                              <strong>{ev.exception_type || "Exception"}:</strong>{" "}
                              {ev.exception_message}
                              {ev.rolled_back ? " (transaction rolled back)" : ""}
                            </div>
                          )}
                        </li>
                      );
                    })}
                  </ol>
                </section>
              ))}
            </>
          ) : (
            <pre
              tabIndex={0}
              className="overflow-x-auto rounded-md border border-border bg-background p-3 font-mono text-[12px] leading-relaxed text-foreground"
            >
              {rawJson}
            </pre>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
