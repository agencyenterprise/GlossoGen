# What a run holds and how to read it

## The run directory

A local run lives in `<runs dir>/<scenario>/<run id>/`. The files that an analysis reads:

| File | Holds |
|---|---|
| `<scenario>.jsonl` | the event log, one JSON event per line |
| `labels.json` | the run's labels, a JSON list |
| `<scenario>_report.json` | the evaluation report, once `glossogen evaluate` has run |
| `fork_manifest.json`, `replace_manifest.json`, `cross_run_replace_manifest.json` | the source of a derived run: a fork or an agent replacement |
| `history_transfer_manifest.json` | the source run of a run whose agents started with another run's history |

## The events

| Event | What to read from it |
|---|---|
| `simulation_started` | `scenario_config` (every knob value), `glossogen_build` (version and commit), `scenario_description` |
| `agent_registered` | each agent's `model`, `provider`, `system_prompt` and tools. A resumed or derived run logs it again |
| `injection_delivered` | the briefing that an agent got at the start of a round or a discussion phase |
| `message_sent` | a channel message, as the channel delivered it |
| `tool_call_invoked` | an agent's tool call: `agent_id`, `tool_name` and its `arguments`, such as a move or a message's text. Its `call_id` matches the `tool_result_received` of the same agent that answers it. Two agents can log the same `call_id` |
| `tool_result_received` | what an agent received from a tool call |
| `llm_response_received` | an agent's reasoning (`thinking`), text, tool calls and token `usage` |
| `round_result_recorded` | whether the round succeeded, and why |
| `round_ended` | what ended the round (`trigger`) |
| `simulation_ended` | why the run ended (`reason`: `scenario_complete`, `error` or `killed`), and the run's `total_messages` and `total_cost_usd`. A resumed run logs one per process, and the last one holds the total. A run without it has not finished. The `total_messages` in it is the count that the last process to end recorded. That count can be lower than the number of `message_sent` events in the log. The runs list and the exports count the events |
| events named after the scenario | the scenario's own records, often including each round's ground truth |

A model's reasoning is in the log only when its provider returned it. An empty `thinking` does not show that the model did not reason.

Under channel noise, `message_sent` holds the text that the channel delivered, which is also the `delivered_text` column of `message_level.csv`. What the sender wrote is the `text` argument of its `send_message` call, and the `text` column of `message_level.csv`.

A derived run's log starts with the rounds that it copied from its source. Its `glossogen_build` is the build that derived it. A history-transfer run's log does not hold the transferred history. That history is in the source run's log, which the manifest names.

## Commands

| Command | Gives |
|---|---|
| `glossogen transcript <scenario> --run-dir <run>` | the log as plain text by round; `--out-dir` writes one file per round |
| `glossogen export --runs-dir <dir> --out <dir> --frames run_level,round_level,agent_level` | one row per run, per round and per agent, with knobs, models and metric values |
| `glossogen export ... --frames message_level,round_context` | one row per message, and each agent's briefing per round |
| `glossogen analyze --runs-dir <dir> ...` | metrics grouped by knob, label or model; `--list-fields` lists what a selection can be grouped by |
| `glossogen evaluate <scenario> --run-dir <run> --metrics <names> --model <judge> --provider <provider>` | runs metrics on a run and writes its report |
| `glossogen export-thread`, `glossogen export-atif --format atif` | one agent's history as a provider request body, or as ATIF trajectories |
| `glossogen export-atif --format inspect` | the run's agents as one Inspect-format log, which Docent's web UI imports |

`export` and `analyze` select runs with `--scenario`, `--label`, `--knob '<knob><op><value>'` and `--run-id`. See the glossogen docs on exporting runs and on analysis for every flag.

A report's metric with no measurement is missing, not zero. The CSV export writes it as an empty cell.

## Runs on a remote server

The glossogen MCP server lists runs (`list_runs`), describes one with its lineage (`get_run_metadata`), returns its messages (`get_run`), and gives a download link for its directory (`export_run_artifacts`). Extract the download into a local runs directory, `<runs dir>/<scenario>/<run id>/`, to use the commands above.
