import { expect, it } from "vitest";
import { collapsedFilterLabels } from "./collapsed-filter-labels";

const ALL = ["a", "b", "c", "d", "e", "f"];

it("fills the places with labels on the loaded runs, newest run first", () => {
  const shown = collapsedFilterLabels(ALL, new Set(), [["e"], ["c", "f"]], 2);
  expect(shown).toEqual(["c", "e"]);
});

it("keeps every selected label even past the limit", () => {
  const shown = collapsedFilterLabels(ALL, new Set(["b", "d", "f"]), [["a"]], 2);
  expect(shown).toEqual(["b", "d", "f"]);
});

it("tops up from the alphabetical list when the loaded runs carry too few labels", () => {
  const shown = collapsedFilterLabels(ALL, new Set(), [["e"]], 3);
  expect(shown).toEqual(["a", "b", "e"]);
});

it("ignores labels on runs that the filter does not offer", () => {
  const shown = collapsedFilterLabels(ALL, new Set(), [["eval:x", "src=y", "d"]], 1);
  expect(shown).toEqual(["d"]);
});
