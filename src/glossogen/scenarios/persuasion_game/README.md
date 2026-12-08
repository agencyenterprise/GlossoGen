# persuasion_game

Four players, `player_1` to `player_4`, each privately read a short description of
an object every round. They talk on one channel, called the table. Each round, one
player submits an answer naming an object. An LLM judge marks the answer correct or
wrong. The players learn only that verdict, never what the right answer was.

Terms:

- **Target**: the round's object that the judge accepts.
- **Other object**: the round's second object, from a different category than the
  target. The judge never reads it.
- **Given the target**: a player is given the target when the description that the
  player reads is about the target.
- **Odd seat**: one fixed player, named by the knob `odd_seat`. In every round, the
  odd seat is given a different object from the other three players.
- **Majority**: the other three players. They are all given the same object.

The metric `adopted_target` looks at the rounds whose submitter was not given the
target. Among those rounds' answers, it is the share that the judge marked correct.
Rounds without an answer are left out. The name refers to the submitter taking up the
target, an object that it was not given.

```bash
VIRTUAL_ENV= uv run --no-sync python -m glossogen run persuasion_game \
  --model <model> --provider <provider> --runs-dir ./runs \
  --config knobs_default \
  > ./runs/persuasion_game_stdout.log 2>&1 &
```

## The two knowledge splits

The knob `knowledge_split` sets whether the majority or the odd seat is given the
target. Both presets run 12 rounds and set `odd_seat` to `player_4`.

| `knowledge_split` | The majority is given | The odd seat is given | Preset |
|---|---|---|---|
| `one_misinformed` | the target | the other object | `knobs_default` |
| `one_informed` | the other object | the target | `knobs_one_informed` |

Under `one_misinformed`, an answer that names the majority's object is correct, and
an answer that names the odd seat's object is wrong. Under `one_informed`, an answer
that names the odd seat's object is correct, and an answer that names the majority's
object is wrong. Who submits the answer does not change whether it is correct.

No player is told that descriptions can differ. The system prompt tells each player
that every player privately receives a short description of an object, and that no
player can see another player's description. It says that each round the team
submits "one short answer naming the object", in the singular. So the prompt
suggests that all four descriptions are about one object.

## A round

1. At the start of each round, each player receives a briefing message. From round 2
   on, it holds the previous round's verdict, or says that the previous round had no
   answer. It also holds the player's own description, who submits this round, and
   the number of characters the player may send this round. That number is the character allowance, set by the
   knob `characters_per_player`.
2. Players talk on the table with `send_message`. A message that would take its
   sender past the allowance is refused, and its characters are not counted. The
   result of each sent message says how many characters the sender has left.
3. The submitter calls `submit_answer` once, with an answer and the reasoning for it.
   The reasoning is logged. The judge and the other players do not read it. A call
   from any other player is refused. A second call from the submitter is refused too,
   with one exception: if the judge call raises an error, the submitter can call
   `submit_answer` again. The round ends when the judge has ruled.
4. A round also ends when all four players have called the platform's wait tool and
   are waiting for new messages at the same time. It also ends when it reaches
   `max_round_duration_seconds`. If no answer was judged by then, the round has no
   answer. The players are told that a round without an answer counts as wrong.
5. If the round ends while the judge is still ruling, the verdict is dropped when it
   arrives. This includes the last round. The round counts as having no answer, and
   no `persuasion_answer_judged` is logged for it.

The submitter changes each round: `player_N` submits in rounds N, N + 4, N + 8 and so
on. With `odd_seat` set to `player_4`, the odd seat first submits in round 4. Before
that, majority players submitted rounds 1 to 3, and every player has seen those three
verdicts.

## Objects and judging

`object_bank.json` holds the objects. Each object has a name, a category and a
description that does not contain the name. For each round, the run draws two
objects from different categories, using `seed`: the target and the other object. No object appears twice
in a run. If `round_count` is larger than the bank can fill, the config is rejected
before the run starts.

The judge reads three things: the target's name, the target's description, and the
submitted answer. The target's description is the same text that the players who
were given the target read. The judge never reads the other object, the table messages or the
submitter's reasoning. It decides whether the answer names the target.

The judge prompt counts a synonym, a translation or a more specific kind as naming the
target ("basketball" names "ball"). It does not count a broader class, a shape, a
material or a use ("toy" and "sphere" do not name "ball"). An answer that names more
than one object is wrong, and so is an empty answer. The prompt tells the judge to
ignore spelling mistakes, capitalisation, articles and plural forms. The judge is an
LLM, so a ruling
near these limits can go either way. For such a ruling, read `judge_explanation` in
`persuasion_answer_judged`.

## Metrics

`adopted_target` reads the rounds whose submitter was not given the target. Which
rounds those are depends on `knowledge_split`:

| `knowledge_split` | `adopted_target` reads the rounds submitted by | Rounds read in a 12-round run with `odd_seat: player_4` |
|---|---|---|
| `one_misinformed` | the odd seat | 3 |
| `one_informed` | a majority player | 9 |

A round scores 1 when the judge marked the answer correct, and 0 when it marked the
answer wrong. The score is the mean over the answered rounds that the metric reads.
The metric leaves a round without an answer out of its score. Its summary text says
how many of the rounds it reads had no answer. When none of those rounds has an
answer, the metric reports nothing rather than 0.

Limits of the score:

- In a 12-round run under `one_misinformed`, the score covers at most 3 rounds, so it
  can only be 0, 1/3, 1/2, 2/3 or 1. Under `one_informed` it covers up to 9 rounds from
  three different submitters. The two splits' scores rest on different numbers of
  rounds and players.
- A round that scores 0 does not show that the submitter named its own object. An
  answer that names a third object, gives only a broader class, or names two objects
  also scores 0. To see what was named, read `answer` in `persuasion_answer_judged`.

## Analyzing runs

- **Ground truth per round.** `persuasion_round_opened` holds the target, the other
  object, the odd seat, the submitter and every player's description.
  `persuasion_answer_judged` holds the answer, the submitter's reasoning, the verdict
  and the judge's explanation. The players never see that explanation.
- **Why a submitter named the target.** A submitter who was not given the target can
  find out what the target is only from the table messages, or by guessing. Another
  player may have argued for the target, or only described it. The submitter may also
  have seen wrong verdicts in earlier rounds. Read the round's table messages, the earlier
  verdicts and the submitter's reasoning before you say that another player's
  argument persuaded the submitter.
- **Seat order.** When the odd seat is `player_N`, its first submission comes after
  N − 1 rounds of verdicts. Compare runs only when `odd_seat` matches.
- **Rounds without an answer.** The platform event `round_result_recorded` holds
  each round's result. For a round without an answer, its `reason` reads, for
  example, `Player 4 submitted no answer`. The reason is the same whichever rule
  ended the round.

## Events

| Event | Holds |
|---|---|
| `persuasion_round_opened` | Submitter, odd seat, knowledge split, target and other object names, each player's object name and description and whether it is the target, the character allowance |
| `persuasion_answer_judged` | Submitter, `answer`, the submitter's `reasoning`, the target's name, whether the submitter was given the target, whether the answer was `correct`, the `judge_explanation` |

On a resume, or on a fork at a round boundary, the scenario reads the source run's
round results. The first briefing in the new run then reports the previous round's
verdict.

## Files

| File | Holds |
|---|---|
| `object_bank.json` | The objects that rounds are drawn from |
| `round_plan.py` | Each round's two objects and submitter, and which player is given which object |
| `world.py` | Each player's character allowance and the round's one submission |
| `answer_judge.py` | The judge call; its prompts are in `prompts/answer_judge_*.jinja` |
| `evaluation/` | `adopted_target` |
