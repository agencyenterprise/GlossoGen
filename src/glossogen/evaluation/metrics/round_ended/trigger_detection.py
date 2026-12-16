"""Helpers for reading round-end trigger information from a simulation event log.

Scenario-agnostic. Used by the generic metrics that flag rounds by how their
main phase or postmortem phase terminated (see ``main_phase_ending_count`` and
``postmortem_ended_timeout_metric``).
"""

from glossogen.models.event import (
    PostmortemEnded,
    PostmortemStarted,
    RoundAdvanced,
    RoundEnded,
    SimulationEvent,
)
from glossogen.models.round_end_trigger import RoundEndTrigger

# ``RoundAdvanced`` triggers that open a round without anything having ended.
_OPENING_TRIGGERS = frozenset({RoundEndTrigger.SIMULATION_START, RoundEndTrigger.FORK_AFTER_ROUND})


def find_round_end_triggers(events: list[SimulationEvent]) -> dict[int, str]:
    """Map ``round_number -> trigger`` from ``RoundEnded`` events."""
    triggers: dict[int, str] = {}
    for event in events:
        if isinstance(event, RoundEnded):
            triggers[event.round_number] = event.trigger
    return triggers


def find_postmortem_end_triggers(events: list[SimulationEvent]) -> dict[int, str]:
    """Map ``round_number -> trigger`` for each postmortem phase whose ending the log records.

    Reads ``PostmortemEnded`` events, which cover the final round. A run that
    predates that event records a postmortem's ending only as the trigger of the
    ``RoundAdvanced`` that follows it, which carries the next round's number; that
    trigger is attributed to the round before it when that round had a
    ``PostmortemStarted``, unless the advance opened the round without ending a
    phase (the simulation's start or a fork). A postmortem with neither event, such as one cut short
    by the run stopping, is absent from the map.
    """
    postmortem_rounds = {
        event.round_number for event in events if isinstance(event, PostmortemStarted)
    }
    ended: dict[int, str] = {}
    advanced: dict[int, str] = {}
    for event in events:
        if isinstance(event, PostmortemEnded):
            ended[event.round_number] = event.trigger
        elif isinstance(event, RoundAdvanced) and _ends_a_postmortem(
            advance=event, postmortem_rounds=postmortem_rounds
        ):
            advanced[event.round_number - 1] = event.trigger
    return {**advanced, **ended}


def _ends_a_postmortem(advance: RoundAdvanced, postmortem_rounds: set[int]) -> bool:
    """Whether ``advance`` records how the previous round's postmortem phase ended."""
    if advance.trigger in _OPENING_TRIGGERS:
        return False
    return advance.round_number - 1 in postmortem_rounds
