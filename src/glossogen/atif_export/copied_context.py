"""Which of a run's events are copied context, and the history each seeded seat started from.

A fork-at-round, replace-agent or cross-run run copies its source's log up to the
boundary event its manifest names. Every event up to and including that one is
copied. A replaced or imported seat is not shown those events as its own past: it
starts from a seed rebuilt with the same filter its first launch used. An in-run
swap seeds the swapped-in agent the same way at the swap round.

A history-transfer run copies no events. Each of its transferred seats starts from
the history saved in the run directory at launch: a source agent's turns, then the
message that opens the new run.

The seeds are rebuilt rather than read from ``resume_context_*.json``, because a
crashed derived run that is resumed again overwrites that file with the later
resume's history.
"""

from pathlib import Path
from typing import NamedTuple

from pydantic import BaseModel
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    SystemPromptPart,
    UserPromptPart,
)

from glossogen.atif_export.seed_history_steps import user_prompt_text
from glossogen.model_catalog.provider_catalog import Provider
from glossogen.models.event import AgentRegistered, AgentSwappedMidRun, SimulationEvent
from glossogen.run_replay.message_history_builder import build_message_history
from glossogen.run_replay.resume_state_loader import (
    ForkProgress,
    read_fork_manifest_info,
    rebuild_fork_state,
    seeded_seat_filters,
)
from glossogen.run_replay.transferred_history import read_transferred_history
from glossogen.run_storage.history_transfer_manifest import (
    HistoryTransferManifest,
    read_history_transfer_manifest,
)
from glossogen.scenario_contract.platform_runner_prompts import registered_prompts


class HistoryTransferSource(BaseModel):
    """The source run, the last source round, and the source agent a seat's history came from."""

    source_run_id: str
    source_round_end: int
    source_agent_id: str
    source_model: str
    source_provider: str


class TransferredHistory(NamedTuple):
    """The history a history-transfer seat started with, split where the new run begins.

    ``system_prompt`` is the source agent's, which the model kept, and
    ``source_turns`` the source agent's turns after it. ``opening_prompt`` is the
    message that opens the new run.
    """

    system_prompt: str
    source_turns: list[ModelMessage]
    opening_prompt: str
    source: HistoryTransferSource


class CopiedContext(NamedTuple):
    """What a run copied from its source.

    ``copied_event_ids`` holds every event up to and including the manifest's
    boundary. ``seeded_agent_id`` is the replaced or imported seat, ``None`` for a
    fork-at-round or an underived run, and ``boundary_seed`` the history it started
    from after the boundary. ``transferred_histories`` maps each seat of a
    history-transfer run to the history it started with.
    """

    copied_event_ids: frozenset[str]
    seeded_agent_id: str | None
    boundary_seed: list[ModelMessage]
    transferred_histories: dict[str, TransferredHistory]


NO_COPIED_CONTEXT = CopiedContext(
    copied_event_ids=frozenset(),
    seeded_agent_id=None,
    boundary_seed=[],
    transferred_histories={},
)


async def load_copied_context(run_dir: Path, events: list[SimulationEvent]) -> CopiedContext:
    """Read the run's manifests: the copied events and seeded seat, and the transferred seats."""
    copied = await _load_fork_context(run_dir=run_dir, events=events)
    transfer_manifest = read_history_transfer_manifest(run_dir=run_dir)
    if transfer_manifest is None:
        return copied
    return copied._replace(
        transferred_histories=await _load_transferred_histories(
            run_dir=run_dir, manifest=transfer_manifest
        )
    )


async def _load_fork_context(run_dir: Path, events: list[SimulationEvent]) -> CopiedContext:
    """Read the run's fork manifest and rebuild its seeded seat's history at the boundary.

    The seed is rebuilt the way the run's first launch built it, through
    :func:`rebuild_fork_state` at a pristine boundary.
    """
    manifest_info = read_fork_manifest_info(run_dir=run_dir)
    if manifest_info is None:
        return NO_COPIED_CONTEXT
    seeded_agent_id = manifest_info.replaced_agent_id
    if seeded_agent_id is None:
        return CopiedContext(
            copied_event_ids=_ids_through(
                events=events, target_event_id=manifest_info.target_event_id
            ),
            seeded_agent_id=None,
            boundary_seed=[],
            transferred_histories={},
        )
    state = rebuild_fork_state(
        events=events,
        manifest_info=manifest_info,
        progress=ForkProgress.PRISTINE,
        agent_filters=await seeded_seat_filters(manifest_info=manifest_info),
    )
    return CopiedContext(
        copied_event_ids=_ids_through(events=events, target_event_id=manifest_info.target_event_id),
        seeded_agent_id=seeded_agent_id,
        boundary_seed=state.agent_message_histories.get(seeded_agent_id, []),
        transferred_histories={},
    )


async def _load_transferred_histories(
    run_dir: Path, manifest: HistoryTransferManifest
) -> dict[str, TransferredHistory]:
    """Each transferred seat's saved history, split where the new run begins."""
    histories: dict[str, TransferredHistory] = {}
    for seat in manifest.seats:
        history = await read_transferred_history(path=run_dir / seat.history_file)
        histories[seat.agent_id] = TransferredHistory(
            system_prompt=_system_prompt(history=history),
            source_turns=history[:-1],
            opening_prompt=_opening_prompt(history=history),
            source=HistoryTransferSource(
                source_run_id=manifest.source_run_id,
                source_round_end=manifest.source_round_end,
                source_agent_id=seat.source_agent_id,
                source_model=seat.source_model,
                source_provider=seat.source_provider,
            ),
        )
    return histories


def _system_prompt(history: list[ModelMessage]) -> str:
    """The system prompt parts ``history`` opens with, joined.

    Raises ``ValueError`` for a history with none.
    """
    parts = [
        part.content
        for message in history
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, SystemPromptPart)
    ]
    if not parts:
        raise ValueError("a transferred history holds no system prompt")
    return "\n\n".join(parts)


def _opening_prompt(history: list[ModelMessage]) -> str:
    """The user prompt of ``history``'s last message, which opens the new run.

    Raises ``ValueError`` when the last message is not a request holding one.
    """
    if not history or not isinstance(history[-1], ModelRequest):
        raise ValueError("a transferred history does not end with the run's opening message")
    prompts = [part for part in history[-1].parts if isinstance(part, UserPromptPart)]
    if not prompts:
        raise ValueError("a transferred history does not end with the run's opening message")
    return "\n".join(user_prompt_text(content=part.content) for part in prompts)


def build_swap_seed(
    events: list[SimulationEvent],
    swap: AgentSwappedMidRun,
    registration: AgentRegistered,
) -> list[ModelMessage]:
    """The history an in-run swap seeded the new agent with, as ``execute_agent_swap`` built it."""
    prompts = registered_prompts(registration=registration)
    swap_index = next(
        index for index, event in enumerate(events) if event.event_id == swap.event_id
    )
    return build_message_history(
        events=events[:swap_index],
        agent_id=swap.agent_id,
        system_prompt=prompts.full_system_prompt,
        runner_prompts=prompts.runner_prompts,
        target_timestamp=swap.timestamp,
        cutoff_round=swap.round_number,
        tool_calls_only=True,
        channel_visibility=swap.channel_visibility,
        history_floor_round=None,
        filter_below_round=None,
        split_parallel_tool_calls=swap.new_provider == Provider.SELF_HOSTED,
    )


def _ids_through(events: list[SimulationEvent], target_event_id: str) -> frozenset[str]:
    ids: set[str] = set()
    for event in events:
        ids.add(event.event_id)
        if event.event_id == target_event_id:
            return frozenset(ids)
    raise ValueError(f"Boundary event {target_event_id} is not in the run's log")
