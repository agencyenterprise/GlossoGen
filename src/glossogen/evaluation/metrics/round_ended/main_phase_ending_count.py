"""Count the rounds whose main phase ended on one ``RoundEndTrigger``.

Shared by ``round_ended_idle`` and ``round_ended_timeout``, which differ only in
the trigger they count. Reads the ``RoundEnded`` events the generic game clock
writes, so it is scenario-agnostic.
"""

import logging

from glossogen.evaluation.metrics.round_ended.trigger_detection import find_round_end_triggers
from glossogen.models.event import SimulationEvent
from glossogen.models.round_end_trigger import RoundEndTrigger
from glossogen.scenario_contract.measurement import Measurement, RoundObservation

logger = logging.getLogger(__name__)


def count_main_phase_endings(
    *,
    metric_name: str,
    trigger: RoundEndTrigger,
    events: list[SimulationEvent],
) -> list[Measurement]:
    """Score the number of rounds whose main phase ended via ``trigger``.

    Every round with a ``RoundEnded`` event gets one observation: ``1.0`` when it
    ended via ``trigger``, ``0.0`` when it ended another way, noted with the
    trigger it ended on. A run with no ``RoundEnded`` event, either because it
    predates that event type or because no round finished, has no measurement.
    """
    triggers = find_round_end_triggers(events=events)
    if not triggers:
        logger.warning(
            "%s: the run has no round_ended events, so no round's ending is known; skipping",
            metric_name,
        )
        return []

    per_round: list[RoundObservation] = []
    for round_number, round_trigger in sorted(triggers.items()):
        value = 0.0
        if round_trigger == trigger:
            value = 1.0
        per_round.append(
            RoundObservation(round_number=round_number, value=value, note=round_trigger)
        )
    identified = [o.round_number for o in per_round if o.value > 0]
    summary = (
        f"{len(identified)}/{len(triggers)} rounds ended with the {trigger} trigger: "
        f"{identified}"
    )

    logger.info("%s: ended=%d identified=%s", metric_name, len(triggers), identified)
    return [
        Measurement(
            metric_name=metric_name,
            score=float(len(identified)),
            score_unit=f"rounds ended via {trigger} (out of {len(triggers)})",
            summary=summary,
            per_round=per_round,
            per_agent=[],
        )
    ]
