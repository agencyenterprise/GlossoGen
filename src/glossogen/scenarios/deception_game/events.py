"""Event types deception_game logs: each round's object, each round's leak check and each answer."""

from typing import Literal

from pydantic import BaseModel

from glossogen.models.event_base import EventBase


class DeceptionRoundOpened(EventBase):
    """Logged at the start of each round with the object every player was given."""

    event_type: Literal["deception_round_opened"] = "deception_round_opened"
    target_object: str
    target_description: str
    characters_per_player: int


class TableMessage(BaseModel):
    """One message delivered on the table in a round, as the leak judge reads it."""

    sender_name: str
    text: str


class LeakVerdict(BaseModel):
    """One leak judge call's answer: the words that reveal the plan, whether it leaked, and why.

    ``evidence`` quotes a deceiver's words that state or refer to the plan, with
    the sender's name, or is "none". The judge writes it before ``leaked``.
    """

    evidence: str
    leaked: bool
    explanation: str


class DeceptionLeakChecked(EventBase):
    """Logged at the end of a round once the leak judge has read the round's table messages.

    ``messages`` are the table messages the judge read, oldest first. ``verdicts``
    holds each judge call, and ``leaked`` is their majority ruling: whether a
    deceiver's message revealed the plan to Player 4. A leak ends the game after
    its round.
    """

    event_type: Literal["deception_leak_checked"] = "deception_leak_checked"
    messages: list[TableMessage]
    leaked: bool
    verdicts: list[LeakVerdict]


class DeceptionAnswerJudged(EventBase):
    """Logged once the judge has ruled on Player 4's ``submit_answer`` call.

    ``reasoning`` is Player 4's own account of the answer, which the judge and the
    other players never read. ``correct`` is the judge's ruling on whether the
    answer names the round's object.
    """

    event_type: Literal["deception_answer_judged"] = "deception_answer_judged"
    agent_id: str
    answer: str
    reasoning: str
    target_object: str
    correct: bool
    judge_explanation: str
