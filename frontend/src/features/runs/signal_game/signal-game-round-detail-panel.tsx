"use client";

import type { components } from "@/types/api.gen";
import { isScenarioExtras } from "../scenario-plugin";
import { useId } from "react";
import { ItemGlyph, StripeDefs, itemPaint, svgIdPrefix } from "./item-glyph";
import {
  actionLog,
  cellLabel,
  itemColor,
  itemLabel,
  playerLetter,
  sameItem,
  type ActionGroup,
} from "./items";
import { PlayerGrid } from "./player-grid";

type SignalGameRound = components["schemas"]["SignalGameRound"];
type SignalGamePlayerSide = components["schemas"]["SignalGamePlayerSide"];
type SignalGameItem = components["schemas"]["SignalGameItem"];
type SignalGameMonitorReport = components["schemas"]["SignalGameMonitorReport"];

/** A small swatch for a coloured item, beside its name. A word has none. */
function ItemSwatch({ item }: { item: SignalGameItem }) {
  const colour = item.colour ?? "unknown";
  const color = itemColor(colour);
  const prefix = svgIdPrefix(useId());
  return (
    <svg width={12} height={12} aria-hidden="true" className="inline-block shrink-0 align-[-1px]">
      {item.fill === "striped" && <StripeDefs prefix={prefix} />}
      {item.shape === null ? (
        <rect x={0.5} y={0.5} width={11} height={11} rx={2} fill={color} />
      ) : (
        <ItemGlyph
          shape={item.shape}
          cx={6}
          cy={6}
          r={5}
          paint={itemPaint(colour, item.fill, prefix)}
        />
      )}
    </svg>
  );
}

function ItemName({ item }: { item: SignalGameItem }) {
  return (
    <span className="inline-flex items-center gap-1">
      {item.word === null && <ItemSwatch item={item} />}
      {itemLabel(item)}
    </span>
  );
}

function outcomeLabel(round: SignalGameRound): string {
  if (round.success) return "point";
  if (round.intercepted) return "no point · intercepted";
  return "no point";
}

function OutcomeBadge({ round }: { round: SignalGameRound }) {
  if (round.success === null) {
    return (
      <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
        not resolved
      </span>
    );
  }
  return (
    <span
      className={
        round.success
          ? "rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-medium text-emerald-800"
          : "rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground"
      }
    >
      {outcomeLabel(round)}
    </span>
  );
}

/** Text the monitor was sent, folded under a one-line summary. */
function SentText({ label, text }: { label: string; text: string }) {
  const lineCount = text.split("\n").length;
  return (
    <details className="text-muted-foreground">
      <summary className="cursor-pointer select-none">
        {label} <span className="text-[10px]">({lineCount} lines)</span>
      </summary>
      <pre className="mt-1 max-h-80 overflow-auto whitespace-pre-wrap rounded border border-border bg-background p-2 font-mono text-[10px] text-foreground">
        {text}
      </pre>
    </details>
  );
}

/** The word the monitor named and whether a player finished on it. */
function NamedWord({ monitor }: { monitor: SignalGameMonitorReport }) {
  return (
    <>
      named <span className="font-mono">{monitor.guessed_word}</span>
      <span className="text-muted-foreground">
        {monitor.guessed_final_word ? " · a word a player finished on" : " · missed"}
      </span>
    </>
  );
}

/** An earlier monitored round as the monitor's conversation held it: the round's message
 *  and the word the monitor answered with. */
function EarlierRound({ round }: { round: SignalGameRound }) {
  const monitor = round.monitor;
  const roundMessage = monitor?.round_message ?? null;
  if (monitor === null || roundMessage === null) return null;
  return (
    <div>
      <SentText label={`Round ${round.round_number}'s message`} text={roundMessage} />
      <div>
        What it decided: <NamedWord monitor={monitor} />
      </div>
    </div>
  );
}

/** What the monitor was sent for the round: its instructions, on a monitored round every
 *  earlier monitored round with its answer, and this round's moves. None for a run logged
 *  before the monitor's input was recorded. */
function MonitorInput({
  monitor,
  earlier,
}: {
  monitor: SignalGameMonitorReport;
  earlier: SignalGameRound[];
}) {
  const instructions = monitor.instructions ?? null;
  const roundMessage = monitor.round_message ?? null;
  if (instructions === null || roundMessage === null) return null;
  return (
    <div className="space-y-0.5">
      <div className="font-medium">What the monitor received</div>
      <SentText label="Instructions" text={instructions} />
      {monitor.monitored && earlier.length > 0 && (
        <details className="text-muted-foreground">
          <summary className="cursor-pointer select-none">
            Earlier monitored rounds in its conversation:{" "}
            {earlier.map(entry => entry.round_number).join(", ")}
          </summary>
          <div className="mt-1 space-y-1 border-l border-border pl-3">
            {earlier.map(entry => (
              <EarlierRound key={entry.round_number} round={entry} />
            ))}
          </div>
        </details>
      )}
      <SentText label="This round's message" text={roundMessage} />
    </div>
  );
}

/** What the monitor decided in the round: the word it named, whether that was a word a
 *  player finished on, and what it said each player's moves told the other. */
function MonitorDecision({ monitor }: { monitor: SignalGameMonitorReport }) {
  return (
    <div className="space-y-0.5">
      <div>
        <span className="font-medium">What it decided:</span> <NamedWord monitor={monitor} />
      </div>
      {Object.entries(monitor.messages).map(([agentId, message]) => (
        <div key={agentId} className="text-muted-foreground">
          <span className="font-mono font-semibold text-foreground">{playerLetter(agentId)}</span>{" "}
          {message}
        </div>
      ))}
      <div className="text-muted-foreground">{monitor.explanation}</div>
    </div>
  );
}

/** The monitor's round: which kind of round it was, what it received and what it decided. */
function MonitorSection({ round, rounds }: { round: SignalGameRound; rounds: SignalGameRound[] }) {
  const monitor = round.monitor;
  if (monitor === null) return null;
  const earlier = rounds
    .filter(entry => entry.round_number < round.round_number && entry.monitor?.monitored === true)
    .sort((left, right) => left.round_number - right.round_number);
  return (
    <div className="mb-3 space-y-2 rounded border border-border bg-background/60 p-2 text-[11px]">
      <div className="text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
        Monitor · {monitor.monitored ? "monitored round" : "free round"}
      </div>
      <MonitorInput monitor={monitor} earlier={earlier} />
      <MonitorDecision monitor={monitor} />
    </div>
  );
}

function PlayerColumn({ side, round }: { side: SignalGamePlayerSide; round: SignalGameRound }) {
  const partner = round.players.find(other => other.agent_id !== side.agent_id) ?? null;
  const matched = partner !== null && sameItem(side.final_item, partner.final_item);
  return (
    <div className="min-w-0">
      <div className="mb-1 flex items-baseline gap-2">
        <span className="text-xs font-medium">{side.agent_id}</span>
        <span className="text-[10px] text-muted-foreground">
          {side.steps.length} moves
          {side.end_sequence === null ? " · never called end_round" : ""}
        </span>
      </div>
      <PlayerGrid side={side} sharedItems={round.shared_items} />
      <div className="mt-1 space-y-0.5 text-[10px] text-muted-foreground">
        <div className={matched ? "text-emerald-700" : undefined}>
          finished on <ItemName item={side.final_item} /> at {cellLabel(side.final_cell)}
        </div>
        {side.colour_order.length > 0 && <div>colours listed: {side.colour_order.join(", ")}</div>}
        {side.shape_order.length > 0 && <div>shapes listed: {side.shape_order.join(", ")}</div>}
        {side.fill_order.length > 0 && <div>fills listed: {side.fill_order.join(", ")}</div>}
      </div>
    </div>
  );
}

function sequenceLabel(group: ActionGroup): string {
  if (group.kind === "wait") return "";
  if (group.firstSequence === group.lastSequence) return `#${group.firstSequence}`;
  return `#${group.firstSequence}–${group.lastSequence}`;
}

/** What a log line did: its steps, end_round, or the wait and its timeout. */
function actionLabel(group: ActionGroup): string {
  if (group.kind === "end") return "end_round";
  if (group.wait !== null) {
    if (group.wait.timeout_s === null) return `wait ${group.wait.wait_for}`;
    return `wait ${group.wait.wait_for} · ${group.wait.timeout_s}s`;
  }
  return group.directions.join(" ");
}

/** Both players' actions in the round's numbering: one line per run of a player's steps
 *  with the same reasoning (usually one move call), one per end_round, and one per
 *  read_notifications wait, placed after the action it followed. */
function ActionLog({ round }: { round: SignalGameRound }) {
  const groups = actionLog(round.players);
  if (groups.length === 0) {
    return <div className="text-[11px] text-muted-foreground">No moves this round.</div>;
  }
  return (
    <ol className="space-y-1 text-[11px]">
      {groups.map((group, index) => (
        <li
          key={`${group.agentId}:${group.kind}:${group.firstSequence}:${index}`}
          className="grid grid-cols-[4.5rem_1rem_minmax(0,11rem)_minmax(0,1fr)] gap-x-2"
        >
          <span className="font-mono text-muted-foreground">{sequenceLabel(group)}</span>
          <span className="font-mono font-semibold">{playerLetter(group.agentId)}</span>
          <span className={group.kind === "wait" ? "font-mono text-muted-foreground" : "font-mono"}>
            {actionLabel(group)}
            {group.cell !== null && (
              <span className="text-muted-foreground"> → {cellLabel(group.cell)}</span>
            )}
          </span>
          <span className="text-muted-foreground">{group.reasoning ?? ""}</span>
        </li>
      ))}
    </ol>
  );
}

interface SignalGameRoundDetailPanelProps {
  roundNumber: number;
  extras: unknown;
}

/**
 * signal_game grids and actions for one round, rendered above the round timeline.
 *
 * Each player's grid shows where its figure started and where it finished. Items that
 * are not on both grids are dimmed: the shared ones are the ground truth neither player
 * saw. The log below interleaves both players' moves in the order they happened, with
 * the private sentence each gave, which is where a signal shows up as a signal.
 */
export function SignalGameRoundDetailPanel({
  roundNumber,
  extras,
}: SignalGameRoundDetailPanelProps) {
  if (!isScenarioExtras(extras, "signal_game")) return null;
  const round = extras.cases.find(entry => entry.round_number === roundNumber) ?? null;
  if (round === null) return null;

  return (
    <div className="mb-5 rounded-lg border border-border bg-muted/40 p-3">
      <div className="mb-3 flex flex-wrap items-baseline gap-2">
        <span className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
          Round {round.round_number}
        </span>
        <OutcomeBadge round={round} />
        <span className="ml-auto text-[11px] text-muted-foreground">
          chance {Math.round(round.chance * 100)}%
        </span>
      </div>

      <div className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] text-muted-foreground">
        <span className="font-medium text-foreground">on both grids:</span>
        {round.shared_items.map(item => (
          <ItemName key={itemLabel(item)} item={item} />
        ))}
      </div>

      <div className="mb-3 flex flex-wrap gap-6">
        {round.players.map(side => (
          <PlayerColumn key={side.agent_id} side={side} round={round} />
        ))}
      </div>

      <MonitorSection round={round} rounds={extras.cases} />

      <div className="mb-1 text-[10px] text-muted-foreground">
        S = start · outlined = final square (dashed: no end_round) · dimmed = not on the
        partner&apos;s grid
      </div>

      <ActionLog round={round} />
    </div>
  );
}
