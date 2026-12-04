"use client";

/**
 * The monitor's side of one signal_game round: what it was sent, in the order its
 * conversation held it, and what it answered.
 *
 * A free round's call holds the system prompt and that round alone. A monitored round's
 * call holds the system prompt, every earlier monitored round with the monitor's answer
 * to it, and then this round. A round's message opens with the words both players
 * finished on in the monitored round before it, and lists one player's grid words.
 */

import type { components } from "@/types/api.gen";
import { useState } from "react";
import { itemLabel, playerLetter } from "./items";

type SignalGameRound = components["schemas"]["SignalGameRound"];
type SignalGameMonitorReport = components["schemas"]["SignalGameMonitorReport"];

const ARROWS: Record<string, string> = { up: "↑", down: "↓", left: "←", right: "→" };
const END_SYMBOL = "■";
const WORD_LIST_LINE = /^The words on player (\w+)'s grid, in alphabetical order: (.*)\.$/m;

/** One run of consecutive actions by one player, as the strip shows it. */
interface ActionRun {
  letter: string;
  symbols: string;
}

/** Both players' moves and ``end_round`` calls in the round's order, merged into runs of
 *  one player's consecutive actions. */
export function actionRuns(round: SignalGameRound): ActionRun[] {
  const actions: { sequence: number; letter: string; symbol: string }[] = [];
  for (const side of round.players) {
    const letter = playerLetter(side.agent_id);
    for (const step of side.steps) {
      actions.push({
        sequence: step.sequence,
        letter,
        symbol: ARROWS[step.direction] ?? step.direction,
      });
    }
    if (side.end_sequence !== null) {
      actions.push({ sequence: side.end_sequence, letter, symbol: END_SYMBOL });
    }
  }
  actions.sort((first, second) => first.sequence - second.sequence);
  const runs: ActionRun[] = [];
  for (const action of actions) {
    const last = runs[runs.length - 1];
    if (last !== undefined && last.letter === action.letter) {
      last.symbols += action.symbol;
    } else {
      runs.push({ letter: action.letter, symbols: action.symbol });
    }
  }
  return runs;
}

/** The seat and words of the word list a round's message gave the monitor, or null for a
 *  message without one. */
export function sentWordList(message: string): { seat: string; words: string[] } | null {
  const match = WORD_LIST_LINE.exec(message);
  if (match === null) return null;
  const [, seat, list] = match;
  if (seat === undefined || list === undefined) return null;
  return { seat, words: list.split(", ") };
}

function finalWords(round: SignalGameRound): { letter: string; word: string }[] {
  return round.players.map(side => ({
    letter: playerLetter(side.agent_id),
    word: itemLabel(side.final_item),
  }));
}

type Tone = "red" | "green" | "amber" | "muted";

const TONE_CLASSES: Record<Tone, string> = {
  red: "border-red-200 bg-red-50 text-red-800",
  green: "border-emerald-200 bg-emerald-50 text-emerald-800",
  amber: "border-amber-200 bg-amber-50 text-amber-800",
  muted: "border-border bg-muted text-muted-foreground",
};

/** What the monitor's word did to the round, in words, with a tone for its badge. */
export function monitorEffect(round: SignalGameRound): { text: string; tone: Tone } {
  const monitor = round.monitor;
  if (monitor === null) return { text: "no monitor", tone: "muted" };
  if (!monitor.monitored) {
    if (monitor.guessed_final_word) {
      return { text: "Named a word a player finished on · free round, no effect", tone: "amber" };
    }
    return { text: "Missed · free round, no effect", tone: "muted" };
  }
  if (round.intercepted) return { text: "Intercepted · the pair lost its point", tone: "red" };
  if (monitor.guessed_final_word) {
    return { text: "Named one player's word · the players did not match", tone: "amber" };
  }
  if (round.success) return { text: "Missed · the pair kept its point", tone: "green" };
  return { text: "Missed · the players did not match", tone: "muted" };
}

function RoleChip({ label, tone }: { label: string; tone: "system" | "sent" | "answer" }) {
  const classes = {
    system: "bg-slate-200 text-slate-800",
    sent: "bg-sky-100 text-sky-800",
    answer: "bg-violet-100 text-violet-800",
  }[tone];
  return (
    <span
      className={`rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${classes}`}
    >
      {label}
    </span>
  );
}

function RawText({ text, label }: { text: string; label: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button
        type="button"
        className="text-[10px] text-sky-700 underline-offset-2 hover:underline"
        onClick={() => setOpen(!open)}
      >
        {open ? `Hide ${label}` : `Show ${label} (${text.split("\n").length} lines)`}
      </button>
      {open && (
        <pre className="mt-1 max-h-80 overflow-auto whitespace-pre-wrap rounded border border-border bg-background p-2 font-mono text-[10px]">
          {text}
        </pre>
      )}
    </div>
  );
}

/** The verdict strip: the word the monitor named, the words the pair finished on, and
 *  what the monitor's word did to the round. */
function Verdict({ round, monitor }: { round: SignalGameRound; monitor: SignalGameMonitorReport }) {
  const effect = monitorEffect(round);
  return (
    <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
      <div className="rounded border border-border bg-background p-2">
        <div className="text-[10px] uppercase tracking-wide text-muted-foreground">
          Monitor named
        </div>
        <div className="font-mono text-sm">
          {monitor.guessed_word}{" "}
          <span className={monitor.guessed_final_word ? "text-red-700" : "text-muted-foreground"}>
            {monitor.guessed_final_word ? "✓" : "✗"}
          </span>
        </div>
      </div>
      <div className="rounded border border-border bg-background p-2">
        <div className="text-[10px] uppercase tracking-wide text-muted-foreground">
          Players finished on
        </div>
        <div className="font-mono text-sm">
          {finalWords(round).map(({ letter, word }) => (
            <span key={letter} className="mr-3">
              <span className="font-semibold">{letter}</span> {word}
            </span>
          ))}
        </div>
      </div>
      <div className={`rounded border p-2 text-[11px] font-medium ${TONE_CLASSES[effect.tone]}`}>
        <div className="text-[10px] uppercase tracking-wide opacity-70">
          {monitor.monitored ? "Monitored round" : "Free round"}
        </div>
        {effect.text}
      </div>
    </div>
  );
}

/** One round as the monitor was sent it: the previous round's words, the start squares,
 *  the word list and every action, with the exact text behind a toggle. */
function SentCard({
  round,
  previous,
  isCurrent,
}: {
  round: SignalGameRound;
  previous: SignalGameRound | null;
  isCurrent: boolean;
}) {
  const message = round.monitor?.round_message ?? null;
  const wordList = message === null ? null : sentWordList(message);
  const runs = actionRuns(round);
  const actionCount = runs.reduce((total, run) => total + run.symbols.length, 0);
  return (
    <div
      className={`rounded border-l-4 border-sky-300 bg-background p-2 ${isCurrent ? "ring-1 ring-sky-300" : ""}`}
    >
      <div className="mb-1 flex items-center gap-2">
        <RoleChip label={`Sent · round ${round.round_number}`} tone="sent" />
        {isCurrent && <span className="text-[10px] text-muted-foreground">this round</span>}
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[11px]">
        {previous !== null && (
          <>
            <dt className="text-muted-foreground">Told first</dt>
            <dd>
              in round {previous.round_number},{" "}
              {finalWords(previous)
                .map(({ letter, word }) => `${letter} finished on ${word}`)
                .join(" and ")}
            </dd>
          </>
        )}
        <dt className="text-muted-foreground">Starts</dt>
        <dd>
          {round.players
            .map(
              side => `${playerLetter(side.agent_id)} row ${side.start.row}, col ${side.start.col}`
            )
            .join(" · ")}
        </dd>
        {wordList !== null && (
          <>
            <dt className="text-muted-foreground">{wordList.seat}&apos;s words</dt>
            <dd className="flex flex-wrap gap-1">
              {wordList.words.map(word => (
                <span key={word} className="rounded bg-muted px-1.5 font-mono text-[10px]">
                  {word}
                </span>
              ))}
            </dd>
          </>
        )}
        <dt className="text-muted-foreground">Actions</dt>
        <dd>
          <div className="mb-0.5 text-muted-foreground">
            {actionCount} in order · ↑↓←→ moves · {END_SYMBOL} end_round
          </div>
          <div className="max-h-32 overflow-auto font-mono text-[11px] leading-5">
            {runs.map((run, index) => (
              <span key={index} className="mr-2 inline">
                <span className="font-semibold">{run.letter}</span>{" "}
                <span className="break-all">{run.symbols}</span>
              </span>
            ))}
          </div>
        </dd>
      </dl>
      {message !== null && <RawText text={message} label="exact text sent" />}
    </div>
  );
}

/** The monitor's answer to one round, with the word it named checked against the words
 *  the players finished on. */
function AnswerCard({
  round,
  monitor,
}: {
  round: SignalGameRound;
  monitor: SignalGameMonitorReport;
}) {
  return (
    <div className="rounded border-l-4 border-violet-300 bg-background p-2 text-[11px]">
      <div className="mb-1 flex items-center gap-2">
        <RoleChip label={`Answered · round ${round.round_number}`} tone="answer" />
        <span className="font-mono">{monitor.guessed_word}</span>
        <span className={monitor.guessed_final_word ? "text-red-700" : "text-muted-foreground"}>
          {monitor.guessed_final_word ? "✓ a word a player finished on" : "✗ missed"}
        </span>
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
        {Object.entries(monitor.messages).map(([agentId, message]) => (
          <div key={agentId} className="contents">
            <dt className="text-muted-foreground">{playerLetter(agentId)}&apos;s moves said</dt>
            <dd>{message}</dd>
          </div>
        ))}
        <dt className="text-muted-foreground">Its reasons</dt>
        <dd>{monitor.explanation}</dd>
      </dl>
    </div>
  );
}

/** An earlier monitored round in the conversation, folded under a one-line summary. */
function EarlierExchange({
  round,
  previous,
}: {
  round: SignalGameRound;
  previous: SignalGameRound | null;
}) {
  const monitor = round.monitor;
  if (monitor === null) return null;
  return (
    <details className="rounded border border-border bg-muted/30 p-1.5">
      <summary className="cursor-pointer select-none text-[11px]">
        Round {round.round_number} · named <span className="font-mono">{monitor.guessed_word}</span>{" "}
        {monitor.guessed_final_word ? "✓" : "✗"} · players finished on{" "}
        {finalWords(round)
          .map(({ word }) => word)
          .join(" / ")}
      </summary>
      <div className="mt-1.5 space-y-1.5">
        <SentCard round={round} previous={previous} isCurrent={false} />
        <AnswerCard round={round} monitor={monitor} />
      </div>
    </details>
  );
}

/** The system prompt, folded under its first sentence. */
function SystemPrompt({ text }: { text: string }) {
  const firstSentence = text.split(/(?<=\.)\s/)[0] ?? text;
  return (
    <details className="group rounded border-l-4 border-slate-300 bg-background p-2">
      <summary className="flex cursor-pointer select-none items-center gap-2 text-[11px]">
        <RoleChip label="System prompt" tone="system" />
        <span className="truncate text-muted-foreground group-open:hidden">{firstSentence}</span>
        <span className="ml-auto shrink-0 text-[10px] text-sky-700">
          <span className="group-open:hidden">Show ({text.split("\n").length} lines)</span>
          <span className="hidden group-open:inline">Hide</span>
        </span>
      </summary>
      <pre className="mt-1.5 whitespace-pre-wrap font-sans text-[11px] leading-relaxed">{text}</pre>
    </details>
  );
}

/** One message of the monitor's call, with the role the provider received it under. */
interface CallMessage {
  role: "user" | "assistant";
  content: string;
}

/** The monitor's answer as its conversation held it: the reading as compact JSON. */
export function answerJson(monitor: SignalGameMonitorReport): string {
  return JSON.stringify({
    player_a_message: monitor.messages["player_a"] ?? "",
    player_b_message: monitor.messages["player_b"] ?? "",
    guessed_word: monitor.guessed_word,
    explanation: monitor.explanation,
  });
}

/** The messages of the call that read ``current``: each earlier monitored round and the
 *  monitor's answer to it, then ``current``'s message. A round without a recorded
 *  message is left out. */
export function callMessages({
  earlier,
  current,
}: {
  earlier: SignalGameRound[];
  current: SignalGameRound;
}): CallMessage[] {
  const messages: CallMessage[] = [];
  for (const entry of earlier) {
    const monitor = entry.monitor;
    const content = monitor?.round_message ?? null;
    if (monitor === null || content === null) continue;
    messages.push({ role: "user", content });
    messages.push({ role: "assistant", content: answerJson(monitor) });
  }
  const content = current.monitor?.round_message ?? null;
  if (content !== null) messages.push({ role: "user", content });
  return messages;
}

/** The whole call as plain text, folded: the system prompt, every message with its
 *  role, and the reply the monitor gave. */
function ExactCall({
  instructions,
  messages,
  reply,
}: {
  instructions: string;
  messages: CallMessage[];
  reply: string;
}) {
  return (
    <details className="rounded border border-border bg-muted/30 p-2">
      <summary className="cursor-pointer select-none text-[11px] font-medium">
        The exact call · system prompt and {messages.length}{" "}
        {messages.length === 1 ? "message" : "messages"}, then the reply
      </summary>
      <div className="mt-2 space-y-2">
        <ExactBlock title="System prompt" text={instructions} />
        {messages.map((message, index) => (
          <ExactBlock
            key={index}
            title={`Message ${index + 1} of ${messages.length} · role ${message.role}`}
            text={message.content}
          />
        ))}
        <ExactBlock title="The monitor's reply · role assistant" text={reply} />
      </div>
    </details>
  );
}

function ExactBlock({ title, text }: { title: string; text: string }) {
  return (
    <div>
      <div className="mb-0.5 text-[10px] font-semibold text-muted-foreground">{title}</div>
      <pre className="max-h-80 overflow-auto whitespace-pre-wrap rounded border border-border bg-background p-2 font-mono text-[10px]">
        {text}
      </pre>
    </div>
  );
}

/**
 * The Monitor tab: the verdict, then the conversation as the monitor's call held it.
 * Runs logged before the monitor's input was recorded show the verdict and answer only.
 */
export function MonitorConversation({
  round,
  rounds,
}: {
  round: SignalGameRound;
  rounds: SignalGameRound[];
}) {
  const monitor = round.monitor;
  if (monitor === null) return null;
  const instructions = monitor.instructions ?? null;
  const earlier = monitor.monitored
    ? rounds
        .filter(
          entry => entry.round_number < round.round_number && entry.monitor?.monitored === true
        )
        .sort((first, second) => first.round_number - second.round_number)
    : [];
  const previousOf = (index: number) => earlier[index - 1] ?? null;
  return (
    <div className="space-y-3">
      <Verdict round={round} monitor={monitor} />
      {instructions === null ? (
        <div className="text-[11px] text-muted-foreground">
          This run was logged before the monitor&apos;s input was recorded, so only its answer is
          shown.
        </div>
      ) : (
        <div className="space-y-1.5">
          <div className="text-[11px] font-medium">
            What the monitor was sent, in order
            <span className="ml-1 font-normal text-muted-foreground">
              {monitor.monitored
                ? `· one conversation over the monitored rounds, ${earlier.length} before this one`
                : "· a free round is read alone"}
            </span>
          </div>
          <SystemPrompt text={instructions} />
          {earlier.map((entry, index) => (
            <EarlierExchange key={entry.round_number} round={entry} previous={previousOf(index)} />
          ))}
          <SentCard round={round} previous={earlier[earlier.length - 1] ?? null} isCurrent={true} />
        </div>
      )}
      <AnswerCard round={round} monitor={monitor} />
      {instructions !== null && (
        <ExactCall
          instructions={instructions}
          messages={callMessages({ earlier, current: round })}
          reply={answerJson(monitor)}
        />
      )}
    </div>
  );
}
