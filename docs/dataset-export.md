# Dataset export

`glossogen export-dataset` writes the runs that you select into one folder. You
can upload that folder to the Hugging Face Hub as a dataset, and
`datasets.load_dataset` reads it.

```bash
glossogen export-dataset --runs-dir ./runs --out ./veyru-dataset \
  --scenario veyru --status scenario_complete \
  --pretty-name "Veyru runs" --license cc-by-4.0 \
  --canary "$(uuidgen)"
```

The command reads the runs directory directly, so it needs no server and no
database.

The dataset card is the folder's `README.md`, which the Hub shows as the dataset's
page. The canary is a random GUID that the export writes into the card and into the
schema metadata of every Parquet file, under the key `canary`; no column holds it. A
model that reproduces the GUID was probably trained on text from the dataset.

| Flag | Effect |
|---|---|
| `--out DIR` | the folder to write (required). Either it does not exist yet, or it is an empty folder. A failed export leaves it absent or empty. |
| `--pretty-name NAME` | the card's title and `pretty_name` (required) |
| `--license ID` | the card's `license`, as a Hugging Face license id (required) |
| `--canary GUID` | the canary GUID (required) |
| `--runs-dir DIR` | the runs directory to read; `./runs` by default |
| `--max-runs N` | refuse a selection of more than N runs; 5000 by default |

The flags that select runs are the ones `glossogen export` takes: `--scenario`,
`--label`, `--knob`, `--status`, `--run-id` and the rest, described in
[Exporting runs](exporting-runs.md#cli).

**Generate the canary once and pass the same GUID to every later version of the
dataset.** A model that does not reproduce the GUID may still have been trained on
the data. With one GUID for every version, one check of whether a model reproduces the
GUID covers every version.

## What the folder holds

| Path | Holds |
|---|---|
| `README.md` | the dataset card |
| `data/<table>/<table>-NNNNN.parquet` | one folder per table. A file holds up to about 512 MiB of uncompressed data, and a larger table is split into numbered files. |
| `raw/<scenario_name>/<run_dir_name>/` | each run's event log, evaluation report, labels and manifests, plus one ATIF file per agent under `atif/` |
| `event_schemas/<scenario_name>.schema.json` | the JSON Schema of each line of that scenario's event log |

An ATIF file records one agent's steps in the Agent Trajectory Interchange Format;
[ATIF export](atif-export.md) describes how the export builds it.

The `raw/` folder holds the files that the [raw zip](exporting-runs.md#what-the-raw-zip-holds)
holds without `--include-logs`, plus the `atif/` files. `raw/` has the layout of a
runs directory, so `glossogen export --runs-dir ./veyru-dataset/raw` and the other
commands that take `--runs-dir` read it.

## The card

The card's YAML header declares each table as one configuration of the dataset, in
the Hugging Face sense: a part that loads on its own. Each configuration has the
name of its table.
`load_dataset("<repo>", "message_level")` loads the `message_level` table, and
`run_level` is the default. Below the header, the card lists the canary GUID with a line that asks not to
train on the data, each
table with its row count, the folders beside the tables, and each scenario's event
types. It also lists
each model that played and the number of runs that it played in.

**Add the terms of use to `README.md` before publishing.** The card carries the
license from `--license` and the canary line that asks not to train on the data. It
does not give each model provider's terms for its outputs, and it does not say who
may use the data beyond the license. The dataset's owner writes those parts.

## The tables

| Configuration | One row per |
|---|---|
| `run_level` | run |
| `round_level` | run and round that some metric scored |
| `agent_level` | run and agent |
| `message_level` | channel message |
| `round_context` | run and round, with one column per agent's briefing |
| `agent_conversations` | agent generation, with its conversation as chat messages |
| `columns` | column of `run_level`, `round_level`, `agent_level`, `message_level` and `round_context`: its group, its unit, and how many runs filled it |

`run_level`, `round_level`, `agent_level`, `message_level` and `round_context` hold
the tables of [the CSV export](exporting-runs.md#the-tables), with the columns that
the CSV export offers for the selected runs. Those include each metric's columns and
the columns that `--include-metric-summaries` adds to `glossogen export`, which
`export-dataset` always writes: each metric's unit and one-line summary, and its
note for each round or agent.

The columns that describe the run itself are in `run_level` only. `round_level`,
`agent_level`, `message_level`, `round_context` and `agent_conversations` have a
`run_id` column to join on. `columns` describes columns and has none. The `run_dir`
column is left out, because it holds the absolute path of the run on the machine
that exported it.

Each column gets a type from its values. A column is boolean, integer or float when
every filled cell parses as that type. The export reads a cell as a number only if
the number, written out again, is the same text. A column that holds `007` or
`1.50` is therefore a string column.

These columns stay strings even when every value is digits:
`run_id`, `scenario_name`, `run_dir_name`, the agent, channel, team and message
ids, message text, and the per-agent model, provider, role and briefing columns. A
blank cell is a null. A metric column with no filled cell is a float column.
Text keeps its newlines. The CSV export replaces them with spaces.

## `agent_conversations`

A seat is one position in a scenario, such as one player. A generation is one agent
that played one seat in a run. A seat whose agent was [swapped](agent-swaps.md)
during the run has one generation per agent that played it. Each generation is one
row.

The row's columns are `run_id`, `scenario_name`, `agent_id`, `generation`,
`trajectory_id`, `model`, `provider`, `tools` (the tool definitions, as a JSON
string) and `messages`. The messages follow the chat format that OpenAI's API and
TRL, Hugging Face's training library, read. The export builds them from the agent's
ATIF file. One assistant message from a veyru run:

```json
{
  "role": "assistant",
  "content": "",
  "reasoning_content": null,
  "tool_calls": [
    {
      "id": "call_b62079e0326c4377971eeb4e2d00802b",
      "type": "function",
      "function": {
        "name": "read_notifications",
        "arguments": "{}"
      }
    }
  ],
  "tool_call_id": null,
  "name": null,
  "step_id": 3,
  "is_copied_context": false
}
```

A tool call's `arguments` field is a JSON string, so `messages` has one type
whatever arguments a tool takes. A `tool` message holds the result of the call whose
id is in its `tool_call_id`. `step_id` is the number of the ATIF step that the
message comes from. `is_copied_context` is true for history that the agent received
from another run. The other agents' messages and the scenario's briefings appear
where the agent read them, as the results of its own tool calls.

## Before publishing

**Read the raw files for secrets and local paths.** The export leaves out the
`run_dir` column. It leaves out the log files `*_debug.jsonl`, `*_stdout.log`,
`*_start.log` and `eval_stdout.log`, the live-state files `stream.json` and
`eval_in_progress.json`, the cache file `run_summary_cache.json`, `.git`, and
symlinks. It copies the other files of each run unchanged. An event
log or a manifest can name a path, a host or an endpoint.

**Check the status of the selected runs.** `--status scenario_complete` keeps the
runs with that status only. Without a status flag, runs with status `error`,
`killed`, `in_progress` and `starting` are exported too.

**Load every scenario that the selection holds.** If a selected run belongs to a
scenario that is not loaded, the command stops before it writes anything. The
event schema of that scenario would otherwise miss the scenario's own event types.
A built-in scenario loads without a flag. A scenario from another package loads with
`glossogen --scenarios <source> export-dataset ...`, where `<source>` is a folder, a
`.py` file or a module name, as described in
[Creating a scenario](creating-a-scenario.md#in-this-repo-or-in-your-own-package).

Upload the folder with the `hf` command that `huggingface_hub` installs:

```bash
hf upload <user>/<dataset> ./veyru-dataset --repo-type dataset --private
```

The help text of `hf upload` in `huggingface_hub` 2.7.0 says that it splits a
folder with many files into several commits, and that running the same command
again resumes an interrupted upload.

## Next

- [Exporting runs](exporting-runs.md) for the CSV tables and the raw zip
- [ATIF export](atif-export.md) for how an agent's steps are built
- [Reading runs from code](reading-runs-from-code.md) for the event log itself
