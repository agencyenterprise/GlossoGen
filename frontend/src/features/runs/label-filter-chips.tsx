"use client";

import { useMemo, useState } from "react";
import { Tag, XCircle } from "lucide-react";
import { cn } from "@/shared/lib/cn";
import { Tooltip } from "@/shared/components/ui/tooltip";
import { COLLAPSED_LABEL_COUNT, collapsedFilterLabels } from "./collapsed-filter-labels";
import { labelColor } from "./label-picker-modal";

/**
 * The runs list's row of label filter chips.
 *
 * Collapsed, it shows the selected labels and the labels on the loaded runs, up to
 * ``COLLAPSED_LABEL_COUNT`` chips; a button expands it to every label.
 */
export function LabelFilterChips({
  labels,
  selectedLabels,
  loadedRunLabels,
  labelDescriptions,
  onToggle,
  onClear,
}: {
  labels: string[];
  selectedLabels: ReadonlySet<string>;
  loadedRunLabels: string[][];
  labelDescriptions: Map<string, string>;
  onToggle: (label: string) => void;
  onClear: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const collapsed = useMemo(
    () => collapsedFilterLabels(labels, selectedLabels, loadedRunLabels, COLLAPSED_LABEL_COUNT),
    [labels, selectedLabels, loadedRunLabels]
  );
  const hiddenCount = labels.length - collapsed.length;
  let shown = collapsed;
  if (expanded) {
    shown = labels;
  }

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <Tag className="h-3.5 w-3.5 text-muted-foreground" />
      {shown.map(label => (
        <LabelChip
          key={label}
          label={label}
          active={selectedLabels.has(label)}
          description={labelDescriptions.get(label)}
          onToggle={onToggle}
        />
      ))}
      {hiddenCount > 0 ? (
        <button
          type="button"
          onClick={() => setExpanded(prev => !prev)}
          className="ml-1 text-[11px] font-medium text-muted-foreground underline-offset-2 transition-colors hover:text-foreground hover:underline"
        >
          {expanded ? "Show fewer" : `+${hiddenCount} more`}
        </button>
      ) : null}
      {labels.some(label => selectedLabels.has(label)) ? (
        <button
          type="button"
          onClick={onClear}
          className="ml-1 inline-flex items-center gap-0.5 text-[11px] text-muted-foreground transition-colors hover:text-foreground"
        >
          <XCircle className="h-3 w-3" />
          Clear
        </button>
      ) : null}
    </div>
  );
}

function LabelChip({
  label,
  active,
  description,
  onToggle,
}: {
  label: string;
  active: boolean;
  description: string | undefined;
  onToggle: (label: string) => void;
}) {
  const color = labelColor(label);
  const chip = (
    <button
      type="button"
      onClick={() => onToggle(label)}
      className={cn(
        "inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium transition-all",
        active
          ? `${color.bg} ${color.text} ring-1 ring-current`
          : "bg-muted/60 text-muted-foreground hover:bg-muted"
      )}
    >
      {label}
    </button>
  );
  if (description === undefined) {
    return chip;
  }
  return (
    <Tooltip label={description} wrap={true}>
      {chip}
    </Tooltip>
  );
}
