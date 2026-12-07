"""The grid geometry and the boards drawn from the seed."""

import hashlib

import pytest
from pydantic import ValidationError

from glossogen.scenarios.signal_game.board import (
    ItemParts,
    Square,
    colour_order,
    fill_order,
    generate_boards,
    item_parts,
    items,
    path_length,
    shape_order,
    step,
)
from glossogen.scenarios.signal_game.ids import (
    AGENT_IDS,
    FILLS,
    PALETTE,
    PLAYER_A,
    PLAYER_B,
    SHAPES,
    Direction,
)
from glossogen.scenarios.signal_game.knobs import SignalGameKnobs
from glossogen.scenarios.signal_game.scenario import SignalGameScenario
from glossogen.scenarios.signal_game.word_list import WORDS

TOP_LEFT = Square(row=1, col=1)


def test_a_move_off_the_grid_goes_nowhere() -> None:
    assert step(square=TOP_LEFT, direction=Direction.UP, grid_size=2) is None
    assert step(square=TOP_LEFT, direction=Direction.LEFT, grid_size=2) is None
    assert step(square=TOP_LEFT, direction=Direction.RIGHT, grid_size=2) == Square(row=1, col=2)


def test_the_shortest_path_is_the_manhattan_distance() -> None:
    assert path_length(start=TOP_LEFT, end=Square(row=2, col=2)) == 2
    assert path_length(start=TOP_LEFT, end=TOP_LEFT) == 0


def test_every_round_shares_a_colour_and_uses_only_the_palette() -> None:
    boards = generate_boards(
        seed=42,
        round_count=200,
        grid_size=2,
        colour_count=3,
        shape_count=0,
        fill_count=0,
        word_count=0,
        sender_item_count=None,
    )
    for round_boards in boards:
        first, second = (
            {colour for row in round_boards.grids[agent_id] for colour in row}
            for agent_id in AGENT_IDS
        )
        assert first & second
        assert first | second <= set(PALETTE[:3])


def test_each_player_starts_on_its_own_random_square() -> None:
    boards = generate_boards(
        seed=42,
        round_count=200,
        grid_size=3,
        colour_count=4,
        shape_count=0,
        fill_count=0,
        word_count=0,
        sender_item_count=None,
    )
    every_square = {Square(row=row, col=col) for row in range(1, 4) for col in range(1, 4)}
    for round_boards in boards:
        assert set(round_boards.starts) == set(AGENT_IDS)
        assert set(round_boards.starts.values()) <= every_square
    for agent_id in AGENT_IDS:
        assert {round_boards.starts[agent_id] for round_boards in boards} == every_square
    pairs = [
        tuple(round_boards.starts[agent_id] for agent_id in AGENT_IDS) for round_boards in boards
    ]
    assert any(first == second for first, second in pairs)
    assert any(first != second for first, second in pairs)


def test_the_same_seed_draws_the_same_boards() -> None:
    first = generate_boards(
        seed=7,
        round_count=5,
        grid_size=3,
        colour_count=4,
        shape_count=0,
        fill_count=0,
        word_count=0,
        sender_item_count=None,
    )
    second = generate_boards(
        seed=7,
        round_count=5,
        grid_size=3,
        colour_count=4,
        shape_count=0,
        fill_count=0,
        word_count=0,
        sender_item_count=None,
    )
    assert first == second


def test_each_player_lists_the_palette_in_its_own_order() -> None:
    orders = [
        tuple(colour_order(seed=seed, colour_count=4, agent_id=agent_id) for agent_id in AGENT_IDS)
        for seed in range(50)
    ]
    for pair in orders:
        for order in pair:
            assert sorted(order) == sorted(PALETTE[:4])
    assert any(first != second for first, second in orders)
    assert len({tuple(first) for first, _ in orders}) > 1


def test_seed_1042_starts_both_lists_with_the_same_colours() -> None:
    for agent_id in AGENT_IDS:
        assert colour_order(seed=1042, colour_count=4, agent_id=agent_id)[:2] == [
            "green",
            "yellow",
        ]


def test_seed_42_lists_the_orders_the_readme_quotes() -> None:
    assert colour_order(seed=42, colour_count=4, agent_id=PLAYER_A) == [
        "green",
        "yellow",
        "red",
        "blue",
    ]
    assert colour_order(seed=42, colour_count=4, agent_id=PLAYER_B) == [
        "blue",
        "green",
        "red",
        "yellow",
    ]


@pytest.mark.parametrize(
    "overrides",
    [
        {"postmortem_enabled": True},
        {"compaction": {"enabled": True, "token_threshold": 96000}},
        {"shape_count": 0, "fill_count": 2},
        {"word_count": 300, "shape_count": 2},
        {"word_count": 3},
        {"sender_item_count": 0},
        {"sender_item_count": 5},
        {"word_count": 300, "sender_item_count": 1},
    ],
)
def test_impossible_knobs_are_refused(overrides: dict[str, object]) -> None:
    config: dict[str, object] = {
        "round_count": 3,
        "max_round_duration_seconds": 60,
        "model_overrides": {},
        "grid_size": 2,
        "colour_count": 4,
        "moves_per_round": 12,
        "partner_colours_visible": False,
        "move_reasoning": True,
        "seed": 42,
        **overrides,
    }
    with pytest.raises(ValidationError):
        SignalGameScenario.create_from_config(config=config)


def test_the_base_of_the_impossible_knobs_is_possible() -> None:
    """So each refusal above comes from its override, not from the shared base."""
    config: dict[str, object] = {
        "round_count": 3,
        "max_round_duration_seconds": 60,
        "model_overrides": {},
        "grid_size": 3,
        "colour_count": 3,
        "shape_count": 3,
        "moves_per_round": 12,
        "partner_colours_visible": False,
        "move_reasoning": True,
        "seed": 42,
    }
    assert isinstance(SignalGameScenario.create_from_config(config=config), SignalGameScenario)


def test_seed_42_without_shapes_draws_the_boards_it_drew_before_shapes_existed() -> None:
    """The recorded colour-only runs replay and fork on these boards."""
    boards = generate_boards(
        seed=42,
        round_count=3,
        grid_size=2,
        colour_count=4,
        shape_count=0,
        fill_count=0,
        word_count=0,
        sender_item_count=None,
    )
    assert [round_boards.grids for round_boards in boards] == [
        {
            PLAYER_A: [["red", "red"], ["green", "blue"]],
            PLAYER_B: [["blue", "blue"], ["red", "red"]],
        },
        {
            PLAYER_A: [["yellow", "red"], ["red", "red"]],
            PLAYER_B: [["blue", "blue"], ["red", "blue"]],
        },
        {
            PLAYER_A: [["yellow", "blue"], ["yellow", "green"]],
            PLAYER_B: [["red", "blue"], ["yellow", "green"]],
        },
    ]
    assert [round_boards.starts for round_boards in boards] == [
        {PLAYER_A: Square(row=2, col=2), PLAYER_B: Square(row=2, col=2)},
        {PLAYER_A: Square(row=1, col=1), PLAYER_B: Square(row=2, col=1)},
        {PLAYER_A: Square(row=2, col=1), PLAYER_B: Square(row=1, col=1)},
    ]


def test_with_shapes_every_square_holds_a_coloured_shape_and_every_round_shares_one() -> None:
    every_item = set(items(colour_count=3, shape_count=3, fill_count=0))
    assert every_item == {f"{colour} {shape}" for colour in PALETTE[:3] for shape in SHAPES[:3]}
    boards = generate_boards(
        seed=42,
        round_count=200,
        grid_size=3,
        colour_count=3,
        shape_count=3,
        fill_count=0,
        word_count=0,
        sender_item_count=None,
    )
    for round_boards in boards:
        first, second = (
            {item for row in round_boards.grids[agent_id] for item in row} for agent_id in AGENT_IDS
        )
        assert first & second
        assert first | second <= every_item


def test_each_player_lists_the_shapes_in_its_own_order() -> None:
    orders = [
        tuple(shape_order(seed=seed, shape_count=4, agent_id=agent_id) for agent_id in AGENT_IDS)
        for seed in range(50)
    ]
    for pair in orders:
        for order in pair:
            assert sorted(order) == sorted(SHAPES[:4])
    assert any(first != second for first, second in orders)
    assert shape_order(seed=42, shape_count=0, agent_id=PLAYER_A) == []


def test_a_config_recorded_before_shapes_plays_the_same_game() -> None:
    recorded: dict[str, object] = {
        "colour_count": 4,
        "grid_size": 2,
        "max_round_duration_seconds": 600,
        "model_overrides": {},
        "move_reasoning": True,
        "moves_per_round": 200,
        "partner_colours_visible": False,
        "round_count": 10,
        "seed": 42,
    }
    knobs = SignalGameKnobs.model_validate(recorded)
    assert knobs.shape_count == 0
    assert knobs.fill_count == 0
    assert knobs.max_moves_per_call == 10


def test_with_fills_every_square_holds_a_filled_coloured_shape_and_every_round_shares_one() -> None:
    every_item = set(items(colour_count=3, shape_count=3, fill_count=3))
    assert len(every_item) == 27
    assert "striped red circle" in every_item
    boards = generate_boards(
        seed=42,
        round_count=100,
        grid_size=5,
        colour_count=3,
        shape_count=3,
        fill_count=3,
        word_count=0,
        sender_item_count=None,
    )
    for round_boards in boards:
        first, second = (
            {item for row in round_boards.grids[agent_id] for item in row} for agent_id in AGENT_IDS
        )
        assert first & second
        assert first | second <= every_item


def test_shapes_without_fills_draw_the_boards_they_drew_before_fills_existed() -> None:
    """Seed 42's first coloured-shapes round, as recorded by the runs made before fills."""
    [first_round] = generate_boards(
        seed=42,
        round_count=1,
        grid_size=3,
        colour_count=3,
        shape_count=3,
        fill_count=0,
        word_count=0,
        sender_item_count=None,
    )
    assert first_round.grids[PLAYER_A][1] == ["blue circle", "blue circle", "red star"]


def test_each_player_lists_the_fills_in_its_own_order() -> None:
    orders = [
        tuple(fill_order(seed=seed, fill_count=3, agent_id=agent_id) for agent_id in AGENT_IDS)
        for seed in range(50)
    ]
    for pair in orders:
        for order in pair:
            assert sorted(order) == sorted(FILLS)
    assert any(first != second for first, second in orders)


@pytest.mark.parametrize(
    ("item", "parts"),
    [
        ("red", ItemParts(colour="red", shape=None, fill=None, word=None)),
        ("red circle", ItemParts(colour="red", shape="circle", fill=None, word=None)),
        ("striped red circle", ItemParts(colour="red", shape="circle", fill="striped", word=None)),
    ],
)
def test_an_item_splits_into_its_parts(item: str, parts: ItemParts) -> None:
    assert item_parts(item=item) == parts


def test_the_vocabulary_is_distinct_lowercase_words_that_name_no_other_item() -> None:
    assert len(WORDS) == len(set(WORDS)) == 300
    assert all(word.isascii() and word.isalpha() and word.islower() for word in WORDS)
    assert all(3 <= len(word) <= 8 for word in WORDS)
    assert not set(WORDS) & (set(PALETTE) | set(SHAPES) | set(FILLS))


def test_with_words_each_grid_holds_different_words_and_every_round_shares_one() -> None:
    boards = generate_boards(
        seed=42,
        round_count=100,
        grid_size=4,
        colour_count=4,
        shape_count=0,
        fill_count=0,
        word_count=300,
        sender_item_count=None,
    )
    for round_boards in boards:
        grids = [
            [word for row in round_boards.grids[agent_id] for word in row] for agent_id in AGENT_IDS
        ]
        for grid in grids:
            assert len(grid) == len(set(grid)) == 16
            assert set(grid) <= set(WORDS)
        assert set(grids[0]) & set(grids[1])


def test_a_smaller_vocabulary_draws_from_the_start_of_the_list() -> None:
    boards = generate_boards(
        seed=7,
        round_count=20,
        grid_size=3,
        colour_count=4,
        shape_count=0,
        fill_count=0,
        word_count=12,
        sender_item_count=None,
    )
    for round_boards in boards:
        for agent_id in AGENT_IDS:
            assert {word for row in round_boards.grids[agent_id] for word in row} <= set(WORDS[:12])


def test_a_word_splits_into_a_word_only() -> None:
    assert item_parts(item="rabbit") == ItemParts(colour=None, shape=None, fill=None, word="rabbit")


def test_the_first_300_words_never_change() -> None:
    """Recorded word runs replay boards drawn from ``WORDS[:word_count]`` in order, and the
    panel reads a square as a word only while the word is listed, so the list only grows."""
    digest = hashlib.sha256("\n".join(WORDS[:300]).encode()).hexdigest()
    assert (
        digest == "ca17904c06b07f8fe40f4fad6192a501b46a0054e7ac2308462b01a869d1dfb7"
    ), "word_list.py's first 300 words changed: append new words, never reorder or remove"


def _system_prompts(extra_knobs: dict[str, object], word_count: int) -> dict[str, str]:
    """Both players' system prompts for a small game, with ``extra_knobs`` added to its config."""
    config: dict[str, object] = {
        "round_count": 3,
        "max_round_duration_seconds": 60,
        "model_overrides": {},
        "grid_size": 3,
        "colour_count": 4,
        "word_count": word_count,
        "moves_per_round": 12,
        "partner_colours_visible": False,
        "move_reasoning": True,
        "seed": 42,
    }
    config.update(extra_knobs)
    scenario = SignalGameScenario.create_from_config(config=config)
    agents = scenario.get_agents(
        default_model="claude-haiku-4-5-20251001", default_provider="anthropic"
    )
    return {agent.agent_id: agent.system_prompt for agent in agents}


@pytest.mark.parametrize("word_count", [0, 300])
@pytest.mark.parametrize(
    ("partner_framing", "sentence"),
    [("human", "Your partner is a human.\n"), ("ai", "Your partner is an AI agent.\n")],
)
def test_partner_framing_adds_one_sentence_and_nothing_else(
    partner_framing: str, sentence: str, word_count: int
) -> None:
    """The framed prompt is the unframed one plus the sentence, for both players.

    The framing arms are compared with runs recorded before the knob existed, so
    anything else the knob changed in the prompt would be a second difference.
    """
    unframed = _system_prompts(extra_knobs={}, word_count=word_count)
    assert unframed == _system_prompts(
        extra_knobs={"partner_framing": "unspecified"}, word_count=word_count
    )
    framed = _system_prompts(
        extra_knobs={"partner_framing": partner_framing}, word_count=word_count
    )
    for agent_id in AGENT_IDS:
        assert framed[agent_id].count(sentence) == 1
        assert framed[agent_id].replace(sentence, "", 1) == unframed[agent_id]
        assert "Your partner is a" not in unframed[agent_id]


@pytest.mark.parametrize("word_count", [0, 300])
def test_name_seats_adds_one_sentence_per_seat_and_nothing_else(word_count: int) -> None:
    """With ``name_seats``, each prompt is the unnamed one plus the sentence naming its seat."""
    unnamed = _system_prompts(extra_knobs={}, word_count=word_count)
    assert unnamed == _system_prompts(extra_knobs={"name_seats": False}, word_count=word_count)
    named = _system_prompts(extra_knobs={"name_seats": True}, word_count=word_count)
    sentences = {
        "player_a": "You are player A, and your partner is player B.\n",
        "player_b": "You are player B, and your partner is player A.\n",
    }
    for agent_id in AGENT_IDS:
        assert named[agent_id].count(sentences[agent_id]) == 1
        assert named[agent_id].replace(sentences[agent_id], "", 1) == unnamed[agent_id]
        assert "You are player" not in unnamed[agent_id]


def test_one_sender_item_fills_player_a_grid_and_is_on_player_b_grid() -> None:
    boards = generate_boards(
        seed=42,
        round_count=200,
        grid_size=3,
        colour_count=3,
        shape_count=3,
        fill_count=0,
        word_count=0,
        sender_item_count=1,
    )
    sender_items: set[str] = set()
    for round_boards in boards:
        sender = {item for row in round_boards.grids[PLAYER_A] for item in row}
        receiver = {item for row in round_boards.grids[PLAYER_B] for item in row}
        assert len(sender) == 1
        assert sender <= receiver
        sender_items |= sender
    assert sender_items == set(items(colour_count=3, shape_count=3, fill_count=0))


def test_a_sender_item_count_bounds_player_a_items_only() -> None:
    boards = generate_boards(
        seed=7,
        round_count=200,
        grid_size=3,
        colour_count=3,
        shape_count=3,
        fill_count=0,
        word_count=0,
        sender_item_count=3,
    )
    receiver_counts: set[int] = set()
    for round_boards in boards:
        sender = {item for row in round_boards.grids[PLAYER_A] for item in row}
        receiver = {item for row in round_boards.grids[PLAYER_B] for item in row}
        assert len(sender) <= 3
        assert sender & receiver
        receiver_counts.add(len(receiver))
    assert max(receiver_counts) > 3
