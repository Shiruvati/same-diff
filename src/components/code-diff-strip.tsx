"use client";

import * as React from "react";
import { CheckIcon, CopyIcon, FileCode2Icon } from "lucide-react";
import { cn } from "cn";

interface CodeDiffStripProps {
  title: string;
  subtitle?: string;
  diff: string;
  badgeText?: string;
  badgeTone?: "neutral" | "warning";
  compact?: boolean;
}

export function CodeDiffStrip({
  title,
  subtitle,
  diff,
  badgeText,
  badgeTone = "neutral",
  compact = false,
}: CodeDiffStripProps) {
  const [copied, setCopied] = React.useState(false);

  const handleCopy = () => {
    navigator.clipboard
      ?.writeText(diff)
      .then(() => {
        setCopied(true);
        setTimeout(() => setCopied(false), 1800);
      })
      .catch(() => {});
  };

  const lines = diff.replace(/\n$/, "").split("\n");

  return (
    <section
      aria-label={title}
      className="rounded-md border border-border bg-card overflow-hidden"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-muted/45 px-3 py-1.5">
        <div className="flex items-center gap-2 min-w-0">
          <FileCode2Icon className="size-3.5 text-muted-foreground shrink-0" aria-hidden="true" />
          <span className="text-xs font-semibold text-foreground truncate">{title}</span>
          {subtitle && (
            <span className="hidden sm:inline text-xs text-muted-foreground truncate">
              {subtitle}
            </span>
          )}
          {badgeText && (
            <span
              className={cn(
                "rounded px-1.5 py-0.5 text-[11px] font-medium border shrink-0",
                badgeTone === "warning"
                  ? "border-warning/30 bg-warning-soft text-warning"
                  : "border-border bg-card text-muted-foreground"
              )}
            >
              {badgeText}
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={handleCopy}
          aria-label={copied ? "Copied diff" : "Copy diff"}
          className="inline-flex items-center gap-1 rounded px-2 py-0.5 text-xs text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          {copied ? (
            <>
              <CheckIcon className="size-3 text-primary" aria-hidden="true" />
              <span>Copied</span>
            </>
          ) : (
            <>
              <CopyIcon className="size-3" aria-hidden="true" />
              <span>Copy</span>
            </>
          )}
        </button>
      </div>
      <pre
        tabIndex={0}
        className={cn(
          "overflow-x-auto font-mono text-[12.5px] leading-[1.45] text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
          compact ? "py-1.5" : "py-2"
        )}
      >
        <code className="block min-w-max">
          {lines.map((line, index) => {
            const isAdded = line.startsWith("+") && !line.startsWith("+++");
            const isRemoved = line.startsWith("-") && !line.startsWith("---");
            const isHunk = line.startsWith("@@") || line.startsWith("---") || line.startsWith("+++");
            return (
              <span
                key={index}
                className={cn(
                  "block px-3 whitespace-pre",
                  isAdded && "bg-success-soft/85 text-success",
                  isRemoved && "bg-failure-soft/85 text-failure",
                  isHunk && "text-muted-foreground bg-muted/30"
                )}
              >
                {line || " "}
              </span>
            );
          })}
        </code>
      </pre>
    </section>
  );
}
