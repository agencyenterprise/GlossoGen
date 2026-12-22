"""Core implementation of the replace-agent and fork-at-round operations.

Used by the ``glossogen replace-agent`` and ``glossogen fork-at-round`` CLI
subcommands. Locates the fork boundary in the source run's JSONL, copies the
run directory with the log truncated at that boundary, writes a manifest, and
launches a resumed subprocess.

The boundary is the *end* of round ``after_round``: the fork keeps rounds
``1..after_round`` complete, verdict and postmortem included, and plays round
``after_round + 1`` onward. When the source finished at ``after_round`` itself
(no later round exists), the clone is truncated before the source told its
agents the game was over, and the resumed clock advances into the new round
instead of re-opening one.

When ``replaced_agent_id`` is set, that agent restarts fresh while every other
agent keeps its full reconstructed history. When ``replaced_agent_id`` is
``None`` (fork-at-round), every agent keeps its full reconstructed history;
only the JSONL clone, knob merge, and round-count adjustment happen.

The steps the other derivation flows share also live here: the boundary, the
source agents, the source and seat checks, the fork config, the clone and the
launch command. Cross-run replace-agent imports them; the history transfer
imports the boundary, the source agents and the seat checks.
"""

import logging
import sys
import time
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple, cast

import orjson

from glossogen.model_catalog.provider_catalog import SIMULATION_PROVIDERS, Provider
from glossogen.models.agent_model_settings import AgentModelSettings
from glossogen.models.event import (
    AgentRegistered,
    AgentResumed,
    AgentSwappedMidRun,
    PostmortemEnded,
    RoundAdvanced,
    RoundEnded,
    RoundResultRecorded,
    RunStatus,
    SimulationEnded,
    SimulationEvent,
    SimulationStarted,
)
from glossogen.run_config.config_overrides import ResolvedAgentModel, model_overrides_config_value
from glossogen.run_config.provider_credentials import require_reachable_models
from glossogen.run_config.run_config_validation import validate_run_config
from glossogen.run_derivation.run_jsonl_rewriter import (
    drop_simulation_ended,
    insert_responses_cut_at_boundary,
    patch_simulation_started_scenario_config,
    rewrite_run_jsonl,
)
from glossogen.run_derivation.run_launching import PreparedForkRun, launch_prepared_run
from glossogen.run_replay.message_rewind import build_rewind_state_at_event
from glossogen.run_storage.cross_run_replace_manifest import (
    CROSS_RUN_REPLACE_MANIFEST_FILENAME,
    read_cross_run_replace_manifest,
)
from glossogen.run_storage.event_log_reader import load_events
from glossogen.run_storage.history_transfer_manifest import (
    HISTORY_TRANSFER_MANIFEST_FILENAME,
    read_history_transfer_manifest,
)
from glossogen.run_storage.replace_manifest import (
    REPLACE_MANIFEST_FILENAME,
    ReplaceManifest,
    read_replace_manifest,
)
from glossogen.run_storage.run_archive import claim_run_dir, copy_run_at_event, find_event_offset
from glossogen.run_storage.run_file_paths import event_log_path, stdout_log_path
from glossogen.run_storage.run_identity import compose_run_id
from glossogen.runtime.glossogen_build_reader import read_glossogen_build
from glossogen.scenario_contract.base_knobs import AgentModelOverride
from glossogen.scenario_contract.loader import get_scenario_class
from glossogen.scenario_contract.protocol import SimulationScenario
from glossogen.scenario_contract.recorded_scenario_rebuild import fill_missing_knobs

logger = logging.getLogger(__name__)


class ReplaceAgentRequest(NamedTuple):
    """Input parameters for a replace-agent or fork-at-round operation.

    The boundary is the *end* of round ``after_round``: the fork keeps that
    round's verdict and postmortem and plays round ``after_round + 1`` onward.
    The exact event that anchors the truncation is resolved internally.

    ``rounds_after`` is how many new rounds the fork plays: round_count is set
    to ``after_round + rounds_after``. When ``None``, a ``round_count`` in
    ``knobs`` sets the total, and without one it defaults to
    ``source_round_count - after_round`` (the source rounds past the boundary);
    forking after the source's final round therefore needs one of the two.

    When ``replaced_agent_id`` is set, that agent restarts with only the
    prior agent's tool-call history (text and thinking stripped, blocked
    channels dropped) and runs under ``model``/``provider``; every other
    agent keeps its full reconstructed history pinned to its
    source-active model. ``history_floor_round`` drops that tool-call
    history's non-channel calls from rounds below it.

    When ``replaced_agent_id`` is ``None``, the operation is a pure
    fork-at-round: ``model``, ``provider``, and
    ``channels_with_visible_history`` must also be ``None``, every agent
    keeps its full reconstructed history pinned to its source-active
    model, and knob overrides are the only behavioural change.
    """

    source_run_dir: Path
    scenario_name: str
    after_round: int
    rounds_after: int | None
    replaced_agent_id: str | None
    model: str | None
    provider: str | None
    knobs: dict[str, Any] | None
    channels_with_visible_history: list[str] | None
    channel_history_floors: dict[str, int]
    history_floor_round: int | None
    runs_dir: Path


class ReplaceAgentResult(NamedTuple):
    """Result of a successful replace-agent launch."""

    new_run_id: str
    new_run_dir: Path


class ForkBoundary(NamedTuple):
    """Where a fork cuts the source log.

    ``target_event_id`` is the last event the clone keeps. When the source
    played rounds past the boundary, that is the ``RoundAdvanced`` for the
    entry round and the resumed clock re-opens it. When the boundary round was
    the source's last, ``advances_into_round`` is ``True``: the clone ends at
    the last event before the source told its agents the game was over, and the
    resumed clock must advance into the entry round with a fresh
    ``RoundAdvanced``.
    """

    target_event_id: str
    boundary_timestamp: datetime
    advances_into_round: bool


def resolve_fork_boundary(
    events: list[SimulationEvent],
    after_round: int,
) -> ForkBoundary:
    """Resolve where the clone's JSONL is truncated for a fork after ``after_round``.

    When the source advanced into round ``after_round + 1``, that
    ``RoundAdvanced`` is the anchor: the clone captures round ``after_round``
    fully closed, with the entry round opened but its injections not yet
    delivered, and the resumed clock re-opens it. When the source *finished* at
    round ``after_round``, the anchor is the last event before its agents were
    told the game was over (see ``_last_event_before_game_over``), and the
    resumed clock advances into the entry round instead.

    Raises ``ValueError`` when ``after_round`` is below 1, when the source
    never completed that round, when the source opened it but never finished
    it, or when the source's last end marker is not ``scenario_complete``: a
    killed or errored source may have stopped mid-round, so its final round
    is not a completed boundary. A ``scenario_complete`` end can also land
    mid-round, through a scenario's ``is_finished_early`` hook, so the
    boundary round must additionally carry its ``RoundEnded``; logs recorded
    before that event existed carry none anywhere and skip the check.
    """
    if after_round < 1:
        raise ValueError(
            "--after-round must be >= 1: a fork keeps rounds 1..N and plays "
            "round N+1 onward; to replay from the beginning, launch a fresh run"
        )
    entry_round = after_round + 1
    last_advanced_round = 0
    log_has_round_ended_events = False
    boundary_round_ended = False
    for event in events:
        if isinstance(event, RoundEnded):
            log_has_round_ended_events = True
            if event.round_number == after_round:
                boundary_round_ended = True
        if isinstance(event, RoundAdvanced):
            last_advanced_round = max(last_advanced_round, event.round_number)
            if event.round_number == entry_round:
                return ForkBoundary(
                    target_event_id=event.event_id,
                    boundary_timestamp=event.timestamp,
                    advances_into_round=False,
                )
    if last_advanced_round < after_round:
        raise ValueError(
            f"source run never completed round {after_round}: "
            f"last round advanced was {last_advanced_round}"
        )
    end_index = _last_simulation_ended_index(events=events)
    if end_index is None:
        raise ValueError(
            f"source run opened round {after_round} but never finished it "
            f"(no simulation_ended); a cut after round {after_round} needs a completed round"
        )
    last_ended = events[end_index]
    assert isinstance(last_ended, SimulationEnded)
    if last_ended.reason != RunStatus.SCENARIO_COMPLETE:
        raise ValueError(
            f"source run ended with reason {last_ended.reason.value!r}, so round "
            f"{after_round} may be incomplete; cut after the last round the "
            f"source completed instead"
        )
    if log_has_round_ended_events and not boundary_round_ended:
        raise ValueError(
            f"source run ended scenario_complete without closing round "
            f"{after_round} (no round_ended for it), so that round was never "
            f"judged; cut after the last round the source completed instead"
        )
    target = _last_event_before_game_over(events=events, end_index=end_index)
    if target is None:
        raise ValueError("source run holds nothing before simulation_ended")
    return ForkBoundary(
        target_event_id=target.event_id,
        boundary_timestamp=target.timestamp,
        advances_into_round=True,
    )


def opening_simulation_started(events: list[SimulationEvent], run_label: str) -> SimulationStarted:
    """The ``SimulationStarted`` that opens ``events``, a run's log.

    Raises ``ValueError`` naming ``run_label`` when the log is empty or opens with
    another event.
    """
    if not events or not isinstance(events[0], SimulationStarted):
        raise ValueError(f"First event in {run_label} JSONL is not SimulationStarted")
    return events[0]


def _last_simulation_ended_index(events: list[SimulationEvent]) -> int | None:
    """Index of the log's last ``SimulationEnded``; a recovered crash leaves earlier ones."""
    for index in range(len(events) - 1, -1, -1):
        if isinstance(events[index], SimulationEnded):
            return index
    return None


def _last_event_before_game_over(
    events: list[SimulationEvent],
    end_index: int,
) -> SimulationEvent | None:
    """The last event of a finished source before its agents were told the game was over.

    A run ends by pushing a done notice to every agent: a parked agent is woken
    with ``AgentResumed(terminated=True)`` and its ``read_notifications`` returns
    the notice, and an agent that asks later is woken the same way at once. A
    clone keeping that notice rebuilds agents who remember the game ending, and
    they stop playing when the fork opens another round. The clock closes the
    final round (its ``RoundEnded``, verdict and postmortem end) before the done
    notice goes out, so the first terminated wake after the last of those
    closing events marks the ending. An in-run swap wakes the agent it replaces
    the same way; starting after the closing events keeps such a wake from ever
    cutting them out of the clone. Without a terminated wake, the last event
    before ``SimulationEnded`` at ``end_index`` is returned.
    """
    search_from = _last_round_closing_index(events=events, end_index=end_index)
    for index in range(search_from, end_index):
        event = events[index]
        if isinstance(event, AgentResumed) and event.terminated:
            return _event_before(events=events, index=index)
    return _event_before(events=events, index=end_index)


def _last_round_closing_index(events: list[SimulationEvent], end_index: int) -> int:
    """Index of the last round-closing event before ``end_index``.

    A round closes with ``RoundEnded``, its ``RoundResultRecorded`` verdicts and,
    with a postmortem, ``PostmortemEnded``. Returns the last ``RoundAdvanced`` for a
    log holding none of them, and 0 for a log holding no round event at all.
    """
    for index in range(end_index - 1, -1, -1):
        if isinstance(events[index], (RoundEnded, RoundResultRecorded, PostmortemEnded)):
            return index
    for index in range(end_index - 1, -1, -1):
        if isinstance(events[index], RoundAdvanced):
            return index
    return 0


def _event_before(events: list[SimulationEvent], index: int) -> SimulationEvent | None:
    """The event just before ``index``, or None when ``index`` is the first."""
    if index == 0:
        return None
    return events[index - 1]


def refuse_unforkable_source(
    source_run_dir: Path,
    replaced_agent_id: str | None,
) -> None:
    """Refuse a source whose log cannot rebuild every seat the fork rebuilds pass-through.

    A cross-run source's log holds the replaced-away agent's turns before its
    import boundary. A replace-agent source's log holds the predecessor's
    turns before its swap, and the filters that hid them live only in the
    source's manifest, which clones do not inherit. Either way, a seat rebuilt
    pass-through from the clone would remember turns its live agent never
    saw. Replacing the same seat again is allowed: the new replacement's
    filters cover that seat's whole prior history.
    """
    if (source_run_dir / CROSS_RUN_REPLACE_MANIFEST_FILENAME).exists():
        raise ValueError(
            f"source run {source_run_dir} is a cross-run replace-agent "
            "run; forking it is not supported because the imported agent's "
            "history cannot be rebuilt past its import boundary"
        )
    if (source_run_dir / HISTORY_TRANSFER_MANIFEST_FILENAME).exists():
        raise ValueError(
            f"source run {source_run_dir} is a history-transfer run; forking it "
            "is not supported because a fork rebuilds each seat from the run's own "
            "log, which does not hold the history its transferred seats started with"
        )
    manifest = read_replace_manifest(run_dir=source_run_dir)
    if manifest is None:
        return
    source_seat = manifest.replaced_agent_id
    if source_seat is None or source_seat == replaced_agent_id:
        return
    raise ValueError(
        f"source run {source_run_dir} is a replace-agent run: its log holds "
        f"the predecessor's unfiltered turns for seat {source_seat!r}, and the "
        "filters that hid them live only in the source's manifest, which the "
        "clone does not inherit. Fork the source's own source instead, or "
        f"replace the same agent ({source_seat!r}) again"
    )


def refuse_boundary_with_swapped_seats(
    events: list[SimulationEvent],
    boundary_timestamp: datetime,
    replaced_agent_id: str | None,
) -> None:
    """Refuse a fork boundary behind which an in-run scheduled swap already fired.

    A ``scheduled_events`` swap leaves no manifest: the swapped-in agent's
    model and its predecessor-hiding filters live only in the
    ``AgentSwappedMidRun`` event and the run's config, neither of which the
    history rebuild consults. A seat swapped at or before the boundary would
    therefore rebuild pass-through, remembering the predecessor's turns and
    hidden channel traffic and running under the pre-swap registration's
    model. Replacing that same seat is allowed: the new replacement's filters
    cover its whole prior history. A swap past the boundary is truncated away
    with the rest of the source's later timeline, so it does not refuse.
    """
    for event in events:
        if event.timestamp > boundary_timestamp:
            break
        if not isinstance(event, AgentSwappedMidRun):
            continue
        if event.agent_id == replaced_agent_id:
            continue
        raise ValueError(
            f"source run swapped seat {event.agent_id!r} in-run at round "
            f"{event.round_number}, before the requested boundary; the swap's "
            "history filters live only in its scheduled_events config, so the "
            "fork would rebuild that seat with its predecessor's full turns "
            "under the pre-swap model. Fork a boundary before the swap, or "
            f"replace that same agent ({event.agent_id!r})"
        )


def refuse_seat_swapped_before_cutoff(
    source_events: list[SimulationEvent],
    cutoff_timestamp: datetime,
    agent_id: str,
) -> None:
    """Refuse taking a seat's history from a run that swapped that seat in-run before the cutoff.

    The seat's turns in the source log before the swap belong to its
    predecessor, so the mounted history would mix two agents' turns with full
    text. A swap of a different seat leaves this seat's log clean, and a swap
    past the cutoff never enters the mounted history.
    """
    for event in source_events:
        if event.timestamp > cutoff_timestamp:
            break
        if not isinstance(event, AgentSwappedMidRun):
            continue
        if event.agent_id != agent_id:
            continue
        raise ValueError(
            f"the source run swapped seat {agent_id!r} in-run at round "
            f"{event.round_number}, before the history cutoff, so its log "
            "mixes two agents' turns for that seat; take its history from the "
            "run the agent originally played in"
        )


def refuse_seat_with_mixed_history(source_run_dir: Path, agent_id: str) -> None:
    """Refuse taking a seat's history from a source log that does not hold it whole.

    When the source run was itself created by replacing or importing that same
    seat, its log holds the replaced-away agent's turns before the source's own
    boundary, and the seat's real earlier context is set by the source's
    manifest filters (and, for a cross-run source, the copy of the imported
    agent's own log it holds), which a rebuild from the log never reads. A seat
    of a history-transfer run started with another run's history, which the log
    does not hold either. Taking a different seat from such a run is fine: that
    seat's turns in the log are all its own.
    """
    transfer_manifest = read_history_transfer_manifest(run_dir=source_run_dir)
    if transfer_manifest is not None and agent_id in {
        seat.agent_id for seat in transfer_manifest.seats
    }:
        raise ValueError(
            f"source run {source_run_dir} is a history-transfer run whose seat "
            f"{agent_id!r} started with the history of {transfer_manifest.source_run_id}, "
            "which its log does not hold. Take that seat's history from the run it "
            "was transferred from"
        )
    cross_run_manifest = read_cross_run_replace_manifest(run_dir=source_run_dir)
    replace_manifest = read_replace_manifest(run_dir=source_run_dir)
    replaced_seats: list[tuple[str, str | None]] = []
    if cross_run_manifest is not None:
        replaced_seats.append(("cross-run replace-agent", cross_run_manifest.replaced_agent_id))
    if replace_manifest is not None:
        replaced_seats.append(("replace-agent", replace_manifest.replaced_agent_id))
    for flow_name, source_seat in replaced_seats:
        if source_seat != agent_id:
            continue
        raise ValueError(
            f"source run {source_run_dir} is a {flow_name} run whose own "
            f"boundary replaced {agent_id!r}: its log holds the "
            "replaced-away agent's turns before that boundary, so taking "
            "that seat would mix two agents' histories. Take it from the "
            "run the agent originally played in"
        )


def collect_source_agents(
    events: list[SimulationEvent],
    boundary_timestamp: datetime,
) -> dict[str, AgentRegistered]:
    """Return each agent's latest ``AgentRegistered`` at the fork boundary.

    Filters to events whose timestamp is at or before
    ``boundary_timestamp`` so forking a multi-swap source picks up each
    agent's model/system_prompt as it was at the chosen boundary, not
    a later in-run swap registration that overwrote it.
    """
    out: dict[str, AgentRegistered] = {}
    for event in events:
        if event.timestamp > boundary_timestamp:
            break
        if isinstance(event, AgentRegistered):
            out[event.agent_id] = event
    return out


def build_model_overrides(
    source_agents: dict[str, AgentRegistered],
    replaced_agent_id: str | None,
    replacement_model: str | None,
    replacement_provider: str | None,
    replacement_settings: AgentModelSettings | None,
    user_overrides: dict[str, ResolvedAgentModel] | None,
) -> dict[str, ResolvedAgentModel]:
    """Pin every source agent to its source-active model, with user overrides on top.

    Encoding every agent explicitly (rather than relying on the top-level
    ``--model``/``--provider`` defaults) keeps non-replaced agents on
    their exact source-active models. Layering ``user_overrides`` on top
    lets the fork caller pin specific agents to a different model (e.g.
    haiku for cheap smoke tests) without losing the source-pin for the
    remaining agents. When ``replaced_agent_id`` is set, the agent's entry
    is set to ``replacement_model``/``replacement_provider`` last. A
    ``--knobs`` entry for that seat naming another pair never gets this far:
    :func:`read_replacement_settings` refuses it.

    A user override keeps its own ``model_settings``. The replaced agent sends
    ``replacement_settings``, or the run's ``agent_model_settings`` when that is
    None, and every other entry sends the run's.
    """
    overrides: dict[str, ResolvedAgentModel] = {}
    for agent_id, registration in source_agents.items():
        overrides[agent_id] = ResolvedAgentModel(
            model=registration.model,
            provider=Provider(registration.provider),
            model_settings=None,
        )
    if user_overrides is not None:
        for agent_id, override in user_overrides.items():
            if agent_id not in overrides:
                # Pre-validation happens later; reject unknown agent IDs early
                # so the user gets a clear error rather than a silently ignored entry.
                raise ValueError(
                    f"model_overrides references unknown agent_id={agent_id!r}; "
                    f"known agents in source: {sorted(overrides)}"
                )
            overrides[agent_id] = override
    if replaced_agent_id is not None:
        if replacement_model is None or replacement_provider is None:
            raise ValueError(
                "replacement_model and replacement_provider are required when "
                "replaced_agent_id is set"
            )
        overrides[replaced_agent_id] = ResolvedAgentModel(
            model=replacement_model,
            provider=Provider(replacement_provider),
            model_settings=replacement_settings,
        )
    return overrides


def read_replacement_settings(
    knobs: dict[str, Any] | None,
    replaced_agent_id: str | None,
    replacement_model: str | None,
    replacement_provider: str | None,
) -> AgentModelSettings | None:
    """Return the ``model_settings`` the caller's knobs name for the replaced agent, if any.

    Read from the caller's ``--knobs`` rather than the merged config, which also holds
    the source run's recorded ``model_overrides``: settings the source gave the seat's
    old model must not follow the seat onto the replacement model. The entry names a
    model and a provider like every other, and they must be ``replacement_model`` and
    ``replacement_provider``, the ones the command names: the command's pair is what
    the seat runs under, so an entry naming another pair is refused rather than
    having its settings applied to a model it did not name.
    """
    if knobs is None or replaced_agent_id is None:
        return None
    raw_overrides = knobs.get("model_overrides")
    if raw_overrides is None:
        return None
    if not isinstance(raw_overrides, dict):
        raise ValueError("model_overrides must be an object mapping agent IDs to overrides")
    entry = cast(dict[str, object], raw_overrides).get(replaced_agent_id)
    if entry is None:
        return None
    override = AgentModelOverride.model_validate(entry)
    provider = fork_override_provider(agent_id=replaced_agent_id, override=override)
    if override.model != replacement_model or provider.value != replacement_provider:
        raise ValueError(
            f"model_overrides[{replaced_agent_id!r}] names {override.model!r} on "
            f"{provider.value!r}, but the replaced agent runs under {replacement_model!r} on "
            f"{replacement_provider!r}, the model and provider the command names. Name the "
            "same pair in the entry, or drop the entry."
        )
    return override.model_settings


def fork_override_provider(agent_id: str, override: AgentModelOverride) -> Provider:
    """Return the provider a fork's ``model_overrides`` entry names, refusing one that names none.

    A fork pins each agent to its own source registration, so there is no
    default provider to fall back on.
    """
    if override.provider is None:
        raise ValueError(
            f"model_overrides[{agent_id!r}] must name a provider: a fork pins each "
            "agent to its own source registration, so there is no default to apply"
        )
    return override.provider


def read_user_model_overrides(
    merged_scenario_config: dict[str, Any],
) -> dict[str, ResolvedAgentModel] | None:
    """Read the ``model_overrides`` a fork's merged knobs carry, each naming both fields.

    Entries are validated through ``AgentModelOverride``. A fork has no single
    default provider to fall back on, since every agent is pinned to its own
    source registration, so an entry without a provider is refused rather than
    guessed. Returns ``None`` when the merged knobs carry no ``model_overrides``.
    """
    raw_user_overrides = merged_scenario_config.get("model_overrides")
    if raw_user_overrides is None:
        return None
    if not isinstance(raw_user_overrides, dict):
        raise ValueError("model_overrides must be an object mapping agent IDs to overrides")
    user_overrides: dict[str, ResolvedAgentModel] = {}
    for agent_id, value in cast(dict[str, object], raw_user_overrides).items():
        override = AgentModelOverride.model_validate(value)
        user_overrides[agent_id] = ResolvedAgentModel(
            model=override.model,
            provider=fork_override_provider(agent_id=agent_id, override=override),
            model_settings=override.model_settings,
        )
    return user_overrides


def _validate_replacement_payload(request: ReplaceAgentRequest) -> None:
    """Enforce the request's ``replaced_agent_id`` invariant before any I/O.

    When ``replaced_agent_id`` is set, ``model``, ``provider``, and
    ``channels_with_visible_history`` must all be present and ``provider``
    must be a known provider name. When ``replaced_agent_id`` is ``None``,
    all three companion fields must also be ``None`` and
    ``channel_history_floors`` must be empty and ``history_floor_round``
    ``None`` so the fork-at-round code path has no half-populated replacement
    state to interpret.

    Every channel named in ``channel_history_floors`` must also appear in
    ``channels_with_visible_history`` (a windowed channel is still a
    visible channel). Each channel floor and ``history_floor_round`` must
    satisfy ``1 <= floor <= after_round + 1`` (a floor of the entry round
    yields zero prior history, the no-history window).
    """
    if request.replaced_agent_id is None:
        misset = [
            field
            for field, value in (
                ("model", request.model),
                ("provider", request.provider),
                ("channels_with_visible_history", request.channels_with_visible_history),
            )
            if value is not None
        ]
        if request.channel_history_floors:
            misset.append("channel_history_floors")
        if request.history_floor_round is not None:
            misset.append("history_floor_round")
        if misset:
            raise ValueError(
                f"replaced_agent_id is None but {', '.join(misset)} is set; "
                "fork-at-round requires all replacement fields to be None"
            )
        return
    missing = [
        field
        for field, value in (
            ("model", request.model),
            ("provider", request.provider),
            ("channels_with_visible_history", request.channels_with_visible_history),
        )
        if value is None
    ]
    if missing:
        raise ValueError(
            f"replaced_agent_id is set but {', '.join(missing)} is missing; "
            "replace-agent requires all replacement fields to be provided"
        )
    if request.provider not in SIMULATION_PROVIDERS:
        raise ValueError(f"Unknown provider: {request.provider}")
    entry_round = request.after_round + 1
    visible = set(request.channels_with_visible_history or [])
    for channel_id, floor in request.channel_history_floors.items():
        if channel_id not in visible:
            raise ValueError(
                f"channel_history_floors names channel {channel_id!r} which is not in "
                f"channels_with_visible_history; a windowed channel must also be visible"
            )
        if not 1 <= floor <= entry_round:
            raise ValueError(
                f"channel_history_floors[{channel_id!r}]={floor} must satisfy "
                f"1 <= floor <= after_round + 1 ({entry_round})"
            )
    floor = request.history_floor_round
    if floor is not None and not 1 <= floor <= entry_round:
        raise ValueError(
            f"history_floor_round={floor} must satisfy 1 <= floor <= after_round + 1 "
            f"({entry_round})"
        )


def _pick_subprocess_default_model(
    request: ReplaceAgentRequest,
    source_agents: dict[str, AgentRegistered],
) -> tuple[str, str]:
    """Return the ``--model`` / ``--provider`` pair to launch the resumed subprocess with.

    For replace-agent runs we forward the caller's replacement model so
    the subprocess's ``run`` defaults match the replacement. For
    fork-at-round runs no agent uses the defaults (every agent is pinned via
    ``model_overrides``) but ``glossogen run`` still requires the flags; we
    pick the first source agent's registration arbitrarily.
    """
    if request.model is not None and request.provider is not None:
        return request.model, request.provider
    first_registration = next(iter(source_agents.values()), None)
    if first_registration is None:
        raise ValueError("Source run has no AgentRegistered events; cannot pick default model")
    return first_registration.model, first_registration.provider


def resolve_rounds_after(
    after_round: int,
    rounds_after: int | None,
    knob_round_count: int | None,
    source_scenario_config: Mapping[str, Any],
) -> int:
    """Return the stored manifest window, ``round_count - entry_round``.

    An explicit ``rounds_after`` of K plays rounds
    ``after_round + 1 .. after_round + K`` and stores ``K - 1``.
    ``knob_round_count`` is a ``round_count`` the caller's ``--knobs`` carry
    (every shipped preset does): it sets the fork's total rounds when
    ``rounds_after`` is omitted, and must agree with it when both are given.
    With neither, the default replays the source rounds past the boundary;
    forking after the source's final round has no such rounds, so it needs
    one of the explicit forms.
    """
    if rounds_after is not None:
        if rounds_after < 1:
            raise ValueError("--rounds-after must be >= 1: the fork must play at least one round")
        if knob_round_count is not None and knob_round_count != after_round + rounds_after:
            raise ValueError(
                f"--rounds-after {rounds_after} and the --knobs round_count "
                f"{knob_round_count} disagree: after_round {after_round} + "
                f"rounds_after {rounds_after} = {after_round + rounds_after}; "
                f"drop one of them"
            )
        return rounds_after - 1
    if knob_round_count is not None:
        stored_window = knob_round_count - (after_round + 1)
        if stored_window < 0:
            raise ValueError(
                f"the --knobs round_count {knob_round_count} leaves no rounds "
                f"past --after-round {after_round}; the fork must play at "
                f"least one round"
            )
        return stored_window
    source_round_count = source_scenario_config.get("round_count")
    if not isinstance(source_round_count, int):
        raise ValueError(
            "Cannot derive default rounds_after: source run's "
            "scenario_config has no integer 'round_count' entry"
        )
    entry_round = after_round + 1
    stored_window = source_round_count - entry_round
    if stored_window < 0:
        raise ValueError(
            f"source run ends at round {source_round_count}; "
            f"--after-round {after_round} leaves no source rounds to "
            f"replay, so pass an explicit --rounds-after"
        )
    return stored_window


def resolve_knob_round_count(knobs: dict[str, Any] | None) -> int | None:
    """Return the integer ``round_count`` a knob payload carries, if any.

    A non-integer value is refused here rather than surfacing later as a
    schema validation error against a config whose ``round_count`` this flow
    computes itself.
    """
    if knobs is None or "round_count" not in knobs:
        return None
    value = knobs["round_count"]
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"--knobs round_count must be an integer, got {value!r}")
    return value


class ForkRunConfig(NamedTuple):
    """A fork's validated scenario config, and the rounds it plays past its entry round.

    ``rounds_after_swap`` is the manifest window :func:`resolve_rounds_after` returns.
    """

    scenario_config: dict[str, Any]
    rounds_after_swap: int


def build_fork_run_config(
    scenario_cls: type[SimulationScenario],
    source_scenario_config: dict[str, Any],
    knobs: dict[str, Any] | None,
    after_round: int,
    rounds_after: int | None,
    source_agents: dict[str, AgentRegistered],
    replaced_agent_id: str | None,
    replacement_model: str | None,
    replacement_provider: str | None,
    default_model: str,
    default_provider: str,
) -> ForkRunConfig:
    """Merge ``knobs`` over the source's config, pin every seat's model, and validate it.

    Knobs the scenario no longer declares are dropped from the source's config,
    and knobs added since the source ran are filled from a preset (see
    :func:`fill_missing_knobs`), so a fork of an older run builds.

    Sets ``round_count`` to the entry round plus the fork's window and
    ``model_overrides`` to :func:`build_model_overrides` of the source agents.
    Raises when the scenario rejects the config or a model it names has no
    reachable credentials.
    """
    entry_round = after_round + 1
    merged_scenario_config: dict[str, Any] = scenario_cls.strip_unknown_knobs(
        config=dict(source_scenario_config)
    )
    if knobs is not None:
        merged_scenario_config.update(knobs)
    # Reconstructed histories include the original system prompt. Its wait
    # instructions must still match the tools offered by the resumed runner.
    protocol = source_scenario_config.get("wait_protocol", "legacy")
    if merged_scenario_config.get("wait_protocol", "legacy") != protocol:
        raise ValueError(
            f"A fork must retain the source wait_protocol={protocol!r}. "
            "Start a new run to change the wait protocol."
        )
    rounds_after_swap = resolve_rounds_after(
        after_round=after_round,
        rounds_after=rounds_after,
        knob_round_count=resolve_knob_round_count(knobs=knobs),
        source_scenario_config=source_scenario_config,
    )
    merged_scenario_config["round_count"] = entry_round + rounds_after_swap
    # Honour any user-provided model_overrides from the merged knobs; anything
    # the user didn't specify falls back to the source-active model.
    model_overrides = build_model_overrides(
        source_agents=source_agents,
        replaced_agent_id=replaced_agent_id,
        replacement_model=replacement_model,
        replacement_provider=replacement_provider,
        replacement_settings=read_replacement_settings(
            knobs=knobs,
            replaced_agent_id=replaced_agent_id,
            replacement_model=replacement_model,
            replacement_provider=replacement_provider,
        ),
        user_overrides=read_user_model_overrides(merged_scenario_config=merged_scenario_config),
    )
    merged_scenario_config["model_overrides"] = model_overrides_config_value(
        overrides=model_overrides
    )
    filled = fill_missing_knobs(scenario_cls=scenario_cls, scenario_config=merged_scenario_config)
    validated = validate_run_config(
        scenario_cls=scenario_cls,
        scenario_config=filled.config,
        default_provider=default_provider,
        valid_providers=set(SIMULATION_PROVIDERS),
    )
    require_reachable_models(
        scenario_cls=scenario_cls,
        scenario_config=validated.scenario_config,
        agent_overrides=validated.normalized_agent_overrides,
        default_model=default_model,
        default_provider=default_provider,
        first_round=entry_round,
    )
    return ForkRunConfig(
        scenario_config=validated.scenario_config, rounds_after_swap=rounds_after_swap
    )


class ClonedRun(NamedTuple):
    """A new run directory holding a source run cut at a fork boundary."""

    new_run_id: str
    new_run_dir: Path
    log_path: Path


async def clone_source_at_boundary(
    source_run_dir: Path,
    runs_dir: Path,
    scenario_name: str,
    truncate_after_offset: int,
) -> ClonedRun:
    """Claim a run directory and copy ``source_run_dir`` into it, cut at the boundary.

    The copied log ends at ``truncate_after_offset``. Each source response whose
    tool calls ran before that point is inserted just before the boundary event.
    The log carries the new run's id and has no ``SimulationEnded``.
    """
    new_run_dir = claim_run_dir(runs_dir=runs_dir, scenario_name=scenario_name)
    new_log_path = event_log_path(run_dir=new_run_dir, scenario_name=scenario_name)
    await copy_run_at_event(
        source_dir=source_run_dir,
        target_dir=new_run_dir,
        jsonl_path_within_run=Path(new_log_path.name),
        truncate_after_offset=truncate_after_offset,
    )
    await insert_responses_cut_at_boundary(
        source_log_path=event_log_path(run_dir=source_run_dir, scenario_name=scenario_name),
        log_path=new_log_path,
        truncate_after_offset=truncate_after_offset,
    )
    new_run_id = compose_run_id(scenario_name=scenario_name, run_dir_name=new_run_dir.name)
    rewrite_run_jsonl(
        log_path=new_log_path,
        new_run_id=new_run_id,
        glossogen_build=await read_glossogen_build(),
        message_edits={},
        should_drop_event=drop_simulation_ended,
    )
    return ClonedRun(new_run_id=new_run_id, new_run_dir=new_run_dir, log_path=new_log_path)


def write_fork_run_config(cloned: ClonedRun, scenario_config: dict[str, Any]) -> Path:
    """Save the fork's config for its resumed launch and record it in the cloned log.

    Returns the path of the saved config, which the launch passes as ``--config``.
    """
    config_path = cloned.new_run_dir / "replace_config.json"
    config_path.write_bytes(orjson.dumps(scenario_config))
    patch_simulation_started_scenario_config(
        log_path=cloned.log_path,
        scenario_config=scenario_config,
    )
    return config_path


def prepared_fork_run(
    cloned: ClonedRun,
    scenario_name: str,
    model: str,
    provider: str,
    config_path: Path,
) -> PreparedForkRun:
    """The ``glossogen run --resume`` launch of ``cloned`` under ``config_path``."""
    return PreparedForkRun(
        new_run_id=cloned.new_run_id,
        new_run_dir=cloned.new_run_dir,
        launch_cmd=(
            sys.executable,
            "-m",
            "glossogen",
            "run",
            scenario_name,
            "--model",
            model,
            "--provider",
            provider,
            "--resume",
            str(cloned.new_run_dir),
            "--config",
            str(config_path),
        ),
        stdout_log_path=stdout_log_path(run_dir=cloned.new_run_dir, scenario_name=scenario_name),
    )


async def prepare_replace_agent_run(request: ReplaceAgentRequest) -> PreparedForkRun:
    """Prepare a replace-agent or fork-at-round run on disk, without launching it.

    Everything up to and including the manifest write: boundary resolution,
    clone with truncated JSONL, config merge and validation, credential
    preflight. Raises ``ValueError`` for caller-fixable errors (unknown
    provider / scenario / agent / inconsistent ``replaced_agent_id`` payload)
    so the CLI layer can surface a clear message without re-implementing
    validation.
    """
    _validate_replacement_payload(request=request)
    # Raises with the loaded scenario names before any file is touched.
    get_scenario_class(name=request.scenario_name)

    refuse_unforkable_source(
        source_run_dir=request.source_run_dir,
        replaced_agent_id=request.replaced_agent_id,
    )

    source_log_path = event_log_path(
        run_dir=request.source_run_dir, scenario_name=request.scenario_name
    )
    if not source_log_path.exists():
        raise ValueError(f"Source run JSONL not found: {source_log_path}")

    source_events = await load_events(log_path=source_log_path)

    boundary = resolve_fork_boundary(
        events=source_events,
        after_round=request.after_round,
    )
    refuse_boundary_with_swapped_seats(
        events=source_events,
        boundary_timestamp=boundary.boundary_timestamp,
        replaced_agent_id=request.replaced_agent_id,
    )
    entry_round = request.after_round + 1
    if boundary.advances_into_round:
        logger.info(
            "Fork boundary is the source's final round: the resumed clock will "
            "advance into round %d, which the source never played",
            entry_round,
        )
    source_agents = collect_source_agents(
        events=source_events,
        boundary_timestamp=boundary.boundary_timestamp,
    )
    if request.replaced_agent_id is not None and request.replaced_agent_id not in source_agents:
        raise ValueError(
            f"Agent {request.replaced_agent_id!r} not found in source run "
            f"as of the end of round {request.after_round} "
            f"(known agents: {sorted(source_agents)})"
        )

    location = await find_event_offset(
        log_path=source_log_path,
        event_id=boundary.target_event_id,
    )
    if location is None:
        raise ValueError(
            f"No event {boundary.target_event_id} "
            f"(fork boundary after round {request.after_round}) "
            f"found in {source_log_path}"
        )

    source_first_event = opening_simulation_started(events=source_events, run_label="source")

    scenario_cls = get_scenario_class(name=request.scenario_name)

    subprocess_model, subprocess_provider = _pick_subprocess_default_model(
        request=request,
        source_agents=source_agents,
    )
    fork_config = build_fork_run_config(
        scenario_cls=scenario_cls,
        source_scenario_config=source_first_event.scenario_config,
        knobs=request.knobs,
        after_round=request.after_round,
        rounds_after=request.rounds_after,
        source_agents=source_agents,
        replaced_agent_id=request.replaced_agent_id,
        replacement_model=request.model,
        replacement_provider=request.provider,
        default_model=subprocess_model,
        default_provider=subprocess_provider,
    )

    cloned = await clone_source_at_boundary(
        source_run_dir=request.source_run_dir,
        runs_dir=request.runs_dir,
        scenario_name=request.scenario_name,
        truncate_after_offset=location.end_offset,
    )

    rewritten_events = await load_events(log_path=cloned.log_path)
    build_rewind_state_at_event(
        events=rewritten_events,
        target_event_id=boundary.target_event_id,
        cutoff_round=entry_round,
        agent_filters={},
    )

    config_path = write_fork_run_config(cloned=cloned, scenario_config=fork_config.scenario_config)

    source_run_id = compose_run_id(
        scenario_name=request.scenario_name,
        run_dir_name=request.source_run_dir.name,
    )
    if request.replaced_agent_id is None:
        blocked_tool_call_channels: list[str] = []
        visible_channels: list[str] = []
    else:
        blocked_tool_call_channels = sorted(
            scenario_cls.get_replace_agent_blocked_tool_call_channels()
        )
        assert request.channels_with_visible_history is not None
        visible_channels = list(request.channels_with_visible_history)
    manifest = ReplaceManifest(
        source_run_id=source_run_id,
        source_run_dir=str(request.source_run_dir),
        round_start=entry_round,
        rounds_after_swap=fork_config.rounds_after_swap,
        target_event_id=boundary.target_event_id,
        replaced_agent_id=request.replaced_agent_id,
        replacement_model=request.model,
        replacement_provider=request.provider,
        channels_with_visible_history=visible_channels,
        blocked_tool_call_channels=blocked_tool_call_channels,
        channel_history_floors=dict(request.channel_history_floors),
        history_floor_round=request.history_floor_round,
        replaced_at=time.time(),
    )
    manifest_path = cloned.new_run_dir / REPLACE_MANIFEST_FILENAME
    manifest_path.write_bytes(orjson.dumps(manifest.model_dump()))

    return prepared_fork_run(
        cloned=cloned,
        scenario_name=request.scenario_name,
        model=subprocess_model,
        provider=subprocess_provider,
        config_path=config_path,
    )


async def replace_agent_in_run(request: ReplaceAgentRequest) -> ReplaceAgentResult:
    """Prepare and launch a replace-agent or fork-at-round run.

    The resumed subprocess is spawned detached as a side-effect; see
    :func:`prepare_replace_agent_run` for everything that happens before the
    launch.
    """
    prepared = await prepare_replace_agent_run(request=request)
    logger.info("Launching forked simulation: %s", " ".join(prepared.launch_cmd))
    launch_prepared_run(prepared=prepared)
    return ReplaceAgentResult(new_run_id=prepared.new_run_id, new_run_dir=prepared.new_run_dir)
