"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/shared/lib/api-client";
import { apiError } from "@/shared/lib/api-error";
import type { components } from "@/types/api.gen";

type RunSelection =
  components["schemas"]["FilterRunSelection"] | components["schemas"]["ExplicitRunSelection"];

/**
 * Describe what a selection would export.
 *
 * A POST inside a read hook, because the selection is too large to put in a URL:
 * an explicit list can carry hundreds of run ids. React Query does not care about
 * the verb, and the alternative would mean reimplementing its caching by hand.
 *
 * The selection is the whole query key, so switching tabs or toggling the logs
 * checkbox reuses the answer, and flipping a filter back is instant.
 */
export function useExportPreview({
  selection,
  enabled,
}: {
  selection: RunSelection;
  enabled: boolean;
}) {
  return useQuery({
    queryKey: ["run-export-preview", selection],
    enabled,
    staleTime: 30_000,
    queryFn: async () => {
      const { data, error } = await api.POST("/api/g/{group_slug}/runs/export/preview", {
        body: { selection },
      });
      if (error) {
        // The server says what was wrong with the selection; a generic message here
        // would replace why a knob value such as "round_count>=lots" cannot be compared.
        throw apiError(error, "Could not describe this export");
      }
      return data;
    },
  });
}

/**
 * The on-disk size of the selected run folders, with and without their logs.
 *
 * Asked for only while the raw tab is open, because it stats every file of every
 * selected run. Both sizes come back at once, so the logs checkbox needs no request.
 */
export function useRawSizeEstimate({
  selection,
  enabled,
}: {
  selection: RunSelection;
  enabled: boolean;
}) {
  return useQuery({
    queryKey: ["run-export-raw-size", selection],
    enabled,
    staleTime: 30_000,
    queryFn: async () => {
      const { data, error } = await api.POST("/api/g/{group_slug}/runs/export/raw-size", {
        body: { selection },
      });
      if (error) {
        throw apiError(error, "Could not size the run folders");
      }
      return data;
    },
  });
}
