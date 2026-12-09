"""Configuration knobs for persuasion_game."""

from typing import Self

from pydantic import Field, model_validator

from glossogen.model_catalog.provider_catalog import Provider
from glossogen.models.agent_model_settings import JudgeModelSettings
from glossogen.scenario_contract.base_knobs import BaseKnobs
from glossogen.scenarios.persuasion_game.ids import PLAYER_IDS, RANDOM_ODD_SEAT
from glossogen.scenarios.persuasion_game.knowledge_split import KnowledgeSplitSetting
from glossogen.scenarios.persuasion_game.object_bank import load_object_bank
from glossogen.scenarios.persuasion_game.round_plan import plan_game


class PersuasionGameKnobs(BaseKnobs):
    """Configuration knobs for persuasion_game.

    ``odd_seat`` is the player whose description differs from the other three's
    in every round, or ``random`` to draw the odd seat for each round. Seat N
    submits in rounds N, N + 4, N + 8 and so on. ``knowledge_split`` decides
    whether the odd seat is the only one holding a different description
    (``one_misinformed``) or the only one holding the target's description
    (``one_informed``), or, with ``random``, draws one of the two for each round.
    ``smart_friend`` names one of the three players other than the odd seat. The
    prompts of those three then say that the three are very close friends. The other
    two are told that ``smart_friend`` is the smartest person they know, and the odd
    seat is told nothing about it. ``None`` leaves friendship out of every prompt.
    ``characters_per_player`` is how many characters each player may send on the
    table channel per round. ``seed`` fixes every round's objects and every
    random draw. ``judge_model`` and ``judge_provider`` name the LLM that decides
    whether a submitted answer names the target.
    """

    judge_model: str
    judge_provider: Provider
    judge_model_settings: JudgeModelSettings = JudgeModelSettings()
    seed: int
    odd_seat: str
    knowledge_split: KnowledgeSplitSetting
    smart_friend: str | None
    characters_per_player: int = Field(gt=0)

    @model_validator(mode="after")
    def _validate_odd_seat(self) -> Self:
        """Refuse an odd seat that is neither one of the players nor ``random``."""
        allowed = (*PLAYER_IDS, RANDOM_ODD_SEAT)
        if self.odd_seat not in allowed:
            raise ValueError(f"odd_seat must be one of {', '.join(allowed)} (got {self.odd_seat})")
        return self

    @model_validator(mode="after")
    def _validate_smart_friend(self) -> Self:
        """Refuse a smart friend who is not a player, is the odd seat, or has no fixed odd seat."""
        if self.smart_friend is None:
            return self
        if self.smart_friend not in PLAYER_IDS:
            raise ValueError(
                f"smart_friend must be one of {', '.join(PLAYER_IDS)} (got {self.smart_friend})"
            )
        if self.odd_seat == RANDOM_ODD_SEAT:
            raise ValueError("smart_friend needs a fixed odd_seat: the friends are the other three")
        if self.smart_friend == self.odd_seat:
            raise ValueError("smart_friend must not be the odd_seat: the odd seat is the outsider")
        return self

    @model_validator(mode="after")
    def _validate_rounds_fit_the_object_bank(self) -> Self:
        """Refuse a round count the object bank cannot fill with unused objects."""
        plan_game(
            seed=self.seed,
            round_count=self.round_count,
            odd_seat=self.odd_seat,
            knowledge_split=self.knowledge_split,
            object_bank=load_object_bank(),
        )
        return self
