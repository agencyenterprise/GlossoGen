"use client";

import { Loader2, XCircle } from "lucide-react";
import { PublicRunViewer } from "@/features/runs/public-run-viewer";
import { useBenchmarkRun } from "./use-benchmark";

/** One run of the public benchmark in the read-only run viewer, with no cost shown. */
export function BenchmarkRunPage({
  scenarioName,
  runNumber,
}: {
  scenarioName: string;
  runNumber: string;
}) {
  const { data, isLoading, error } = useBenchmarkRun(scenarioName, runNumber);

  if (isLoading) {
    return (
      <div className="flex h-dvh items-center justify-center">
        <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="flex h-dvh flex-col items-center justify-center gap-2 text-destructive">
        <XCircle className="h-8 w-8" />
        <p>{error ? error.message : "Could not load this run"}</p>
      </div>
    );
  }

  return (
    <PublicRunViewer
      run={data}
      evaluation={null}
      totalCostUsd={null}
      backLink={{ href: "/benchmark", label: "Back to the benchmark" }}
      withTour={false}
      bundleUrl={null}
    />
  );
}
