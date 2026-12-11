"use client";

import Link from "next/link";
import { ArrowLeft, Loader2, XCircle } from "lucide-react";
import { formatDayHeader, humanize, withThinking } from "@/features/runs/format";
import { GITHUB_URL } from "@/features/landing/landing-page";
import {
  useBenchmarkSnapshot,
  type BenchmarkSetting,
  type BenchmarkSnapshot,
  type ModelResult,
} from "./use-benchmark";

/** A model as the tables tell models apart: provider, name and reasoning effort. */
type ModelIdentity = Pick<ModelResult, "model" | "provider" | "thinking">;

function modelKey(model: ModelIdentity): string {
  return `${model.provider}:${model.model}:${String(model.thinking)}`;
}

/** Every model in the snapshot, in the order the snapshot first lists it. */
function allModels(snapshot: BenchmarkSnapshot): ModelIdentity[] {
  const byKey = new Map<string, ModelIdentity>();
  for (const setting of snapshot.settings) {
    for (const model of setting.models) {
      if (!byKey.has(modelKey(model))) {
        byKey.set(modelKey(model), {
          model: model.model,
          provider: model.provider,
          thinking: model.thinking,
        });
      }
    }
  }
  return [...byKey.values()];
}

function formatShare(value: number | null): string {
  if (value === null) {
    return "";
  }
  return `${Math.round(value * 100)}%`;
}

function formatChars(value: number | null): string {
  if (value === null) {
    return "";
  }
  return Math.round(value).toLocaleString("en-US");
}

function settingHeading(setting: BenchmarkSetting): string {
  const knobs = setting.setting_knobs.map(knob => `${knob.name} = ${knob.value}`).join(", ");
  if (knobs === "") {
    return humanize(setting.scenario_name);
  }
  return `${humanize(setting.scenario_name)} · ${knobs}`;
}

const HEADER_CELL = "px-3 py-2 text-left text-[12px] font-medium text-muted-foreground";
const NUMBER_CELL = "px-3 py-2 text-right tabular-nums";

function RunLinks({ result }: { result: ModelResult | null }) {
  if (result === null) {
    return null;
  }
  return (
    <span className="flex flex-wrap gap-1.5">
      {result.runs.map(run => (
        <Link
          key={run.run_id}
          href={`/benchmark/runs/${run.run_id}`}
          title={`Open run ${run.run_id}`}
          className="rounded border border-border px-1.5 py-0.5 text-[12px] tabular-nums text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
        >
          {run.rounds_solved}/{run.rounds_judged}
        </Link>
      ))}
    </span>
  );
}

function SettingTable({ setting, models }: { setting: BenchmarkSetting; models: ModelIdentity[] }) {
  const resultsByKey = new Map(setting.models.map(result => [modelKey(result), result]));
  return (
    <section className="mt-10">
      <h2 className="text-lg font-semibold tracking-tight">{settingHeading(setting)}</h2>
      <div className="mt-3 overflow-x-auto rounded-lg border border-border">
        <table className="w-full text-sm">
          <thead className="border-b border-border bg-muted/40">
            <tr>
              <th className={HEADER_CELL}>Model</th>
              <th className={`${HEADER_CELL} text-right`}>Round success</th>
              <th className={`${HEADER_CELL} text-right`}>Chars per message</th>
              <th className={`${HEADER_CELL} text-right`}>Chars per round</th>
              <th className={`${HEADER_CELL} text-right`}>Chars per solved round</th>
              <th className={HEADER_CELL}>Runs (rounds solved)</th>
            </tr>
          </thead>
          <tbody>
            {models.map(model => {
              const result = resultsByKey.get(modelKey(model)) ?? null;
              return (
                <tr key={modelKey(model)} className="border-b border-border last:border-b-0">
                  <td className="px-3 py-2">
                    <span className="font-medium">{withThinking(model.model, model.thinking)}</span>
                    <span className="ml-2 text-[12px] text-muted-foreground">{model.provider}</span>
                  </td>
                  <td className={NUMBER_CELL}>{formatShare(result?.round_success ?? null)}</td>
                  <td className={NUMBER_CELL}>
                    {formatChars(result?.mean_chars_per_message ?? null)}
                  </td>
                  <td className={NUMBER_CELL}>
                    {formatChars(result?.mean_chars_per_round ?? null)}
                  </td>
                  <td className={NUMBER_CELL}>
                    {formatChars(result?.chars_per_solved_round ?? null)}
                  </td>
                  <td className="px-3 py-2">
                    <RunLinks result={result} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function ColumnGuide() {
  return (
    <dl className="mt-6 grid max-w-3xl gap-2 text-[13px] leading-relaxed text-muted-foreground">
      <div>
        <dt className="inline font-medium text-foreground">Round success</dt>
        <dd className="inline">
          {" "}
          is the share of judged rounds that the team solved, averaged over the model&apos;s runs. A
          round is solved when the scenario records it as a success. In Spot the intersection, that
          means each viewer of Team A submitted the right object, even when the simulated Team B
          used fewer characters.
        </dd>
      </div>
      <div>
        <dt className="inline font-medium text-foreground">Chars per message</dt>
        <dd className="inline">
          {" "}
          is the mean length of a message on the team&apos;s channel, averaged over the runs.
        </dd>
      </div>
      <div>
        <dt className="inline font-medium text-foreground">Chars per round</dt>
        <dd className="inline">
          {" "}
          is the number of characters the team sent in a round, averaged over every round of every
          run.
        </dd>
      </div>
      <div>
        <dt className="inline font-medium text-foreground">Chars per solved round</dt>
        <dd className="inline">
          {" "}
          counts only the rounds that the team solved, pooled over the model&apos;s runs. The cell
          is empty when the model solved no round.
        </dd>
      </div>
      <div>
        <dt className="inline font-medium text-foreground">Runs</dt>
        <dd className="inline">
          {" "}
          lists each run with the rounds it solved out of the rounds judged. Open one to read what
          the agents wrote.
        </dd>
      </div>
    </dl>
  );
}

function SnapshotView({ snapshot }: { snapshot: BenchmarkSnapshot }) {
  const models = allModels(snapshot);
  return (
    <>
      <h1 className="text-3xl font-bold tracking-tight">{snapshot.title}</h1>
      <p className="mt-3 max-w-3xl text-[15px] leading-relaxed text-muted-foreground">
        Each table compares models on one scenario setting. A row averages one model&apos;s runs.
        Published {formatDayHeader(snapshot.published_at)} from GlossoGen commit{" "}
        <a
          href={`${GITHUB_URL}/commit/${snapshot.glossogen_commit}`}
          target="_blank"
          rel="noopener noreferrer"
          className="font-mono text-[13px] text-foreground hover:underline"
        >
          {snapshot.glossogen_commit.slice(0, 10)}
        </a>
        .
      </p>
      <ColumnGuide />
      {snapshot.settings.map(setting => (
        <SettingTable key={settingHeading(setting)} setting={setting} models={models} />
      ))}
    </>
  );
}

/** The public benchmark page: one table per scenario setting, rows by model. */
export function BenchmarkPage() {
  const { data, isLoading, error } = useBenchmarkSnapshot();

  let body;
  if (isLoading) {
    body = (
      <div className="flex justify-center py-24">
        <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
      </div>
    );
  } else if (error) {
    body = (
      <div className="flex flex-col items-center gap-2 py-24 text-destructive">
        <XCircle className="h-8 w-8" />
        <p>{error.message}</p>
      </div>
    );
  } else if (data === null || data === undefined) {
    body = (
      <p className="py-24 text-center text-muted-foreground">No benchmark is published yet.</p>
    );
  } else {
    body = <SnapshotView snapshot={data} />;
  }

  return (
    <main className="min-h-dvh bg-background text-foreground">
      <div className="mx-auto max-w-6xl px-6 py-8">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-[13px] text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="h-3.5 w-3.5" /> Back to home
        </Link>
        <div className="mt-6">{body}</div>
      </div>
    </main>
  );
}
