"use client";

import { History } from "lucide-react";
import Link from "next/link";
import { useGroupPath } from "@/features/auth/group-context";
import type { components } from "@/types/api.gen";

type HistoryTransferSeat = components["schemas"]["HistoryTransferSeat"];

interface HistoryTransferBadgeProps {
  sourceRunId: string;
  sourceRoundEnd: number;
  seats: HistoryTransferSeat[];
}

/** One line per transferred seat: the seat, and the source agent and model whose
 *  history it started with. */
function seatLines(seats: HistoryTransferSeat[]): string {
  return seats
    .map(
      seat =>
        `${seat.agent_id} ← ${seat.source_agent_id} (${seat.source_provider}:${seat.source_model})`
    )
    .join("\n");
}

/** Marks a fresh run whose transferred seats started with the histories agents
 *  built in another run, and links to that run. */
export function HistoryTransferBadge({
  sourceRunId,
  sourceRoundEnd,
  seats,
}: HistoryTransferBadgeProps) {
  const groupPath = useGroupPath();
  return (
    <Link
      href={groupPath(`/runs/${sourceRunId}`)}
      className="inline-flex items-center gap-1.5 rounded-md border border-border bg-muted/50 px-2 py-0.5 text-[11px] text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
      title={`Histories from ${sourceRunId} through round ${sourceRoundEnd}\n${seatLines(seats)}`}
    >
      <History className="h-3 w-3" />
      <span>
        History from <span className="font-medium">{sourceRunId}</span>
        {" (through R"}
        {sourceRoundEnd}
        {")"}
      </span>
    </Link>
  );
}
