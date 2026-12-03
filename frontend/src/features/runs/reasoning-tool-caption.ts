/**
 * The line shown under a collapsed tool-call row whose call has a `reasoning`
 * argument, the sentence the agent wrote about why it acted. Scenario tools that
 * ask for one take it, such as signal_game's and move_a_box's, and so does
 * `read_notifications` under the `wait_reasoning` knob.
 */

/** A tool-call argument shown as a caption under the collapsed tool-call row. */
export interface ToolCaption {
  argumentName: string;
  text: string;
}

const REASONING_ARGUMENT = "reasoning";

/** The call's `reasoning` argument as a caption, or null when the call has none. */
export function reasoningCaption(toolArguments: Record<string, unknown>): ToolCaption | null {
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
