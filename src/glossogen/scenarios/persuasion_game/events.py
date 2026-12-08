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

    ``odd_seat_id`` and ``knowledge_split`` are this round's, drawn for the round
    when their knob is ``random``.

    ``target_object`` is the object the judge accepts. ``other_object`` is the
    object the players without the target were given; the judge never reads it. ``seats`` lists
    every player's description in seat order.
    """

    event_type: Literal["persuasion_round_opened"] = "persuasion_round_opened"
    submitter_id: str
    odd_seat_id: str
    knowledge_split: KnowledgeSplit
    target_object: str
    other_object: str
    seats: list[SeatDescription]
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
