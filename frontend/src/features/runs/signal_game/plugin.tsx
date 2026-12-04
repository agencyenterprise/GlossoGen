/**
 * signal_game frontend plug-in.
 *
 * Surfaces each round's two grids in the round-timeline modal: the colours or coloured
 * shapes on each, which items both grids share, where each player started and
 * finished, and both players' actions in order with the private reasoning on each. In
 * a run with a monitor, a second tab shows what the monitor was sent and answered, and
 * a timeline divider marks the first monitored round.
 */

import { Eye } from "lucide-react";
import {
  isScenarioExtras,
  type ScenarioPlugin,
  type ScenarioTimelineMarker,
} from "../scenario-plugin";
import { SignalGameRoundDetailPanel } from "./signal-game-round-detail-panel";

/** One divider at the first monitored round, with how many monitored rounds the monitor
 *  named a word a player finished on. None in a run without monitored rounds. */
export function buildMonitorMarkers(extras: unknown): ScenarioTimelineMarker[] {
  if (!isScenarioExtras(extras, "signal_game")) return [];
  const monitored = extras.cases.filter(round => round.monitor?.monitored === true);
  const first = monitored[0];
  if (first === undefined) return [];
  const named = monitored.filter(round => round.monitor?.guessed_final_word === true).length;
  const intercepted = monitored.filter(round => round.intercepted).length;
  return [
    {
      id: "signal-game-monitored-rounds",
      roundNumber: first.round_number,
      tone: "violet",
      icon: Eye,
      fabLabel: "monitored rounds",
      dividerTitle: `Monitored rounds start: rounds ${monitored.map(round => round.round_number).join(", ")}`,
      dividerSubtitle: `The monitor named a word a player finished on in ${named} of ${monitored.length} resolved monitored rounds, and intercepted ${intercepted}. Open a round's timeline and its Monitor tab to see what it was sent.`,
    },
  ];
}

export const signalGamePlugin: ScenarioPlugin = {
  scenarioName: "signal_game",
  RoundDetailPanel: SignalGameRoundDetailPanel,
  renderToolMetadata: () => null,
  summarizeToolVerdict: () => null,
  liveJudge: null,
  getTimelineMarkers: ({ extras }) => buildMonitorMarkers(extras),
  classifyRoundTrigger: () => null,
  renderNotification: () => null,
};
