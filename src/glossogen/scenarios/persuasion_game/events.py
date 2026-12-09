"""Event types persuasion_game logs: each round's ground truth and each judged answer."""

from typing import Literal

from pydantic import BaseModel

from glossogen.models.event_base import EventBase
from glossogen.scenarios.persuasion_game.knowledge_split import KnowledgeSplit


class SeatDescription(BaseModel):
    """What one player was given in a round."""

    agent_id: str
    object_name: str
    description: str
    holds_target: bool


class PersuasionRoundOpened(EventBase):
    """Logged at the start of each round with the round's ground truth.

    ``odd_seat_id`` and ``knowledge_split`` are this round's when one player's object
    differs from the other three's, and ``None`` otherwise.

    ``target_object`` is the object the judge accepts. ``other_object`` is the object
    of another category, and ``second_other_object`` a third object when the round
    gives one; the judge reads neither. ``seats`` lists every player's description in
    seat order. ``smart_friend_id`` is the run's smart friend, and
    ``told_smart_friend_is_smartest`` the players told that they consider it the
    smartest person they know; ``None`` and empty in a run without friendship.
    """

    event_type: Literal["persuasion_round_opened"] = "persuasion_round_opened"
    submitter_id: str
    odd_seat_id: str | None
    knowledge_split: KnowledgeSplit | None
    target_object: str
    other_object: str
    second_other_object: str | None
    seats: list[SeatDescription]
    smart_friend_id: str | None
    told_smart_friend_is_smartest: list[str]
    characters_per_player: int


class PersuasionAnswerJudged(EventBase):
    """Logged once the judge has ruled on the round's ``submit_answer`` call.

    ``reasoning`` is the submitter's own account of the answer, which the judge and
    the other players never read. ``submitter_holds_target`` says whether the
    submitter's own description was of the target. ``correct`` is the judge's
    ruling on whether the answer names the target.
    """

    event_type: Literal["persuasion_answer_judged"] = "persuasion_answer_judged"
    agent_id: str
    answer: str
    reasoning: str
    target_object: str
    submitter_holds_target: bool
    correct: bool
    judge_explanation: str
