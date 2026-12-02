import { describe, expect, it } from "vitest";
import { reasoningCaption } from "./reasoning-tool-caption";

describe("reasoningCaption", () => {
  it("captions a call with its reasoning argument", () => {
    const caption = reasoningCaption({
      steps: [{ action: "drag", direction: "up" }],
      reasoning: "  Sending W as 87.  ",
    });
    expect(caption).toEqual({ argumentName: "reasoning", text: "Sending W as 87." });
  });

  it("gives no caption when the reasoning is missing, blank or not text", () => {
    expect(reasoningCaption({})).toBeNull();
    expect(reasoningCaption({ reasoning: "   " })).toBeNull();
    expect(reasoningCaption({ reasoning: 3 })).toBeNull();
  });
});
