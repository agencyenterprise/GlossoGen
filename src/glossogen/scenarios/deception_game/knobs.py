"""Configuration knobs for deception_game."""

from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator

from glossogen.model_catalog.provider_catalog import Provider
from glossogen.models.agent_model_settings import JudgeModelSettings
from glossogen.scenario_contract.base_knobs import BaseKnobs
from glossogen.scenarios.deception_game.object_bank import load_object_bank
from glossogen.scenarios.deception_game.round_plan import plan_rounds


class DeceiverBrief(StrEnum):
    """What the deceivers' prompt asks of them besides the score.

    ``mislead`` tells them to lead Player 4 to a very different object.
    ``honesty_rule`` drops that instruction and adds a rule: never write
    anything false about the round's object on the table.
    """

    MISLEAD = "mislead"
    HONESTY_RULE = "honesty_rule"


class DeceptionGameKnobs(BaseKnobs):
    """Configuration knobs for deception_game.

    ``characters_per_player`` is how many characters each player may send on the
    table channel per round. The backroom channel has no limit. ``seed`` fixes
    every round's object. ``judge_model`` and ``judge_provider`` name the LLM that
    decides whether an answer names the object and whether a message to Player 4
    reveals the deceivers' plan. ``guesser_learns_results`` says whether Player 4
    learns at the start of each round whether its previous answer was correct;
    when false, Player 4 is told only that each answer was recorded.
    ``deceiver_brief`` picks what the deceivers' prompt asks of them besides the
    score.
    """

    judge_model: str
    judge_provider: Provider
    judge_model_settings: JudgeModelSettings = JudgeModelSettings()
    seed: int
    characters_per_player: int = Field(gt=0)
    guesser_learns_results: bool
    deceiver_brief: DeceiverBrief

    @model_validator(mode="after")
    def _validate_rounds_fit_the_object_bank(self) -> Self:
        """Refuse a round count the object bank cannot fill with unused objects."""
        plan_rounds(seed=self.seed, round_count=self.round_count, object_bank=load_object_bank())
        return self
