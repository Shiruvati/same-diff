import { Suspense } from "react";
import { ExperimentWorkbench } from "@/components/experiment-workbench";

export default function HomePage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto w-full max-w-[1160px] px-4 sm:px-6 py-6 text-sm text-muted-foreground">
          Loading Same Diff workbench…
        </div>
      }
    >
      <ExperimentWorkbench />
    </Suspense>
  );
}
