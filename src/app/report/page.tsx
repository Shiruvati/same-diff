import { Suspense } from "react";
import { ReportWorkbench } from "@/components/report-workbench";

export default function ReportPage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto w-full max-w-[1160px] px-4 sm:px-6 py-6 text-sm text-muted-foreground">
          Loading evaluation report…
        </div>
      }
    >
      <ReportWorkbench />
    </Suspense>
  );
}
