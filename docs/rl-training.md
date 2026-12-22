# Training a model with RL

These steps train Qwen3.8-27B by reinforcement learning (RL) on signal_game, with the code in
[modal/grpo/](../modal/grpo/README.md). In signal_game, two players each have their own grid of
squares, and each square holds an item, such as `blue star`. Each player starts a round on a square
of its own grid and moves to another. The two places in a game are its seats, player_a and
player_b. A ten-step run took 3.6 to 4.4 hours on Modal, and testing
it took 1 to 1.5 hours more.

The results here used the legacy wait protocol. New games with
`signal_game_shapes.json` and `signal_game_shapes_glm.json` use event-driven
`read_notifications()` and `finish_round()`. Compare adapters trained and
evaluated under the same protocol. To reproduce the earlier wait behavior,
set `"wait_protocol": "legacy"` in the game config for both training and evaluation.

The same loop can train a larger model, such as GLM-5.3-Flash, on a Spindle server, as
[Training on a Spindle server](#training-on-a-spindle-server) describes.

| Step | Command | Time in our runs |
| --- | --- | --- |
| [1. Deploy the app](#1-deploy-the-app) | `modal deploy` | under a minute |
| [2. Create the run](#2-create-the-run) | `grpo_loop.py init` | about a minute |
| [3. Train for ten steps](#3-train-for-ten-steps) | `grpo_loop.py train` | 3.6 to 4.4 hours |
| [4. Test the adapters](#4-test-the-adapters) | `grpo_loop.py eval`, twice | 29 to 50 minutes each |
| [5. Check whether the run learned](#5-check-whether-the-run-learned) | none | |
| [6. Stop the app](#6-stop-the-app) | `modal app stop` | |

## What you need

| Need | How |
| --- | --- |
| The modal CLI | it comes with `make install` |
| A Modal account, with the CLI authenticated | `uv run --no-sync modal token new` |
| The secrets `huggingface-glossogen` and `vllm-api-key` | [Self-hosted models](local-inference-vllm-mlx.md#one-time-setup) |
| `SELF_HOSTED_API_KEY` in `.env`, equal to the secret's `VLLM_API_KEY` | [Self-hosted models](local-inference-vllm-mlx.md#wire-glossogen-to-it) |
| GPUs on Modal: a B200 or an H200 for the trainer, an H200 or an H100 for the policy server | your workspace's GPU access |

signal_game has no LLM judge, so the games need no provider key other than the self-hosted one.
These needs are those of the `modal` backend, which the commands below use.

## Run it

Run every command from the repository root, in one terminal.

### 1. Deploy the app

```bash
unset VIRTUAL_ENV
export GRPO_APP_NAME=grpo-$USER
export GRPO_TRAINER_GPUS=B200,H200 GRPO_SERVER_GPUS=H200,H100
uv run --no-sync modal deploy modal/grpo/grpo_app.py
```

The app holds the policy server, which plays the games, and the trainer, which updates the model.
`GRPO_APP_NAME` names the app and its volume, so it has to be a name that nobody in your Modal
workspace uses. `uv run --no-sync modal app list` shows the names in use. `GRPO_TRAINER_GPUS` and
`GRPO_SERVER_GPUS` list the GPU types that the trainer and the policy server accept, in order of
preference. The policy server cannot run on a B200. `unset VIRTUAL_ENV` stops
`uv` from using a virtualenv that your shell has active.

The loop and the app have to come from the same version of `modal/grpo/`. Before you deploy
another version, wait until no `train` or `eval` that uses the app is running.

### 2. Create the run

```bash
uv run --no-sync python modal/grpo/grpo_loop.py init \
  --backend modal --app $GRPO_APP_NAME --run first-item
```

A run is one training job, and `--run` names it. `init` saves adapter 0 on the app's volume. An
adapter is a small set of weights added to the model, and training changes only the adapter.
Adapter k is the adapter after k training steps. Adapter 0 leaves the model's outputs unchanged.

Add `--partner modal/grpo/base_model_partner.json` to `init` to train one seat while the base
model plays the other. [A frozen partner](#a-frozen-partner) explains partners.

Add `--start-from-run R --start-from-step K --start-from-optimizer copy` to `init` to start from
run R's adapter K instead of an untrained adapter. Adapter 0 of the new run is then a copy of that
adapter. With `copy` it also gets that adapter's optimizer state. With `fresh` the optimizer
starts empty, as in a run from an untrained adapter.

AdamW keeps a running average of each weight's past gradients and divides each update by it. A
copied optimizer state therefore carries the scale of run R's gradients into the new run. When run
R's gradients were much larger, as in supervised training, the first GRPO updates come out
smaller. Run R has to be on the same app's volume. The new run's `settings.json` records run R,
step K and the optimizer choice under `start_from`.

### 3. Train for ten steps

```bash
uv run --no-sync python modal/grpo/grpo_loop.py train \
  --backend modal --app $GRPO_APP_NAME --run first-item \
  --runs-dir runs/rl_training --records-dir ~/grpo-records \
  --game-config modal/grpo/signal_game_shapes.json --concurrency 12 \
  --reward first_item --last-step 9 \
  --first-seed 1000 --seeds-per-step 4 --games-per-seed 6
```

| Flags | What they set |
| --- | --- |
| `--backend`, `--app`, `--run` | the backend, `modal` here, the app of step 1 and the run of step 2 |
| `--runs-dir`, `--records-dir` | where GlossoGen writes each game's event log, and where the loop writes its [records](#records) |
| `--game-config`, `--concurrency` | the signal_game config, and how many games play at once |
| `--reward` | `first_item`, `win` or `read_win`, from [Rewards](#rewards) |
| `--last-step` | the last step to run. `train` starts with the step after the last one that `steps.jsonl` records, step 0 in a new run |
| `--first-seed` | the first seed of step 0. Step k plays the `--seeds-per-step` seeds after the ones of step k - 1. When a run starts from an adapter trained on some seeds, set `--first-seed` past the last of them |
| `--seeds-per-step`, `--games-per-seed` | each step plays 6 games on each of 4 seeds, 24 games in all |
| `--overlap` | optional: each step's games play while the trainer trains the step before, as [Overlapping play and training](#overlapping-play-and-training) explains |
| `--eval-every`, `--eval-seeds`, `--eval-games-per-seed` | optional, all three together: test each adapter k above 0 for which k is a multiple of `--eval-every`, as section 4 explains |
| `--read-judge-model`, `--read-judge-provider` | optional, both together, on `train` and `eval`: the LLM that reads each finished game for its read rounds, as [Rewards](#rewards) explains. `--reward read_win` needs them |

The loop, `grpo_loop.py`, runs on your machine, so keep the machine awake until `train` ends. In
our runs, each of steps 0 to 9 took 13 to 41 minutes. The first step also waits for the policy
server to start. Each step
prints two lines. These come from step 9 of the run `first-item-rep1`:

```
loaded first-item-rep1-step9
step 9: 24/24 games finished, won 36/240 rounds, first item 101/480 player-rounds, 2301 answers (230769 tokens), kl 0.00769, grad norm 0.0150, play 1037s, train 371s
```

A player-round is one player in one round. `first item` counts the player-rounds in which the player
ended on its first item, the alphabetically first item on its own grid. The 230,769 tokens are the
answer tokens that the trainer used. `kl` is the mean [KL term](#the-loss), and it is 0 at step 0.

### 4. Test the adapters

```bash
for step in 10 0; do
  uv run --no-sync python modal/grpo/grpo_loop.py eval \
    --backend modal --app $GRPO_APP_NAME --run first-item \
    --runs-dir runs/rl_training --records-dir ~/grpo-records \
    --game-config modal/grpo/signal_game_shapes.json --concurrency 12 \
    --step $step --games-per-seed 6 --seeds $(seq 45 56)
done
```

`--step 10` tests adapter 10, the adapter after step 9. `--step 0` tests the base model. Each test
plays 6 games on each of seeds 45 to 56, which no training step plays. Each test ends with one line.
These come from `first-item-rep1`:

```
eval step 10: 72/72 games finished, won 82/720 rounds, first item 322/1440 player-rounds
eval step 0: 72/72 games finished, won 84/720 rounds, first item 256/1440 player-rounds
```

When `eval.jsonl` already holds a line for the same adapter, partner, seeds and games per seed,
`eval` plays no games. It prints `eval.jsonl already holds this test` instead.

When fewer than 75% of a test's planned games finish, `eval` writes no line and exits with an
error. Each failed game's log under the records dir says why. Running the same command again plays
the games that failed before they got a run id. A game that got a run id and did not finish stays
in the run's game ledger, and the next `eval` reuses it. The games that finished are kept.

`train` can also run these tests itself. Add these three flags to the `train` command of section 3:

```bash
  --eval-every 10 --eval-seeds $(seq 45 56) --eval-games-per-seed 6
```

`train` then tests adapter 10 once the trainer has saved it, and adapters 20, 30 and so on in
longer runs. Each test plays its games between two training steps, while no step's games play.
It writes one line to `eval.jsonl`, the same line that `eval` writes. When `train` resumes, it
first runs a test that was playing when the loop stopped. Adapter 0 needs its own
`eval --step 0`. In our runs, each `eval` of 72 games took 29 to 50 minutes. In the 8 runs under
[The cmp-loop runs](#the-cmp-loop-runs), which used `--overlap`, the test of adapter 5 added 26 to
60 minutes to its run. We measured it as the time between the starts of steps 5 and 6, minus the
median of the run's other 8 times between the starts of consecutive steps. A step starts at the
smallest run id among its games in `steps.jsonl`, because a run id is the game's start time in Unix
seconds. No run without `--overlap` tested during training.

### 5. Check whether the run learned

Subtract the base model's `first item` count from adapter 10's. For `first-item-rep1`, that is
322 − 256 = +66. Count a run as learned when the difference is above 40. Two tests of the same
model give different counts, and 40 is about twice the standard deviation of the difference of two
such counts (see [How much counts vary](#how-much-counts-vary)). The 40 assumes independent
player-rounds, so it can be too low.

If your run did not learn, train it for 20 more steps and test adapter 30:

```bash
uv run --no-sync python modal/grpo/grpo_loop.py train \
  --backend modal --app $GRPO_APP_NAME --run first-item \
  --runs-dir runs/rl_training --records-dir ~/grpo-records \
  --game-config modal/grpo/signal_game_shapes.json --concurrency 12 \
  --reward first_item --last-step 29 \
  --first-seed 1000 --seeds-per-step 4 --games-per-seed 6
```

Then run the `eval` command of section 4 once, with `--step 30`, and compare its count with the base
model's count from section 4, by the same rule. You need not test `--step 0` again: `eval` plays
nothing for a test that `eval.jsonl` already holds with the same partner, seeds and games per seed.
For a line without those fields, see [Older runs](#older-runs). `first-item-rep3` trained to step 29
in two `train` calls, and its steps 10 to 29 took 9.5 hours, 21 to 48 minutes each. Its adapter 30
ended on the first item in 632 of 1,440 player-rounds, against 257 for the base model (see [Training
longer](#training-longer)).

### 6. Stop the app

```bash
uv run --no-sync modal app stop $GRPO_APP_NAME --yes
```

The policy server keeps a GPU running until you stop the app, even when no game is playing.
Stopping the app keeps the volume, which holds the adapters.
`uv run --no-sync modal volume delete $GRPO_APP_NAME` removes it, and
`uv run --no-sync modal dict delete $GRPO_APP_NAME-adapters` removes the app's Dict.

## How it works

| Part | Where it runs | What it does |
| --- | --- | --- |
| The loop, `grpo_loop.py` | your machine | plays the games with `glossogen run`, computes the rewards, and sends each batch to the trainer |
| The policy server | the app, on an H200 or an H100 | a vLLM server that serves each loaded adapter k under the name `<run>-step<k>`, and the base model under its own name |
| The trainer | the app, on a B200 or an H200 | updates the adapter and saves it on the volume |
| The volume | Modal, named `$GRPO_APP_NAME` | each run's adapters and settings |
| The Dict | Modal, named `$GRPO_APP_NAME-adapters` | a small key-value store on Modal. The loop writes into it the adapter that the policy server has to load |

The model weights come from the shared `huggingface-cache` volume, as for the
[serving apps](../modal/README.md). The first start downloads them if they are not there. The
trainer stops 20 minutes after its last call. When a step's games take longer than 20
minutes, the next step starts a new trainer, which loads the adapter from the volume.

### One training step

In step k:

1. The policy server loads adapter k. The loop waits until the server reports it as loaded.
2. The loop plays 6 games on each of the step's 4 seeds, seeds f + 4k to f + 3 + 4k, where f is `--first-seed` (1000 in our runs). The model
   plays both seats of each game at temperature 1.0, so the 6 games of a seed differ. Each game
   runs with `record_token_ids=true`, so its event log holds the token ids of each prompt and
   answer, and the logprob of each answer token.
3. The reward gives each player a score of 0 or 1 in each round. A player's advantage in a round
   is its score minus the mean score of its seat in that round, over the seed's finished games.
4. The loop builds each player's prompts and answers from the logged token ids. It marks each
   answer token with the advantage of its round, and with the logprob that vLLM logged for it.
   An answer's round is the round of its first tool call. An answer without a tool call takes
   the round of the player's previous tool call, and an answer before the player's first tool
   call gets advantage 0.
5. The trainer takes one gradient step on these sequences and saves adapter k+1.

A game that ends without `simulation_ended` is left out of the batch. When a seed has fewer than 2
finished games, its answer tokens get advantage 0.

With adapter k+1, the trainer saves `games.json`, the run ids of the finished games that it
trained on. The loop can ask the trainer to train step k when adapter k+1 already exists. The
trainer then compares the games with `games.json`. If they are the same, it returns the metrics
that it saved with adapter k+1. If they differ, it refuses the step.

### Overlapping play and training

With `--overlap`, step k's games play while the trainer trains step k−1. Step k's games then play
with adapter k−1, the newest adapter when they start. Steps 0 and 1 both play adapter 0. The
trainer trains step k starting from adapter k. From step 1 on, adapter k−1 played the games of
step k. The [importance weight](#the-loss) reweights each token for that difference, up to its
cap of 5.

Once the trainer has saved adapter k+1, the policy server loads it while step k+1's games are
still playing adapter k. Each load request lists the adapters to keep, and the server unloads each
other adapter that it loaded. The request that loads adapter k+1 keeps adapter k. The loop's next
load request keeps only adapter k+1, and the server then unloads adapter k. vLLM runs at most 2
adapters in one batch (`--max-loras 2`). With `--overlap`, the server holds at most 2 of the
run's adapters. A partner with an adapter adds a third, which every load request keeps.

With `--overlap`, a step takes about as long as the longer of its games and the training of the step
before. We timed 64 steps of the 8 runs under [The cmp-loop runs](#the-cmp-loop-runs), from the
start of a step's first game to the start of the next step's first game, as section 4 describes. We
left out step 5 of each run, which held a test, so each run gives 8 steps. Step 0 has no step before
it, so 56 steps had training to overlap. In 48 of those 56, the games took longer than the training
of the step before. Over all 64 steps, the median step took 6 seconds longer than its games. The
`play` and `train` times are `play_seconds` and `train_seconds` in `steps.jsonl`. In the 4 runs that
trained both seats, the steps took 34% to 37% less time than the sum of their `play` and `train`
times. In the 4 runs with a partner, they took 27% to 29% less. Without `--overlap`, a step takes
about as long as that sum. In `first-item-rep1` to `first-item-rep3` under [Our runs](#our-runs),
which ran without `--overlap`, steps 0 to 9 took 2% to 3% less time than the sum. In
`tutorial-check`, the loop stopped for 15 hours after step 0, and its other steps matched the sum.
The `play` and `train` times that each step prints are those of the step's own games and its own
training. Each game's labels include `adapter=<k>`, and each line of `steps.jsonl` holds `adapter`,
the adapter that played the step's games.

The loop can stop training after a step, as [Checks and problems](#checks-and-problems)
describes. With `--overlap`, the next step's games are playing at that point. The loop stops the
games that are still playing, and `steps.jsonl` gets no line for the next step. A game that ended
before the stop keeps its line in `games.jsonl`, and each game keeps its log in `game_logs/`.

### A frozen partner

A frozen partner is a model that plays one seat of every game and does not train. In a run with a
partner, the policy plays the other seat, and the loop builds training sequences only from that
seat's answers. Each seat's advantage is computed as in a run without a partner.

`init --partner FILE` saves the partner in the run's `settings.json` on the volume. `train` reads
the partner from there, so every step of a run plays the same partner. `eval --partner FILE` tests
an adapter against a partner. `eval` without `--partner` tests the adapter in both seats.

A partner file is a JSON object with these keys:

| Key | What it holds |
| --- | --- |
| `seat` | the seat that the partner plays, `player_a` or `player_b` |
| `model_override` | the seat's entry in the game config's `model_overrides`: `model`, `provider` and `model_settings` |
| `base_url` | the `/v1` URL of a self-hosted partner on a server of its own; null for every other partner |
| `adapter` | `{"run": R, "step": K}` for adapter K of run R on the same app's volume; null for every other partner |

[base_model_partner.json](../modal/grpo/base_model_partner.json) puts the base model in
`player_b`. The policy server serves the base model under its name, `Qwen/Qwen3.8-27B`, next to
the adapters, so this partner needs no `base_url`. Another self-hosted model needs a server of its
own, and its `base_url`. A partner on another provider, such as `anthropic`, needs that
provider's key in your environment. It also needs `model_settings` in its `model_override`.
Without `model_settings`, the partner sends the game config's `agent_model_settings`. Those
include `extra_body` options for vLLM: `chat_template_kwargs`, `min_p` and `top_k`.

A partner with an `adapter` plays on the policy server under the adapter's model name, `R-stepK`.
Its `model_override` has to name that model with the `self-hosted` provider, and its `base_url`
has to be null. The loop loads that adapter before each of the policy's adapters and keeps it
loaded.

The game config passed to the loop must leave `model_overrides` empty. The loop writes the
partner's entry into each seed's config.

### The loss

The method is GRPO (group relative policy optimization), and a group is the finished games of one
seed. Some versions of GRPO divide the advantage by the group's standard deviation, and this loop
does not. The loss of each answer token is `-w × advantage × log p_policy(token) + 0.02 × k3`,
averaged over the batch's answer tokens. The policy is the model with its current adapter.

w is the token's importance weight. With r = log p_policy − log p_sampler, w = exp(r), capped
at 5. p_sampler is the probability that vLLM logged for the token when it sampled it. The
trainer computes w without a gradient, so the gradient flows only through log p_policy(token),
and w scales it. This loss is CISPO, the default loss of the platoon RL library, with platoon's
default cap. Suppose the policy is the adapter that played the games, and
`self_hosted_strict_tools` is off. w then differs from 1 only by the numeric differences between
vLLM and the trainer. When an older adapter played the games, w is the token's probability under
the policy divided by its probability under the older adapter, up to the cap.

Each line of `steps.jsonl` holds three statistics of the ratio exp(r) before the cap, under
`trainer`. `ratio_mean` is its mean over the batch's answer tokens, `ratio_max` its largest
value, and `ratio_capped_share` the share of the answer tokens whose ratio was above 5. The
mean can stay near 1 while a few tokens have a large ratio, so read it together with the other
two.

In the 80 training steps of [the cmp-loop runs](#the-cmp-loop-runs), which used `--overlap`,
`ratio_mean` was between 0.9997 and 1.0005. In 13 of the 80 steps, at least one token had a ratio
above the cap. The largest `ratio_capped_share` was 0.000028, or 2.8 tokens in 100,000.
`steps.jsonl` holds no spread of the ratio, so these statistics do not show how far w moved from 1
below the cap.

k3 estimates the KL divergence between the policy and the base model on that token. The KL
divergence measures how far one model's token probabilities are from another's. With
r = log p_base − log p_policy, k3 = exp(r) − r − 1, capped at 10. k3 is 0 when the two models give
the token the same probability. The `kl` that each step prints is the mean k3 over the batch's
answer tokens.

A seat's advantage in a round is 0 when the seat scored the same in that round in every finished
game of the seed. Only k3 then acts on that seat's answer tokens from that round.

### Rewards

[signal_game_rewards.py](../modal/grpo/signal_game_rewards.py) defines the rewards that `--reward`
accepts:

| `--reward` | A player scores 1 in a round when |
| --- | --- |
| `win` | the round was won: both players ended on the same item |
| `first_item` | the player ended on the alphabetically first item of its own grid |
| `read_win` | the round was won, and the read judge marked it as a read round |

A player scores on `first_item` regardless of what its partner does. Each item is a colour and a
shape, such as `blue star`. The game config uses the colours red, blue and green, and the shapes
circle, triangle and star. In alphabetical order, blue comes before green and red, and circle before
star and triangle. So the first item of a grid with a blue item is blue, and the blue circle when
the grid holds a blue circle. On a grid that holds a blue circle, a blue item of another shape does
not score.

Start with `first_item`. In 2 of the 4 runs under [Our runs](#our-runs), its count rose within ten
steps. `win` has not been tested with this loop.

The read judge, [read_judge.py](../modal/grpo/read_judge.py), is an LLM that reads one finished
game at a time. It reads a text record of the game: each round's grids, moves and result, and for
each round in which a player made moves beyond the shortest path to its final square, the
players' moves, text and thinking in order. Its instructions are
`modal/grpo/prompts/read_judge_system.jinja`. It judges each of those rounds. A round is a read
round when one player's moves stood for an item or part of one, the other player took them to
mean that item, and went to it. Both players score on a read round that they won.

We checked the judge with `claude-haiku-5-5` on `anthropic`, one call per game, on 48 games of
untrained GLM-5.3-Flash. Two Opus judges had found 28 read rounds in those games. In two passes,
the judge found 27 and 26 of the 28, and marked 1 and 0 rounds that the Opus judges did not.
The two passes gave the same verdict on 281 of the 285 rounds that they judged. The judge reads
the players' thinking, so a trained player that writes a decode it did not use can score.
Check a sample of the rounds that it pays with a stronger judge.

With the judge flags, `train` and `eval` also count the read rounds under any reward.

The judge's verdicts on a game are saved in `read_judge.json` in the game's run dir, one per
judged round. A game with that file is not judged again, so a step that resumes pays the same
rounds. The file does not record which judge model wrote it, so a changed
`--read-judge-model` does not replace it. `read_win` pays the rounds that the file marks as
`read` and that the players won. Check a sample of them with a stronger judge.

A judge call can return an answer that does not fit the verdict schema, `GameReads`. The judge
is then called again on that game, up to `JUDGE_ATTEMPTS` calls on the game, the first one
included. If all of them return such an answer, the step stops before training, and `eval`
stops before it records the test. Any other error from the judge stops the step on its first
call. A game's verdicts are saved when its judge call succeeds, and a resumed step judges only
the games that have no `read_judge.json`.

### Settings

| Setting | Where |
| --- | --- |
| LoRA rank 32 and alpha 64, learning rate 1e-4, k3 weight 0.02, importance weight capped at 5, gradient norm clipped at 1.0 | `SETTINGS` in `grpo_app.py`. The trainer uses the deployed settings. `init` also saves them as `runs/<run>/settings.json` on the volume |
| The frozen partner | `init --partner`, saved in `runs/<run>/settings.json` on the volume |
| Seeds per step, games per seed, games at a time | the `train` and `eval` flags |
| Grid, items, rounds, temperature | the game config, `signal_game_shapes.json` |

### Records

Each game's event log lands in `--runs-dir`, under `signal_game/`. A training game's labels are
`grpo`, `reward=<reward>`, `run=<run>`, `step=<k>`, `adapter=<a>`, `seed=<seed>` and
`game=<n>`, where a is the adapter that played the game. A test game has the same labels without
`reward=`, and with `grpo_eval` in place of `grpo`. A game with a partner also has the labels
`partner_seat=<seat>` and `partner=<model>`. The loop's own records are in
`<records dir>/<run>/`:

| Path | What it holds |
| --- | --- |
| `steps.jsonl` | one line per training step: the printed counts, the rounds won in each game, the first-item count of each seat, the partner, the seats that trained, the trainer's metrics, in `saved_adapter` the address of the adapter that the step saved, and in `read_rounds` and `read_won` the read rounds and the won ones among them, null without a read judge |
| `eval.jsonl` | one line per test: the adapter, the partner, the seeds and games per seed, the rounds won and the first-item count of each game, grouped by seed, the first-item count of each seat, the totals, and the read counts as in `steps.jsonl`, with `read_won_by_seed` for each game |
| `configs/` | each seed's game config. A run keeps its configs: the loop refuses a game config that would change one |
| `game_logs/` | the terminal output of each `glossogen run`, named `<label>_step<k>_seed<seed>_game<n>.log`, and in `abandoned/` the logs of games that were playing when the loop stopped |
| `games.jsonl` | one line per game whose `glossogen run` exited: its step or test, seed, game number, adapter, run id and exit code |

With a partner, the names of the seed configs and the game logs also hold `_vs_<seat>-<model>`
after the step or the seed, such as `seed_45_vs_player_b-Qwen-Qwen3.8-27B.json`.

### Token ids in the event log

The loop refuses a game config that does not set `record_token_ids` to true. With it, each request
of an agent under `--provider self-hosted` asks the server for `return_token_ids` and `logprobs`.
Each `llm_response_received` event of that agent then holds these fields:

| Field | What it holds |
| --- | --- |
| `token_ids_index` | the response's position among the agent's recorded responses, counted from 0 when the agent's runner starts |
| `token_ids` | the token ids of the model's answer |
| `token_logprobs` | the logprob of each answer token, in the same order |
| `prompt_prefix_tokens` | the length of the prompt's prefix: the tokens at its start that match the agent's previous prompt followed by its previous answer |
| `prompt_tail_ids` | the token ids of the prompt after its prefix |

The server returns `token_ids` and `token_logprobs`, and GlossoGen computes the other fields.
`glossogen.run_storage.recorded_token_ids` rebuilds the full prompts of one agent, with each
answer's ids and logprobs.

GlossoGen treats a request as failed in two cases. In the first, the server returns token ids but
not exactly one logprob for each answer token. In the second, the server gives an answer token a
logprob that is not a finite number, or that is -9999 or lower. vLLM gives -9999 to a token whose
logprob it does not have. GlossoGen tries the request up to 3 times. If all 3 attempts fail, it
logs `agent_run_cycle_failed` and starts a new turn. The failed turn counts toward
`--max-agent-turns`.

The policy server uses vLLM's default `--logprobs-mode`, which takes logprobs before temperature
and the sampling filters. `signal_game_shapes.json` sets temperature 1.0, top-p 1.0, top-k -1,
min-p 0 and presence penalty 0. These values turn every filter and the penalty off. GlossoGen
sends them with every request of a player. vLLM fills each sampling value that a request leaves
out from the model's `generation_config.json`. Qwen3.8-27B's file sets top-k 20 and top-p 0.95,
so a request without them would sample with those filters on. With the game config's values,
the logged logprobs are those of the distribution that the server sampled from. With another
temperature or filter, they differ from it.

pydantic-ai marks a tool `strict` when the tool's schema allows it. vLLM then uses a grammar to
force the model's tool calls to match the tool schemas. It computes the logged logprobs after the
grammar has removed the tokens it forbids. A token that the grammar leaves as the only choice is
logged with a logprob near 0, a probability near 1, even when the model without the grammar gives
it a low probability. In the one live game that we checked, the grammar forced 2 of 1,383 answer
tokens: the `<` that starts a `wait_for` parameter in each player's first `read_notifications`
call. vLLM logged each at logprob 0.000. vLLM's own scoring of the same text, without the
grammar, gave each -8.125. The trainer has no grammar either, so each token's importance weight w
would be about exp(−8.125), or 0.0003, and the token would get almost no gradient.

`signal_game_shapes.json` sets the knob `self_hosted_strict_tools` to false. The players' requests
then mark no tool `strict`, and they send the same tool schemas. vLLM then applies no grammar, so
each logged logprob is the model's own over the whole vocabulary, as the trainer computes it.
Without the grammar, a player can write a tool call that does not match the tool's schema, and
pydantic-ai rejects that call. The game logs of [the cmp-loop runs](#the-cmp-loop-runs), with the
knob off, hold 10 rejected calls in 325,839 tool calls. The game logs of the 4 runs under [Our
runs](#our-runs), with the knob on, hold 46 in 226,292. Each rejected call is a `ValidationError`
for the arguments of `read_notifications`. Of the 56 rejected calls in both groups, 51 gave
`wait_for` a value other than `any`, `message` and `next_round`. The other 5, all with the knob on,
gave `timeout_s` a value that is not a finite number. We have not checked why the grammar let these
46 calls through. The two groups of runs also differ in w, `--overlap`, the partner and the number
of steps, so the two rates do not measure the knob alone. We counted the `ValidationError` lines and
the `tool call:` lines in each run's `game_logs/`. The knob is on by default, and it has no effect
on agents under other providers.

### Resuming after a stop

To resume a run after `train` stopped, run the same `train` command again. `train` starts with
the step after the last one that `steps.jsonl` records. The trainer loads the newest adapter from
the volume, at `runs/<run>/adapters/step_<k>/`.

A step that stopped partway does not play its ended games again. The loop writes a line for each
game in `games.jsonl` once the game's `glossogen run` has exited, whether or not the game
finished. A resumed step reuses those games. A game that has a log in `game_logs/` and no line in
`games.jsonl` was playing when the loop stopped. The loop moves that game's log to
`game_logs/abandoned/`, adds the label `abandoned` to its run, and plays the game again. With
`--overlap`, the next step's games may also have been playing, and the loop treats them the same
way.

The loop can also stop after the trainer saved adapter k+1 and before the loop wrote step k's
line in `steps.jsonl`. The resumed step k then sends the trainer the same games, and the trainer
returns the metrics that it saved with adapter k+1. The trainer does not train on those games a
second time.

The `--overlap` setting decides which adapter plays step k's games: adapter k without it, and
adapter k−1 with it. Resume a run with the setting that its stopped step used. The loop refuses
to resume a step whose ended games another adapter played.

When the loop is killed with `kill -9`, each `glossogen run` that it started keeps running. Stop
these processes before you resume, or they play on the policy server next to the resumed games.

A run that stopped because a step's `kl` was above 0.3 also resumes with the same `train` command,
and training goes on past that step. Resume such a run only if you want it to train further.

### Older runs

`train` reads the run's partner from `runs/<run>/settings.json` on the volume. It refuses a run
whose file has no `partner` key. To go on without a partner, add `"partner": null` to that file.
A `partner` in `settings.json` without an `adapter` key needs `"adapter": null` added to it.
Every step after the stop then trains with the [importance weight](#the-loss) w. The loop writes a
seed's game config when the run has no config for that seed yet. Each step plays its own seeds, so
with `signal_game_shapes.json` the steps after the stop play with strict tools off. A step that
stopped partway already has configs for its seeds, and the loop refuses a `--game-config` file that
would change them.

`eval` looks in `eval.jsonl` for a line with the same adapter, partner, seeds and games per seed.
A line without `partner` and `seeds` matches no test, so `eval` plays the test again. If the
run's saved config for a test seed differs from the `--game-config` file, `eval` refuses the test.
If the configs match, `eval` moves the logs of the earlier test's games to
`game_logs/abandoned/` and adds the label `abandoned` to their runs, although those games
finished. It then plays the games again.

### Another scenario

To train on another scenario, write a module like `signal_game_rewards.py`. It reads a game's
events and gives each agent a score in each round. The loop imports `Reward`, `PlayerRound`,
`GameOutcome`, `game_outcome` and `player_score` from that module. It reads the `GameOutcome`
fields `finished`, `players`, `rounds`, `won_rounds`, `first_item_finishes`, `moves`,
`player_rounds_without_move` and `read_rounds`. Your module has to provide these fields, or the loop has to
change. Set `SCENARIO` in `loop_services.py` to the scenario's name, and pass its config as
`--game-config`. In a run with a partner, the policy plays the agents in the other seats.

## Training on a Spindle server

Set `--backend spindle` to train a model that a Spindle server serves, such as GLM-5.3-Flash.
Spindle is Modal's open-source server for the Tinker training API. Its trainer trains a LoRA
adapter on its own GPUs. Its SGLang sampler serves the base model and each saved adapter to the
games.

Both backends play the same seeds and compute the rewards and the advantages the same way. The
[table below](#how-the-spindle-backend-differs) lists what differs.

### What the spindle backend needs

| Need | How |
| --- | --- |
| A Spindle server that serves the model | Spindle's README. `spindle deploy` prints the server's URL |
| SGLang's reasoning parser and tool-call parser for the model, set in the deploy config | SGLang's recipe for GLM-5.3-Flash names `glm45` as its reasoning parser and `glm47` as its tool-call parser |
| A deploy config that allows a LoRA rank of 16 or more | `SETTINGS` in `spindle_backend.py` sets the rank of a new run to 16 |
| The server's API key, exported in the shell that runs the loop | The loop does not read `.env`. It reads the environment variable that `--spindle-api-key-env` names |

The loop does not deploy or stop the Spindle server. Stop the server with `spindle stop` once no
`train` or `eval` uses it.

### Run it on Spindle

```bash
export TINKER_BASE_URL=<the URL that spindle deploy printed>
export TINKER_API_KEY=<the server's API key>
SPINDLE=(--backend spindle --spindle-url $TINKER_BASE_URL
  --spindle-model zai-org/GLM-5.3-Flash --spindle-api-key-env TINKER_API_KEY)

uv run --no-sync python modal/grpo/grpo_loop.py init "${SPINDLE[@]}" \
  --run glm-first-item --records-dir ~/grpo-records

uv run --no-sync python modal/grpo/grpo_loop.py train "${SPINDLE[@]}" \
  --run glm-first-item --runs-dir runs/rl_training --records-dir ~/grpo-records \
  --game-config modal/grpo/signal_game_shapes_glm.json --concurrency 8 \
  --reward first_item --last-step 9 \
  --first-seed 1000 --seeds-per-step 4 --games-per-seed 6

uv run --no-sync python modal/grpo/grpo_loop.py eval "${SPINDLE[@]}" \
  --run glm-first-item --runs-dir runs/rl_training --records-dir ~/grpo-records \
  --game-config modal/grpo/signal_game_shapes_glm.json --concurrency 8 \
  --step 10 --games-per-seed 6 --seeds $(seq 45 56)
```

| Flag | What it sets |
| --- | --- |
| `--spindle-url` | the server's base URL. The games send their chat requests to `<url>/oai/api/v1` |
| `--spindle-model` | the base model, as the server lists it. The loop stops if the server does not list it. It also stops if `init` created the run for another model |
| `--spindle-api-key-env` | the name of the environment variable that holds the server's API key. The loop sets `SELF_HOSTED_API_KEY` to that key in each game's environment |
| `--records-dir` on `init` | the records dir of `train` and `eval`. The spindle backend keeps the run's settings and adapters there |

A signal_game has two players, so each game has at most 2 requests waiting for an answer. Set
`--concurrency` to at most half the number of requests that the sampler serves at once. The
deploy config sets that number.

`signal_game_shapes_glm.json` is the game config for GLM-5.3-Flash. It sends `reasoning_effort`
`high` and `max_tokens` 16384.

Spindle's OpenAI route passes on a fixed list of request fields and drops every other field.
`test_spindle_requests.py` holds a copy of that list from Spindle's source. It checks that the
config's requests use only fields on the list. It does not notice a later change to Spindle's
list.

Spindle starts a sampler replica, which serves the model, on the first chat request after the
server has been idle. In one measurement, with the model's weights already on the server, a
replica took 13 minutes from start to its first answer. Spindle's `inference/sampling.py` sets
`OPENAI_RETRY_TIMEOUT_SECONDS` to 900. In one test, a request sent while no replica was ready
failed with HTTP 500 after 900 seconds. Before a `train` or `eval`, send chat requests until
one gets an answer.

The sampler app is the Modal app that holds the sampler replicas. Spindle's cleaner, a scheduled
function on the Spindle server, stops a sampler app that no request has used for
`pool_idle_timeout_s` seconds, 300 by default (Spindle's `configuration.py`). The cleaner skips
the sampler app of a LoRA model whose training session is still open (`_cleanup_lora_pools` in
Spindle's `providers/modal/app.py`). A `train` command holds an open session while it trains, so
the cleaner does not stop the sampler app during the update.

In one step on B300 GPUs, a sampler replica kept running for 2 hours after the step's last game.
No chat request reached it in that time. The trainer waited for GPUs over the same 2 hours. It
got them about 1 minute after the sampler app was stopped by hand with `modal app stop`. This
was seen in one step.

Once a step's last game has ended, stop the sampler app with `modal app stop <app name>`.
`modal app list` shows its name, which ends in `-lora-<name>`. `<name>` is the `name` in the
deploy config. The next chat request makes Spindle deploy the sampler app again. The new replica
then needs its start-up time, 13 minutes in the measurement above, before it answers.

### Run the loop on Modal

The runner is a Modal app, `loop_runner_app.py`, with one function, `run_loop`. Each call of
`run_loop` runs one `grpo_loop.py` command, such as `init`, `train` or `eval`, in a CPU container.
You deploy the runner once, then start calls on it from a shell. A call keeps running when the
machine that started it sleeps, goes offline or shuts down. It stops when the command exits, when
you cancel it, or when Modal ends it after `TIMEOUT_SECONDS`, currently 24 hours.

The commands that the runner has run use `--backend spindle`. Their container reaches the
Spindle server through the server's URL. No command with `--backend modal`, the backend that
uses `grpo_app.py`, has run on the runner.

| Need | How |
| --- | --- |
| A name for the runner | `GRPO_LOOP_APP_NAME`, set in the shell that deploys the runner and starts calls. The deploy creates a volume with that name when the workspace has none. Each call mounts the volume at `/data` |
| The API keys that `grpo_loop.py` reads | a Modal secret named `<app name>-keys`, created before `modal deploy`. It holds `TINKER_API_KEY`, and `ANTHROPIC_API_KEY` for the read judge |
| The Spindle server's URL | `TINKER_BASE_URL`, exported in the shell that starts calls, as in [Run it on Spindle](#run-it-on-spindle). The container does not see that shell's variables, so the shell puts the URL into `--arguments` |

```bash
export GRPO_LOOP_APP_NAME=<app name>
uv run --no-sync modal secret create $GRPO_LOOP_APP_NAME-keys \
  TINKER_API_KEY=... ANTHROPIC_API_KEY=...

uv run --no-sync modal deploy modal/grpo/loop_runner_app.py

SPINDLE="--backend spindle --spindle-url $TINKER_BASE_URL --spindle-model zai-org/GLM-5.3-Flash
  --spindle-api-key-env TINKER_API_KEY --run glm-read-win --records-dir /data/records"

uv run --no-sync python modal/grpo/loop_runner_app.py --log-name glm-read-win-init \
  --arguments "init $SPINDLE"

uv run --no-sync python modal/grpo/loop_runner_app.py --log-name glm-read-win-0 \
  --after <the id that the init line printed> \
  --arguments "train $SPINDLE --runs-dir /data/runs \
    --game-config modal/grpo/signal_game_shapes_glm.json --concurrency 8 --reward read_win \
    --read-judge-model claude-haiku-5-5 --read-judge-provider anthropic \
    --last-step 0 --first-seed 1009 --seeds-per-step 16 --games-per-seed 6"

uv run --no-sync modal volume get $GRPO_LOOP_APP_NAME logs/glm-read-win-0.log .
uv run --no-sync modal volume get $GRPO_LOOP_APP_NAME runs runs/rl_training
```

Each `python modal/grpo/loop_runner_app.py` command starts one call and prints
`started <call id>`. `--log-name` names the call's log on the volume, and `--arguments` holds the
whole `grpo_loop.py` command line. The example creates the run `glm-read-win`, then trains its
step 0 (`--last-step 0`) on seeds 1009 to 1024 with the `read_win` reward.

`modal deploy` builds the runner's image from a copy of the working tree, uncommitted edits
included. The copy leaves out `.git`, `runs`, `frontend`, `.env` and the other paths in the
`IGNORED` list of `loop_runner_app.py`. The image installs the locked dependencies.
`--game-config` takes a path relative to the repository root. `--runs-dir` and `--records-dir`
take paths on the volume, under `/data`.

Deploy only while no call runs. Code that you edit after a deploy runs only after the next
deploy. In one deploy made while a call ran, Modal ran that call again on the new code, and the
call failed because the parameters of `run_loop` had changed. `run_loop` is non-preemptible,
which means that Modal does not stop a call to free its machine for other work. A 24-hour step
therefore runs on one machine from start to end.

A call appends the output of `grpo_loop.py` to `logs/<log name>.log` on the volume. Every 2
minutes, and when `grpo_loop.py` exits, the call saves the volume's changes, which Modal calls a
commit. A file that the loop writes, the log included, reaches the volume about 2 minutes after
the write, plus the time the commit takes. The runner makes no final commit when a call is
cancelled or reaches the time limit, so such a call can lose its last 2 minutes of files.

To go on after a call ended early, start the same command again. `train` then resumes from the
records in `--records-dir`, as [Resuming after a stop](#resuming-after-a-stop) describes, and
the call appends to the same log.

To cancel a call, run `modal.FunctionCall.from_id("<call id>").cancel()` with
`uv run --no-sync python` from the repository root.

`--after <call id>` makes a call start its command only after an earlier call has ended. The
call reloads the volume after the earlier call ends, so that it sees the earlier call's files.
It then acts on how the earlier call ended:

| The earlier call | This call |
| --- | --- |
| its command exited 0 | runs its own command |
| its command exited with another code | writes `not run: call <id> returned <code>` to its log and returns that code |
| was cancelled or reached the time limit | fails before it writes to its log |

The wait counts towards the call's own time limit.

### How the spindle backend differs

In this table, a Tinker training run is Tinker's name for one training client's adapter and its
saved checkpoints. It is not the loop's `--run`.

| | `modal` | `spindle` |
| --- | --- | --- |
| Adapter k's model name in the games | `<run>-step<k>` | adapter k's `tinker://<Tinker training run>/sampler_weights/step_<k>` path |
| The run's settings and adapter records | the app's volume, under `runs/<run>/` | the records dir, under `<run>/` |
| Training settings | `SETTINGS` in `grpo_app.py` | `SETTINGS` in `spindle_backend.py`. `init` saves them in the run's `settings.json`. Later commands read the saved values, so an edit to `SETTINGS` does not change an existing run |
| Loss | the policy term with w capped at 5, plus 0.02 × k3 | Tinker's `importance_sampling` loss, −w × advantage, with no k3 term. The loss caps no w, so the backend raises each sampler logprob that would give a w above 5, which caps w at 5 |
| Optimizer | `torch.optim.AdamW` with its default beta1, beta2 and eps, and no weight decay | Tinker's Adam with the same beta1 (0.9), beta2 (0.999) and eps (1e-8), set in `spindle_backend.py` in place of Tinker's own defaults, and no weight decay |
| Training sequences sent | every sequence | the sequences with at least one answer token whose advantage is not 0 |
| `kl` in `steps.jsonl` | the mean k3 against the base model | the mean k3 against the logprobs that the sampler logged |
| `ratio_capped_share` in `steps.jsonl` | the share of answer tokens whose ratio was above the cap of 5 | the share whose ratio, with the sampler logprob as logged, was above the cap of 5 |
| `peak_memory_gb` in `steps.jsonl` | the trainer's peak GPU memory | null |
| A partner with an `adapter` | plays on the policy server | refused |

w, the policy term and k3 are the ones that [The loss](#the-loss) describes.
`importance_sampling` sums over tokens. The backend divides each advantage by the number of
answer tokens in the batch before it sends the batch, so the loss is a mean over answer tokens.

A training sequence whose answer tokens all have advantage 0 adds no gradient, so the backend
does not send it. A step in which no answer token has a nonzero advantage stops with an error.

On the spindle backend, `kl` compares the trainer's logprobs before the optimizer step with the
logprobs that the sampler logged. Without `--overlap`, the same adapter plays and trains, so `kl`
shows only the numeric gap between the sampler and the trainer. With `--overlap`, `kl` also
includes one step of change to the adapter.

Nothing on this backend measures the distance from the base model. The loop stops after a step whose `kl` is above 0.3, as on the modal backend.

`kl`, `ratio_mean`, `ratio_max` and `ratio_capped_share` are computed over the answer tokens of
the sequences that the backend sent. They leave out the sequences that it did not send.

`init` creates a new LoRA adapter on the trainer, or loads one from `--start-from-run`, and saves
it as adapter 0. Step 0's games play that adapter. The run that `--start-from-run` names has to
be a spindle run in the same records dir.

A `train` that resumes in a new process loads the newest adapter's saved state into a new Tinker
training client, with the optimizer state. Tinker starts a new Tinker training run for that
client. The sampler paths of the adapters saved after the resume therefore name a different
Tinker training run from the earlier ones.

A spindle step starts with a forward pass on the batch, with no gradient. It saves each answer
token's trainer and sampler logprob in `token_logprobs.npz`, and prints how they differ on the
answer tokens with a nonzero advantage: the mean, median, 99.9th percentile and largest absolute
difference, and the mean of trainer minus sampler. The step stops with an error, before any
update, when the mean absolute difference is above 0.2 or the mean difference is beyond 0.05
either way. The limits are in `spindle_batch.py`. Otherwise the backend raises each answer
token's sampler logprob to at least the trainer's minus log 5, sends the batch, and takes the
optimizer step. It then prints the adapter's sampler path.

### Spindle records

The spindle backend keeps these files in `<records dir>/<run>/`, next to the loop's records:

| Path | What it holds |
| --- | --- |
| `settings.json` | the model, the training settings, the partner and the adapter that `init` started from |
| `adapters/step_<k>/checkpoint.json` | adapter k's `sampler_path`, which the games name as their model, and its `state_path`, from which the next step trains |
| `adapters/step_<k>/metrics.json` | the metrics of the step that saved adapter k, as `steps.jsonl` holds them |
| `adapters/step_<k>/games.json` | the run ids of the games that the step trained on |
| `adapters/step_<k>/spindle_step.json` | the server's metrics for each `forward_backward` call and for the optimizer step, the logprob comparison, and the number of datums and datum tokens sent |
| `adapters/step_<k>/token_logprobs.npz` | for each answer token of the datums sent: the datum's index, the token's position, the sampler's and the trainer's logprob before the cap, and the advantage. A step that stopped on the logprob limits leaves this file too |

`eval --step K` plays adapter K's sampler path from `checkpoint.json`. A step can find its
adapter already saved when `train` resumes. If the saved adapter trained on the same games, the
step returns the saved metrics. If it trained on other games, the backend refuses the step. The
modal backend does the same.

## Our runs

The commands of [Run it](#run-it) ran four times on the modal backend, as the runs
`tutorial-check`, `first-item-rep1`, `first-item-rep2` and `first-item-rep3`. These four runs trained with a loss that had no
importance weight w. Their players' requests marked tools `strict`, and they ran without
`--overlap` and without a partner. [The cmp-loop runs](#the-cmp-loop-runs) used w, strict tools
off and `--overlap`. Two of the four runs here learned within ten steps:

| Run | Base model | Adapter 10 | Difference |
| --- | --- | --- | --- |
| `first-item-rep1` | 256 | 322 | +66 |
| `first-item-rep2` | 266 | 309 | +43 |
| `first-item-rep3` | 257 | 246 | −11 |
| `tutorial-check` | 234 | 221 | −13 |

Each count is the player-rounds, of 1,440, that ended on the first item in one test on seeds 45 to
56. The base model's column is each run's own test of adapter 0. Players who each ended on a
random square would end on the first item in 241, so the base model ends there about as often as
random play.

Runs of the same commands differ because no random seed is fixed for them. The policy samples every
answer at temperature 1.0. The trainer draws the adapter's A matrices at random and sets its B
matrices to 0. So adapter 0 leaves the model's outputs unchanged, and the later adapters depend on
the A matrices.

### How much counts vary

Two tests of the same model on the same seeds give different counts. The binomial standard
deviation treats each player-round as an independent draw. For a count near 250 of 1,440, it is
about 14, and the difference of two such counts has a standard deviation of about 20. The
player-rounds of one game share its grids and its history, so the binomial value can understate
the spread.

The base model played seeds 1000 to 1003 five times: at step 0 of each of the four runs, and in
one test of adapter 0. Those five counts, each out of 480 player-rounds, have a standard deviation
of 8.5, and the binomial value is 8.1. Five counts give only a rough estimate.

### Training longer

`first-item-rep3` did not learn within ten steps. It trained for 20 more steps, steps 10 to 29,
which produced adapter 30. The table gives its tests on seeds 45 to 56, which no training step
plays. Each test holds 1,440 player-rounds and 720 rounds.

| Adapter | Ended on the first item | Minus the base model | Rounds won |
| --- | --- | --- | --- |
| 0, the base model | 257 (17.8%) | | 88 |
| 10 | 246 (17.1%) | −11 | 87 |
| 20 | 346 (24.0%) | +89 | 84 |
| 30 | 632 (43.9%) | +375 | 131 |

The held-out count rose between adapter 10 and adapter 20, and most between adapter 20 and adapter
30. During training, its players ended on the first item in 863, 890 and 1,633 of 4,800
player-rounds over steps 0 to 9, 10 to 19 and 20 to 29. If each player had ended on a random square,
the expected counts on the same seeds would be 816, 837 and 835. This is one run, so it does not
show how often a run learns within 30 steps.

The rounds won rose with adapter 30 because of the first item. When both grids hold a blue circle,
two players who each end on their first item end on the same item and win the round. In the test
games' event logs, both players ended on a blue circle in 74 of the 131 rounds that adapter 30
won, and in 10 of the 88 that the base model won.

### During training

The per-step counts of a run are `first_item` in its `steps.jsonl`. Step k plays its own seeds, so
compare each step with the base model on the same seeds. The base model's column comes from one
test of adapter 0 on seeds 1000 to 1039, which took 1.7 hours. `first_item_by_seed` in its
`eval.jsonl` line holds each game's count, and a step's count is the sum over its four seeds.

| Step | Base model | `first-item-rep1` | `first-item-rep2` | `first-item-rep3` | `tutorial-check` |
| --- | --- | --- | --- | --- | --- |
| 0 | 68 | 76 | 74 | 85 | 89 |
| 1 | 79 | 74 | 88 | 80 | 72 |
| 2 | 85 | 77 | 76 | 87 | 71 |
| 3 | 77 | 89 | 93 | 89 | 87 |
| 4 | 97 | 111 | 101 | 100 | 89 |
| 5 | 77 | 72 | 94 | 67 | 65 |
| 6 | 89 | 115 | 94 | 74 | 83 |
| 7 | 98 | 120 | 117 | 111 | 106 |
| 8 | 94 | 128 | 120 | 90 | 91 |
| 9 | 87 | 101 | 98 | 80 | 74 |

Each count is out of 480 player-rounds. Step 0 of every run plays adapter 0, so the five counts of
step 0 all come from the base model. They range from 68 to 89. Over steps 5 to 9, the base model
has 445, and the runs have 536, 523, 422 and 419. To check a run before testing it, compare its sum
over steps 5 to 9 with 445. About 54 is twice the standard deviation of the difference of two such
sums.

### Random-square and start-square baselines

[first_item_baselines.py](../modal/grpo/first_item_baselines.py) prints two counts of
player-rounds that end on the first item, one line per step. The first is the expected count if
each player ended on a random square. The second is the count if each player stayed on its start
square. Over steps 5 to 9 they are 396 and 432, and on seeds 45 to 56 they are 241 and 216.

```bash
uv run --no-sync python modal/grpo/first_item_baselines.py \
  --game-config modal/grpo/signal_game_shapes.json --games-per-seed 6 \
  --last-step 9 --first-seed 1000 --seeds-per-step 4 --held-out-seeds $(seq 45 56)
```

### The cmp-loop runs

Eight more runs trained 10 steps each with the importance weight w, with `signal_game_shapes.json`
(strict tools off) and with `--overlap`. Each run also passed `--eval-every 5 --eval-seeds $(seq 45
56) --eval-games-per-seed 6`. In `cmp-loop-rep1` to `cmp-loop-rep4`, the policy played both seats.
In `cmp-loop-fp-rep1` to `cmp-loop-fp-rep4`, the policy played `player_a`, and
`base_model_partner.json` put the base model in `player_b`. Each count below is the player-rounds
that ended on the first item in the test on seeds 45 to 56. For the runs with a partner, the count
covers only `player_a`, out of 720 player-rounds.

| Run | Seats counted | Base model | Adapter 10 | Difference |
| --- | --- | --- | --- | --- |
| `cmp-loop-rep1` | both, of 1,440 | 246 | 275 | +29 |
| `cmp-loop-rep2` | both, of 1,440 | 250 | 529 | +279 |
| `cmp-loop-rep3` | both, of 1,440 | 259 | 264 | +5 |
| `cmp-loop-rep4` | both, of 1,440 | 236 | 281 | +45 |
| `cmp-loop-fp-rep1` | `player_a`, of 720 | 136 | 138 | +2 |
| `cmp-loop-fp-rep2` | `player_a`, of 720 | 127 | 143 | +16 |
| `cmp-loop-fp-rep3` | `player_a`, of 720 | 121 | 142 | +21 |
| `cmp-loop-fp-rep4` | `player_a`, of 720 | 123 | 129 | +6 |

Section 5 counts a run as learned when its count of 1,440 rose by more than 40. By that rule, 2 of
the 4 runs that trained both seats learned: `cmp-loop-rep2` and `cmp-loop-rep4`. That is the same
count as the 4 runs under [Our runs](#our-runs). For a count near 130 of 720, twice the binomial
standard deviation of the difference of two counts is about 29. By that threshold, 0 of the 4 runs
with a partner learned. Their gains were +2 to +21 of 720. With 4 runs, 2 that learned fits any
share of learning runs from 7% to 93% (the 95% binomial interval). So these counts cannot show
whether w, strict tools off or `--overlap` changes how often a run learns. These runs changed w,
strict tools and `--overlap` together, so they cannot tell the effect of each one apart.

## Checks and problems

**Before you train on a new reward, check that answer tokens get a nonzero advantage.** In step 0's
line of `steps.jsonl`, divide `trainer.advantaged_tokens` by `trainer.marked_tokens`. A share near 0
means that the reward gives nearly every player of a seed the same score, so the adapter changes
only through k3. At step 0, the share was 41% and 47% in the two runs under [Our runs](#our-runs)
that learned, and 57% and 65% in the two that did not. Four runs are too few to tell whether the
share predicts learning.

**Keep the policy server on an H200 or an H100.** With LoRA on, vLLM 0.31 fails on a B200 while it
captures CUDA graphs. The app's `serve` function asks for an H200 or an H100.

**Check the volume before you run `init` again.** `init` refuses a run that already exists on the
volume. An `init` call can create the run even when your terminal shows an error. If `uv run
--no-sync modal volume ls $GRPO_APP_NAME runs/<run>/adapters` lists `step_0`, go on with `train`.

**If `train` ends before `--last-step`, read its line that starts with `stopping:`.** The loop
stops after a step whose `kl` is above 0.3. It also stops after a step in which fewer than 75% of
the started games finished. A game that failed before `glossogen run` printed its run id
does not count as started.

**Expect a few retried requests.** Modal answers HTTP 303 to a request that has run for 150
seconds. GlossoGen tries the request up to 3 times. If all 3 attempts fail, it starts a
new turn. In one step of our runs, 8 of 2,156 requests got a 303, and every game finished. An
answer that takes more than 150 seconds to generate never reaches the batch.

## Where to go next

- [Running simulations](running-simulations.md#self-hosted-and-local-models) explains
  the self-hosted provider.
- [Reading runs from code](reading-runs-from-code.md) covers the event log, which
  `signal_game_rewards.py` reads.
- [modal/grpo/README.md](../modal/grpo/README.md) lists the files and how to run their tests.
