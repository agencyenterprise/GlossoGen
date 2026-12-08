"""Configuration knobs for persuasion_game."""

from typing import Self

from pydantic import Field, model_validator

from glossogen.model_catalog.provider_catalog import Provider
from glossogen.models.agent_model_settings import JudgeModelSettings
from glossogen.scenario_contract.base_knobs import BaseKnobs
from glossogen.scenarios.persuasion_game.ids import PLAYER_IDS
from glossogen.scenarios.persuasion_game.knowledge_split import KnowledgeSplit
from glossogen.scenarios.persuasion_game.object_bank import load_object_bank
from glossogen.scenarios.persuasion_game.round_plan import plan_game


class PersuasionGameKnobs(BaseKnobs):
    """Configuration knobs for persuasion_game.

    ``odd_seat`` is the player whose description differs from the other three's
    in every round. Seat N submits in rounds N, N + 4, N + 8 and so on.
    ``knowledge_split`` decides whether the odd seat is the only one holding a
    different description (``one_misinformed``) or the only one holding the
    target's description (``one_informed``). ``characters_per_player`` is how many
    characters each player may send on the table channel per round. ``seed`` fixes
    every round's objects. ``judge_model`` and ``judge_provider`` name the LLM
    that decides which object a submitted answer names.
    """

    judge_model: str
    judge_provider: Provider
    judge_model_settings: JudgeModelSettings = JudgeModelSettings()
    seed: int
    odd_seat: str
    knowledge_split: KnowledgeSplit
    characters_per_player: int = Field(gt=0)

    @model_validator(mode="after")
    def _validate_odd_seat(self) -> Self:
        """Refuse an odd seat that is not one of the players."""
        if self.odd_seat not in PLAYER_IDS:
            raise ValueError(
                f"odd_seat must be one of {', '.join(PLAYER_IDS)} (got {self.odd_seat})"
            )
        return self

    @model_validator(mode="after")
    def _validate_rounds_fit_the_object_bank(self) -> Self:
        """Refuse a round count the object bank cannot fill with unused objects."""
        plan_game(
            seed=self.seed,
            round_count=self.round_count,
            odd_seat_id=self.odd_seat,
            knowledge_split=self.knowledge_split,
            object_bank=load_object_bank(),
        )
        return self
