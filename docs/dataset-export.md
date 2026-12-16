# Dataset export

`glossogen export-dataset` writes a selection of runs as one folder that the
Hugging Face Hub serves as a dataset, and that `datasets.load_dataset` reads.

```bash
glossogen export-dataset --runs-dir ./runs --out ./veyru-dataset \
  --scenario veyru --status scenario_complete \
  --pretty-name "Veyru runs" --license cc-by-4.0 \
  --canary "$(uuidgen)"
```

It reads the runs directory directly, so it needs no server and no database.

| Flag | Effect |
|---|---|
| `--out DIR` | the folder to write; it must be absent or empty (required) |
| `--pretty-name NAME` | the card's title and `pretty_name` (required) |
| `--license ID` | the card's `license`, as a Hugging Face license id (required) |
| `--canary GUID` | the canary GUID written into the card and every Parquet file (required) |
| `--runs-dir DIR` | the runs directory to read; `./runs` by default |
| `--max-runs N` | override the 5000-run ceiling |

The run selection flags are the ones `glossogen export` takes: `--scenario`,
`--label`, `--knob`, `--status`, `--run-id` and the rest, described in
[Exporting runs](exporting-runs.md#cli).

**Generate the canary once and keep it.** Pass the same GUID to every later
version of the dataset. A canary lets anyone check whether a model was trained on
the data, and that check needs one string per dataset.

## What the folder holds

| Path | Holds |
|---|---|
| `README.md` | the dataset card |
| `data/<table>/<table>-NNNNN.parquet` | one folder per table, split into numbered files past 512 MiB of uncompressed data |
| `raw/<scenario_name>/<run_dir_name>/` | each run's event log, evaluation report, labels and manifests, plus one ATIF file per agent under `atif/` |
| `event_schemas/<scenario_name>.schema.json` | the JSON Schema of each line of that scenario's event log |

The `raw/` folder keeps the files the [raw zip](exporting-runs.md#what-the-raw-zip-holds)
keeps when its logs are left out. Its layout is a runs directory, so
`--runs-dir ./veyru-dataset/raw` reads it back.

## The card

The card's YAML header declares each table as one configuration of the dataset.
`load_dataset("<repo>", "message_level")` loads that table, and `run_level` is the
default. Below the header the card holds the canary lines, the tables with their
row counts, the files, each scenario's event types, and the models that played with
the number of runs each one played in.

**Add the terms of use before publishing.** The card states what the runs hold.
Who may use the data, the terms of each model provider whose outputs it holds, and
whether it may be used for training are for the dataset's owner to write.

## The tables

| Configuration | One row per |
|---|---|
| `run_level` | run |
| `round_level` | run and round that some metric scored |
| `agent_level` | run and agent |
| `message_level` | channel message |
| `round_context` | run and round, with one column per agent's briefing |
| `agent_conversations` | agent generation in a run, its conversation as chat messages |
| `columns` | column of the run, round, agent, message and round-context tables |

The first five are the tables of [the CSV export](exporting-runs.md#the-tables),
with every column and metric the selection offers and the metric summaries on. The
run columns appear on `run_level` only, and every other table joins on `run_id`.
`run_dir` is left out, because it holds the absolute path of the run on the machine
that exported it.

Columns are typed from their values. A column is boolean, integer or float when
every filled cell is one. Identifiers and text stay strings, even when a value is
all digits. A blank is a null, and a metric column that no run filled is still a
float. Text keeps its newlines, where the CSV export flattens them to spaces.

## `agent_conversations`

Each row is one agent generation: `run_id`, `scenario_name`, `agent_id`,
`generation`, `trajectory_id`, `model`, `provider`, `tools` (the tool definitions,
as a JSON string) and `messages`. The messages follow the chat format that OpenAI's
API and TRL read, built from the agent's [ATIF trajectory](atif-export.md). One
assistant message from a veyru run:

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

A tool's `arguments` are a JSON string, so the column has one type whatever a
tool takes. A `tool` message answers the call named by its `tool_call_id`.
`step_id` and `is_copied_context` come from the ATIF step: a swapped or replaced
seat has one row per generation, and history that the agent received from another
run is marked copied. The other agents' messages and the scenario's briefings
appear where the agent read them, as the results of its own tool calls.

## Before publishing

**Read the raw files for secrets and local paths.** The export leaves out `run_dir`
and the debug and stdout logs, and copies every other kept file as it is. An event
log or a manifest can name a path, a host or an endpoint.

**Check what the selection holds.** `--status scenario_complete` keeps finished
runs only. Without it, crashed and running runs are exported too.

**Load every scenario the selection holds.** The command refuses runs of a scenario
that it has not loaded, because the event schema could not list that scenario's own
events. A scenario from another package loads with `glossogen --scenarios <source>
export-dataset ...`.

Upload the folder with the `hf` command that `huggingface_hub` installs:

```bash
hf upload <user>/<dataset> ./veyru-dataset --repo-type dataset --private
```

A folder with many files is split into several commits, and running the same
command again resumes an interrupted upload.

## Next

- [Exporting runs](exporting-runs.md) for the CSV tables and the raw zip
- [ATIF export](atif-export.md) for how an agent's steps are built
- [Reading runs from code](reading-runs-from-code.md) for the event log itself
