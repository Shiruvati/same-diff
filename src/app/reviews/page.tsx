import { Suspense } from "react";
import { ReviewsWorkbench } from "@/components/reviews-workbench";

export default function ReviewsPage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto w-full max-w-[1160px] px-4 sm:px-6 py-6 text-sm text-muted-foreground">
          Loading blinded reviews workbench…
        </div>
      }
    >
      <ReviewsWorkbench />
    </Suspense>
  );
}
