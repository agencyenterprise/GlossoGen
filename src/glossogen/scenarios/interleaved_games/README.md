# interleaved_games

Two agents alternate rounds of [veyru](../veyru/README.md) and
[spot_the_intersection](../spot_the_intersection/README.md) in one conversation,
over one link and one discussion channel. It asks whether agents who play several
games together build one language or one per game.

```bash
VIRTUAL_ENV= uv run --no-sync python -m glossogen run interleaved_games \
  --model claude-haiku-4-5-20251001 --provider anthropic --runs-dir ./runs \
  --config knobs_default \
  > ./runs/interleaved_games_stdout.log 2>&1 &
```

## The session

Odd rounds play veyru, even rounds spot_the_intersection. The seats are fixed:

| Player | In veyru | In spot_the_intersection |
|---|---|---|
| `player_1` | Field observer, with `stabilize_veyru` | Viewer 1, with `submit_object` |
| `player_2` | Stabilization engineer | Viewer 2, with `submit_object` |

Each game runs as its own scenario, unmodified, inside this one. It generates its
rounds, judges them, counts the link characters and writes its briefings. The k-th
round of a game is round k of that game's own scenario under the same seed and
settings. A round is charged only for its own characters, and a tool called in the
other game's round is refused.

A player's system prompt holds the rules of its seat in both games. Each briefing is
the game's own, under a heading that names the game. A game's briefing reports the
result of that game's previous round, not of the round just played.

The discussion phase follows every round. Its prompt is this scenario's, and it is the
same after both games: it asks for "conventions for future rounds" and does not say
whether they should cover one game or both.

## Comparing with runs of one game

The rounds match, but these differ from a run of either game alone:

- Each system prompt also holds the other game's rules.
- The discussion prompts are this scenario's. Veyru's own asks the agents to "develop
  shorthand".
- spot_the_intersection has two viewers, so it has no decoys and no near-misses. Compare
  it with runs that have `team_size` 2, `two_teams` false and the same filler counts.

## Knobs

`BaseKnobs` supplies `round_count`, which counts the rounds of both games together, and
the other platform knobs. The scenario adds:

| Knob | Meaning | `knobs_default` |
|---|---|---|
| `seed` | Both games' rounds | 42 |
| `veyru_time_budget_seconds` | Characters a Veyru survives | 150 |
| `intersection_grid_size` | Squares per side of a board | 6 |
| `intersection_filler_count_values`, `intersection_filler_count_weights` | How many objects each board holds that the other does not | 2, 4 or 6, equally likely |
| `judge_model`, `judge_provider`, `judge_model_settings` | The LLM that judges stabilization actions | Claude Haiku 4.5 |

Everything else in the two games comes from veyru's `knobs_default` and
spot_the_intersection's `knobs_single_team`.

## Reading a run

`interleaved_round_started` names each round's game and its round number within that
game. The games' own events follow it, under the run's round numbers and player ids.
`round_success` and the character and language metrics average both games, so split
their per-round values by game: odd rounds are veyru.

## Limits

A run cannot be resumed or forked, and takes no scheduled agent swaps and no channel
noise. The run page has no panel for the cases or the boards.
