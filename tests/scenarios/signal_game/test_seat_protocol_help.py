"""The ``seat_protocol_help`` knob: one ``protocol_help`` level per seat."""

import pytest
from pydantic import ValidationError

from glossogen.scenarios.signal_game.ids import PLAYER_A, PLAYER_B
from glossogen.scenarios.signal_game.scenario import SignalGameScenario


def _config(
    protocol_help: str, seat_protocol_help: dict[str, str], shape_count: int
) -> dict[str, object]:
    """A small game's config."""
    return {
        "round_count": 3,
        "max_round_duration_seconds": 60,
        "model_overrides": {},
        "grid_size": 3,
        "colour_count": 3,
        "shape_count": shape_count,
        "moves_per_round": 200,
        "partner_colours_visible": False,
        "move_reasoning": True,
        "seed": 42,
        "protocol_help": protocol_help,
        "seat_protocol_help": seat_protocol_help,
    }


def _system_prompts(config: dict[str, object]) -> dict[str, str]:
    """Both players' system prompts."""
    scenario = SignalGameScenario.create_from_config(config=config)
    agents = scenario.get_agents(
        default_model="claude-haiku-4-5-20251001", default_provider="anthropic"
    )
    return {agent.agent_id: agent.system_prompt for agent in agents}


def test_each_seat_gets_the_prompt_of_its_own_level() -> None:
    mixed = _system_prompts(
        config=_config(
            protocol_help="none", seat_protocol_help={PLAYER_A: "code_and_roles"}, shape_count=3
        )
    )
    coded = _system_prompts(
        config=_config(protocol_help="code_and_roles", seat_protocol_help={}, shape_count=3)
    )
    plain = _system_prompts(
        config=_config(protocol_help="none", seat_protocol_help={}, shape_count=3)
    )
    assert mixed[PLAYER_A] == coded[PLAYER_A]
    assert mixed[PLAYER_B] == plain[PLAYER_B]


def test_a_seat_level_replaces_protocol_help_for_that_seat_only() -> None:
    mixed = _system_prompts(
        config=_config(
            protocol_help="code_and_roles", seat_protocol_help={PLAYER_B: "none"}, shape_count=3
        )
    )
    coded = _system_prompts(
        config=_config(protocol_help="code_and_roles", seat_protocol_help={}, shape_count=3)
    )
    plain = _system_prompts(
        config=_config(protocol_help="none", seat_protocol_help={}, shape_count=3)
    )
    assert mixed[PLAYER_A] == coded[PLAYER_A]
    assert mixed[PLAYER_B] == plain[PLAYER_B]


def test_an_unknown_seat_is_refused() -> None:
    with pytest.raises(ValidationError, match="seat_protocol_help names"):
        SignalGameScenario.create_from_config(
            config=_config(
                protocol_help="none", seat_protocol_help={"player_c": "code"}, shape_count=3
            )
        )


def test_a_seat_code_level_needs_coloured_shapes() -> None:
    with pytest.raises(ValidationError, match="need coloured shapes"):
        SignalGameScenario.create_from_config(
            config=_config(
                protocol_help="none", seat_protocol_help={PLAYER_A: "code"}, shape_count=0
            )
        )
