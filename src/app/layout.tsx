import type { Metadata } from "next";
import { TooltipProvider } from "@/components/ui/tooltip";
import { WorkbenchHeader } from "@/components/workbench-header";
import "./globals.css";

export const metadata: Metadata = {
  title: "Same Diff — Infrastructure-Aware Code Review Workbench",
  description:
    "Independent local-first evaluation workbench comparing how code reviewers respond when deployment evidence changes while code stays fixed.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full flex flex-col bg-background text-foreground">
        <TooltipProvider>
          <a
            href="#main-content"
            className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-primary focus:px-3 focus:py-1.5 focus:text-sm focus:font-medium focus:text-primary-foreground"
          >
            Skip to main content
          </a>
          <WorkbenchHeader />
          <main id="main-content" className="flex-1 w-full">
            {children}
          </main>
        </TooltipProvider>
      </body>
    </html>
  );
}
