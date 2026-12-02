/**
 * signal_game frontend plug-in.
 *
 * Surfaces each round's two grids in the round-timeline modal: the colours or coloured
 * shapes on each, which items both grids share, where each player started and
 * finished, and both players' actions in order with the private reasoning on each.
 * Shows each move's reasoning under its collapsed tool-call row in the chat.
 */

import type { ScenarioPlugin } from "../scenario-plugin";
import { reasoningArgumentCaption } from "../reasoning-tool-caption";
import { SignalGameRoundDetailPanel } from "./signal-game-round-detail-panel";

export const signalGamePlugin: ScenarioPlugin = {
  scenarioName: "signal_game",
  RoundDetailPanel: SignalGameRoundDetailPanel,
  renderToolMetadata: () => null,
  summarizeToolVerdict: () => null,
  toolCaption: reasoningArgumentCaption,
  liveJudge: null,
  getTimelineMarkers: () => [],
  classifyRoundTrigger: () => null,
  renderNotification: () => null,
};
