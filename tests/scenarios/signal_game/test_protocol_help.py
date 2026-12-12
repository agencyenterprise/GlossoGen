"""The ``protocol_help`` knob's instructions in the players' system prompts."""

import pytest
from pydantic import ValidationError

from glossogen.scenarios.signal_game.ids import AGENT_IDS, PLAYER_A, PLAYER_B
from glossogen.scenarios.signal_game.scenario import SignalGameScenario

CODE_LEVELS = ["code", "code_and_roles", "code_and_one_item", "code_roles_and_example"]


def _config(protocol_help: str | None, item_knobs: dict[str, int]) -> dict[str, object]:
    """A small game's config, with ``protocol_help`` left out when None."""
    config: dict[str, object] = {
        "round_count": 3,
        "max_round_duration_seconds": 60,
        "model_overrides": {},
        "grid_size": 3,
        "colour_count": 3,
        "moves_per_round": 200,
        "partner_colours_visible": False,
        "move_reasoning": True,
        "seed": 42,
        **item_knobs,
    }
    if protocol_help is not None:
        config["protocol_help"] = protocol_help
    return config


def _system_prompts(protocol_help: str | None, item_knobs: dict[str, int]) -> dict[str, str]:
    """Both players' system prompts for a small game."""
    scenario = SignalGameScenario.create_from_config(
        config=_config(protocol_help=protocol_help, item_knobs=item_knobs)
    )
    agents = scenario.get_agents(
        default_model="claude-haiku-4-5-20251001", default_provider="anthropic"
    )
    return {agent.agent_id: agent.system_prompt for agent in agents}


SHAPES_3X3 = {"shape_count": 3}


def test_none_leaves_the_prompt_as_a_config_without_the_knob_renders_it() -> None:
    assert _system_prompts(protocol_help="none", item_knobs=SHAPES_3X3) == _system_prompts(
        protocol_help=None, item_knobs=SHAPES_3X3
    )


@pytest.mark.parametrize("protocol_help", ["hint", *CODE_LEVELS])
def test_each_level_appends_its_instructions_and_changes_nothing_else(
    protocol_help: str,
) -> None:
    """The help arms are compared with runs without help, so the rest of the prompt
    has to be the same text."""
    plain = _system_prompts(protocol_help="none", item_knobs=SHAPES_3X3)
    helped = _system_prompts(protocol_help=protocol_help, item_knobs=SHAPES_3X3)
    for agent_id in AGENT_IDS:
        assert helped[agent_id].startswith(plain[agent_id] + "\n\n")
        assert len(helped[agent_id]) > len(plain[agent_id]) + 2


def test_both_players_get_the_same_numbers_although_their_lists_differ() -> None:
    prompts = _system_prompts(protocol_help="code", item_knobs=SHAPES_3X3)
    numbers = "Colours: blue = 1, green = 2, red = 3.\nShapes: circle = 1, star = 2, triangle = 3."
    assert numbers in prompts[PLAYER_A]
    assert numbers in prompts[PLAYER_B]
    assert prompts[PLAYER_A] != prompts[PLAYER_B]


@pytest.mark.parametrize("protocol_help", CODE_LEVELS)
def test_only_the_role_levels_say_who_sends(protocol_help: str) -> None:
    prompts = _system_prompts(protocol_help=protocol_help, item_knobs=SHAPES_3X3)
    with_roles = protocol_help in ("code_and_roles", "code_roles_and_example")
    assert ("You send first, and your partner answers." in prompts[PLAYER_A]) == with_roles
    assert ("Your partner sends first, and you answer." in prompts[PLAYER_B]) == with_roles
    assert "You send first" not in prompts[PLAYER_B]
    assert "Your partner sends first" not in prompts[PLAYER_A]


def test_the_one_item_level_has_player_a_send_one_item_and_player_b_read_it() -> None:
    prompts = _system_prompts(protocol_help="code_and_one_item", item_knobs=SHAPES_3X3)
    assert "Send it once." in prompts[PLAYER_A]
    assert "do not wait for an answer" in prompts[PLAYER_A]
    assert "Your partner sends, and you read." in prompts[PLAYER_B]
    assert "Send it once." not in prompts[PLAYER_B]
    assert "Your partner sends, and you read." not in prompts[PLAYER_A]


def test_the_example_spells_its_coloured_shapes_in_the_code() -> None:
    """Red is colour 3 and circle shape 1; blue is colour 1 and triangle shape 3."""
    prompt = _system_prompts(protocol_help="code_roles_and_example", item_knobs=SHAPES_3X3)[
        PLAYER_A
    ]
    assert (
        "red circle as 3 vertical bounces and 1 horizontal bounce: "
        + ("up, down, up, down, up, down, left, right.")
        in prompt
    )
    assert (
        "blue triangle as 1 vertical bounce and 3 horizontal bounces: "
        + ("up, down, left, right, left, right, left, right.")
        in prompt
    )


def test_the_hint_is_allowed_with_words() -> None:
    prompts = _system_prompts(protocol_help="hint", item_knobs={"word_count": 300})
    assert "your moves can carry a code" in prompts[PLAYER_A]


@pytest.mark.parametrize("protocol_help", CODE_LEVELS)
@pytest.mark.parametrize(
    "item_knobs",
    [{}, {"word_count": 300}, {"shape_count": 3, "fill_count": 2}],
)
def test_the_code_is_refused_for_items_other_than_coloured_shapes(
    protocol_help: str, item_knobs: dict[str, int]
) -> None:
    with pytest.raises(ValidationError):
        SignalGameScenario.create_from_config(
            config=_config(protocol_help=protocol_help, item_knobs=item_knobs)
        )
