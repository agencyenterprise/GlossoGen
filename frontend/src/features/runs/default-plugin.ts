/**
 * Default no-op scenario plug-in used by every scenario that does not
 * register a custom one. Mirrors the contract in `scenario-plugin.ts`
 * with slots that return null / an empty record so the platform UI
 * falls back to its generic rendering, except `toolCaption`, which shows a
 * tool call's `reasoning` argument when it has one.
 */

import { reasoningArgumentCaption } from "./reasoning-tool-caption";
import type { ScenarioPlugin } from "./scenario-plugin";

export const DEFAULT_SCENARIO_PLUGIN: ScenarioPlugin = {
  scenarioName: "__default__",
  RoundDetailPanel: null,
  renderToolMetadata: () => null,
  summarizeToolVerdict: () => null,
  toolCaption: reasoningArgumentCaption,
  liveJudge: null,
  getTimelineMarkers: () => [],
  classifyRoundTrigger: () => null,
  renderNotification: () => null,
};
