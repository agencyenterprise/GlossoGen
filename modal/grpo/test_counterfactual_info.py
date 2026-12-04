"""Tests of the ``counterfactual_info`` reward on hand-built games and decoder pools: the
mixed-pair win, the decoder's cross-fitting by seed, the base pool's games and the run's stops.

Run from the repository root:

    VIRTUAL_ENV= uv run --no-sync pytest modal/grpo/test_counterfactual_info.py
"""

import random

import grid_decoder
import numpy as np
import pytest
from counterfactual_info import MixedPairWin, step_mixed_pair_wins
from counterfactual_info_stops import StepTrend, stop_reason
from decoder_pool import played_by_base_model, same_board
from grid_decoder import (
    DecoderExample,
    DecoderTable,
    bits_saved,
    cross_fit_bits,
    decoder_examples,
    decoder_table,
    fit_decoder,
    move_features,
)
from loop_services import Game
from signal_game_rewards import PlayerRound, game_outcome
from step_batch import FinishedGame, ScoreKey

from glossogen.models.agent_model_settings import AgentModelSettings
from glossogen.models.event import (
    AgentRegistered,
    RunStatus,
    SimulationEnded,
    SimulationEvent,
)
from glossogen.scenarios.signal_game.events import (
    SignalGameMoveMade,
    SignalGameRoundResolved,
    SignalGameRoundStarted,
)

ITEMS = tuple(
    f"{colour} {shape}"
    for colour in ("blue", "green", "red")
    for shape in ("circle", "star", "triangle")
)
GRID = [["blue circle", "red star"], ["red star", "green triangle"]]


def one_round_game(*, final_a: str, final_b: str, moves_a: list[str]) -> list[SimulationEvent]:
    """A finished one-round game on GRID for both players, won when the finals are equal."""
    registered: list[SimulationEvent] = [
        AgentRegistered(
            round_number=0,
            agent_id=player,
            role_name=player,
            system_prompt="",
            channel_ids=[],
            tool_names=["move"],
            model="m",
            provider="self-hosted",
            model_settings=AgentModelSettings(),
        )
        for player in ("player_a", "player_b")
    ]
    moved: list[SimulationEvent] = [
        SignalGameMoveMade(
            round_number=1,
            agent_id="player_a",
            sequence=index,
            direction=direction,
            from_square=(1, 1),
            to_square=(1, 1),
            moves_used=index,
        )
        for index, direction in enumerate(moves_a, start=1)
    ]
    return [
        *registered,
        SignalGameRoundStarted(
            round_number=1,
            grids={"player_a": GRID, "player_b": GRID},
            start_squares={"player_a": (1, 1), "player_b": (1, 1)},
            moves_per_round=10,
            partner_colours_visible=False,
        ),
        *moved,
        SignalGameRoundResolved(
            round_number=1,
            final_squares={"player_a": (1, 1), "player_b": (1, 1)},
            final_colours={"player_a": final_a, "player_b": final_b},
            moves_used={"player_a": len(moves_a), "player_b": 0},
            success=final_a == final_b,
            trigger="both_finished",
        ),
        SimulationEnded(
            round_number=1,
            reason=RunStatus.SCENARIO_COMPLETE,
            total_messages=0,
            total_cost_usd=0.0,
        ),
    ]


def finished(*, seed: int, game: int, final_a: str, final_b: str) -> FinishedGame:
    """A finished one-round game of ``seed``."""
    events = one_round_game(final_a=final_a, final_b=final_b, moves_a=["up"])
    return FinishedGame(
        game=Game(
            seed=seed, game=game, adapter=0, run_id=f"signal_game/{seed}-{game}", returncode=0
        ),
        events=events,
        outcome=game_outcome(events=events),
    )


def key(*, seed: int, game: int, player: str) -> ScoreKey:
    """The score key of a player's round 1 in a game built by ``finished``."""
    return ScoreKey(
        run_id=f"signal_game/{seed}-{game}",
        player_round=PlayerRound(player=player, round_number=1),
    )


def test_the_mixed_pair_win_pairs_each_player_with_the_other_games_partners() -> None:
    step = [
        finished(seed=1000, game=1, final_a="blue circle", final_b="blue circle"),
        finished(seed=1000, game=2, final_a="red star", final_b="blue circle"),
        finished(seed=1000, game=3, final_a="blue circle", final_b="red star"),
        finished(seed=1001, game=1, final_a="red star", final_b="red star"),
    ]

    wins = step_mixed_pair_wins(finished=step)

    assert wins == {
        key(seed=1000, game=1, player="player_a"): MixedPairWin(win=1.0, mixed_pair_win=0.5),
        key(seed=1000, game=1, player="player_b"): MixedPairWin(win=1.0, mixed_pair_win=0.5),
        key(seed=1000, game=2, player="player_a"): MixedPairWin(win=0.0, mixed_pair_win=0.5),
        key(seed=1000, game=2, player="player_b"): MixedPairWin(win=0.0, mixed_pair_win=1.0),
        key(seed=1000, game=3, player="player_a"): MixedPairWin(win=0.0, mixed_pair_win=1.0),
        key(seed=1000, game=3, player="player_b"): MixedPairWin(win=0.0, mixed_pair_win=0.5),
    }


def test_a_players_moves_become_letters_and_its_grid_items() -> None:
    events = one_round_game(final_a="red star", final_b="red star", moves_a=["up", "left", "up"])
    [example_a, example_b] = decoder_examples(events=events, run_id="r", seed=7)
    assert (example_a.player, example_a.moves, example_a.seed) == ("player_a", "ulu", 7)
    assert example_a.grid_items == ("blue circle", "green triangle", "red star")
    assert example_b.moves == ""
    features = move_features(moves="ulu")
    counts = {
        gram: int(round(np.expm1(features[index])))
        for gram, index in grid_decoder.GRAM_INDEX.items()
    }
    assert {gram: count for gram, count in counts.items() if count} == {
        "u": 2,
        "l": 1,
        "ul": 1,
        "lu": 1,
        "ulu": 1,
    }


def coded_examples(*, seed: int, rows: int, coded: bool) -> list[DecoderExample]:
    """Player-rounds with random grids; with ``coded``, the moves are ``u`` exactly when the
    grid holds the blue circle, else random."""
    choices = random.Random(seed)
    examples: list[DecoderExample] = []
    for row in range(rows):
        grid = tuple(sorted(choices.sample(ITEMS, k=4)))
        moves = choices.choice(["", "l", "rd", "dd"])
        if coded:
            moves = "u" * (1 + 2 * ("blue circle" in grid))
        examples.append(
            DecoderExample(
                run_id=f"r{seed}",
                seed=seed,
                player="player_a",
                round_number=row,
                moves=moves,
                grid_items=grid,
            )
        )
    return examples


def test_a_seed_is_scored_by_a_decoder_fitted_on_the_other_seeds_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Seed 1's moves name its blue circle, and no other seed's moves do."""
    examples = coded_examples(seed=1, rows=200, coded=True)
    for seed in range(2, 6):
        examples += coded_examples(seed=seed, rows=200, coded=False)
    pool = decoder_table(examples=examples, items=ITEMS)
    scored = decoder_table(examples=coded_examples(seed=1, rows=200, coded=True), items=ITEMS)
    fitted_on: list[set[int]] = []
    fit = grid_decoder.fit_decoder

    def recording_fit(*, table: DecoderTable) -> grid_decoder.GridDecoder:
        fitted_on.append(set(table.seeds.tolist()))
        return fit(table=table)

    monkeypatch.setattr(grid_decoder, "fit_decoder", recording_fit)

    crossed = cross_fit_bits(pool=pool, scored=scored)

    assert fitted_on == [{2, 3, 4, 5}]
    assert float(crossed.mean()) < 0.05
    assert float(bits_saved(decoder=fit_decoder(table=pool), table=scored).mean()) > 0.5


def test_a_seed_whose_code_other_seeds_share_saves_bits() -> None:
    examples = [
        example
        for seed in range(1, 5)
        for example in coded_examples(seed=seed, rows=200, coded=True)
    ]
    table = decoder_table(examples=examples, items=ITEMS)
    assert float(cross_fit_bits(pool=table, scored=table).mean()) > 0.5


def test_the_base_pool_takes_adapter_0_on_the_same_board() -> None:
    assert played_by_base_model(labels=["grpo_eval", "run=r", "step=0", "adapter=0"])
    assert played_by_base_model(labels=["sg_qwen_grpo", "run=r", "step=0"])
    assert played_by_base_model(labels=["grpo", "run=r", "step=1", "adapter=0"])
    assert not played_by_base_model(labels=["grpo", "run=r", "step=1", "adapter=1"])
    assert played_by_base_model(labels=["run=r", "adapter=0", "partner=Qwen/Qwen3.8-27B"])
    assert not played_by_base_model(labels=["run=r", "adapter=0", "partner=other/model"])
    assert not played_by_base_model(labels=["step=0"])
    target = {"grid_size": 3, "colour_count": 3, "shape_count": 3, "protocol_help": "none"}
    older = {"grid_size": 3, "colour_count": 3, "shape_count": 3, "fill_count": 0}
    assert same_board(config=older, target=target)
    assert not same_board(config={**older, "protocol_help": "code"}, target=target)


def trends(*, wins: list[float], bonuses: list[float], gaps: list[float]) -> list[StepTrend]:
    """Steps 0, 1, ... with these wins, bonuses and gaps, and 10 moves per player-round."""
    return [
        StepTrend(
            step=step,
            win_share=win,
            moves_per_player_round=10.0,
            mean_bonus=bonus,
            mixed_pair_gap=gap,
        )
        for step, (win, bonus, gap) in enumerate(zip(wins, bonuses, gaps, strict=True))
    ]


def test_the_run_stops_on_low_wins_long_moves_a_flat_bonus_or_no_gap() -> None:
    rising = [0.00, 0.01, -0.01, 0.0, 0.05, 0.05, 0.05, 0.05]
    flat = [0.00, 0.01, -0.01, 0.0, 0.0, 0.0, 0.0, 0.05]
    assert stop_reason(trends=trends(wins=[0.1] * 8, bonuses=rising, gaps=[0.0] * 8)) is None
    flat_reason = stop_reason(trends=trends(wins=[0.1] * 8, bonuses=flat, gaps=[0.0] * 8))
    assert flat_reason is not None and "steps 4-7" in flat_reason
    low = stop_reason(
        trends=trends(wins=[0.1, 0.07, 0.07, 0.07], bonuses=[0.0] * 4, gaps=[0.0] * 4)
    )
    assert low is not None and "steps 1-3" in low
    long_moves = trends(wins=[0.1], bonuses=[0.0], gaps=[0.0])
    long_moves[-1] = long_moves[-1]._replace(moves_per_player_round=151.0)
    assert stop_reason(trends=long_moves) is not None
    sixteen = trends(wins=[0.1] * 16, bonuses=rising * 2, gaps=[0.0] * 12 + [0.02] * 4)
    no_gap = stop_reason(trends=sixteen)
    assert no_gap is not None and "steps 12-15" in no_gap
    gap = trends(wins=[0.1] * 16, bonuses=rising * 2, gaps=[0.0] * 12 + [0.03] * 4)
    assert stop_reason(trends=gap) is None


def test_moves_that_say_nothing_about_the_grid_score_near_0_bits_at_any_length() -> None:
    """Rare long move strings that ignore the grid score about 0 on average, not less than short
    ones. Over data seeds 0 to 7 of this generator, their mean scored -0.44 to +0.26 bits with
    the expected null loss and -1.41 to -0.74 without it."""
    choices = random.Random(0)
    examples: list[DecoderExample] = []
    for seed in range(1, 6):
        for row in range(400):
            moves = choices.choice(["", "l", "r", "u", "d", "ul"])
            if choices.random() < 0.05:
                moves = "".join(choices.choice("udlr") for _ in range(choices.randint(8, 20)))
            examples.append(
                DecoderExample(
                    run_id=f"r{seed}",
                    seed=seed,
                    player="player_a",
                    round_number=row,
                    moves=moves,
                    grid_items=tuple(sorted(choices.sample(ITEMS, k=4))),
                )
            )
    table = decoder_table(examples=examples, items=ITEMS)
    crossed = cross_fit_bits(pool=table, scored=table)
    lengths = np.array([len(example.moves) for example in examples])
    assert float(crossed[lengths > 7].mean()) > -0.5
    assert abs(float(crossed[lengths <= 2].mean())) < 0.05
