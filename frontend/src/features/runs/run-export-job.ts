import { api, downloadAuthenticatedFile } from "@/shared/lib/api-client";
import { apiError } from "@/shared/lib/api-error";
import type { components } from "@/types/api.gen";

/**
 * Running a multi-run export as a server job.
 *
 * The export endpoints answer at once with a job. This polls the job until its
 * build ends, then downloads the file. No request stays open while the server
 * builds, so an export that takes longer than the browser waits for a response
 * still finishes. The server cancels a build nobody polls for a few minutes, so
 * polling is also what keeps the build going.
 */

export type ExportJobStatus = components["schemas"]["ExportJobStatus"];

const POLL_INTERVAL_MS = 2_000;

/** Resolve after `ms`, or reject at once when `signal` aborts. */
function pause(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(signal.reason);
      return;
    }
    const handle = window.setTimeout(resolve, ms);
    signal.addEventListener(
      "abort",
      () => {
        window.clearTimeout(handle);
        reject(signal.reason);
      },
      { once: true }
    );
  });
}

async function pollExportJob(jobId: string): Promise<ExportJobStatus> {
  const { data, error } = await api.GET("/api/g/{group_slug}/runs/export/jobs/{job_id}", {
    params: { path: { job_id: jobId } },
  });
  if (error) {
    throw apiError(error, "Lost track of this export");
  }
  return data;
}

/**
 * Poll the job until its build ends, reporting each status.
 *
 * Resolves with the ready status. Throws the job's own error when the build failed.
 */
export async function waitForExportJob(
  started: ExportJobStatus,
  onStatus: (status: ExportJobStatus) => void,
  signal: AbortSignal
): Promise<ExportJobStatus> {
  let status = started;
  onStatus(status);
  while (status.state === "queued" || status.state === "building") {
    await pause(POLL_INTERVAL_MS, signal);
    status = await pollExportJob(started.job_id);
    onStatus(status);
  }
  if (status.state === "failed") {
    throw new Error(status.error ?? "The export failed");
  }
  return status;
}

/** Download a ready job's file, reporting progress. */
export async function downloadExportJobFile(
  status: ExportJobStatus,
  onProgress: (received: number, total: number | null) => void
): Promise<void> {
  await downloadAuthenticatedFile({
    path: `/api/g/{group_slug}/runs/export/jobs/${encodeURIComponent(status.job_id)}/file`,
    searchParams: new URLSearchParams(),
    fallbackFilename: status.filename,
    method: "GET",
    onProgress,
  });
}

/**
 * Ask the server to stop the job's build if it is running and delete its file.
 *
 * Called once the file is downloaded, and when the dialog closes mid-build. A
 * failure is not reported: the server deletes the file on its own later.
 */
export async function discardExportJob(jobId: string): Promise<void> {
  await api.DELETE("/api/g/{group_slug}/runs/export/jobs/{job_id}", {
    params: { path: { job_id: jobId } },
  });
}
