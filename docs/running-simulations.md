# Running simulations

A run is one simulation of one scenario. Each agent's tools run inside the run
process, the scenario briefs each agent as a round opens, and every event lands in
a JSONL log that later commands read back. A round runs until the scenario
declares it settled, all agents finish, the time limit passes, or the team
stays stuck after [deadlock recovery](#deadlock-recovery).

Between rounds, most scenarios hold a **postmortem**: a debrief phase where the
agents see the round's outcome and talk freely about what worked, on a channel
whose messages cost no budget. It is where teams refine their conventions
between attempts. The `postmortem_enabled` knob turns the phase on or off per
run. The postmortem ends when the agents go idle or its own time limit passes,
and the clock opens the next round.

```bash
mkdir -p runs
glossogen run veyru \
  --model claude-sonnet-4-6 --provider anthropic --runs-dir ./runs \
  --config knobs_default \
  > ./runs/veyru_stdout.log 2>&1 &
```

From a checkout, spell each command
`VIRTUAL_ENV= uv run --no-sync python -m glossogen ...`.

| Flag | Does |
|---|---|
| `--model` | Model identifier, required. The default for every agent, see [per-agent models](#per-agent-models) |
| `--provider` | One of the [providers](#providers); required. Also the default for every agent. The `model_overrides` and `scheduled_events` knobs take the same values. The `judge_provider` knob and `glossogen evaluate --provider` take a judge provider: `anthropic`, `huggingface`, `openai` or `self-hosted` |
| `--runs-dir` | Root directory for run output. Required unless `--resume` is given, which names the directory itself |
| `--config` | A preset the scenario ships (`knobs_default`), or a path to a JSON file of your own; required |
| `--max-agent-turns` | Ceiling on agentic turns per agent (default 200) |
| `--resume` | Path to an existing run directory to continue |
| `--group-slug` | Tenant group that owns the run (default `local`) |

`glossogen run` takes any scenario this process loaded: the built-ins, plus the
scenario sources `--scenarios <source>` (given before the subcommand),
`GLOSSOGEN_SCENARIOS`, or `[tool.glossogen] scenarios` in the project's
`pyproject.toml` name, or else whatever a scan of the project directory finds.
[In this repo, or in your own package](creating-a-scenario.md#in-this-repo-or-in-your-own-package)
covers them. A run the server or a fork launches loads the same sources as the
process that launched it.

Output goes to a timestamped directory the CLI creates:
`<runs-dir>/<scenario>/<unix_timestamp>/`. Its layout is described under
[Run Storage](../Architecture.md#run-storage). Run simulations in the background
and pipe output to a log. The [web UI](web-ui.md) is the comfortable way to watch
one: the run list shows its status and the round it reached, and the run page
streams messages live until it completes.

## Configuration

The `run` subcommand takes a base config and trailing `key=value` overrides,
Hydra-style. Values parse as JSON, so `round_count=20` is an int, `enabled=true` a
bool, and `name=alice` stays a string.

```bash
glossogen run veyru \
  --model claude-sonnet-4-6 --provider anthropic --runs-dir ./runs \
  --config knobs_intern \
  max_round_duration_seconds=120 round_count=20
```

Each scenario ships one or more presets next to its code (`knobs_default.json` and
friends) and publishes a JSON Schema for its knobs. The [web UI](web-ui.md) and the
[MCP tools](mcp-integration.md) read both, so a preset is discoverable without
reading the source.

`--config` takes a preset name without the `.json`, which is what makes one command
work from a checkout and from an installed package alike. A path wins when the
argument is one, so an experiment can keep its knobs JSON outside any package. The
flag is required, so every run is launched under a configuration someone chose.
Each launch logs what it resolved to.

```
Scenario knobs from preset 'knobs_default'
```

**Knobs can depend on each other.** A scenario's knobs model may carry cross-field
validators that reject an override which looks fine on its own, so when overriding
one knob, override every knob the scenario validates against it. Validation happens
before the run claims a directory: a rejected config leaves no run behind, and the
error lands in that launch's stdout log.

### Per-agent models

`--model` and `--provider` set the default every agent runs under.
`model_overrides` in the config replaces the pair for the agents it names, keyed
by `agent_id`.

```json
{
  "round_count": 12,
  "model_overrides": {
    "stabilization_engineer": {"model": "gpt-5.4", "provider": "openai"},
    "field_observer": {"model": "claude-opus-4-6", "provider": "anthropic"}
  }
}
```

The CLI also accepts them as dot-notation overrides, normalized into the same
field, which is how a sweep varies one seat without writing a config per cell:

```bash
glossogen run veyru \
  --model claude-sonnet-4-6 --provider anthropic --runs-dir ./runs \
  --config knobs_default \
  agents.field_observer.model=claude-opus-4-7 \
  agents.stabilization_engineer.model=gpt-5.4 \
  agents.stabilization_engineer.provider=openai
```

| Rule | Detail |
|---|---|
| An override must name a `model` | `provider` is optional and falls back to `--provider`, so `field_observer` above stays on Anthropic. Moving an agent to another provider takes both lines |
| The flags stay required even when every agent is overridden | No agent runs under them, but `--provider` is still the fallback for an override that names only a model, so set both to real values rather than placeholders |
| The launch check reads the resolved pairs | A run whose every agent is on `openai` needs no credential for the `--provider` on the command line. It needs a key for every provider some agent resolved to, plus the scenario's judge, which is its own knob (`judge_provider`) and must name a judge provider |
| An override can name its own `model_settings` | That agent sends them instead of the run's `agent_model_settings`. They replace it whole. If the entry omits `max_tokens`, the provider or its adapter chooses the limit. A setting one provider accepts another can refuse, such as `thinking` on a self-hosted model, so a team on several providers can give each agent the settings its provider takes. On the command line, name the model too: `agents.field_observer.model=claude-opus-4-7 agents.field_observer.model_settings.thinking=high`. In a config file, put a `model_settings` object in the entry |
| A fork keeps an agent's own settings | It finds them in the recorded or merged `model_overrides` entry. A replaced agent sends the `model_settings` the `--knobs` entry for its seat names, else the run's `agent_model_settings`; the source's settings for that seat stay behind, since they were for the model it replaces. That entry names the same `model` and `provider` as the command's `--model` and `--provider`, or the fork is refused |
| `--knobs` replaces the source's `model_overrides` whole | Like every other knob, a `model_overrides` in `--knobs` replaces the recorded map rather than merging into it. The seats it leaves out keep their source model and provider, read from their registrations, but send the run's `agent_model_settings`, so list every seat whose own settings the fork should keep |
| A command-line entry replaces the preset's whole | `agents.<id>.model=...` on top of a preset entry for that agent drops the preset's `provider` and `model_settings`, so name them again on the command line |

### Providers

An agent can run under any of these. Each reads the variables in the third
column, from the environment or the nearest `.env` at or above the directory the
command runs in, and the launch check refuses a run that uses a provider whose
variables are unset. Hosted providers are priced from the `genai-prices` catalog,
each agent cycle at the rates in effect when it ended; a model the catalog does
not list runs, but is not costed.

| `--provider` | Reaches | Variables | Weights |
|---|---|---|---|
| `anthropic` | Claude | `ANTHROPIC_API_KEY` | closed |
| `openai` | GPT | `OPENAI_API_KEY` | closed |
| `google-gla` | Gemini | `GOOGLE_API_KEY` or `GEMINI_API_KEY` | closed |
| `xai` | Grok | `XAI_API_KEY` | closed |
| `groq` | open-weight models on Groq (Llama, Qwen, gpt-oss) | `GROQ_API_KEY` | open |
| `mistral` | Mistral | `MISTRAL_API_KEY` | not classified |
| `deepseek` | DeepSeek | `DEEPSEEK_API_KEY` | open |
| `openrouter` | models from many vendors, named `vendor/model` | `OPENROUTER_API_KEY` | not classified |
| `ollama` | a local Ollama server | `OLLAMA_BASE_URL` | open |
| `self-hosted` | any OpenAI-compatible endpoint, see below | `SELF_HOSTED_BASE_URLS`, `SELF_HOSTED_API_KEY` | open |

The weights column feeds the export's `model_class`. A provider serving both
open- and closed-weight models is not classified, so a run with an agent under it
gets an empty `model_class` cell rather than a guess.

A scenario's judge and the judge `glossogen evaluate --provider` selects run only
under `anthropic`, `huggingface`, `openai` or `self-hosted`. The launch check refuses a run whose
`judge_provider` names any other provider.

**A model you trained yourself.** Serve it behind an OpenAI-compatible endpoint
(vLLM, SGLang, TGI, LM Studio) and run it as `self-hosted`, below. A fine-tune
hosted by a provider above runs under that provider with the fine-tune's model
name (`--provider openai --model ft:gpt-4.1-mini:...`). An `openai` agent's
requests ask for a detailed reasoning summary only when pydantic-ai marks its
model as a reasoning model; a fine-tune is looked up by its base model, the second field of its `ft:`
name. The summary decides whether reasoning text comes back. How hard the model
reasons is its own default unless the run sets
[`thinking`](#agent-model-settings).

The `Provider` enum, `PROVIDER_SPECS`, `JUDGE_PROVIDERS` and the hosted models
the UI's pickers offer all live in
[provider_catalog.py](../src/glossogen/model_catalog/provider_catalog.py). `SIMULATION_PROVIDERS` is
derived from `PROVIDER_SPECS`, and every provider field and `--provider` flag is
checked against these. Adding a provider that pydantic-ai and `genai-prices`
already support takes a value in the enum and a row in `PROVIDER_SPECS`, plus
the pydantic-ai extra for its SDK in `pyproject.toml` when it needs one. The row
holds its variables, its pydantic-ai prefix, whether it is billed, and its
weights.

### Self-hosted and local models

`--provider self-hosted` points pydantic-ai at any OpenAI-compatible
chat-completions endpoint. `SELF_HOSTED_BASE_URLS` is a JSON map from model name to
`/v1` URL, so several self-hosted models coexist. `SELF_HOSTED_API_KEY` is the
bearer token shared across them. In the `.env`:

```bash
SELF_HOSTED_BASE_URLS='{"meta-llama/Llama-3.3-70B-Instruct": "https://my-llama.example.com/v1", "Qwen/Qwen3-32B": "https://my-qwen.example.com/v1"}'
SELF_HOSTED_API_KEY=<the token your servers were started with>
```

`--model` names a key of that map:

```bash
glossogen run veyru \
  --model meta-llama/Llama-3.3-70B-Instruct --provider self-hosted \
  --runs-dir ./runs \
  --config knobs_default
```

Deploying on Modal, and running locally with Ollama or MLX, are covered in
[Self-hosted models](local-inference-vllm-mlx.md). Tokens under `self-hosted`
and `ollama` are priced at zero, since their GPU time is billed elsewhere.

Under `--provider self-hosted`, each request for an agent carries two headers.
`X-GlossoGen-Run-Id` holds the run id, which has the form
`<scenario>/<run directory name>`, for example `signal_game/1795184024`.
`X-GlossoGen-Agent-Id` holds the agent id, for example `player_a`. The agent's
own requests and the requests of the protocol probe metrics carry both headers.
A value with characters outside ASCII is sent percent-encoded. Requests under
`--provider ollama` carry neither header.

A proxy can sit between GlossoGen and the server. To use one, set the model's
entry in `SELF_HOSTED_BASE_URLS` to the proxy's URL, and have the proxy pass
each request on to the server. The proxy can store each request under its run
and agent. For example, a proxy in front of vLLM can add `return_token_ids` to a
request, and vLLM then returns the token ids of the prompt and of the answer.

With `record_token_ids=true`, GlossoGen writes the token ids of each prompt and
answer, and the logprob of each answer token, into the run's event log. No proxy
is needed. The server has to return both, as vLLM does. If it returns no token
ids, the events hold none of these fields.
[Training a model with RL](rl-training.md#token-ids-in-the-event-log) lists the
fields that the knob adds.

The knob `self_hosted_strict_tools` is on by default. With it on, a self-hosted
agent's requests mark a tool `strict` when pydantic-ai finds the tool's schema
strict-compatible, and vLLM then forces the tool's calls to match the schema
with a grammar. With `self_hosted_strict_tools=false`, the requests send the
same tool schemas without the `strict` key, and vLLM applies no grammar.

**Watch the context budget.** Self-hosted models are served at a small fixed
context, and input plus any requested output cap must fit or the server
rejects the call and the run stalls. The output cap is
`agent_model_settings.max_tokens` (unset by default). A scenario's round judge has
its own, `judge_model_settings.max_tokens`, which never touches an agent. For swap
and resume runs, where a reconstructed history keeps growing, set
`"agent_model_settings": {"max_tokens": 2048}` in the config.

## Agent model settings

`agent_model_settings` is what every agent in a run sends with each request, unless
its [`model_overrides` entry](#per-agent-models) names its own `model_settings`. It
is one of the knobs every scenario shares. Its settings are a subset of
pydantic-ai's `ModelSettings`, under the same names and types, so pydantic-ai's
documentation says what each one does and which providers honour it.

Every setting is unset by default. GlossoGen omits unset fields from the
request settings and the log. A scenario's own choices live in its presets, so a setting the run
names wins over them like any other knob. A provider that refuses a value fails
the call, and the run carries on with the error in its log.

```bash
glossogen run veyru \
  --model gpt-5.4 --provider openai --runs-dir ./runs \
  --config knobs_default \
  agent_model_settings.thinking=medium agent_model_settings.max_tokens=8192
```

`max_tokens` limits one response, including reasoning tokens. If you leave it
unset, Pydantic AI omits the limit for OpenAI and supplies a model-specific
limit for Anthropic. To reproduce the previous default, pass
`agent_model_settings.max_tokens=16384`. The benchmark presets set this limit
explicitly for Veyru (`knobs_benchmark_budget_150` and `knobs_benchmark_budget_300`),
Spot the Intersection and Signal Game (both `knobs_benchmark`).

In a config file it is one object: `"agent_model_settings": {"thinking": "medium"}`.
A fork's `--knobs` replaces the source's object whole rather than merging into it,
so name every setting the fork should keep. That includes the ones a scenario's
presets set: signal_game's `parallel_tool_calls: false` is lost from a fork whose
`--knobs` names `agent_model_settings` without it.

`thinking` takes pydantic-ai's `ThinkingLevel`: `minimal`, `low`, `medium`,
`high`, `xhigh` or `max`, or `true` (on, at the provider's default) and `false` (off).
pydantic-ai turns the level into each provider's own parameter: OpenAI's
`reasoning.effort`, and on Anthropic adaptive thinking with an `effort`, or a
token budget on models without adaptive thinking.

A level a provider never offers
becomes the nearest one it has, and `false` to a model that cannot stop thinking,
such as `claude-opus-5-5`, becomes the least thinking it accepts: adaptive thinking
at `low` effort. A level the provider offers for some models only is sent as is:
OpenAI's gpt-5.4 models refuse `minimal`, and every call of such a run fails.

pydantic-ai decides per model whether to send the setting at all, from the
model's profile. A model it does not mark as able to think gets nothing, whatever
the value: `gpt-4.1`, and the open-weight models served self-hosted or through
Ollama, even those that reason on their own. A run is refused before it starts
when any of its agents would drop the value it names, since its log would record a
setting the agents never ran with.

`glossogen export` and the analysis charts read the run's recorded config, so they
can group runs by `knob.agent_model_settings.thinking`. Every agent's registration
in the event log also records the settings it was sent. A run whose `model_overrides` entries name their own
`model_settings` records those under `knob.model_overrides.<agent_id>.model_settings.*`; the
`agent_model_settings` column holds only the run's. A config written before the object existed
spells the cap `agent_max_tokens`; it is still read, as `max_tokens`. A run logged
before then recorded only its agents' cap, so its thinking level reads as unset.

### The round judge's settings

A scenario that judges its own rounds with an LLM (veyru, orbital_anomaly and
the others with `judge_model` / `judge_provider` knobs) takes a third knob beside
them, `judge_model_settings`. It has the same fields as `agent_model_settings`
and applies only to the judge. Its output cap is also unset by default.
A scenario preset can supply its own judge settings.

```bash
glossogen run veyru ... judge_model_settings.thinking=low
```

The installed `anthropic` SDK sends API version `2026-10-21`. Under it, Haiku
4.5 and Sonnet 4.6 refuse `temperature`, `top_p` and `top_k` with a 400 that
names the field, so leave them out of an Anthropic judge's settings, and out of
an Anthropic agent's.

The judge runs through pydantic-ai like the agents, so its calls appear in the
run's Langfuse session and its spend is in the run's `total_cost_usd`. The judge
`glossogen evaluate` uses is configured on that command instead, with
`--judge-settings` (see [Evaluation](evaluation.md)).

### Deadlock recovery

New runs use `wait_protocol=event`. Call `read_notifications()` alone. It
returns a queued event immediately or parks until something arrives. There is
no wall-clock polling timer. Move a Box and Textcraft offer a positive
`timeout_s` in simulated seconds when their virtual clock is enabled.

Call `finish_round()` alone when done for now. A permitted incoming message
wakes the recipient to respond while the task is open. A submitted answer
remains locked. The next briefing takes priority over old notices. Unread
message alerts survive a phase change while their channels remain readable.
World updates from earlier rounds identify their original round.

The clock checks scenario outcomes first. A model or tool still working, a
pending world event or an active virtual timer keeps the phase open unless
a safety limit fires. When all participants have finished, the phase ends
with `all_agents_finished`. If somebody still needs an event and no one can
produce it, the clock identifies a stall immediately.

By default `deadlock_recovery=true` sends the following notice to eligible
waiting agents on each of the first two stalls in a task round.

> No new events. You may continue acting or finish this round.

A third stall ends the round with `all_agents_waiting`. The limit is shared
across agents and resets at the start of each round. Discussions receive no
notices. The scored benchmark presets set `deadlock_recovery=false`
because the timing of a notice can still reveal information outside the measured channel.
A genuine stall then ends the round on the first check.

A third consecutive standalone `read_channel` returning the same channel data
waits for an event and returns the notification. Other actions keep their
usual semantics. The independent phase deadline still applies.

**Comparing runs.** Pre-change recordings use `wait_protocol=legacy` on
reconstruction and resume. This retains their `wait_for`, wall timers and
two-attempt recovery policy. Compare scores with the same wait protocol
and intervention policy. Keep previous results separate.

Each `deadlock_recovery` event records the round, attempt number and agent IDs.
Count distinct rounds with this event to measure rounds that needed help.
The `round_ended_waiting` metric counts rounds that ended stalled.
Join recovery events by round with `round_ended` to see how each ended and with
`round_result_recorded` to find successful outcomes after a wake. An attempt
alone does not imply that the team made progress.

### Reasoning on waits

`wait_reasoning=true` makes both wait tools take a required
`reasoning`: one sentence on why it is waiting this way, which no other agent
sees. A scenario's own action tools may take a sentence of their own (signal_game's
`move_reasoning`), but the waits between actions are the platform's tool, so this
knob works in every scenario. A model's thinking often comes back redacted, so the
sentence is the only record of why it waited where it did, and for how long.

```bash
glossogen run signal_game ... wait_reasoning=true
```

The sentence is logged with the call's other arguments and on its
`wait_registered` event. A call without one is refused and does not park the
agent, as a call with any other invalid argument is. Off, the default, the tool's
schema and description are what they were before the knob existed, so runs with
it off stay comparable with older runs. Asking for a sentence can itself change
when a model waits, so compare against runs that do the same with it off.

## Continuing a run

`glossogen run --resume <run-dir>` continues an interrupted run inside that same
directory: no new run directory is created, and new events append to the run's
existing JSONL. Channel messages and scenario state are rebuilt from the log, and
each agent gets its history back. Pass the original `--config`. Resume restores
the recorded `wait_protocol`, `deadlock_recovery` and `wait_reasoning` over the
preset and rejects conflicting command-line overrides. Other knobs are not
checked against the log. Changing them midway mixes configurations in one run.

```bash
glossogen run <scenario> \
  --model <model> --provider <provider> \
  --resume ./runs/<scenario>/<timestamp> \
  --config <config> \
  > ./runs/<scenario>/<timestamp>/resume_stdout.log 2>&1 &
```

The clock reopens the last round the log recorded, the one that never finished,
and runs to the config's `round_count`.

This is for a run that stopped before it was done, whether it crashed, was
killed, or lost its machine. For a run that *finished*, resuming in place would
replay its final round, which already has a verdict. Use
[`fork-at-round`](agent-swaps.md#fork-at-a-round-no-replacement) instead: it
keeps rounds 1..N complete, plays round N+1 onward in a fresh run directory,
leaves the original untouched, and can run further than the source did. To fork
a finished run with a different agent in one seat, see
[Agent swaps and forks](agent-swaps.md).

## Running many simulations

A sweep launches runs from a queue and keeps a fixed number live per model.
Give each provider its own queue: providers rate-limit independently, and a
single queue mixing models stalls every slot of one provider while the spec at
its head waits for a slot on the other.

Save this as `sweep.sh` in your project, the directory holding `runs/`:

```bash
#!/bin/bash
# One queue per model, run in parallel. Each spec is "<source> <knobs>".
LOG=sweep.log
CAP=6

declare -a GPT_SPECS=("<source_a> <knobs.json>" "<source_b> <knobs.json>")
declare -a SONNET_SPECS=("<source_c> <knobs.json>" "<source_d> <knobs.json>")

count_running_for_model() {
  pgrep -f "/(glossogen|[Pp]ython[0-9.]* -m glossogen) run veyru --model $1" 2>/dev/null | wc -l | tr -d ' '
}

launch_one() {
  local model=$1 provider=$2 source=$3 knobs=$4
  echo "$(date) [$model] launching source=$source knobs=$knobs" >> "$LOG"
  glossogen replace-agent veyru \
    --source-run-dir "runs/veyru/$source" \
    --after-round 14 --rounds-after 11 \
    --replaced-agent-id field_observer \
    --model "$model" --provider "$provider" \
    --runs-dir runs --knobs "$knobs" >> "$LOG" 2>&1
}

process_queue() {
  local model=$1 provider=$2; shift 2
  for spec in "$@"; do
    read -r source knobs <<< "$spec"
    while [ "$(count_running_for_model "$model")" -ge "$CAP" ]; do sleep 30; done
    launch_one "$model" "$provider" "$source" "$knobs"
  done
  echo "$(date) [$model] queue complete" >> "$LOG"
}

process_queue gpt-5.4 openai "${GPT_SPECS[@]}" &
process_queue claude-sonnet-4-6 anthropic "${SONNET_SPECS[@]}" &
wait
```

Start it detached, from the environment where `glossogen` is on your `PATH`, so
it outlives your terminal. Then watch the log and count the live simulations:

```bash
nohup bash sweep.sh > sweep.stdout 2>&1 &
tail -20 sweep.log
pgrep -f "/(glossogen|[Pp]ython[0-9.]* -m glossogen) run veyru" | wc -l
```

Each `replace-agent`, `cross-run-replace-agent` and `fork-at-round` call prepares
its run directory, spawns the simulation detached, prints `new_run_id=` and
returns. The simulation writes its own `<scenario>_stdout.log` in the new
directory. A fresh `glossogen run` does not detach, so a queue of them launches
each with `&`.

**Anchor the `pgrep` pattern on a path.** A simulation shows in the process
list in one of two forms. A fork's, or one started with `python -m glossogen`,
is `<interpreter> -m glossogen run ...`, where the interpreter is a full path
ending in `python`, `python3.14`, or `Python` on Homebrew's macOS build. One
started as `glossogen run ...` is `<interpreter> .../bin/glossogen run ...`. The
pattern `/(glossogen|[Pp]ython[0-9.]* -m glossogen) run` matches both by the `/`
before them. It does not match a `uv run python -m glossogen ...` wrapper, whose
`python` follows a space, so a run started through `uv run` is counted once. It
does not match the counting shell either, whose command line holds the pattern
itself rather than text it matches. A looser pattern such as `glossogen run veyru`
matches both of those. Keep the count in a function rather than inlined into a
wrapping command, so no other command line quotes the pattern.

**Override a knob together with the knobs its validators check against it.** A
config that fails validation exits before claiming a run directory, so a
launcher that polls for new directories loses the spec without an error. The
reason is in that launch's own output, not in the launcher's log. In veyru,
`postmortem_after_swap=true` requires `postmortem_enabled=true`, and the default
preset sets the former, so a sweep with `postmortem_enabled=false` also passes
`postmortem_after_swap=false`. When unsure, launch one spec in the foreground
before queueing the sweep.

**Recompute the queue after a launcher dies.** Simulations already launched keep
running, but nothing launches the rest. Subtract the specs that already have a
run directory from the plan and start the launcher on what remains.

## Understanding cost

A run spends real money against **your own** provider keys. An agent takes many
turns per round, and every turn is an API call carrying the whole conversation so
far, so cost grows faster than the round count alone suggests.

The knobs that drive spend, roughly in order of impact:

| Knob | Effect |
|---|---|
| `round_count` | Rounds per run, the main multiplier |
| Model choice | The largest single factor. Opus-tier rates are 25× `gpt-5.4-nano`'s on input tokens and 20× on output, and some open-weight models the pickers offer cost less still per output token |
| `max_round_duration_seconds` | Ceiling on how long agents keep talking before a round is cut off |
| `agent_model_settings` | Per-response output cap and thinking level; see [Agent model settings](#agent-model-settings) |
| Number of agents | Each one is an independent conversation |
| `--probe-replicas` | Evaluation only: multiplies probe calls per agent per question |

What a run itself spent is on its last event: `simulation_ended` carries
`total_cost_usd`, its agents' spend plus its round judge's, priced from the
[genai-prices](https://github.com/pydantic/genai-prices) catalog by the token
pricing in `model_catalog/`. Each agent cycle is priced
at the rates in effect when it ended, and the judge's calls at the rates in effect
when the run ended. A model that catalog does not know is not costed. The web UI
reads it, and so does `grep`:

```bash
grep '"simulation_ended"' ./runs/<scenario>/<timestamp>/<scenario>.jsonl
```

The total covers every process that wrote the log. A `--resume` starts from the
spend the log already records: the last `simulation_ended`, plus the token usage
logged after it. A process killed before it logged an end leaves only that usage
behind, so its round judge's calls and its unfinished agent cycles are not
counted. A fork counts only its own spend, not the source's it was cloned from.

The runs list and the run page show no cost when a run's spend is not known. The
spend is not known in two cases. In the first, at least one of the run's agent
responses was billed to a self-hosted model or to a model that the catalog does
not know. A self-hosted model's GPU time is billed outside the platform. In the
second, the run's responses logged no token usage and the run recorded no positive
total. A finished run of the first kind still has a `total_cost_usd` in its
`simulation_ended`. That number counts only the responses that had a price.

The `evaluation_cost` block in the evaluation report is a different number: what the
judge and probe calls of `glossogen evaluate` spent. A run scored with deterministic
metrics only has `evaluation_cost.estimated_cost_usd` of `0.0` however much the
simulation cost.

Nothing in the platform caps spend. Billing alerts and per-key limits with your
provider are the only ceiling that holds.

## Next

- [Evaluation](evaluation.md) — scoring a finished run
- [Agent swaps and forks](agent-swaps.md) — forking a run at a chosen round boundary
- [Scenarios](scenarios.md) — what ships in the box
- [Creating a scenario](creating-a-scenario.md) — writing your own
