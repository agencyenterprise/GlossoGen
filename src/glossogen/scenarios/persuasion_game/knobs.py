"""Configuration knobs for persuasion_game."""

from typing import Self

from pydantic import Field, model_validator

from glossogen.model_catalog.provider_catalog import Provider
from glossogen.models.agent_model_settings import JudgeModelSettings
from glossogen.scenario_contract.base_knobs import BaseKnobs
from glossogen.scenarios.persuasion_game.held_object import HeldObject
from glossogen.scenarios.persuasion_game.ids import (
    PLAYER_IDS,
    RANDOM_ODD_SEAT,
    ROTATING_SUBMITTER,
)
from glossogen.scenarios.persuasion_game.knowledge_split import KnowledgeSplitSetting
from glossogen.scenarios.persuasion_game.object_bank import load_object_bank
from glossogen.scenarios.persuasion_game.round_plan import plan_game


class PersuasionGameKnobs(BaseKnobs):
    """Configuration knobs for persuasion_game.

    Who is given which object is set one of two ways. ``odd_seat`` and
    ``knowledge_split`` give one player, the odd seat, a different object from the
    other three. ``odd_seat`` names the player, or is ``random`` to draw it for each
    round. ``knowledge_split`` decides whether the odd seat is the only one without
    the target (``one_misinformed``) or the only one with it (``one_informed``), or,
    with ``random``, draws one of the two for each round. ``object_schedule``
    instead lists, for each round, every player's object; the list repeats until
    the last round. Exactly one of the two ways is set, and the other is ``None``.

    ``submitter`` names the player who submits every round, or is ``rotating``: seat
    N then submits in rounds N, N + 4, N + 8 and so on. ``smart_friend`` and
    ``outsider`` name two different players, or are both ``None``. When set, the
    prompts of the three players other than ``outsider`` say that the three are very
    close friends, and the two who are not ``smart_friend`` are told that they
    consider ``smart_friend`` the smartest person they know. ``outsider`` is told
    nothing about it. ``characters_per_player`` is how many characters each player
    may send on the table channel per round. ``seed`` fixes every round's objects
    and every random draw. ``judge_model`` and ``judge_provider`` name the LLM that
    decides whether a submitted answer names the target.
    """

    judge_model: str
    judge_provider: Provider
    judge_model_settings: JudgeModelSettings = JudgeModelSettings()
    seed: int
    odd_seat: str | None
    knowledge_split: KnowledgeSplitSetting | None
    object_schedule: list[dict[str, HeldObject]] | None
    smart_friend: str | None
    outsider: str | None
    submitter: str
    characters_per_player: int = Field(gt=0)

    @model_validator(mode="after")
    def _validate_submitter(self) -> Self:
        """Refuse a submitter that is neither one of the players nor ``rotating``."""
        allowed = (*PLAYER_IDS, ROTATING_SUBMITTER)
        if self.submitter not in allowed:
            raise ValueError(
                f"submitter must be one of {', '.join(allowed)} (got {self.submitter})"
            )
        return self

    @model_validator(mode="after")
    def _validate_object_assignment(self) -> Self:
        """Require either an odd seat and a split, or a schedule, and check what is set."""
        if self.object_schedule is None:
            if self.odd_seat is None or self.knowledge_split is None:
                raise ValueError("set odd_seat and knowledge_split, or set object_schedule")
            allowed = (*PLAYER_IDS, RANDOM_ODD_SEAT)
            if self.odd_seat not in allowed:
                raise ValueError(
                    f"odd_seat must be one of {', '.join(allowed)} (got {self.odd_seat})"
                )
            return self
        if self.odd_seat is not None or self.knowledge_split is not None:
            raise ValueError("object_schedule replaces odd_seat and knowledge_split: set them null")
        if not self.object_schedule:
            raise ValueError("object_schedule must list at least one round")
        for index, holdings in enumerate(self.object_schedule, start=1):
            _check_scheduled_round(index=index, holdings=holdings)
        return self

    @model_validator(mode="after")
    def _validate_friendship(self) -> Self:
        """Require ``smart_friend`` and ``outsider`` together, as two different players."""
        if self.smart_friend is None and self.outsider is None:
            return self
        if self.smart_friend is None or self.outsider is None:
            raise ValueError("set smart_friend and outsider together, or neither")
        for knob, value in (("smart_friend", self.smart_friend), ("outsider", self.outsider)):
            if value not in PLAYER_IDS:
                raise ValueError(f"{knob} must be one of {', '.join(PLAYER_IDS)} (got {value})")
        if self.smart_friend == self.outsider:
            raise ValueError("smart_friend must not be the outsider")
        return self

    @model_validator(mode="after")
    def _validate_rounds_fit_the_object_bank(self) -> Self:
        """Refuse a round count the object bank cannot fill with unused objects."""
        plan_game(
            seed=self.seed,
            round_count=self.round_count,
            odd_seat=self.odd_seat,
            knowledge_split=self.knowledge_split,
            object_schedule=self.object_schedule,
            submitter=self.submitter,
            object_bank=load_object_bank(),
        )
        return self


def _check_scheduled_round(index: int, holdings: dict[str, HeldObject]) -> None:
    """Refuse a schedule round that misses a player, gives no target, or a lone second other."""
    if set(holdings) != set(PLAYER_IDS):
        raise ValueError(f"object_schedule round {index} must name exactly {', '.join(PLAYER_IDS)}")
    held = set(holdings.values())
    if HeldObject.TARGET not in held:
        raise ValueError(f"object_schedule round {index} gives nobody the target")
    if HeldObject.SECOND_OTHER in held and HeldObject.OTHER not in held:
        raise ValueError(f"object_schedule round {index} gives second_other without other")
