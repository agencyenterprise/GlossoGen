"use client";

/**
 * Reading the published benchmark through the public routes.
 *
 * Both calls go through `publicApi`, which sends no credential, so the pages work
 * for a visitor who is not signed in.
 */

import { useQuery } from "@tanstack/react-query";
import { publicApi } from "@/shared/lib/api-client";
import { apiError } from "@/shared/lib/api-error";
import type { components } from "@/types/api.gen";

export type BenchmarkSnapshot = components["schemas"]["BenchmarkSnapshot"];
export type BenchmarkSetting = components["schemas"]["BenchmarkSetting"];
export type ModelResult = components["schemas"]["ModelResult"];

const NOT_FOUND = 404;

/** The published snapshot, or null when none has been published. */
export function useBenchmarkSnapshot() {
  return useQuery({
    queryKey: ["public-benchmark"],
    queryFn: async (): Promise<BenchmarkSnapshot | null> => {
      const { data, error, response } = await publicApi.GET("/api/public/benchmark");
      if (response.status === NOT_FOUND) {
        return null;
      }
      if (error) {
        throw apiError(error, "Could not load the benchmark");
      }
      return data;
    },
  });
}

/** One run the benchmark lists, as the run viewer reads it. */
export function useBenchmarkRun(scenarioName: string, runNumber: string) {
  return useQuery({
    queryKey: ["public-benchmark", "runs", scenarioName, runNumber],
    staleTime: Infinity,
    queryFn: async () => {
      const { data, error } = await publicApi.GET(
        "/api/public/benchmark/runs/{scenario_name}/{run_number}",
        { params: { path: { scenario_name: scenarioName, run_number: runNumber } } }
      );
      if (error) {
        throw apiError(error, "Could not load this run");
      }
      return data;
    },
  });
}
