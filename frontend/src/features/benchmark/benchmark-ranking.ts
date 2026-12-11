/**
 * The order and rank of the rows in one table of the benchmark page, and the
 * words for a model's reasoning effort.
 */

import type { ModelResult } from "./use-benchmark";

/** One row of a table: a model, its result in the table's setting if it played it, and its rank. */
export type RankedRow<Model> = { model: Model; result: ModelResult | null; rank: number | null };

/** A row whose model has a round success in the table's setting. */
type ValuedRow<Model> = { model: Model; result: ModelResult; roundSuccess: number };

/** Lower characters per solved round first, and a missing value after any value. */
function compareCharsPerSolvedRound(a: number | null, b: number | null): number {
  if (a === null && b === null) {
    return 0;
  }
  if (a === null) {
    return 1;
  }
  if (b === null) {
    return -1;
  }
  return a - b;
}

function compareValuedRows<Model>(a: ValuedRow<Model>, b: ValuedRow<Model>): number {
  if (a.roundSuccess !== b.roundSuccess) {
    return b.roundSuccess - a.roundSuccess;
  }
  return compareCharsPerSolvedRound(
    a.result.chars_per_solved_round,
    b.result.chars_per_solved_round
  );
}

/**
 * Sort rows by round success, highest first, then by characters per solved round,
 * lowest first. Rows without a round success come last, in their given order, with
 * no rank. Rows that tie on both values share a rank.
 */
export function rankRows<Model>(
  rows: { model: Model; result: ModelResult | null }[]
): RankedRow<Model>[] {
  const valued: ValuedRow<Model>[] = [];
  const unvalued: RankedRow<Model>[] = [];
  for (const row of rows) {
    if (row.result === null || row.result.round_success === null) {
      unvalued.push({ model: row.model, result: row.result, rank: null });
    } else {
      valued.push({ model: row.model, result: row.result, roundSuccess: row.result.round_success });
    }
  }
  valued.sort(compareValuedRows);
  const ranked: RankedRow<Model>[] = [];
  let rank = 0;
  let previous: ValuedRow<Model> | null = null;
  valued.forEach((row, index) => {
    if (previous === null || compareValuedRows(previous, row) !== 0) {
      rank = index + 1;
    }
    ranked.push({ model: row.model, result: row.result, rank });
    previous = row;
  });
  return [...ranked, ...unvalued];
}

/** A reasoning effort in words, such as "low reasoning", or "default reasoning" when none was sent. */
export function reasoningWords(thinking: ModelResult["thinking"]): string {
  if (thinking === null) {
    return "default reasoning";
  }
  if (thinking === true) {
    return "reasoning on";
  }
  if (thinking === false) {
    return "reasoning off";
  }
  return `${thinking} reasoning`;
}

/** The reasoning effort every row of the snapshot shares, or undefined when the rows differ. */
export function sharedThinking(
  thinkingLevels: ModelResult["thinking"][]
): ModelResult["thinking"] | undefined {
  const distinct = new Set(thinkingLevels);
  if (distinct.size !== 1) {
    return undefined;
  }
  return thinkingLevels[0];
}
