# Dataset export

`glossogen export-dataset` writes the runs that you select into one folder. You
can upload that folder to the Hugging Face Hub as a dataset, and
`datasets.load_dataset` reads it.

```bash
glossogen export-dataset --runs-dir ./runs --out ./veyru-dataset \
  --scenario veyru \
  --pretty-name "Veyru runs" --license cc-by-4.0 \
  --canary "$(uuidgen)"
```

The command reads the runs directory directly, so it needs no server and no
database.

The dataset card is the folder's `README.md`, which the Hub shows as the dataset's
page. The canary is a random GUID that the export writes into the card. A model that
reproduces the GUID was probably trained on text from the dataset.

The export keeps the selected runs whose status is `scenario_complete`, which means
that the run reached the end of its scenario. It logs how many runs it left out.

| Flag | Effect |
|---|---|
| `--out DIR` | the folder to write (required). Either it does not exist yet, or it is an empty folder. A failed export leaves the files that it wrote, so delete the folder before you run the command again. |
| `--pretty-name NAME` | the card's title and `pretty_name` (required) |
| `--license ID` | the card's `license`, as a Hugging Face license id (required) |
| `--canary GUID` | the canary GUID (required) |
| `--runs-dir DIR` | the runs directory to read; `./runs` by default |
| `--max-runs N` | refuse a selection of more than N runs; 5000 by default |
| `--include-unfinished` | also export the runs whose status is `error`, `killed`, `in_progress` or `starting` |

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
| `data/<table>.parquet` | one file per table |
| `raw/<scenario_name>/<run_dir_name>/` | the files at the top of each run's folder: its event log, evaluation report, labels and manifests. One ATIF file per agent generation is under `atif/`. |

An ATIF file records one agent's steps in the Agent Trajectory Interchange Format;
[ATIF export](atif-export.md) describes how the export builds it.

The `raw/` folder holds the top-level files that the
[raw zip](exporting-runs.md#what-the-raw-zip-holds) holds without `--include-logs`,
plus the `atif/` files. It leaves out the subfolders of each run's folder. Those hold
what other tools wrote during the run, such as an agent harness's configuration, its
machine identifiers and its installed plugins. The command logs how many files it
left out. `raw/` has the layout of a runs directory, so
`glossogen export --runs-dir ./veyru-dataset/raw` and the other commands that take
`--runs-dir` read it.

## The card

The card's YAML header declares each table as one configuration of the dataset, in
the Hugging Face sense: a part that loads on its own. Each configuration has the
name of its table.
`load_dataset("<repo>", "message_level")` loads the `message_level` table, and
`run_level` is the default. Below the header, the card lists the canary GUID with a
line that asks not to train on the data. It lists each table with its row count, and
the folders beside the tables. It also lists each model that played an agent and the
number of runs that it played in. The judge models that scored the runs are not
listed.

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

Each column has a type, as described in
[CSV or Parquet](exporting-runs.md#csv-or-parquet). Text keeps its newlines. The
CSV export replaces them with spaces.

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

A tool call that has no result in the log is left out of `messages`. Its ATIF step
still holds it. Such a call is one that was still open when a derived run cut its
source's history, and the agent that resumed was sent its history without it.

## Before publishing

**Read the raw files for secrets and local paths.** The export removes the
absolute path of the runs folder from the tables, the ATIF files and the raw text
files, and from the raw files' names. A path such as `/home/me/runs/veyru/1797426214`
becomes `veyru/1797426214`. A path outside the runs folder stays as it is. A binary
file, one with a NUL byte in its first 8 KiB, is copied unchanged, because removing
bytes from a database or an image breaks it.

The export leaves out the `run_dir` column and the subfolders of each run's folder.
It leaves out the log files `*_debug.jsonl`, `*_stdout.log`, `*_start.log` and
`eval_stdout.log`, the live-state files `stream.json` and `eval_in_progress.json`,
the cache file `run_summary_cache.json`, `.git`, and symlinks. An event log or a
manifest can name a host or an endpoint.

**Load every scenario that the selection holds.** If a selected run belongs to a
scenario that is not loaded, the command stops before it writes anything. Without
the scenario's code, the message table's `is_primary_channel` and `team_id` columns
would be empty for its runs.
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
