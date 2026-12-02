/**
 * The `toolCaption` that every scenario plug-in uses: a tool call's `reasoning`
 * argument, the sentence the agent wrote about why it acted, shown under the
 * collapsed tool-call row. Scenario tools take one, and so does
 * `read_notifications` under the `wait_reasoning` knob.
 */

import type { ToolCaption } from "./scenario-plugin";

const REASONING_ARGUMENT = "reasoning";

/** The call's `reasoning` argument as a caption, or null when the call has none. */
export function reasoningArgumentCaption({
  toolArguments,
}: {
  toolName: string;
  toolArguments: Record<string, unknown>;
}): ToolCaption | null {
  const reasoning = toolArguments[REASONING_ARGUMENT];
  if (typeof reasoning !== "string") {
    return null;
  }
  const text = reasoning.trim();
  if (text === "") {
    return null;
  }
  return { argumentName: REASONING_ARGUMENT, text };
}
