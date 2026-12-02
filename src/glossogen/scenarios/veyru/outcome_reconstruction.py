"""Build ``VeyruOutcome`` records from live state or from a JSONL event log.

Each entry point returns the same ``VeyruOutcome`` shape:

* :func:`compute_outcome_if_needed` reads the current ``TeamState`` and
  builds an outcome on demand. Used by postmortem injections, which run
  *before* the next round's reset clears the team's per-round counters, so
  the caller passes the count the engine is still holding for that round.
* :func:`restore_outcomes_from_events` walks a JSONL event list on
  resume / fork / replace-agent and appends one ``VeyruOutcome`` per
  completed round per team. Without it the round-N injection right
  after resume would render a blank "previous round" block.
"""

from typing import Any

from glossogen.engine.canvas_link import CanvasCharge, message_charge
from glossogen.engine.round_outcome_log import RoundOutcomeLog
from glossogen.models.event import MessageSent, RoundEnded
from glossogen.scenarios.veyru.events import VeyruStabilizationJudged
from glossogen.scenarios.veyru.ids import TeamId
from glossogen.scenarios.veyru.veyru_cases import VeyruCase
from glossogen.scenarios.veyru.world_state import StageOutcome, TeamState, VeyruOutcome


def compute_outcome_if_needed(
    teams: dict[TeamId, TeamState],
    veyru_cases: list[VeyruCase],
    round_number: int,
    team_id: TeamId,
    case_overrides: dict[int, VeyruCase],
    characters_used: int,
    outcome_log: RoundOutcomeLog[VeyruOutcome],
) -> VeyruOutcome | None:
    """Compute and store the outcome for ``team_id`` / ``round_number`` if not already done.

    Returns the outcome, or ``None`` when ``round_number < 1``. Idempotent:
    if an outcome for this round was already appended, returns it without
    appending a duplicate. ``case_overrides`` provides per-round case
    overrides set by ``InjectCase`` scheduled events. When ``round_number``
    has an override, the outcome's ``failure_name`` / ``stages`` / budget
    reflect the injected case rather than the natural-cycle pick.
    """
    if round_number < 1:
        return None
    team = teams[team_id]
    recorded = outcome_log.recorded_for(team_id=team_id, round_number=round_number)
    if recorded is not None:
        return recorded
    override = case_overrides.get(round_number)
    if override is not None:
        case = override
    else:
        case_index = (round_number - 1) % len(veyru_cases)
        case = veyru_cases[case_index]
    all_stage_outcomes = list(team.stage_outcomes)
    for i in range(len(all_stage_outcomes), len(case.stages)):
        all_stage_outcomes.append(
            StageOutcome(
                motif_name=case.stages[i].motif_name,
                stabilized=False,
            )
        )
    outcome = VeyruOutcome(
        team_id=team_id,
        case_number=round_number,
        failure_name=case.failure_name,
        stabilized=team.veyru_stabilized,
        characters_used=characters_used,
        time_elapsed_seconds=characters_used,
        time_budget_seconds=case.time_budget_seconds,
        stages_completed=len(team.stage_outcomes),
        total_stages=len(case.stages),
        stage_outcomes=tuple(all_stage_outcomes),
    )
    return outcome_log.record(team_id=team_id, round_number=round_number, outcome=outcome)


def restore_outcomes_from_events(
    teams: dict[TeamId, TeamState],
    veyru_cases: list[VeyruCase],
    events: list[Any],
    outcome_log: RoundOutcomeLog[VeyruOutcome],
    canvas_charge: CanvasCharge,
) -> None:
    """Seed per-team ``outcomes`` from a JSONL event list.

    The channel-to-team index is derived from ``teams`` rather than passed in;
    a team already knows the channel it works on.

    Walks the events once, groups per-round/per-team data from
    ``message_sent`` (charge totals on link channels: characters, or for a
    drawing its charge under ``canvas_charge``),
    ``veyru_stabilization_judged`` (per-team stages stabilized), and
    ``round_ended`` (which rounds completed), then appends one
    ``VeyruOutcome`` per completed round per team. A team is stabilized when
    the judge matched every stage of the round's case, which is decided per
    team: a round that ended with the teams split still records the team
    that stabilized as stabilized.
    """
    channels_by_team: dict[str, TeamId] = {
        state.link_channel_id: team_id for team_id, state in teams.items()
    }
    characters_by_round_team: dict[int, dict[TeamId, int]] = {}
    matched_stages_by_round_team: dict[int, dict[TeamId, int]] = {}
    completed_rounds: set[int] = set()
    for event in events:
        round_number = event.round_number
        if round_number < 1:
            continue
        if isinstance(event, MessageSent):
            channel_id = event.message.channel_id
            if channel_id in channels_by_team:
                team_id = channels_by_team[channel_id]
                bucket = characters_by_round_team.setdefault(round_number, {})
                bucket[team_id] = bucket.get(team_id, 0) + message_charge(
                    message=event.message, canvas_charge=canvas_charge
                )
        elif isinstance(event, VeyruStabilizationJudged):
            if not event.judge_match:
                continue
            resolved_team_id = _team_for_agent_id_lookup(teams=teams, agent_id=event.agent_id)
            if resolved_team_id is None:
                continue
            bucket = matched_stages_by_round_team.setdefault(round_number, {})
            bucket[resolved_team_id] = bucket.get(resolved_team_id, 0) + 1
        elif isinstance(event, RoundEnded):
            completed_rounds.add(round_number)

    for round_number in sorted(completed_rounds):
        case_index = (round_number - 1) % len(veyru_cases)
        case = veyru_cases[case_index]
        chars_for_round = characters_by_round_team.get(round_number, {})
        matched_for_round = matched_stages_by_round_team.get(round_number, {})
        for team_id in teams:
            if outcome_log.recorded_for(team_id=team_id, round_number=round_number) is not None:
                continue
            chars = chars_for_round.get(team_id, 0)
            matched = matched_for_round.get(team_id, 0)
            stage_outcomes = tuple(
                StageOutcome(
                    motif_name=case.stages[i].motif_name,
                    stabilized=i < matched,
                )
                for i in range(len(case.stages))
            )
            outcome_log.record(
                team_id=team_id,
                round_number=round_number,
                outcome=VeyruOutcome(
                    team_id=team_id,
                    case_number=round_number,
                    failure_name=case.failure_name,
                    stabilized=matched >= len(case.stages),
                    characters_used=chars,
                    time_elapsed_seconds=chars,
                    time_budget_seconds=case.time_budget_seconds,
                    stages_completed=matched,
                    total_stages=len(case.stages),
                    stage_outcomes=stage_outcomes,
                ),
            )


def _team_for_agent_id_lookup(teams: dict[TeamId, TeamState], agent_id: str) -> TeamId | None:
    """Return the team whose observer or engineer is ``agent_id``, or None."""
    for team_id, state in teams.items():
        if state.current_observer_id == agent_id:
            return team_id
        if state.stabilization_engineer_id == agent_id:
            return team_id
    return None
