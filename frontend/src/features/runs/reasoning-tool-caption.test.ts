import { describe, expect, it } from "vitest";
import { reasoningArgumentCaption } from "./reasoning-tool-caption";

describe("reasoningArgumentCaption", () => {
  it("captions a call with its reasoning argument", () => {
    const caption = reasoningArgumentCaption({
      toolName: "act",
      toolArguments: {
        steps: [{ action: "drag", direction: "up" }],
        reasoning: "  Sending W as 87.  ",
      },
    });
    expect(caption).toEqual({ argumentName: "reasoning", text: "Sending W as 87." });
  });

  it("gives no caption when the reasoning is missing, blank or not text", () => {
    expect(
      reasoningArgumentCaption({ toolName: "read_notifications", toolArguments: {} })
    ).toBeNull();
    expect(
      reasoningArgumentCaption({ toolName: "act", toolArguments: { reasoning: "   " } })
    ).toBeNull();
    expect(
      reasoningArgumentCaption({ toolName: "act", toolArguments: { reasoning: 3 } })
    ).toBeNull();
  });
});
