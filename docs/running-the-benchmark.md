# Running the benchmark

The public benchmark compares models on fixed settings of the `veyru` and `spot_the_intersection` scenarios. Publishing it takes four steps:

1. [Launch](#launching-the-runs) each model on each preset with `glossogen run`.
2. [Score](#scoring-the-runs) each finished run with `glossogen evaluate`.
3. [List](#writing-the-manifest) the runs in a manifest file.
4. [Publish](#publishing) them with `glossogen benchmark publish`.

The page lives at `/benchmark` on the frontend. Anyone can open the page, and the runs that it links to, without signing in.

## The presets

A preset is a file of knob values that a scenario ships. `glossogen run --config <preset>` starts a run with those values. You choose the models: the page shows whichever runs you publish.

| Scenario | Preset | What it sets |
|---|---|---|
| `veyru` | `knobs_benchmark_budget_150` | 15 rounds, `seed` 42, `round_time_budget_seconds` 150 |
| `veyru` | `knobs_benchmark_budget_300` | The same as `knobs_benchmark_budget_150`, with `round_time_budget_seconds` 300 |
| `spot_the_intersection` | `knobs_benchmark` | 15 rounds, `seed` 42, a Team A of four viewers against a simulated Team B, `round_time_budget_seconds` -1 |

In `round_time_budget_seconds`, each character that the agents send costs one second, so the knob caps the characters sent per round. The value -1 means no cap. [Scenarios](scenarios.md) explains the knob. The [spot_the_intersection README](../src/glossogen/scenarios/spot_the_intersection/README.md) explains the viewers and the simulated Team B.

## Launching the runs

Run each model three times on each preset, with `agent_model_settings.thinking=low`. One run is one command:

```bash
glossogen run veyru --model <model> --provider <provider> --runs-dir ./runs \
  --config knobs_benchmark_budget_150 agent_model_settings.thinking=low \
  > <log-file> 2>&1 &
```

The three runs of a model use the same seed, so they get the same rounds. They differ in what the agents write and, in `veyru`, in the judge model's verdicts.

**Launch every run from one commit, with no uncommitted changes.** Each run records the glossogen commit that it started from, and whether `src/` held uncommitted changes. An editable install of a git checkout records both, and so does `pip install git+<repository-url>@<commit>`. An install from a wheel records no commit. Publishing refuses runs that recorded different commits, runs that recorded no commit, and runs started with uncommitted changes under `src/`.

**Keep at most five runs live per provider.** Give each provider one launch queue that starts a run only while fewer than five of that provider's runs are live. [Running many simulations](running-simulations.md#running-many-simulations) has the `pgrep` pattern that counts live runs of one model. Change its scenario name to match.

## Scoring the runs

**Wait for `simulation_ended` before scoring a run.** A run writes its events to `<runs-dir>/<scenario>/<run_number>/<scenario>.jsonl`, its event log. A log without `simulation_ended` belongs to a run that is still going or that stopped early. Its last round may have no recorded result.

```bash
glossogen evaluate veyru --run-dir ./runs/veyru/<run_number> \
  --metrics round_success,mean_chars_per_message,mean_chars_per_round \
  --model claude-haiku-5-5 --provider anthropic
```

The command writes the run's report, `<scenario>_report.json`, beside the event log. These three metrics read the event log and send no request to the model that `--model` names. The command still requires `--model` and `--provider`. [Evaluation](evaluation.md) describes the metrics.

The scenario decides each round's result during the run, before any scoring. In `veyru`, the judge model that the preset names in `judge_model` decides it. This judge is separate from the `--model` of `glossogen evaluate`. In `spot_the_intersection`, the scenario checks the answers itself.

## Writing the manifest

The manifest is a text file with one run id per line. A run id is `<scenario>/<run_number>`, where `<run_number>` is the name of the run's folder. Blank lines are skipped, and so are lines that start with `#`.

```text
# veyru, budget 150
veyru/1797003498
veyru/1797003505
# spot_the_intersection
spot_the_intersection/1797010211
```

The manifest names runs and nothing else. Publishing reads each run's scenario, knob values, model and provider from the run's own event log.

## Publishing

```bash
glossogen benchmark publish --runs-dir ./runs --manifest benchmark_manifest.txt \
  --title "GlossoGen benchmark"
```

A setting is a group of runs from one scenario whose recorded knob values are all equal. The command reads each run that the manifest lists. It publishes nothing if the manifest has a malformed or repeated line, or if any run fails one of these checks:

| Check | What publishing reads |
|---|---|
| The run finished | The event log ends with `simulation_ended`, with the reason `scenario_complete` |
| All agents played one model | All `agent_registered` events name one model, provider and reasoning effort. The log has no `agent_swapped_mid_run` |
| The scenario judged one team | The log has at least one `round_result_recorded` event. All of them name one team, such as `team_a`, or all name no team, as in a single-team scenario like `veyru` |
| The run is scored | The report holds `round_success`, `mean_chars_per_message` and `mean_chars_per_round`. When the judged team has a name, the three metric names end with it, such as `round_success_team_a` |
| The runs share one commit | Each `simulation_started` event records the same commit, and no uncommitted changes under `src/` |

The command lists each failed check and exits with an error. When no check fails, the command uploads each run's event log, and then the snapshot. The snapshot is the file that holds the page's tables. The command then prints each setting with its models and run counts.

A run that differs from the others in any knob, `seed` included, forms its own setting. The page titles each setting with the knobs whose values differ between the scenario's settings, such as `round_time_budget_seconds = 150`.

The page orders the settings by their first run in the manifest. Within a setting, it orders the models by their first run in the manifest. The page then lists the models of the first setting, followed by any new models of the next setting, and so on. Every table uses that order.

Publishing again replaces the snapshot. The store is the folder or bucket that holds the snapshot and the event logs. Event logs from an earlier snapshot stay in the store, but the server serves a run only when the current snapshot lists it.

### Publishing locally

With no `BENCHMARK_BUCKET_*` variable set, the command writes to `<runs-dir>/_public_benchmark`. A server started on the same runs directory serves that folder:

```bash
glossogen serve --runs-dir ./runs --port 8000 --ui-port 3000
```

Then open `http://localhost:3000/benchmark`.

**Check the environment before publishing locally.** The command loads the nearest `.env` file at or above the working directory. A variable set in the shell overrides the file. If the shell or that file sets the bucket variables, the command publishes to the bucket.

### Publishing to a Railway bucket

The deployed server reads the benchmark from an S3-compatible bucket, such as a Railway storage bucket. Railway buckets are private. The server reads the bucket with the bucket's credentials, and the machine that publishes writes to it with the same credentials.

| Variable | Value |
|---|---|
| `BENCHMARK_BUCKET_NAME` | The bucket's name for the S3 API. Railway lists it as `BUCKET`. Railway's `RAILWAY_BUCKET_NAME` is a display name and does not work here |
| `BENCHMARK_BUCKET_ENDPOINT_URL` | The S3 endpoint, such as `https://t3.storageapi.dev` |
| `BENCHMARK_BUCKET_REGION` | The bucket's region. Railway lists `auto` |
| `BENCHMARK_BUCKET_ACCESS_KEY_ID` | The access key id |
| `BENCHMARK_BUCKET_SECRET_ACCESS_KEY` | The secret access key |
| `BENCHMARK_BUCKET_ADDRESSING_STYLE` | `virtual` puts the bucket name in the host, and `path` puts it in the URL path. Use the style that the bucket's Credentials tab on Railway lists |

1. Create a bucket in the Railway project. Its Credentials tab lists the values in the table.
2. Set the variables in the table on the backend service, and redeploy it. The server stops at startup when only some of them are set.
3. On the machine with the runs, set the same variables in the shell and run `glossogen benchmark publish`. The command prints `Published to bucket <name> at <endpoint>`.

The server reads the bucket on every request, so a new snapshot appears on the page without a redeploy.

## What the page shows

The page has one table per setting. Each table has one row per model, provider and reasoning effort. A model with no runs in a setting gets an empty row in that setting's table.

A solved round is a round that the scenario recorded as a success. In `spot_the_intersection`, a round is solved when each of Team A's viewers submits the right object. The simulated Team B uses fewer characters than Team A in every round, so Team B beats Team A in every round. The page still counts a round as solved when Team A found the right object.

| Column | How it is computed | What it leaves out |
|---|---|---|
| Round success | The share of judged rounds that the team solved in each run, averaged over the model's runs | How close an unsolved round came |
| Chars per message | Each run's `mean_chars_per_message`, averaged over the runs | What the messages said |
| Chars per round | Each run's `mean_chars_per_round`, averaged over the runs. A round with no message counts as 0 characters | Whether the team solved the round |
| Chars per solved round | The characters sent per round, over the solved rounds of all the model's runs pooled together. A run with more solved rounds adds more rounds to the mean | Unsolved rounds. The cell is empty when the model solved no round |
| Runs | Each run, with the rounds that it solved out of the rounds judged | |

The page reads two routes, and neither needs a credential:

| Route | Returns |
|---|---|
| `GET /api/public/benchmark` | The snapshot, or 404 before anything is published |
| `GET /api/public/benchmark/runs/{scenario}/{run_number}` | One run, read from its stored event log. 404 for a run that the snapshot does not list |

A run page shows what the event log holds: the messages, the agents and the round results. It has no evaluation panel and shows no cost.

## Next

- [Running simulations](running-simulations.md) for providers, presets and overrides
- [Evaluation](evaluation.md) for the metrics and the report
- [Deployment](deployment.md) for the backend's other variables
