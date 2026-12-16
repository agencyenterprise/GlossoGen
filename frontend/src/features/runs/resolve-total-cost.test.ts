import { expect, it } from "vitest";
import { resolveTotalCostUsd } from "./use-run-detail-data";

it("shows nothing for a finished run whose spend the server does not know", () => {
  expect(resolveTotalCostUsd(null, 0, false)).toBeNull();
});

it("shows the live figure while a run with no recorded cost is going", () => {
  expect(resolveTotalCostUsd(null, 1.5, true)).toBe(1.5);
});

it("shows nothing while a run with no recorded cost has reported no live cost", () => {
  expect(resolveTotalCostUsd(null, 0, true)).toBeNull();
});

it("shows the larger of the recorded and the live cost", () => {
  expect(resolveTotalCostUsd(2, 3, true)).toBe(3);
  expect(resolveTotalCostUsd(2, 0, false)).toBe(2);
});
