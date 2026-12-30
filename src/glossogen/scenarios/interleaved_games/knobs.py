"""Configuration knobs for the interleaved_games scenario."""

from typing import Self

from pydantic import Field, model_validator

from glossogen.model_catalog.provider_catalog import Provider
from glossogen.models.agent_model_settings import JudgeModelSettings
from glossogen.scenario_contract.base_knobs import BaseKnobs
from glossogen.scenarios.interleaved_games.ids import GAME_ORDER


class InterleavedGamesKnobs(BaseKnobs):
    """Knobs for a run that alternates veyru and spot_the_intersection rounds.

    ``round_count`` counts the rounds of both games together, so 30 plays 15 of
    each. ``seed`` generates both games' rounds. A game's k-th round is the round
    k that the game's own scenario generates from the same seed and settings.

    ``veyru_time_budget_seconds`` is the characters a Veyru survives, as in
    veyru's ``round_time_budget_seconds``. ``intersection_grid_size`` and the
    ``intersection_filler_count_*`` pair are spot_the_intersection's
    ``grid_size`` and ``filler_count_*``. The ``judge_*`` knobs name the LLM that
    judges stabilization actions; spot_the_intersection needs no judge.
    """

    seed: int
    judge_model: str
    judge_provider: Provider
    judge_model_settings: JudgeModelSettings = JudgeModelSettings()
    veyru_time_budget_seconds: int = Field(gt=0)
    intersection_grid_size: int
    intersection_filler_count_values: list[int]
    intersection_filler_count_weights: list[int]

    @model_validator(mode="after")
    def _validate_every_game_is_played(self) -> Self:
        if self.round_count < len(GAME_ORDER):
            raise ValueError(
                f"round_count must be >= {len(GAME_ORDER)} so that every game is played "
                f"(got {self.round_count})"
            )
        return self

    @model_validator(mode="after")
    def _validate_unsupported_platform_knobs(self) -> Self:
        if self.scheduled_events:
            raise ValueError("interleaved_games does not support scheduled_events")
        if self.channel_noise_level > 0:
            raise ValueError("interleaved_games does not support channel noise")
        return self
