/** How many label chips the runs list's label filter shows before "more" is clicked. */
export const COLLAPSED_LABEL_COUNT = 20;

/**
 * The filter labels shown while the label filter is collapsed, in alphabetical order.
 *
 * Every selected label is shown, so a collapsed row never hides an active filter. The
 * remaining places go first to labels on the loaded runs, newest run first, then to the
 * other labels in alphabetical order. ``filterLabels`` is the full alphabetical list the
 * expanded row shows; a label outside it is never returned.
 */
export function collapsedFilterLabels(
  filterLabels: string[],
  selectedLabels: ReadonlySet<string>,
  loadedRunLabels: string[][],
  limit: number
): string[] {
  const offered = new Set(filterLabels);
  const shown = new Set(filterLabels.filter(label => selectedLabels.has(label)));
  const candidates = [...loadedRunLabels.flat(), ...filterLabels];
  for (const label of candidates) {
    if (shown.size >= limit) {
      break;
    }
    if (offered.has(label)) {
      shown.add(label);
    }
  }
  return filterLabels.filter(label => shown.has(label));
}
