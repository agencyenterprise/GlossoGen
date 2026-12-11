import { describe, expect, it } from "vitest";
import { rankRows, reasoningWords, sharedThinking } from "./benchmark-ranking";
import type { ModelResult } from "./use-benchmark";

function result(roundSuccess: number | null, charsPerSolvedRound: number | null): ModelResult {
  return {
    model: "m",
    provider: "p",
    display_name: "M",
    maker: null,
    thinking: "low",
    runs: [],
    round_success: roundSuccess,
    mean_chars_per_message: null,
    mean_chars_per_round: null,
    chars_per_solved_round: charsPerSolvedRound,
  };
}

describe("rankRows", () => {
  it("ranks by round success, then by fewer characters per solved round", () => {
    const ranked = rankRows([
      { model: "slow", result: result(0.5, 300) },
      { model: "best", result: result(0.9, 500) },
      { model: "terse", result: result(0.5, 100) },
    ]);
    expect(ranked.map(row => [row.model, row.rank])).toEqual([
      ["best", 1],
      ["terse", 2],
      ["slow", 3],
    ]);
  });

  it("gives tied rows one rank and puts rows without a value last, unranked", () => {
    const ranked = rankRows([
      { model: "absent", result: null },
      { model: "unsolved", result: result(0, null) },
      { model: "a", result: result(0.5, 200) },
      { model: "b", result: result(0.5, 200) },
      { model: "unmeasured", result: result(null, null) },
    ]);
    expect(ranked.map(row => [row.model, row.rank])).toEqual([
      ["a", 1],
      ["b", 1],
      ["unsolved", 3],
      ["absent", null],
      ["unmeasured", null],
    ]);
  });
});

describe("reasoning effort", () => {
  it("is shared only when every row has the same effort", () => {
    expect(sharedThinking(["low", "low"])).toBe("low");
    expect(sharedThinking([null, null])).toBeNull();
    expect(sharedThinking(["low", "high"])).toBeUndefined();
  });

  it("reads as words", () => {
    expect(reasoningWords("low")).toBe("low reasoning");
    expect(reasoningWords(null)).toBe("default reasoning");
  });
});
