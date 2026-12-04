# Training a model with RL

These steps train Qwen3.8-27B by reinforcement learning (RL) on signal_game, with the code in
[modal/grpo/](../modal/grpo/README.md). In signal_game, two players each have their own grid of
squares, and each square holds an item, such as `blue star`. Each player starts a round on a square
of its own grid and moves to another. The two places in a game are its seats, player_a and
player_b. A ten-step run took 3.6 to 4.4 hours on Modal, and testing
it took 1 to 1.5 hours more.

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
uv run --no-sync python modal/grpo/grpo_loop.py init --app $GRPO_APP_NAME --run first-item
```

A run is one training job, and `--run` names it. `init` saves adapter 0 on the app's volume. An
adapter is a small set of weights added to the model, and training changes only the adapter.
Adapter k is the adapter after k training steps. Adapter 0 leaves the model's outputs unchanged.

Add `--partner modal/grpo/base_model_partner.json` to `init` to train one seat while the base
model plays the other. [A frozen partner](#a-frozen-partner) explains partners.

### 3. Train for ten steps

```bash
uv run --no-sync python modal/grpo/grpo_loop.py train \
  --app $GRPO_APP_NAME --run first-item \
  --runs-dir runs/rl_training --records-dir ~/grpo-records \
  --game-config modal/grpo/signal_game_shapes.json --concurrency 12 \
  --reward first_item --last-step 9 \
  --first-seed 1000 --seeds-per-step 4 --games-per-seed 6
```

| Flags | What they set |
| --- | --- |
| `--app`, `--run` | the app of step 1 and the run of step 2 |
| `--runs-dir`, `--records-dir` | where GlossoGen writes each game's event log, and where the loop writes its [records](#records) |
| `--game-config`, `--concurrency` | the signal_game config, and how many games play at once |
| `--reward` | `first_item`, `win` or `counterfactual_info`, from [Rewards](#rewards) |
| `--decoder-pool` | with `--reward counterfactual_info` only: the file of base-model games that its decoder learns from, as [counterfactual_info](#counterfactual_info) explains |
| `--last-step` | the last step to run. `train` starts with the step after the last one that `steps.jsonl` records, step 0 in a new run |
| `--first-seed` | the first seed of step 0. Step k plays the `--seeds-per-step` seeds after the ones of step k - 1. When a run starts from an adapter trained on some seeds, set `--first-seed` past the last of them |
| `--seeds-per-step`, `--games-per-seed` | each step plays 6 games on each of 4 seeds, 24 games in all |
| `--overlap` | optional: each step's games play while the trainer trains the step before, as [Overlapping play and training](#overlapping-play-and-training) explains |
| `--eval-every`, `--eval-seeds`, `--eval-games-per-seed` | optional, all three together: test each adapter k above 0 for which k is a multiple of `--eval-every`, as section 4 explains |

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
    --app $GRPO_APP_NAME --run first-item \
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
  --app $GRPO_APP_NAME --run first-item \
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
| The Dict | Modal, named `$GRPO_APP_NAME-adapters` | a small key-value store on Modal. The loop writes into it the adapter that the policy server has to load, and the policy server writes into it the URL of its tunnel |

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
3. The reward gives each player a score in each round: 0 or 1 under `win` and `first_item`.
   A player's advantage in a round is its score minus the mean score of its seat in that round,
   over the seed's finished games.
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
adapters in one batch (`--max-loras 2`). With `--overlap`, the server holds at most 2 adapters.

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

A partner file is a JSON object with three keys:

| Key | What it holds |
| --- | --- |
| `seat` | the seat that the partner plays, `player_a` or `player_b` |
| `model_override` | the seat's entry in the game config's `model_overrides`: `model`, `provider` and `model_settings` |
| `base_url` | the `/v1` URL of a self-hosted partner on a server of its own; null for every other partner |

[base_model_partner.json](../modal/grpo/base_model_partner.json) puts the base model in
`player_b`. The policy server serves the base model under its name, `Qwen/Qwen3.8-27B`, next to
the adapters, so this partner needs no `base_url`. Another self-hosted model needs a server of its
own, and its `base_url`. A partner on another provider, such as `anthropic`, needs that
provider's key in your environment. It also needs `model_settings` in its `model_override`.
Without `model_settings`, the partner sends the game config's `agent_model_settings`. Those
include `extra_body` options for vLLM: `chat_template_kwargs`, `min_p` and `top_k`.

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

A player scores on `first_item` regardless of what its partner does. Each item is a colour and a
shape, such as `blue star`. The game config uses the colours red, blue and green, and the shapes
circle, triangle and star. In alphabetical order, blue comes before green and red, and circle before
star and triangle. So the first item of a grid with a blue item is blue, and the blue circle when
the grid holds a blue circle. On a grid that holds a blue circle, a blue item of another shape does
not score.

Start with `first_item`. In 2 of the 4 runs under [Our runs](#our-runs), its count rose within ten
steps. `win` and `counterfactual_info` have not been tested with this loop.

#### counterfactual_info

`--reward counterfactual_info` scores a player in a round with the counterfactual win plus a
weight times the information bonus. [counterfactual_info.py](../modal/grpo/counterfactual_info.py)
computes both terms. The counterfactual win depends on the other games of the same seed in the
step. The bonus comes from a decoder that is fitted on other games. The next paragraphs define the
two terms and the weight.

The games of one seed have the same grids and the same start squares. Take one player in one
round of one game, and call it player P. Then look at the seed's other finished games that
reached the end of that round. In each of them, look at the player in the seat opposite P's seat.
P's mixed-pair win is the share of those games in which that opposite player ended the round on
P's final item, such as `blue star`. The opposite players saw the moves of their own games, not
P's moves. So the mixed-pair win estimates how often P would win with a partner that did not see
P's moves. P's counterfactual win is the round's win, 1 or 0, minus P's mixed-pair win.

Take a player that ends on the same item whatever its partner does. Over the seed's games, its
mean win and its mean mixed-pair win are the same, so its mean counterfactual win is 0. When
every game of a seed ends on the same item, the mean counterfactual win is also 0, even for a
pair that reads each other's moves. The counterfactual win counts only the part of the wins that
differs between the seed's games. It does not show which of the two players read the other's
moves.

The information bonus scores how well a decoder,
[grid_decoder.py](../modal/grpo/grid_decoder.py), predicts which items are on a player's grid
from the player's moves in the round. The decoder counts each string of 1 to 4 moves in the
round, such as `up up left`, overlaps included, and takes the log of 1 plus each count. It fits
one logistic regression for each item. For each item, the decoder gives a probability that the
item is on the grid. Take, for each item, the log2 of the probability that the decoder gave to
the truth: on the grid or not. The decoder's sum is the total over all the items. The base sum is
the same total, with each item's share of the grids in the decoder's training data as its
probability. The decoder's sum minus the base sum is below 0 when the decoder does worse than
those shares. When moves say nothing about the grid, its average for a move string is minus the
sum over the items of KL(share || decoder's probability), so a move string scores lower the
further the decoder's probabilities for it sit from the shares. The bonus adds that KL sum back.
It is in bits, and its average is 0 for every move string when moves and grids are unrelated. The decoder starts with no list of what moves mean: it
learns from the players' games which moves go with which grids. It reads only the player's own
moves and grid, so it misses information in the order of more than 4 moves and in the timing of
moves.

The decoder that scores a seed never sees that seed's games. It is fitted on the player-rounds of
every other seed in three sources:

- the base pool, a file of player-rounds from games of the base model;
- the finished games of the steps before this one: up to 3, and fewer at steps 0 to 2.
  `DECODER_WINDOW_STEPS` in counterfactual_info.py is 4, the step itself and the 3 before it;
- the step's own finished games.

A player-round gets a score only when another finished game on its seed reached the end of the
same round. Otherwise its whole score is 0, bonus included, and that 0 counts in its
seat's mean when the loop computes the advantages. The step fails when no seed has two finished games that reached the end of the
same round.

The weight gives both terms the same standard deviation at step 0. At step 0, the loop takes
both standard deviations over the step's scored player-rounds. The weight is the standard
deviation of the counterfactual win divided by the standard deviation of the bonus. The run fails at step 0 when either term has a standard deviation of 0. Step 0's line
in `steps.jsonl` records the weight. At every later step, including after a resume, the loop
reads the weight from that line. The weight stays fixed, so the standard deviations of the two
terms can drift apart after step 0.

Build the base pool once, before the run starts, so that the run's own games are not in it:

```bash
uv run --no-sync python modal/grpo/decoder_pool.py \
  --runs-dir runs/rl_training --game-config <your game config> \
  --out ~/grpo-records/base_pool.jsonl
```

decoder_pool.py puts a game from `--runs-dir` into the pool when all of these hold:

- The game finished.
- Its labels hold a `run=` label and `adapter=0`. In a run whose games have no `adapter=` label,
  `step=0` takes the place of `adapter=0`.
- It has no `partner=` label, or one that names the base model.
- Its config has the same grid size, the same numbers of colours, shapes, fills and words, and
  the same `protocol_help` as `--game-config`.

decoder_pool.py compares only those knobs. A game with another `name_seats` or other sampling
settings still goes into the pool. Pass the pool file to `train` with `--decoder-pool`.

Each step's line in `steps.jsonl` has a `counterfactual_info` object with these fields:

| Field | What it holds |
| --- | --- |
| `bonus_weight` | the weight of the bonus |
| `scored_player_rounds` | the player-rounds that got a score |
| `mean_win`, `mean_mixed_pair_win` | the mean win and the mean mixed-pair win over the scored player-rounds |
| `mixed_pair_gap` | `mean_win` minus `mean_mixed_pair_win`, which is the mean counterfactual win |
| `mean_bonus`, `bonus_sd`, `counterfactual_win_sd` | the mean bonus, and the standard deviation of each term |
| `decoder_pool_player_rounds`, `window_steps` | the player-rounds in the decoder's training data before a seed is left out, and the steps whose games are in it |

The loop prints a second line for each step with the mean win, the mean mixed-pair win, the gap,
the mean bonus, the weight and the moves per player-round.

A `counterfactual_info` run also stops after a step in any of these cases, which
[counterfactual_info_stops.py](../modal/grpo/counterfactual_info_stops.py) checks:

- The players won fewer than 8% of the rounds in each of the last 3 steps.
- The step's player-rounds averaged more than 150 moves. This stop is there for a policy that
  raises the bonus with long move strings.
- Once, after step 7: the bonus did not rise. The run stops when the mean bonus over steps 4 to
  7 is at most 0.03 bits above the mean over steps 0 and 1.
- Once, after step 15: the mean `mixed_pair_gap` over steps 12 to 15 is at most 0.02.

The loop's other stops are under [Checks and problems](#checks-and-problems). To print each step's
win share, moves per player-round, mean bonus and `mixed_pair_gap`, and the result of each check,
pass the run's `steps.jsonl` to the script:

```bash
uv run --no-sync python modal/grpo/counterfactual_info_stops.py ~/grpo-records/<run>/steps.jsonl
```

Before a run, check the decoder with [decoder_gate.py](../modal/grpo/decoder_gate.py). It
computes the mean bonus on three sets of player-rounds, and it scores each seed with a decoder
fitted on the other seeds:

1. The finished games of one adapter, chosen with `--adapter` and `--game-set` from a loop's
   `games.jsonl`. Pick an adapter whose moves you expect to show its grid.
2. The base pool.
3. The first set, with its grids shuffled among its player-rounds. Its moves and grids are then
   unrelated.

The gate passes when the mean bonus is at least 0.3 bits per player-round on the first set, and
at most 0.02 bits on each of the other two. The script exits with status 1 when the gate fails.

```bash
uv run --no-sync python modal/grpo/decoder_gate.py --runs-dir runs/rl_training \
  --base-pool ~/grpo-records/base_pool.jsonl --ledger ~/grpo-records/<run>/games.jsonl \
  --adapter <adapter> --game-set grpo_eval_step<adapter>
```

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
| `steps.jsonl` | one line per training step: the printed counts, the rounds won in each game, the first-item count of each seat, the partner, the seats that trained, the trainer's metrics, and under `counterfactual_info` the values of its two terms |
| `eval.jsonl` | one line per test: the adapter, the partner, the seeds and games per seed, the rounds won and the first-item count of each game, grouped by seed, the first-item count of each seat, and the totals |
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
fields `finished`, `players`, `rounds`, `won_rounds`, `first_item_finishes`, `final_items`,
`moves` and `player_rounds_without_move`. Your module has to provide these fields, or the loop has to
change. Set `SCENARIO` in `loop_services.py` to the scenario's name, and pass its config as
`--game-config`. In a run with a partner, the policy plays the agents in the other seats.

## Our runs

The commands above ran four times, as the runs `tutorial-check`, `first-item-rep1`,
`first-item-rep2` and `first-item-rep3`. These four runs trained with a loss that had no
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

**The games reach the policy server through a tunnel.** Modal answers HTTP 303 to a request to
a web URL that has run for 150 seconds, and an answer with thinking on can take longer. The
policy server opens a Modal tunnel to vLLM, which has no such limit, and writes its URL into the
Dict. Before each step's games, the loop reads that URL and waits until vLLM's `/health` answers
through it.

## Where to go next

- [Running simulations](running-simulations.md#self-hosted-and-local-models) explains
  the self-hosted provider.
- [Reading runs from code](reading-runs-from-code.md) covers the event log, which
  `signal_game_rewards.py` reads.
- [modal/grpo/README.md](../modal/grpo/README.md) lists the files and how to run their tests.
