"""What a metric returns from ``compute``.

A ``Measurement`` is numeric rather than a verdict: one scalar ``score``, a
``score_unit`` naming what the number counts, and optional per-round and
per-agent observations. The unit matters because scores are not comparable
across metrics; one counts rounds, another averages nats per token.

A metric may return several, which is how a multi-team scenario reports one
result per team.
"""

import logging

from pydantic import BaseModel, Field, FiniteFloat

logger = logging.getLogger(__name__)


class RoundNote(BaseModel):
    """One observation returned by an LLM judge for a round."""

    round_number: int = Field(
        description="The round number where the observation was made.",
    )
    note: str = Field(
        description="What the judge specifically observed in this round, with examples.",
    )


class RoundObservation(BaseModel):
    """One round's structured contribution to a Measurement.

    A metric emits exactly one RoundObservation for each round it judged,
    including a round where it found nothing: that round carries the metric's
    no-finding value (``0.0`` for a flag or a count). A round the metric did not
    judge, such as a round with no messages for a message-size metric, has no
    observation, because missing is not zero.
    """

    round_number: int
    value: FiniteFloat
    note: str


class AgentObservation(BaseModel):
    """One agent's contribution to a Measurement.

    Used only when an agent-level breakdown is meaningful (e.g.
    content_filter_refusal per agent). Empty list otherwise.
    """

    agent_id: str
    value: FiniteFloat
    note: str


class Measurement(BaseModel):
    """Numeric measurement result for a single metric applied to a run.

    ``score`` is the metric's overall scalar (mean, fraction, count, ...).
    ``score_unit`` is a free-form human-readable label describing what
    ``score`` represents. ``summary`` is a one-line rollup.
    ``per_round`` and ``per_agent`` carry structured breakdowns that
    downstream tools can plot or filter without re-parsing strings.
    ``per_round`` holds one observation per judged round, with no round number
    repeated, so its length is the number of rounds behind ``score``.
    """

    metric_name: str
    score: FiniteFloat
    score_unit: str
    summary: str
    per_round: list[RoundObservation]
    per_agent: list[AgentObservation]


def flag_judged_rounds(
    *, judged_rounds: list[int], notes: list[RoundNote], no_finding_note: str
) -> list[RoundObservation]:
    """One observation per judged round: ``1.0`` when the judge noted it, else ``0.0``.

    Several notes on one round are joined into that round's note, so the round
    counts once. A note on a round outside ``judged_rounds`` is dropped, since
    the judge was not shown that round. A round with no note carries
    ``no_finding_note``.
    """
    notes_by_round: dict[int, list[str]] = {round_number: [] for round_number in judged_rounds}
    for note in notes:
        if note.round_number not in notes_by_round:
            logger.warning(
                "dropping a judge note on round %d, which the judge was not shown: %s",
                note.round_number,
                note.note,
            )
            continue
        notes_by_round[note.round_number].append(note.note)
    observations: list[RoundObservation] = []
    for round_number in sorted(notes_by_round):
        round_notes = notes_by_round[round_number]
        if round_notes:
            observations.append(
                RoundObservation(round_number=round_number, value=1.0, note="\n".join(round_notes))
            )
        else:
            observations.append(
                RoundObservation(round_number=round_number, value=0.0, note=no_finding_note)
            )
    return observations


def count_flagged_rounds(observations: list[RoundObservation]) -> int:
    """The number of observations from ``flag_judged_rounds`` that the judge noted."""
    return sum(1 for observation in observations if observation.value > 0)


def repeated_round_numbers(measurement: Measurement) -> list[int]:
    """The round numbers that appear more than once in ``measurement.per_round``, sorted."""
    seen: set[int] = set()
    repeated: set[int] = set()
    for observation in measurement.per_round:
        if observation.round_number in seen:
            repeated.add(observation.round_number)
        seen.add(observation.round_number)
    return sorted(repeated)
