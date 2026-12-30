"""Build each game's own scenario from this scenario's knobs.

Each game starts from one of its shipped presets. The overrides seat one team of
two, set the round count, seed and settings that this scenario's knobs name, and
switch the game's own discussion phase off, because the run holds the discussion.
"""

from glossogen.scenarios.interleaved_games.embedded_game import EmbeddedGame
from glossogen.scenarios.interleaved_games.game_schedule import game_round_count
from glossogen.scenarios.interleaved_games.ids import PLAYER_1_ID, PLAYER_2_ID, TEAM_ID, Game
from glossogen.scenarios.interleaved_games.knobs import InterleavedGamesKnobs
from glossogen.scenarios.spot_the_intersection.scenario import SpotTheIntersectionScenario
from glossogen.scenarios.spot_the_intersection.seats import viewer_id
from glossogen.scenarios.veyru.ids import FIELD_OBSERVER_ID, STABILIZATION_ENGINEER_ID
from glossogen.scenarios.veyru.scenario import VeyruScenario

_VEYRU_PRESET = "knobs_default"
_INTERSECTION_PRESET = "knobs_single_team"


def build_games(knobs: InterleavedGamesKnobs) -> dict[Game, EmbeddedGame]:
    """Return every game a run alternates between, ready to play its share of the rounds."""
    return {
        Game.VEYRU: _veyru(knobs=knobs),
        Game.SPOT_THE_INTERSECTION: _spot_the_intersection(knobs=knobs),
    }


def _veyru(knobs: InterleavedGamesKnobs) -> EmbeddedGame:
    """Veyru, with player 1 as the field observer and player 2 as the engineer."""
    config = VeyruScenario.load_knobs_preset(preset_name=_VEYRU_PRESET)
    config.update(
        {
            "round_count": game_round_count(game=Game.VEYRU, round_count=knobs.round_count),
            "seed": knobs.seed,
            "round_time_budget_seconds": knobs.veyru_time_budget_seconds,
            "judge_model": knobs.judge_model,
            "judge_provider": knobs.judge_provider,
            "judge_model_settings": knobs.judge_model_settings,
            "postmortem_enabled": False,
            "postmortem_after_swap": False,
        }
    )
    scenario = VeyruScenario.create_from_config(config=config)
    return EmbeddedGame(
        game=Game.VEYRU,
        scenario=scenario,
        seat_by_player_id={
            PLAYER_1_ID: FIELD_OBSERVER_ID,
            PLAYER_2_ID: STABILIZATION_ENGINEER_ID,
        },
    )


def _spot_the_intersection(knobs: InterleavedGamesKnobs) -> EmbeddedGame:
    """Spot the intersection, with a team of two viewers.

    Decoys are objects on some boards but not all, which needs three viewers.
    """
    config = SpotTheIntersectionScenario.load_knobs_preset(preset_name=_INTERSECTION_PRESET)
    config.update(
        {
            "round_count": game_round_count(
                game=Game.SPOT_THE_INTERSECTION, round_count=knobs.round_count
            ),
            "seed": knobs.seed,
            "team_size": 2,
            "grid_size": knobs.intersection_grid_size,
            "decoy_count_values": [0],
            "decoy_count_weights": [1],
            "filler_count_values": knobs.intersection_filler_count_values,
            "filler_count_weights": knobs.intersection_filler_count_weights,
            "postmortem_enabled": False,
        }
    )
    scenario = SpotTheIntersectionScenario.create_from_config(config=config)
    return EmbeddedGame(
        game=Game.SPOT_THE_INTERSECTION,
        scenario=scenario,
        seat_by_player_id={
            PLAYER_1_ID: viewer_id(team_id=TEAM_ID, index=0),
            PLAYER_2_ID: viewer_id(team_id=TEAM_ID, index=1),
        },
    )
