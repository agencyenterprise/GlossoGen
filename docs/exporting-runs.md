# Exporting runs

Two exports, both covering any number of runs:

- **Tables** — flat data frames for R, pandas, or a journal's supplementary
  materials, as CSV or Parquet files.
- **Raw run folders** — one zip holding the selected runs' directories, for
  handing to a coding agent or archiving.

Available from the **Export** button on the runs page, from `glossogen export`,
and from three REST endpoints. To publish runs as a dataset on the Hugging Face Hub,
see [Dataset export](dataset-export.md). To chart the same numbers instead of exporting
them, see [analysis and dashboards](analysis.md). To see the tables read in
pandas against a real cohort, see
[the export notebook](../notebooks/04_analyze_an_export.ipynb).

## The tables

| Table | One row per | In `glossogen export`'s default set |
|---|---|---|
| `run_level` | run | yes |
| `round_level` | run and round | yes |
| `agent_level` | run and agent | yes |
| `message_level` | message | no, reads event logs |
| `round_context` | run and round, one column per agent's briefing | no, reads event logs |

Each table is one file, `run_level.csv` or `run_level.parquet` and so on, in the
format chosen: `--file-format` on the CLI, `file_format` over REST, or the File
format choice in the Export dialog. CSV is the default.

Every table is wide in metrics: a metric is a column, never a value in a
`metric_name` column. A round row carries every metric measured on that round
side by side, so a model can be fitted to it directly.

Over REST and from the Export dialog, one table comes back as a bare file. Two or more
come back as a zip with a `columns` legend naming each column's family, its
unit where it has one, and how many runs filled it. A metric's unit in the legend is
the unit that every run's measurement shares. Units often end with the run's own
counts, such as `(7/15)`. When those counts differ between runs, the legend drops
them. `glossogen export` writes the
legend beside the tables in `--out` whatever the number of tables. That coverage count matters because a blank is ambiguous: a knob a
scenario never declared and a knob it declared as null both render empty. The
legend is what says which columns were sparse. It lists every metric column the
tables carry, `metric_rounds.` and the summary columns included. The unit,
summary and note columns carry no coverage count, since they describe a
measurement rather than make one.

`agent_level.csv` is keyed on the run's registered agents rather than on what
the metrics reported. It is the roster of who ran under which model even when no
metric has a per-agent number to add. `agent_model` is the model that the agent
played last. An agent that played more than one model also has
`agent_models_played`, which lists each model with the round where it started, for
example `opus from round 1, gpt-5.4 from round 15`. A swap or a replace-agent run
changes an agent's model, and a derived run keeps the rounds that the source's model
played. An agent's metric value covers every round of the run, whichever model
played it, so grouping the agent table by `agent_model` gives the last model the
rounds that an earlier model played.

`round_level.csv` and `round_context.csv` carry `copied_from_source` on each row.
It is `True` for a round that a derived run copied whole from its source: rounds 1
to `lineage.after_round` of a replace-agent, cross-run replace-agent or fork-at-round
run. It is `False` for each round of a run that copied no rounds. A fork cuts its
source at a message rather than at a round, so its cells are empty.

`repeat_run_columns` copies the run context onto every row of the round, agent
and message tables, so each row stands alone without a join back to
`run_level.csv`. On by default.

### Column prefixes

Column names are prefixed by where they came from, because a scenario is free to
declare a knob called `status` or `perplexity`, and those are also a run field
and a metric name.

| Prefix | Holds |
|---|---|
| *(none)* | `run_id`, `scenario_name`, and run metadata: `run_dir_name`, `run_dir`, status, timestamp, round reached, message count, cost, duration, `provider`, `model_changes`, models, labels, `model_class`, `has_evaluation`, `has_note` |
| `knob.` | the run's recorded `scenario_config`, flattened |
| `label.` | labels of the form `key=value`, split out (`budget=800` becomes `label.budget` = `800`) |
| `label_flag.` | bare tags, `True` where the run carries one (`baseline_oss` becomes `label_flag.baseline_oss`) |
| `agent_model.` / `agent_provider.` / `agent_role.` | one column per agent id; the model and provider are the ones that the agent played last |
| `lineage.` | where a derived run came from. `derivation_type` names the kind: `fork`, `replace_agent`, `cross_run_replace_agent`, `fork_at_round` or `history_transfer`. A history-transfer run fills `lineage.source_run_id`, `lineage.source_round_end` and `lineage.seats`, a JSON list of the transferred seats |
| `metric.` | one column per evaluator |
| `metric_rounds.` | how many rounds that evaluator reported, the denominator behind a fraction |
| `metric_unit.` / `metric_summary.` / `metric_note.` | with `--include-metric-summaries`: each metric's unit and one-line summary on the run table, its per-observation note on the round and agent tables |

`total_messages` counts the run's `message_sent` events, the ones a derived run
copied from its source included. `total_cost_usd` is empty when any of the run's own
responses has no known price, or when the run logged no usage. A model missing
from the price table has no known price. A self-hosted model's tokens cost 0. `duration_seconds` is empty for a run that never
logged `simulation_ended`.

Neither the knob columns nor the metric columns come from a list anyone
maintains: knobs come from what each run recorded, metrics from the names its
report carries. `run_id` and `scenario_name` are always emitted and cannot be
deselected, because every other table joins back on them.

Knobs flatten under one rule. A scalar is its own column. A mapping explodes
into dotted keys, so `model_overrides` becomes
`knob.model_overrides.field_observer.model`. A list stays one column of compact
JSON: a list like `scheduled_events` varies in length per run, and exploding it
by index would invent columns that mean different things in different rows.

`provider` lists every provider that the run's agents played on, sorted.
`model_changes` lists each agent that played more than one model, with each model
and the round where it started. It is empty when no agent changed model.

`model_class` is `open`, `closed`, or `mixed`, read from the providers the run's
agents used, each classified by its weights in the
[providers table](running-simulations.md#providers). Provider rather than model
name, so a family nobody has run yet still classifies. A run with any agent on a
provider the table leaves unclassified, such as `openrouter` or `mistral`, gets an
empty cell rather than a guess.

The two label prefixes keep a cohort carrying both `budget` and `budget=800`
from collapsing a flag and a value into one column. They also mean filtering
never substring-matches the joined `labels` cell, where `baseline` also matches
`baseline_oss`.

### An empty cell is not a zero

**A blank metric cell means no number exists**: the metric did not apply, was
never run, or the run has no report. **A `0.0` cell means the metric ran and
counted zero**, a real observation for every metric that counts occurrences.
Filling blanks with zeros would merge the two and bias any average over the
column. To tell the blank cases apart, read `has_evaluation` and the
`runs_without_report` count on the preview.

`round_level.csv` says it twice over: a row exists for a round only when some
selected metric reported it, and within that row a metric that said nothing
leaves its cell empty.

`metric_rounds.<name>` is the denominator as a number. `round_success` of
`0.4667` is a different claim over 15 rounds than over 3, and this column is what
lets `cbind(successes, failures) ~ ...` skip parsing the unit string. A
`metric_rounds` of `0` means a run-level score with nothing per round. Empty
means the metric did not run.

A metric reports one value for each round that it judged, `0.0` included. Reports
written before that rule left out some rounds where the metric found nothing, and
listed some rounds once per finding. For those reports a blank round cell can mean
`0`, and `metric_rounds` counts only the rounds that the report lists. A round listed
more than once becomes one cell: its values are added up and its notes are joined.
`metric_rounds` counts that round once. Evaluating the run again writes a report
under the current rule.

### Cells a spreadsheet would misread

This section covers CSV only. Parquet keeps every cell as written.

Control characters are stripped from text cells and newlines become spaces. Both
are legal in quoted CSV and both break line-oriented tools.

A cell beginning `=`, `+`, `@`, or a tab is prefixed with an apostrophe, which a
spreadsheet reads as "this is text" and does not display. Without it, a judge
note beginning `@ notation established ...` renders as `#NAME?` and is lost with
no indication. A cell beginning `-` gets the apostrophe too, unless the cell is a
number. So `-1.5` stays as it is, and a briefing that begins `--- NEW ROUND ---` is
prefixed.

### CSV or Parquet

In a CSV file every cell is text. In a Parquet file each column has a type.

The columns that the export defines itself have a declared type: counts are
integers, measures and costs are floats, flags are booleans, the run's `timestamp`
and `message_timestamp` are UTC timestamps, and ids, names and text are strings. A metric's score column is a float column, and its
round count column is an integer column. The values can still widen a declared
type: an integer column that holds a decimal value is written as a float column.

These columns are strings whatever values they hold: the per-agent model, provider
and role columns, each metric's note, summary and unit, and the briefing columns.

Every other column, such as a knob, label or lineage column, takes its type from its
values. A column is boolean, integer, float or timestamp when every filled cell
parses as that type, and a mix of integers and floats is a float column. The export
reads a cell as a number or a time only if the value, written out again, is the same
text. So a column that holds `007` or `1.50` is a string column. `nan` and `inf` are
floats. A time must end in `+00:00`, because a Parquet timestamp keeps the moment in
UTC and drops the offset it was written with. `lineage.forked_at` is a timestamp
column this way.

A blank cell is a null. The exception is `text` and `delivered_text`: every message
has both, so a blank cell there is an empty message and stays an empty string. A
column of the last kind with no filled cell is a string column. So the type of such a column can differ between two exports that select
different runs.

### `message_level.csv`

One row per channel message: the text, who sent it under which model, and the
numbers defined per message. The other tables aggregate this one, so having it
means reading a distribution rather than a mean, and a message next to its own
scores.

| Column | Holds |
|---|---|
| `round_number`, `channel_id`, `message_index_in_round` | where in the run it sits; the index restarts per round and channel |
| `is_primary_channel`, `team_id` | from the scenario's `get_primary_channels`; both empty when it could not be resolved |
| `message_id`, `message_timestamp` | from the message event |
| `copied_from_source` | `True` for a message that a derived run copied from its source run, logged before the run's own events start |
| `sender_agent_id`, `sender_display_name` | from the message event |
| `sender_role`, `sender_model`, `sender_provider` | resolved from the run's roster, which the message event does not carry; the model and provider are the ones that the sender played in the message's round |
| `text` | what the sender composed; for a canvas drawing, its size and every painted pixel written out, in both text columns |
| `delivered_text` | what the channel delivered, which differs under a transform like veyru's noise |
| `chars` | `len(text)`, the per-message value `mean_chars_per_message` averages; empty for a canvas drawing |
| `pixels` | the painted pixels of a canvas drawing; empty for a text message |
| `character_entropy_bits`, `gzip_compression_ratio` | recomputed here with the same helpers those metrics use; empty for a canvas drawing and for a message with no text |
| `repetition_factor` | joined by `message_id` from the `language_repetition` sidecar, empty when the metric never ran or did not score the message |

Every channel is exported, so filter on `is_primary_channel` rather than having
the export decide. To leave out the messages that derived runs copied, filter on
`copied_from_source`.

The table holds `message_sent` events only. In some scenarios the agents send
nothing through a channel and act through other tools, such as moves on a grid,
radio transmissions or files. For those runs the table has no rows and
`total_messages` is `0`. Their tool calls are in the agents' trajectories and in the
event log. Surprisal is not
recomputed here, because it needs the `metrics-ml` extra a browsing server does
not install. Its per-round means are on `round_level.csv`.

### `round_context.csv`

One row per run and round, with `injection.<agent_id>` holding the briefing that
agent got at the start of the round and `postmortem_injection.<agent_id>` the one
that opened its postmortem. This is the per-round prompt: read beside
`message_level.csv` it gives what an agent knew going in against what it then
said. The columns are the roster, so a sheet reads one agent's briefings down a
column instead of pivoting.

It stays separate from `round_level.csv` even though both are keyed on
`(run, round)`. These cells are the largest text in the export, so they stay out of the table
people join to and filter on. Join on `run_id` + `round_number`.

### How the event-log tables read

`message_level.csv` and `round_context.csv` read every selected run's event log,
which is why neither is in the default set. Runs are read one at a time, so
memory does not grow with the selection. Asking for both reads each log twice.

Only `message_sent`, `tool_result_received`, `injection_delivered` and
`channel_created` are parsed. The round number and the postmortem phase are
tracked from `round_advanced` and `postmortem_started`. A line that fails to
parse is skipped and counted in the log, so one damaged run costs its own rows
and not the export.

`is_primary_channel` and `team_id` come from rebuilding the scenario from the
run's recorded config. A config predating a newer required knob is backfilled
from the scenario's shipped presets, the run's own values always winning. When no
preset rebuilds, or the rebuilt scenario raises when asked for its primary
channels, both columns render empty and the log names the error.

## Selecting runs

Either specific runs or everything matching a filter, never a mix. In the UI that
is a radio button. Over the wire it is a tagged union, so there is no precedence
rule to get wrong. Checking rows in the runs list builds an explicit selection,
and "Select all loaded" covers the pages fetched so far. Filter mode resolves
server-side, where the whole set is known.

### Filtering by knob

`--knob` takes one condition written `<knob><operator><value>`, with the operator
one of `=` `!=` `>=` `<=` `>` `<`. Repeat it to require several, and every condition
must hold.

```bash
glossogen export --out ./out \
  --scenario veyru \
  --knob 'round_time_budget_seconds>=200' \
  --knob postmortem_enabled=true
```

**Quote any condition containing `>` or `<`.** Unquoted, the shell reads them as
redirection: `--knob round_time_budget_seconds>=200` writes a file named `=200`
and the flag never arrives.

The comparison is typed from the value the run recorded, not from the scenario's
knobs schema, so a run recorded before a knob changed type still answers.

| Recorded as | Compares |
|---|---|
| a number | numerically, under every operator |
| a boolean | under `=` and `!=`, against `true`/`false` (or `1`/`0`, `yes`/`no`, `on`/`off`) |
| a string | case-insensitively, under `=` and `!=` |

An ordering operator against a boolean or a string matches nothing. A value that
cannot be read as the recorded type is refused rather than matched against
nothing: `round_count>=lots` against a run recording a number, or
`postmortem_enabled=maybe` against one recording a boolean, is a 422 over REST and
a non-zero exit naming the knob, the operator and the value on the CLI.
A knob holding a list or a mapping is not filterable. A nested knob is addressed
with dots, the way the CSV names its column:
`--knob 'model_overrides.field_observer.model=gpt-5.4'`.

`null` names a recorded null, and is the only reserved value (`none` and `unset`
are ordinary strings). `swap_round=null` keeps the runs that never swapped,
`swap_round!=null` the ones that did. `swap_round!=16` includes a run that never
swapped, since not swapping at all is not swapping at round 16. The ordering
operators never match a null. `judge_model=` is not a null test, it asks for the
empty string.

A knob the run never recorded keeps nothing, even under `!=`: the run cannot
answer the question, which is not the same as answering it in the negative. That
separates "runs that never swapped" from "runs predating the knob".

A condition with no operator is refused rather than dropped, since dropping it
would export a wider set than was asked for. A condition naming a knob no
scenario in the selection declares is not an error and selects nothing.

The same conditions apply in the UI's filter bar and over REST, as the
selection's `knob` array.

## CLI

Reads the runs directory directly, so it needs no server and no database, and it
covers runs that were never evaluated and runs still in progress.

```bash
glossogen export --runs-dir ./runs --out ./export \
  --label baseline_oss --label budget=800 \
  --frames run_level,round_level \
  --raw
```

| Flag | Effect |
|---|---|
| `--out DIR` | where to write (required) |
| `--runs-dir DIR` | the runs directory to read; `./runs` by default |
| `--scenario NAME` | only these scenarios (repeatable) |
| `--label LABEL` | only runs carrying every one of these (repeatable) |
| `--run-id-contains SUB` | substring of `scenario/run_dir_name` |
| `--contains-agent-id ID` | only runs that registered this agent |
| `--knob COND` | only runs whose recorded config satisfies this condition (repeatable, AND-matched) |
| `--status STATE` | only runs in one state, e.g. `scenario_complete` to skip crashed runs |
| `--run-id ID` | exactly these runs (repeatable); cannot be combined with any filter flag |
| `--frames` | which tables, comma-separated; the default is the first three |
| `--file-format FORMAT` | `csv` (the default) or `parquet` |
| `--include-metric-summaries` | add each metric's unit and summary at run level, and its per-observation note on the round and agent tables |
| `--no-repeat-run-columns` | keep the round, agent and message tables narrow |
| `--raw` | also write `runs.zip` |
| `--include-logs` | keep debug and stdout logs in that zip |
| `--trajectories FORMAT` | with `--raw`, add the agents' [trajectories](atif-export.md) to that zip: `atif` or `inspect` |

Every column and metric available for the selection is included. The flags trim
tables, not columns. Use the REST endpoint to pick columns.

## REST

The preview and the two downloads are POSTs, because a selection can carry hundreds
of run ids and a column list a hundred keys. That is more than a query string
reliably holds.

| Endpoint | Returns |
|---|---|
| `POST /api/g/{slug}/runs/export/preview` | JSON: run count, scenarios, available columns and metrics with per-column coverage, row counts per metric |
| `POST /api/g/{slug}/runs/export/raw-size` | JSON: the on-disk size of the selected run folders with their logs and without them, before compression |
| `POST /api/g/{slug}/runs/export/tables` | 202 and a job that builds one CSV or Parquet file, or a zip of tables plus the legend |
| `POST /api/g/{slug}/runs/export/raw` | 202 and a job that builds a zip of the run folders |
| `GET /api/g/{slug}/runs/export/jobs/{job_id}` | the job's status: `queued`, `building`, `ready` or `failed`, with the progress while it builds, the error when it failed and the `download_path` when it is ready |
| `GET /api/export-files/{token}` | the finished file; this is the `download_path` of a ready job |
| `DELETE /api/g/{slug}/runs/export/jobs/{job_id}` | stops the build and deletes the file |

The preview and the downloads share one selection model, so the preview describes
exactly what the download produces.

The preview reads every selected run's evaluation report. The server keeps what
each report adds to the preview in memory until the report file changes, so a
repeat preview parses only the reports that changed. A restart empties that memory.

A download answers with a job instead of the file. A browser stops waiting for a
response after about five minutes, and an export of a few thousand runs can take
longer than that to build. The client polls the job every few seconds. When the job
is `ready`, its status carries a `download_path`, and the client downloads the file
from there. While the job is `building`, its status carries a `progress` once the
build starts reading runs: how many of the selected runs it has read, and for a
table export which table it is writing. The Export dialog shows it on the button.
The server cancels a build that nobody has polled
for 3 minutes. It deletes a finished file 30 minutes after the build ends. At most
2 builds run at once, and later jobs wait as `queued`. Jobs are held in the server
process, so a restart drops them, and polling a dropped job answers 404.

The download path needs no sign-in, so the Export dialog opens it as a plain link,
and the browser saves the file straight to disk. A random token in the path grants
that one file. The path answers 404 once the file is deleted.

```bash
job=$(curl -s -X POST "$API/api/g/local/runs/export/tables" -H 'content-type: application/json' -d '{
  "selection": {"kind":"filters","scenario":["veyru"],"labels":["baseline_oss"],
                "run_id_contains":null,"status":null,"contains_agent_id":null,
                "knob":["round_time_budget_seconds>=200"]},
  "frames": ["run_level"],
  "columns": ["status","knob.round_count","label.budget"],
  "metrics": ["round_success","mean_chars_per_round"],
  "repeat_run_columns": false,
  "include_metric_summaries": false,
  "file_format": "csv"
}' | jq -r .job_id)
until curl -s "$API/api/g/local/runs/export/jobs/$job" | jq -e '.state == "ready" or .state == "failed"'; do
  sleep 2
done
path=$(curl -s "$API/api/g/local/runs/export/jobs/$job" | jq -r .download_path)
curl -s "$API$path" -o run_level.csv
```

A download refuses a selection that matches no runs with a 422. A column or metric
name that the preview does not offer for the selection fails the job, with the
names in the job's error. An explicit id that no longer resolves shows up on the preview, and a
download refuses it with a 404. Refusing is the safer failure: a table with one row fewer
than asked for looks exactly like a correct one. The Export dialog drops such ids
from the request and reports how many, leaving the 404 for a run deleted between
preview and download.

## Limits

A Parquet table is typed from a scratch file of its rows, which the server writes to
its temporary directory before the Parquet file. One table's scratch file may hold at
most 4 GiB, counted as uncompressed JSON lines. A request past that fails before it
fills the disk, and the job's error says what to change. `glossogen export` writes no
scratch file, so this limit does not apply to it.

The finished file has no size limit. The job writes it as a temporary file under
`TMPDIR`; point that at a larger volume if the default is small.

## What the raw zip holds

Each run nests under `{scenario_name}/{run_dir_name}/`, so extracting at `runs/`
reproduces the layout. A `manifest.csv` at the root names what went in.

Logs (`*_debug.jsonl`, `*_stdout.log`, `*_start.log`, `eval_stdout.log`) are
left out by default, since a run's `_debug.jsonl` is routinely larger than the
event log. `--include-logs` or the Export dialog's checkbox puts them back.
`stream.json` and `eval_in_progress.json` are always left out: they describe work
in flight, so a re-imported run carrying them reads as still running.
`run_summary_cache.json` is always left out too, since it names no run and an
importing server would trust it for the wrong one.

The zip can also hold the agents' [trajectories](atif-export.md), generated from
each event log while the zip is written. The Export dialog's **Agent
trajectories** choice, the CLI's `--trajectories` flag and the REST body's
`trajectory_format` field set their format. The REST field is required:

| Choice | CLI | REST `trajectory_format` | What the zip holds |
| --- | --- | --- | --- |
| ATIF, the dialog's default | `--trajectories atif` | `"atif"` | an `atif/` folder in each run, with one ATIF file per agent |
| Inspect log for [Docent](docent.md) | `--trajectories inspect` | `"inspect"` | one [Inspect log](atif-export.md#the-inspect-format), `inspect_log.json`, at the zip root, with one sample per agent generation of every run |
| None | no flag | `null` | no trajectories |

A run whose event log does not parse is archived without trajectories, so it adds
no `atif/` folder and no samples. A single run's zip download includes the `atif/`
folder. A run's page also has an **Export Inspect log for Docent** button, which
downloads that run's Inspect log as one JSON file. For a run whose event log is
missing or does not parse, the button downloads nothing and shows an error.

A run still being written is safe to export. Members are streamed into the
archive rather than pre-declaring a size, so a JSONL that grows mid-read does not
corrupt its entry.

## Not covered here

The **ground-truth meaning** behind a round: what the scenario planted, what it
expected, which sub-stage a message belongs to. A hand-written exporter reads a
scenario's own case events to get there. Making that scenario-agnostic needs a
contract for declaring the meaning, so it is tracked separately.

**Pre-aggregated frames**, the per-cell `n` / mean / std a hand-written exporter
ships. That is one `groupby` in R or Pandas, and shipping it would bake in the
grouping keys.
