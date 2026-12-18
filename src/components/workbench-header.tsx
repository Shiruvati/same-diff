"use client";

import * as React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  CheckCircle2Icon,
  RefreshCwIcon,
  SlidersHorizontalIcon,
  WifiOffIcon,
} from "lucide-react";

import { api } from "@/lib/api";
import type { IntegrationsResponse } from "@/lib/types";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { cn } from "cn";

const NAV_ITEMS = [
  { href: "/", label: "Experiments" },
  { href: "/reviews", label: "Reviews" },
  { href: "/report", label: "Report" },
] as const;

export function WorkbenchHeader() {
  const pathname = usePathname();
  const [status, setStatus] = React.useState<"checking" | "online" | "offline">("checking");
  const [integrations, setIntegrations] = React.useState<IntegrationsResponse | null>(null);
  const [settingsOpen, setSettingsOpen] = React.useState(false);
  const [resetMessage, setResetMessage] = React.useState<string | null>(null);
  const [resetting, setResetting] = React.useState(false);

  const checkBackend = async (signal?: AbortSignal) => {
    try {
      await api.health(signal);
      setStatus("online");
      const info = await api.integrations(signal);
      setIntegrations(info);
    } catch (err: unknown) {
      if (err instanceof Error && err.name === "AbortError") return;
      setStatus("offline");
    }
  };

  React.useEffect(() => {
    const controller = new AbortController();
    let active = true;
    async function pollInitial() {
      try {
        await api.health(controller.signal);
        if (!active) return;
        setStatus("online");
        const info = await api.integrations(controller.signal);
        if (!active) return;
        setIntegrations(info);
      } catch (err: unknown) {
        if (!active || (err instanceof Error && err.name === "AbortError")) return;
        setStatus("offline");
      }
    }
    void pollInitial();
    return () => {
      active = false;
      controller.abort();
    };
  }, []);

  const handleResetPractice = async () => {
    setResetting(true);
    setResetMessage(null);
    try {
      const res = await api.resetPracticeData();
      setResetMessage(res.message);
    } catch (err: unknown) {
      setResetMessage(
        err instanceof Error ? err.message : "Could not reset practice data."
      );
    } finally {
      setResetting(false);
    }
  };

  return (
    <header className="sticky top-0 z-30 h-14 w-full border-b border-border bg-card/95 backdrop-blur-xs">
      <div className="mx-auto flex h-full w-full max-w-[1160px] items-center justify-between gap-2 sm:gap-3 px-3 sm:px-6">
        <div className="flex items-center gap-2.5 sm:gap-5 min-w-0">
          <Link
            href="/"
            className="flex items-center gap-1.5 sm:gap-2 text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring rounded-sm shrink-0"
            aria-label="Same Diff home"
          >
            <svg
              width="20"
              height="20"
              viewBox="0 0 20 20"
              fill="none"
              aria-hidden="true"
              className="shrink-0"
            >
              <rect
                x="1"
                y="1"
                width="18"
                height="18"
                rx="3"
                stroke="#162E32"
                strokeWidth="1.5"
                fill="#FAFAF7"
              />
              <line x1="10" y1="3.5" x2="10" y2="16.5" stroke="#D3DDDA" strokeWidth="1.25" />
              <path d="M4.5 7H8M4.5 10H8M4.5 13H7" stroke="#9F351E" strokeWidth="1.6" strokeLinecap="round" />
              <path d="M12 7H15.5M12 10H15.5M12 13H15.5" stroke="#07665C" strokeWidth="1.6" strokeLinecap="round" />
            </svg>
            <span className="text-[14px] sm:text-[15px] font-semibold tracking-tight text-foreground whitespace-nowrap">
              Same Diff
            </span>
          </Link>

          <nav aria-label="Primary" className="flex items-center gap-0.5 sm:gap-1 min-w-0">
            {NAV_ITEMS.map((item) => {
              const active =
                item.href === "/"
                  ? pathname === "/"
                  : pathname.startsWith(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "relative rounded px-1.5 sm:px-2.5 py-1.5 text-[12.5px] sm:text-sm font-medium whitespace-nowrap transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                    active
                      ? "bg-accent text-foreground"
                      : "text-muted-foreground hover:bg-muted/70 hover:text-foreground"
                  )}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>
        </div>

        <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
          <div
            role="status"
            aria-live="polite"
            className={cn(
              "hidden sm:inline-flex items-center gap-1.5 rounded border px-2 py-1 text-xs font-medium",
              status === "online" &&
                "border-border bg-background text-muted-foreground",
              status === "offline" &&
                "border-failure/30 bg-failure-soft text-failure",
              status === "checking" &&
                "border-border bg-background text-muted-foreground"
            )}
          >
            {status === "online" ? (
              <>
                <span className="size-1.5 rounded-full bg-primary" aria-hidden="true" />
                <span>Local engine</span>
              </>
            ) : status === "offline" ? (
              <>
                <WifiOffIcon className="size-3.5" aria-hidden="true" />
                <span>Backend offline</span>
              </>
            ) : (
              <>
                <span className="size-1.5 rounded-full bg-muted-foreground/50" aria-hidden="true" />
                <span>Checking</span>
              </>
            )}
          </div>

          <Sheet
            open={settingsOpen}
            onOpenChange={(open) => {
              setSettingsOpen(open);
              if (open) {
                void checkBackend();
              }
            }}
          >
            <SheetTrigger
              render={
                <Button
                  variant="outline"
                  size="sm"
                  aria-label="Open integrations and settings"
                  className="h-8 gap-1.5 border-border bg-card text-foreground hover:bg-muted"
                />
              }
            >
              <SlidersHorizontalIcon className="size-3.5" aria-hidden="true" />
              <span className="hidden md:inline">Settings</span>
            </SheetTrigger>
            <SheetContent
              side="right"
              className="w-full sm:max-w-md overflow-y-auto bg-card text-foreground"
            >
              <SheetHeader className="border-b border-border pb-4">
                <SheetTitle>Local Workbench &amp; Integrations</SheetTitle>
                <SheetDescription>
                  Read-only capability status from the loopback FastAPI backend. No secrets are
                  sent to the browser and no paid probes run automatically.
                </SheetDescription>
              </SheetHeader>

              <div className="flex flex-col gap-5 p-4 text-sm">
                <section className="space-y-2">
                  <div className="flex items-center justify-between">
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                      Backend Connection
                    </h3>
                    <Button
                      variant="ghost"
                      size="xs"
                      onClick={() => void checkBackend()}
                    >
                      <RefreshCwIcon className="size-3" aria-hidden="true" />
                      Recheck
                    </Button>
                  </div>
                  <div className="rounded border border-border bg-background p-3">
                    <div className="flex items-center gap-2 font-medium">
                      {status === "online" ? (
                        <CheckCircle2Icon className="size-4 text-primary" aria-hidden="true" />
                      ) : (
                        <WifiOffIcon className="size-4 text-failure" aria-hidden="true" />
                      )}
                      <span>
                        {status === "online"
                          ? "Connected via same-origin proxy (/api)"
                          : "Backend unreachable on loopback"}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-muted-foreground">
                      Local execution traces, SQLite persistence, blinded grading, and fictional
                      practice runs work without any external keys.
                    </p>
                  </div>
                </section>

                <section className="space-y-2">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                    External Adapters
                  </h3>
                  {integrations ? (
                    <div className="divide-y divide-border rounded border border-border bg-background">
                      {(
                        [
                          ["ScaleDown Decisions", integrations.integrations.scaledown],
                          ["Proofline API", integrations.integrations.proofline],
                          ["GitHub REST (Read-only)", integrations.integrations.github],
                        ] as const
                      ).map(([label, item]) => (
                        <div key={label} className="p-3 space-y-1">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-medium text-foreground">{label}</span>
                            <span
                              className={cn(
                                "rounded px-1.5 py-0.5 text-[11px] font-medium border",
                                item.configured
                                  ? "border-primary/25 bg-success-soft text-success"
                                  : "border-border bg-card text-muted-foreground"
                              )}
                            >
                              {item.configured ? "Key configured" : "Not configured"}
                            </span>
                          </div>
                          <p className="text-xs text-muted-foreground">{item.status_label}</p>
                          <p className="font-mono text-[11px] text-muted-foreground truncate">
                            Origin: {item.origin}
                            {item.model ? ` · model=${item.model}` : ""}
                          </p>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-xs text-muted-foreground">
                      Start the FastAPI backend to inspect adapter status.
                    </p>
                  )}
                </section>

                <section className="space-y-2 border-t border-border pt-4">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                    Practice Data Maintenance
                  </h3>
                  <p className="text-xs text-muted-foreground">
                    Removes only fictional practice runs (<code className="font-mono">kind=practice</code>).
                    Empirical experiments and replay traces remain intact.
                  </p>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={resetting || status !== "online"}
                    onClick={handleResetPractice}
                    className="w-full"
                  >
                    {resetting ? "Clearing practice runs..." : "Clear fictional practice runs"}
                  </Button>
                  {resetMessage && (
                    <p className="text-xs text-muted-foreground" role="status">
                      {resetMessage}
                    </p>
                  )}
                </section>

                <section className="rounded border border-border bg-background p-3 text-xs text-muted-foreground space-y-1">
                  <p className="font-medium text-foreground">Independent project notice</p>
                  <p>
                    Same Diff is an independent local-first workbench built for the Proofline
                    benchmark challenge. Unaffiliated with Proofline.
                  </p>
                </section>
              </div>
            </SheetContent>
          </Sheet>
        </div>
      </div>
    </header>
  );
}
