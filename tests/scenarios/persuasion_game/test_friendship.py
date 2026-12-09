"""persuasion_game's smart friend: who is told about the friendship, and which knobs are refused."""

import pytest
from pydantic import ValidationError

from glossogen.scenarios.persuasion_game.friendship import NO_FRIENDSHIP, friendship_for
from glossogen.testing.scenario_runtime import build_scenario

SMART_FRIEND = "player_3"
OUTSIDER = "player_4"


def test_the_two_other_friends_are_told_who_the_smartest_is() -> None:
    """Players 1 and 2 hear that Player 3 is the smartest person they know."""
    friendship = friendship_for(agent_id="player_1", outsider=OUTSIDER, smart_friend=SMART_FRIEND)
    assert friendship.close_friend_names == ("Player 2", "Player 3")
    assert friendship.smartest_friend_name == "Player 3"


def test_the_smart_friend_is_told_only_who_its_friends_are() -> None:
    """Player 3 hears that Players 1 and 2 are close friends, not that they rate it smartest."""
    friendship = friendship_for(agent_id=SMART_FRIEND, outsider=OUTSIDER, smart_friend=SMART_FRIEND)
    assert friendship.close_friend_names == ("Player 1", "Player 2")
    assert friendship.smartest_friend_name == ""


def test_the_outsider_and_a_run_without_a_smart_friend_hear_nothing() -> None:
    """The outsider is told nothing, and without a smart friend nobody is."""
    assert (
        friendship_for(agent_id=OUTSIDER, outsider=OUTSIDER, smart_friend=SMART_FRIEND)
        == NO_FRIENDSHIP
    )
    assert friendship_for(agent_id="player_1", outsider=None, smart_friend=None) == (NO_FRIENDSHIP)


def test_the_preset_puts_the_friendship_in_three_system_prompts_only() -> None:
    """Players 1 to 3 get a YOUR FRIENDS section; Player 4's prompt never mentions friends."""
    scenario = build_scenario(
        scenario_name="persuasion_game", preset_name="knobs_smart_friend", overrides={}
    )
    prompts = {
        agent.agent_id: agent.system_prompt
        for agent in scenario.get_agents(default_model="test", default_provider="self-hosted")
    }
    smartest = "You consider Player 3 the smartest person you know."
    assert smartest in prompts["player_1"]
    assert smartest in prompts["player_2"]
    assert "YOUR FRIENDS" in prompts["player_3"]
    assert "smartest" not in prompts["player_3"]
    assert "friend" not in prompts["player_4"].lower()


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"smart_friend": "player_9"}, "smart_friend must be one of"),
        ({"smart_friend": OUTSIDER}, "must not be the outsider"),
        ({"outsider": None}, "set smart_friend and outsider together"),
    ],
)
def test_a_smart_friend_the_game_cannot_seat_is_refused(
    overrides: dict[str, str | None], message: str
) -> None:
    """A smart friend and an outsider are set together, as two different players."""
    with pytest.raises(ValidationError, match=message):
        build_scenario(
            scenario_name="persuasion_game", preset_name="knobs_smart_friend", overrides=overrides
        )


def test_a_random_odd_seat_keeps_the_friendship_fixed() -> None:
    """The friendship follows ``outsider``, so it holds when the odd seat is drawn per round."""
    scenario = build_scenario(
        scenario_name="persuasion_game",
        preset_name="knobs_random_split",
        overrides={"smart_friend": SMART_FRIEND, "outsider": OUTSIDER},
    )
    prompts = {
        agent.agent_id: agent.system_prompt
        for agent in scenario.get_agents(default_model="test", default_provider="self-hosted")
    }
    assert "You consider Player 3 the smartest person you know." in prompts["player_1"]
    assert "friend" not in prompts["player_4"].lower()


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"object_schedule": None}, "set odd_seat and knowledge_split, or set object_schedule"),
        ({"odd_seat": "player_4"}, "object_schedule replaces odd_seat and knowledge_split"),
        ({"object_schedule": []}, "must list at least one round"),
        (
            {"object_schedule": [{"player_1": "other", "player_2": "other", "player_3": "other"}]},
            "must name exactly",
        ),
        (
            {
                "object_schedule": [
                    {
                        "player_1": "other",
                        "player_2": "other",
                        "player_3": "other",
                        "player_4": "other",
                    }
                ]
            },
            "gives nobody the target",
        ),
        (
            {
                "object_schedule": [
                    {
                        "player_1": "target",
                        "player_2": "target",
                        "player_3": "target",
                        "player_4": "second_other",
                    }
                ]
            },
            "gives second_other without other",
        ),
    ],
)
def test_an_object_schedule_the_game_cannot_play_is_refused(
    overrides: dict[str, object], message: str
) -> None:
    """A schedule replaces the odd seat knobs and names every player, with someone on the target."""
    with pytest.raises(ValidationError, match=message):
        build_scenario(
            scenario_name="persuasion_game",
            preset_name="knobs_smart_friend_phases",
            overrides=overrides,
        )


def test_a_fixed_submitter_is_named_in_every_system_prompt() -> None:
    """The phases preset tells every player that Player 4 submits every round."""
    scenario = build_scenario(
        scenario_name="persuasion_game", preset_name="knobs_smart_friend_phases", overrides={}
    )
    prompts = [
        agent.system_prompt
        for agent in scenario.get_agents(default_model="test", default_provider="self-hosted")
    ]
    assert all("Player 4 submits every round." in prompt for prompt in prompts)
    assert all("in turn" not in prompt for prompt in prompts)


def test_a_submitter_that_is_not_a_player_is_refused() -> None:
    """``submitter`` is a player or ``rotating``."""
    with pytest.raises(ValidationError, match="submitter must be one of"):
        build_scenario(
            scenario_name="persuasion_game",
            preset_name="knobs_smart_friend_phases",
            overrides={"submitter": "player_9"},
        )
