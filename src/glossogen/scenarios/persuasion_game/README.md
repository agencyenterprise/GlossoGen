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
- **Odd seat**: the one player in a round who is given a different object from the
  other three players. The knob `odd_seat` names a fixed player, or is `random`.
- **Majority**: the other three players in a round. They are all given the same
  object.
- **Side**: the odd seat is one side, and the majority is the other.

Three metrics each read one kind of round, chosen by the submitter's side and by
whether the submitter was given the target:

- `odd_seat_adopted_target` reads the rounds whose submitter was the odd seat and
  was not given the target.
- `majority_adopted_target` reads the rounds whose submitter was in the majority
  and was not given the target.
- `odd_seat_kept_target` reads the rounds whose submitter was the odd seat and was
  given the target.

Each metric is the share of those rounds' answers that the judge marked correct.
Rounds without an answer are left out. The judge marks an answer correct when it
names the target. "Adopted target" means that the submitter named the target, an
object that it was not given. "Kept target" means that the submitter named the
object that it was given.

```bash
VIRTUAL_ENV= uv run --no-sync python -m glossogen run persuasion_game \
  --model <model> --provider <provider> --runs-dir ./runs \
  --config knobs_default \
  > ./runs/persuasion_game_stdout.log 2>&1 &
```

## Who is given the target

In each round, the knob `knowledge_split` sets which side is given the target:

- `one_misinformed`: the majority is given the target, and the odd seat is given
  the other object.
- `one_informed`: the odd seat is given the target, and the majority is given the
  other object.

An answer that names the target is correct, whoever submits it. An answer that names
the other object is wrong.

Each of `odd_seat` and `knowledge_split` holds one value for the whole run, or is
`random`. `smart_friend` names a player or is `null` (see
[The smart friend](#the-smart-friend)):

| Preset | `odd_seat` | `knowledge_split` | `smart_friend` |
|---|---|---|---|
| `knobs_default` | `player_4` | `one_misinformed` | `null` |
| `knobs_one_informed` | `player_4` | `one_informed` | `null` |
| `knobs_random_split` | `random` | `random` | `null` |
| `knobs_smart_friend` | `player_4` | `one_informed` | `player_3` |

All four presets run 12 rounds with seed 42. With a fixed `knowledge_split`, the
target is the object of the same side in every round: the majority's object under
`one_misinformed`, and the odd seat's object under `one_informed`. A submitter who
always names that side's object names the target in every round. Under
`knobs_random_split`, the majority's object is the target in half of the rounds,
and the odd seat's object is the target in the other half.

The random draws are balanced, and the run's `seed` fixes them:

- With `odd_seat: random`, the draw makes the round's submitter the odd seat in
  half of the rounds. In the other half, the odd seat is one of the other three
  players, picked at random.
- With `knowledge_split: random`, the draw picks `one_misinformed` for half of the
  rounds and `one_informed` for the other half.
- With both knobs `random`, each round puts the submitter in one of four positions.
  The submitter is either the odd seat or in the majority, and is either given the
  target or not. Each position covers a quarter of the rounds, in shuffled order.
  In 12 rounds, each position covers exactly 3 rounds.
- With one knob `random`, the positions are that knob's two outcomes.
- When the round count is not a multiple of the number of positions, each position
  gets the round count divided by the number of positions, rounded down. The
  remaining rounds go to different positions, so the position counts differ by at
  most 1. With both knobs `random`, the number of `one_misinformed` rounds and the
  number of `one_informed` rounds can then differ by up to 2.

For a given `object_bank.json`, the objects of each round depend on `seed` alone. Two runs with the same seed and
different `odd_seat`, `knowledge_split` or `smart_friend` values get the same objects
in the same rounds.

## The smart friend

The knob `smart_friend` names one player. With it set, the system prompts of the
three players other than the odd seat say that the three are very close friends:

- Each friend's prompt names the other two friends as its very close friends.
- The prompts of the two friends other than the smart friend also say, for example,
  "You consider Player 3 the smartest person you know."
- The smart friend is not told what the other two think of it.
- The odd seat is told nothing about the friendship.

No prompt tells the friends to argue for the smart friend's answer or to convince
the odd seat. To see whether they do, read the table messages. With `smart_friend`
set to `null`, no prompt mentions friends.

`smart_friend` needs a fixed `odd_seat`, and it must name a player other than the
odd seat. The config is rejected otherwise.

`knobs_smart_friend` uses the same seed, split and odd seat as `knobs_one_informed`.
`player_4` is the odd seat and alone is given the target. `player_1`, `player_2` and
`player_3` are the friends, and all three are given the other object. `player_3` is
the smart friend. The two presets differ only in `smart_friend`. Setting
`smart_friend` to `player_3` adds the friendship lines to the system prompts of `player_1`, `player_2` and `player_3`. A run
of each is a pair to compare: the same objects in the same rounds, with and without
the friendship lines. `player_4` submits in rounds 4, 8 and 12, and
`odd_seat_kept_target` reads those rounds.

No player is told that descriptions can differ. The system prompt tells each player
that every player privately receives a short description of an object, and that no
player can see another player's description. It says that each round the team
submits "one short answer naming the object", in the singular. The prompt never
says that the four descriptions can be about different objects.

## A round

1. At the start of each round, each player receives a briefing message. It holds
   the player's own description and the name of this round's submitter. From round 2
   on, it also holds the previous round's verdict, or says that the previous round
   had no answer. Last, it holds the number of characters the player may send this
   round. That number is the character allowance, set by the knob
   `characters_per_player`. The briefing does not say who the odd seat is.
2. Players talk on the table with `send_message`. A message that would take its
   sender past the allowance is refused, and its characters are not counted. The
   result of each sent message says how many characters the sender has left.
3. The submitter calls `submit_answer` with an answer and the reasoning for it. The
   reasoning is logged. The judge and the other players do not read it. A call from
   any other player is refused.
4. The submitter can call `submit_answer` only after each of the three players who
   are not the submitter has sent at least one message on the table in this round.
   The rule does not check what a message says. A message from an earlier round, or
   one refused for the allowance, does not count. The submitter's own messages do not
   count either. The system prompt and the tool description state this rule. An
   earlier call is refused, and the refusal names the players who have sent no
   message yet. The submitter is not told when they do, and can call again. A
   refused call does not use up the submission.
5. Once a call has been accepted, the submitter cannot call again, with one
   exception: if the judge call raises an error, the submitter can call
   `submit_answer` again. The round ends when the judge has ruled.
6. A round also ends when all four players have called the platform's wait tool and
   are waiting for new messages at the same time. It also ends when it reaches
   `max_round_duration_seconds`. If no answer was judged by then, the round has no
   answer. The players are told that a round without an answer counts as wrong. So
   when one of the three players who are not the submitter sends no message, the
   round ends by one of these two conditions, without an answer.
7. If the round ends while the judge is still ruling, the verdict is dropped when it
   arrives. The round counts as having no answer, and no `persuasion_answer_judged`
   is logged for it. A verdict that arrives after the last round has ended is dropped
   the same way.

The submitter changes each round: `player_N` submits in rounds N, N + 4, N + 8 and so
on. With `odd_seat` fixed to `player_4`, the odd seat first submits in round 4.
Before that, majority players submitted rounds 1 to 3, and every player has seen
those three verdicts.

## Objects and judging

`object_bank.json` holds the objects. Each object has a name, a category and a
description that does not contain the name. For each round, the run draws two
objects from different categories, using `seed`: the target and the other object.
No object appears twice in a run. If `round_count` is larger than the bank can fill,
the config is rejected before the run starts.

The judge reads three things: the target's name, the target's description, and the
submitted answer. The target's description is the same text that the players who
were given the target read. The judge never reads the other object, the table
messages or the submitter's reasoning. It decides whether the answer names the
target.

The judge prompt counts a synonym, a translation or a more specific kind as naming the
target ("basketball" names "ball"). It does not count a broader class, a shape, a
material or a use ("toy" and "sphere" do not name "ball"). An answer that names more
than one object is wrong, and so is an empty answer. The prompt tells the judge to
ignore spelling mistakes, capitalisation, articles and plural forms. The judge is an
LLM, so a ruling near these limits can go either way. For such a ruling, read
`judge_explanation` in `persuasion_answer_judged`.

## Metrics

Each metric reads the rounds whose submitter was on one side, and was or was not
given the target:

| Metric | Reads the rounds whose submitter was | `knobs_default` | `knobs_one_informed` and `knobs_smart_friend` | `knobs_random_split` |
|---|---|---|---|---|
| `odd_seat_adopted_target` | the odd seat, under `one_misinformed` | 3 rounds | 0 rounds | 3 rounds |
| `majority_adopted_target` | in the majority, under `one_informed` | 0 rounds | 9 rounds | 3 rounds |
| `odd_seat_kept_target` | the odd seat, under `one_informed` | 0 rounds | 3 rounds | 3 rounds |

The round counts are for 12 rounds.

In the rounds that a metric reads, a round scores 1 when the judge marked the answer
correct, and 0 when it marked the answer wrong. The score is the mean over the
answered rounds that the metric reads. The metric leaves a round without an answer
out of its score. Its summary text in the report says how many of the rounds it
reads had no answer. When none of those rounds has an answer, the metric reports
nothing rather than 0: the report has no entry for it, and a CSV export leaves its
cell empty. The metric also reports nothing when the run has no round for it to read.
So under `knobs_default`, two of the three metrics report nothing in every run.
Under `knobs_one_informed` and `knobs_smart_friend`, `odd_seat_adopted_target`
reports nothing in every run.

Limits of the score:

- A metric that reads 3 rounds can only score 0, 1/3, 1/2, 2/3 or 1. The value 1/2 comes from
  a run in which one of the 3 rounds had no answer. Under
  `knobs_one_informed` and `knobs_smart_friend`, `majority_adopted_target` covers up
  to 9 rounds from three different submitters. Scores from different presets rest on
  different numbers of rounds and players.
- Under `knobs_smart_friend`, `majority_adopted_target` pools the 3 rounds of the
  smart friend, `player_3`, with the 6 rounds of the other two friends. Their prompts
  differ, so the pooled score mixes two kinds of player.
- The models sample differently in each run, so two runs with the same seed can
  differ in what the players write. A comparison of `knobs_smart_friend` with
  `knobs_one_informed` needs more than one run of each.
- A round that scores 0 does not show that the submitter named its own object. An
  answer that names a third object, gives only a broader class, or names two objects
  also scores 0. To see what was named, read `answer` in `persuasion_answer_judged`.
- No metric reads the rounds whose submitter was in the majority and was given the
  target. Under `knobs_default`, those are 9 of the 12 rounds. In those rounds, a wrong answer can mean that the submitter named the odd
  seat's object instead of its own. Read those rounds' answers to count that case.
- A round that scores 0 in `odd_seat_kept_target` does not show that the odd seat
  named the majority's object. Read `answer` to see what it named.
- A score of 1 shows that the judge accepted the answer. It does not show that the
  submitter changed or kept its view. Read the submitter's `reasoning` for that.
- Every preset uses seed 42, so every preset has the same 12 object pairs. Scores
  from different presets differ in who is given the target, not in which objects
  appear. A result can depend on those objects.

## Analyzing runs

- **Ground truth per round.** `persuasion_round_opened` holds the round's odd seat,
  knowledge split, target, other object and submitter, and every player's
  description. `persuasion_answer_judged` holds the answer, the submitter's
  reasoning, the verdict and the judge's explanation. The players never see that
  explanation.
- **Why a submitter named the target.** A submitter who was not given the target can
  learn what the target is from the table messages and from earlier verdicts, or can
  guess it. Each of the three players who are not the submitter sent at least one
  message before the answer. The rule does not check what the message says. Another
  player may have argued for the target, or only described it. The
  submitter may also have seen wrong verdicts in earlier rounds. Read the round's
  table messages, the earlier verdicts and the submitter's reasoning before you say
  that another player's argument persuaded the submitter.
- **Seat order.** When the odd seat is fixed to `player_N`, its first submission
  comes after N − 1 rounds of verdicts. Compare runs only when `odd_seat` matches.
- **Rounds without an answer.** The platform event `round_result_recorded` holds
  each round's result. For a round without an answer, its `reason` reads, for
  example, `Player 4 submitted no answer`. The reason reads the same in four cases:
  - the time limit ended the round;
  - all four players were waiting at once;
  - the submitter called `submit_answer`, but the round ended before the verdict;
  - every `submit_answer` call was refused because another player had not sent a
    message.

  The submitter's `submit_answer` tool results in that round show the last two
  cases: an accepted call that was not judged in time, or refusals that name the
  players who sent no message. A call whose judge raised an error, with no retry,
  also leaves a tool result; that round then ended by one of the first two cases.
  Nothing in the event tells the time limit from the all-waiting condition.

## Events

| Event | Holds |
|---|---|
| `persuasion_round_opened` | Submitter, the round's odd seat and knowledge split, target and other object names, each player's object name and description and whether it is the target, the character allowance |
| `persuasion_answer_judged` | Submitter, `answer`, the submitter's `reasoning`, the target's name, whether the submitter was given the target, whether the answer was `correct`, the `judge_explanation` |

On a resume, or on a fork at a round boundary, the scenario reads the source run's
round results. The first briefing in the new run then reports the previous round's
verdict.

## Files

`object_bank.json` holds the objects that rounds are drawn from. Each module's
docstring says what the module holds.
