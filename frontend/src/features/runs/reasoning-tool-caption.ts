/**
 * A `toolCaption` for scenarios whose tools take a `reasoning` argument: the
 * sentence the agent wrote about why it acted, shown under the collapsed
 * tool-call row. A scenario plug-in opts in by setting it as its `toolCaption`.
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
