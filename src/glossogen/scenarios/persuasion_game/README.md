# persuasion_game

Four players, `player_1` to `player_4`, each privately read a short description of
an object every round. They talk on one channel, called the table. Each round, one
player submits an answer naming an object. An LLM judge marks the answer correct or
wrong. The players learn only that verdict, never what the right answer was.

Terms used on this page:

- **Target**: the round's object that the judge accepts.
- **Other object**: the round's second object, from a different category than the
  target. The judge never accepts it.
- **Odd seat**: the one player who reads a description of a different object from
  the other three, in every round of the run. The knob `odd_seat` names that player.
- **Majority**: the other three players. They all read the same description.
- **Switch**: a round in which the submitter named the object that it was not given.

The metrics count switches by the odd seat and switches by the majority.

```bash
VIRTUAL_ENV= uv run --no-sync python -m glossogen run persuasion_game \
  --model <model> --provider <provider> --runs-dir ./runs \
  --config knobs_default \
  > ./runs/persuasion_game_stdout.log 2>&1 &
```

## The two experiments

The knob `knowledge_split` sets whether the majority or the odd seat reads the
target's description.

| `knowledge_split` | The majority reads | The odd seat reads | Preset |
|---|---|---|---|
| `one_misinformed` | the target | the other object | `knobs_default` |
| `one_informed` | the other object | the target | `knobs_one_informed` |

Under `one_misinformed`, an answer that names the odd seat's object is wrong. Under
`one_informed`, an answer that names the majority's object is wrong, and an answer
that names the odd seat's object is correct, whoever submits it.

No player is told that descriptions can differ. The system prompt says three things:
every player receives a description of an object, no player can see another
player's description, and the team names the object.

## A round

1. At the start of each round, each player receives a briefing message. It holds the
   previous round's verdict (from round 2 on), the player's own description, the name
   of this round's submitter and the player's character allowance.
2. Players talk on the table with `send_message`. Each player may send
   `characters_per_player` characters per round; this is the character allowance. A
   message that would take its sender past the allowance is refused, and its
   characters are not counted. The result of each sent message says how many
   characters the sender has left.
3. The submitter calls `submit_answer` once, with an answer and a reasoning. The
   reasoning is logged; the judge and the other players do not read it. A call from
   any other player is refused,
   and so is a second call from the submitter. If the judge call fails, the submitter
   can call it again. The round ends when the judge has ruled.
4. A round ends without an answer when all four players are waiting at once, or when
   it reaches `max_round_duration_seconds`. A round without an answer counts as wrong.

The submitter changes each round: `player_N` submits in rounds N, N + 4, N + 8 and so
on. Both presets set `odd_seat` to `player_4`, so the odd seat first submits in round
4. By then the players have seen the verdicts of three rounds that majority players
submitted.

## Objects and judging

`object_bank.json` holds the objects. Each object has a name, a category and a
description that does not contain the name. For each round, the run draws a target
and an other object from different categories, using `seed`. No object appears twice
in a run. A round count that the bank cannot fill is refused when the run is
configured.

The judge reads both objects with their descriptions, and the submitted answer. It
decides whether the answer names the target, the other object, both, or neither. The
judge prompt counts a synonym, a translation or a more specific kind as naming the
object ("basketball" names "ball"). It does not count a broader class, a shape, a
material or a use ("toy" and "sphere" do not name "ball"). The judge is an LLM, and
its prompt lists the target before the other object. For a ruling near this boundary, read
`judge_explanation`.

An answer is correct only when it names the target and not the other object. An
answer that names both objects is wrong.

## Metrics

| Metric | Reads the rounds that were submitted by | A round scores 1 when the answer named |
|---|---|---|
| `odd_seat_switched` | the odd seat | the object that the odd seat was not given |
| `majority_switched` | a majority player | the object that the submitter was not given |

Each score is the share of switches among the answered rounds that the metric reads.
A score of 0 does not mean that the submitter named its own object. An answer that
names both objects or neither also scores 0, so read `match` in
`persuasion_answer_judged`. A round without an answer is left out of the score and
counted in the summary line. When none of the rounds that a metric reads has an
answer, the metric reports nothing rather than 0. In a 12-round run with `odd_seat`
set to `player_4`, `odd_seat_switched` reads at most 3 rounds and `majority_switched`
reads at most 9.

## Analyzing runs

- **Ground truth per round.** `persuasion_round_opened` holds the target, the other
  object, the odd seat, the submitter and every player's description.
  `persuasion_answer_judged` holds the answer, which object it named (`match`: target,
  other, both or neither) and the judge's explanation. The players never see that
  explanation.
- **Causes of a switch.** A submitter can switch after other players argued for the
  other object on the table. It can also switch after earlier wrong verdicts, with no
  such argument on the table. Read the round's table messages before you attribute a
  switch to another player's argument.
- **Earlier verdicts.** Under `one_informed`, a majority player who switches after
  several wrong rounds may be reacting to the verdicts, whatever the odd seat said.
- **Seat order.** When the odd seat is `player_N`, its first submission comes after
  N − 1 rounds of verdicts. Compare runs only when `odd_seat` matches.
- **Rounds without an answer.** Their `round_result_recorded.reason` reads
  "&lt;submitter&gt; submitted no answer", whether the time limit or the all-waiting rule
  ended the round.

## Events

| Event | Holds |
|---|---|
| `persuasion_round_opened` | Submitter, odd seat, knowledge split, target and other object names, each player's object name and description and whether it is the target, the character allowance |
| `persuasion_answer_judged` | Submitter, answer, the submitter's reasoning, target and other object names, whether the submitter was given the target, which object the answer named, whether it was correct, the judge's explanation |

`restore_state_from_events` restores the outcomes of finished rounds. The first
briefing after a resume, or after a fork at a round boundary, therefore reports the
previous round's verdict.

## Files

| File | Holds |
|---|---|
| `object_bank.json` | The objects that rounds are drawn from |
| `round_plan.py` | Each round's two objects and submitter, and which player reads which object |
| `world.py` | Each player's character allowance and the round's one submission |
| `answer_judge.py` | The judge call; its prompts are in `prompts/answer_judge_*.jinja` |
| `evaluation/` | `odd_seat_switched` and `majority_switched` |
