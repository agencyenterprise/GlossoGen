"""A run summary's message count, duration and cost, and what each is when it is not known.

``total_messages`` counts the log's ``message_sent`` events. ``duration_seconds`` is
None for a run that has not ended. ``total_cost_usd`` is None when any of the run's
own responses had no price, and when the run logged no usage and recorded no total.
The run detail page applies the same rules. Priced at a flat $1 per token, except
the model named ``UNPRICED_MODEL``, which has no price.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import orjson
import pytest

from glossogen.model_catalog.token_pricing import TokenPricing
from glossogen.models.agent_model_settings import AgentModelSettings
from glossogen.models.event import (
    AgentRegistered,
    LLMResponseReceived,
    MessageSent,
    RunStatus,
    SimulationEnded,
    SimulationEvent,
    SimulationStarted,
    StopReason,
)
from glossogen.models.event_base import TokenUsage
from glossogen.models.message import SimulationMessage
from glossogen.run_export.lineage_columns import lineage_cells
from glossogen.run_storage.history_transfer_manifest import (
    HistoryTransferManifest,
    TransferredSeat,
    write_history_transfer_manifest,
)
from glossogen.run_storage.replace_manifest import REPLACE_MANIFEST_FILENAME, ReplaceManifest
from glossogen.run_storage.run_discovery import build_summary
from glossogen.run_storage.run_model_spend import ModelSpendFigures, run_total_cost_usd
from glossogen.run_storage.run_summary_models import RunSummary
from glossogen.server.runs.detail_reader import load_run_detail

STARTED_AT = datetime.fromtimestamp(1_700_000_000, tz=UTC)
RUN_DIR_NAME = "1700000000"
PRICED_MODEL = "claude-haiku-4-5-20251001"
UNPRICED_MODEL = "a-model-no-price-table-lists"
SUMMARY_BASIS = "last_played_models"

DOLLAR_PER_TOKEN = TokenPricing(
    input_per_mtok=1_000_000.0,
    output_per_mtok=1_000_000.0,
    cache_read_per_mtok=1_000_000.0,
    cache_write_per_mtok=1_000_000.0,
)


def flat_pricing(model: str, provider: str, at: datetime) -> TokenPricing | None:
    """Price every model at a dollar a token, except ``UNPRICED_MODEL``."""
    _ = provider, at
    if model == UNPRICED_MODEL:
        return None
    return DOLLAR_PER_TOKEN


@pytest.fixture(autouse=True)
def priced_at_a_dollar_per_token(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every reading of a log prices through ``token_pricing.find_pricing``."""
    monkeypatch.setattr("glossogen.model_catalog.token_pricing.find_pricing", flat_pricing)


def at(seconds: int) -> datetime:
    """A moment ``seconds`` after the run started."""
    return STARTED_AT + timedelta(seconds=seconds)


def started() -> SimulationStarted:
    return SimulationStarted(
        round_number=0,
        run_id=f"smoke/{RUN_DIR_NAME}",
        scenario_name="smoke",
        scenario_description="",
        channel_ids=["link"],
        provider="anthropic",
        scenario_config={},
    ).model_copy(update={"timestamp": STARTED_AT})


def registered(agent_id: str, model: str, provider: str) -> AgentRegistered:
    return AgentRegistered(
        round_number=0,
        agent_id=agent_id,
        role_name=agent_id,
        model=model,
        provider=provider,
        system_prompt="",
        channel_ids=["link"],
        tool_names=["send_message"],
        model_settings=AgentModelSettings(max_tokens=16384),
    ).model_copy(update={"timestamp": STARTED_AT})


def response(agent_id: str, tokens: int, seconds: int) -> LLMResponseReceived:
    """A response whose input and output come to ``tokens``, so it costs ``tokens`` dollars."""
    return LLMResponseReceived(
        round_number=1,
        agent_id=agent_id,
        text="sent",
        tool_calls=[],
        stop_reason=StopReason.END_TURN,
        usage=TokenUsage(
            input_tokens=max(tokens - 1, 0),
            output_tokens=min(tokens, 1),
            reasoning_tokens=0,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
        ),
    ).model_copy(update={"timestamp": at(seconds=seconds)})


def sent(message_id: str, seconds: int) -> MessageSent:
    return MessageSent(
        round_number=1,
        token_count=1,
        message=SimulationMessage(
            message_id=message_id,
            channel_id="link",
            sender_agent_id="first_agent",
            sender_display_name="First Agent",
            text="hello",
            timestamp=at(seconds=seconds),
            round_number=1,
        ),
    ).model_copy(update={"timestamp": at(seconds=seconds)})


def ended(total_messages: int, total_cost_usd: float, seconds: int) -> SimulationEnded:
    return SimulationEnded(
        round_number=1,
        reason=RunStatus.SCENARIO_COMPLETE,
        total_messages=total_messages,
        total_cost_usd=total_cost_usd,
    ).model_copy(update={"timestamp": at(seconds=seconds)})


def write_run(tmp_path: Path, events: list[SimulationEvent]) -> Path:
    """Write a run directory holding ``events`` as its log, and return the directory."""
    run_dir = tmp_path / "smoke" / RUN_DIR_NAME
    run_dir.mkdir(parents=True)
    (run_dir / "smoke.jsonl").write_bytes(
        b"\n".join(event.model_dump_json().encode() for event in events) + b"\n"
    )
    return run_dir


async def summary_of(run_dir: Path) -> RunSummary:
    summary = await build_summary(
        scenario_name="smoke", timestamp_dir=run_dir, evaluation_content_hash=None
    )
    assert summary is not None
    return summary


def write_replace_manifest(run_dir: Path, replaced_at: datetime) -> None:
    """Mark ``run_dir`` as a fork whose own events start at ``replaced_at``."""
    manifest = ReplaceManifest(
        source_run_id="smoke/1690000000",
        source_run_dir="/elsewhere/smoke/1690000000",
        round_start=2,
        rounds_after_swap=0,
        target_event_id="e-1",
        replaced_agent_id=None,
        replacement_model=None,
        replacement_provider=None,
        channels_with_visible_history=[],
        blocked_tool_call_channels=[],
        replaced_at=replaced_at.timestamp(),
    )
    (run_dir / REPLACE_MANIFEST_FILENAME).write_text(manifest.model_dump_json())


# --- total_messages ---------------------------------------------------------------


async def test_the_message_count_is_the_logs_message_sent_events(tmp_path: Path) -> None:
    """The end event's count is what the last process held in memory, and can be short."""
    run_dir = write_run(
        tmp_path=tmp_path,
        events=[
            started(),
            sent(message_id="m-1", seconds=1),
            sent(message_id="m-2", seconds=2),
            sent(message_id="m-3", seconds=3),
            ended(total_messages=1, total_cost_usd=0.5, seconds=4),
        ],
    )

    summary = await summary_of(run_dir=run_dir)
    detail = await load_run_detail(log_path=run_dir / "smoke.jsonl", children=[])

    assert summary.total_messages == 3
    assert detail.total_messages == 3


async def test_a_derived_runs_count_includes_the_messages_it_copied(tmp_path: Path) -> None:
    run_dir = write_run(
        tmp_path=tmp_path,
        events=[
            started(),
            sent(message_id="m-copied", seconds=1),
            sent(message_id="m-own", seconds=20),
            ended(total_messages=1, total_cost_usd=0.5, seconds=30),
        ],
    )
    write_replace_manifest(run_dir=run_dir, replaced_at=at(seconds=10))

    summary = await summary_of(run_dir=run_dir)

    assert summary.fork_at_round_source is not None
    assert summary.total_messages == 2


# --- duration_seconds -------------------------------------------------------------


async def test_a_run_that_never_ended_has_no_duration(tmp_path: Path) -> None:
    run_dir = write_run(
        tmp_path=tmp_path,
        events=[started(), sent(message_id="m-1", seconds=1)],
    )

    summary = await summary_of(run_dir=run_dir)
    detail = await load_run_detail(log_path=run_dir / "smoke.jsonl", children=[])

    assert summary.status is RunStatus.ERROR
    assert summary.duration_seconds is None
    assert detail.duration_seconds is None


async def test_a_finished_run_has_its_duration(tmp_path: Path) -> None:
    run_dir = write_run(
        tmp_path=tmp_path,
        events=[started(), ended(total_messages=0, total_cost_usd=0.0, seconds=90)],
    )

    summary = await summary_of(run_dir=run_dir)

    assert summary.duration_seconds == pytest.approx(90.0)


# --- total_cost_usd -----------------------------------------------------------------


async def test_a_self_hosted_run_costs_nothing(tmp_path: Path) -> None:
    """Its tokens are priced at zero because its GPU time is billed elsewhere."""
    run_dir = write_run(
        tmp_path=tmp_path,
        events=[
            started(),
            registered(agent_id="first_agent", model="Qwen/Qwen3-32B", provider="self-hosted"),
            response(agent_id="first_agent", tokens=10, seconds=1),
            ended(total_messages=0, total_cost_usd=0.0, seconds=2),
        ],
    )

    summary = await summary_of(run_dir=run_dir)
    detail = await load_run_detail(log_path=run_dir / "smoke.jsonl", children=[])

    assert summary.total_cost_usd == 0.0
    assert detail.total_cost_usd == 0.0


async def test_a_run_with_a_self_hosted_seat_costs_its_priced_seats(tmp_path: Path) -> None:
    run_dir = write_run(
        tmp_path=tmp_path,
        events=[
            started(),
            registered(agent_id="first_agent", model=PRICED_MODEL, provider="anthropic"),
            registered(agent_id="second_agent", model="Qwen/Qwen3-32B", provider="self-hosted"),
            response(agent_id="first_agent", tokens=10, seconds=1),
            response(agent_id="second_agent", tokens=10, seconds=2),
            ended(total_messages=0, total_cost_usd=0.0, seconds=3),
        ],
    )

    summary = await summary_of(run_dir=run_dir)

    assert summary.total_cost_usd == pytest.approx(10.0)


async def test_a_run_with_one_unpriced_seat_has_no_known_cost(tmp_path: Path) -> None:
    """The priced seat's spend alone would read as the whole run's."""
    run_dir = write_run(
        tmp_path=tmp_path,
        events=[
            started(),
            registered(agent_id="first_agent", model=PRICED_MODEL, provider="anthropic"),
            registered(agent_id="second_agent", model=UNPRICED_MODEL, provider="openai"),
            response(agent_id="first_agent", tokens=10, seconds=1),
            response(agent_id="second_agent", tokens=10, seconds=2),
            ended(total_messages=0, total_cost_usd=10.0, seconds=3),
        ],
    )

    summary = await summary_of(run_dir=run_dir)

    assert summary.total_cost_usd is None


async def test_unpriced_responses_copied_from_a_source_leave_the_cost_known(
    tmp_path: Path,
) -> None:
    """A fork that replaced its unpriced agent costs what its own responses cost."""
    run_dir = write_run(
        tmp_path=tmp_path,
        events=[
            started(),
            registered(agent_id="first_agent", model=UNPRICED_MODEL, provider="openai"),
            response(agent_id="first_agent", tokens=10, seconds=1),
            registered(agent_id="first_agent", model=PRICED_MODEL, provider="anthropic"),
            response(agent_id="first_agent", tokens=7, seconds=20),
            ended(total_messages=0, total_cost_usd=0.0, seconds=30),
        ],
    )
    write_replace_manifest(run_dir=run_dir, replaced_at=at(seconds=10))

    summary = await summary_of(run_dir=run_dir)

    assert summary.total_cost_usd == pytest.approx(7.0)


async def test_a_run_that_never_ended_and_logged_no_usage_has_no_known_cost(
    tmp_path: Path,
) -> None:
    run_dir = write_run(
        tmp_path=tmp_path,
        events=[
            started(),
            registered(agent_id="first_agent", model=PRICED_MODEL, provider="anthropic"),
            response(agent_id="first_agent", tokens=0, seconds=1),
            response(agent_id="first_agent", tokens=0, seconds=2),
        ],
    )

    summary = await summary_of(run_dir=run_dir)
    detail = await load_run_detail(log_path=run_dir / "smoke.jsonl", children=[])

    assert summary.total_cost_usd is None
    assert detail.total_cost_usd is None


async def test_a_run_that_never_ended_costs_its_priced_usage(tmp_path: Path) -> None:
    run_dir = write_run(
        tmp_path=tmp_path,
        events=[
            started(),
            registered(agent_id="first_agent", model=PRICED_MODEL, provider="anthropic"),
            response(agent_id="first_agent", tokens=4, seconds=1),
        ],
    )

    summary = await summary_of(run_dir=run_dir)

    assert summary.total_cost_usd == pytest.approx(4.0)


async def test_a_run_that_ended_before_any_response_cost_nothing(tmp_path: Path) -> None:
    run_dir = write_run(
        tmp_path=tmp_path,
        events=[
            started(),
            registered(agent_id="first_agent", model=PRICED_MODEL, provider="anthropic"),
            ended(total_messages=0, total_cost_usd=0.0, seconds=2),
        ],
    )

    summary = await summary_of(run_dir=run_dir)

    assert summary.total_cost_usd == 0.0


def test_a_recorded_total_stands_when_every_response_is_priced() -> None:
    """The recorded total also counts spend the log carries no usage for, such as a judge."""
    figures = ModelSpendFigures(priced_usd=2.0, unpriced_responses=0, responses=3, tokens=50)

    assert run_total_cost_usd(figures=figures, ended_total_usd=2.5) == 2.5
    assert run_total_cost_usd(figures=figures, ended_total_usd=0.0) == 2.0


def test_an_unpriced_response_overrides_a_recorded_total() -> None:
    figures = ModelSpendFigures(priced_usd=2.0, unpriced_responses=1, responses=3, tokens=50)

    assert run_total_cost_usd(figures=figures, ended_total_usd=2.5) is None


def test_responses_that_logged_no_tokens_leave_a_zero_total_unknown() -> None:
    figures = ModelSpendFigures(priced_usd=0.0, unpriced_responses=0, responses=3, tokens=0)

    assert run_total_cost_usd(figures=figures, ended_total_usd=0.0) is None


# --- history transfer ---------------------------------------------------------------


def write_history_transfer(run_dir: Path) -> None:
    write_history_transfer_manifest(
        run_dir=run_dir,
        manifest=HistoryTransferManifest(
            source_run_id="veyru/1690000000",
            source_run_dir="/somewhere/on/a/laptop/runs/veyru/1690000000",
            source_round_end=15,
            seats=[
                TransferredSeat(
                    agent_id="first_agent",
                    source_agent_id="field_observer",
                    source_model="claude-opus-5-5",
                    source_provider="anthropic",
                    history_file="transferred_history_first_agent.json",
                )
            ],
        ),
    )


async def test_a_history_transfer_run_carries_its_source(tmp_path: Path) -> None:
    run_dir = write_run(
        tmp_path=tmp_path,
        events=[started(), ended(total_messages=0, total_cost_usd=0.0, seconds=60)],
    )
    write_history_transfer(run_dir=run_dir)

    scanned = await summary_of(run_dir=run_dir)
    cached = await summary_of(run_dir=run_dir)
    detail = await load_run_detail(log_path=run_dir / "smoke.jsonl", children=[])

    assert scanned.history_transfer_source is not None
    assert scanned.history_transfer_source.source_run_id == "veyru/1690000000"
    assert scanned.history_transfer_source.source_round_end == 15
    assert [seat.source_agent_id for seat in scanned.history_transfer_source.seats] == [
        "field_observer"
    ]
    assert cached.history_transfer_source == scanned.history_transfer_source
    assert detail.history_transfer_source == scanned.history_transfer_source
    # A fresh run: its duration runs from its own start.
    assert scanned.duration_seconds == pytest.approx(60.0)


async def test_a_history_transfer_run_has_lineage_cells_without_the_source_folder(
    tmp_path: Path,
) -> None:
    run_dir = write_run(
        tmp_path=tmp_path,
        events=[started(), ended(total_messages=0, total_cost_usd=0.0, seconds=60)],
    )
    write_history_transfer(run_dir=run_dir)

    cells = lineage_cells(summary=await summary_of(run_dir=run_dir))

    assert cells["derivation_type"] == "history_transfer"
    assert cells["lineage.source_run_id"] == "veyru/1690000000"
    assert cells["lineage.source_round_end"] == "15"
    assert orjson.loads(cells["lineage.seats"]) == [
        {
            "agent_id": "first_agent",
            "source_agent_id": "field_observer",
            "source_model": "claude-opus-5-5",
            "source_provider": "anthropic",
        }
    ]
    assert not [value for value in cells.values() if "/somewhere/on/a/laptop" in value]


# --- the summary cache --------------------------------------------------------------


def cache_from_an_earlier_build() -> dict[str, object]:
    """A complete cache as a build before the current rules wrote it, without ``basis``."""
    return {
        "scenario_name": "smoke",
        "scenario_description": "",
        "scenario_config": {},
        "provider": "anthropic",
        "total_messages": 999,
        "total_cost_usd": 0.0,
        "duration_seconds": 2.0,
        "status": "scenario_complete",
        "models": [PRICED_MODEL],
        "agent_models": [],
        "current_round": 1,
        "round_results": [],
        "fork_source": None,
        "replace_agent_source": None,
        "cross_run_replace_agent_source": None,
        "fork_at_round_source": None,
        "cost_basis": "own_events",
    }


async def test_a_cache_written_under_earlier_rules_is_rescanned_and_rewritten(
    tmp_path: Path,
) -> None:
    run_dir = write_run(
        tmp_path=tmp_path,
        events=[
            started(),
            registered(agent_id="first_agent", model=UNPRICED_MODEL, provider="openai"),
            response(agent_id="first_agent", tokens=10, seconds=1),
            sent(message_id="m-1", seconds=1),
            ended(total_messages=999, total_cost_usd=0.0, seconds=2),
        ],
    )
    write_history_transfer(run_dir=run_dir)
    cache_path = run_dir / "run_summary_cache.json"
    cache_path.write_bytes(orjson.dumps(cache_from_an_earlier_build()))

    summary = await summary_of(run_dir=run_dir)

    assert summary.total_messages == 1
    assert summary.total_cost_usd is None
    assert summary.history_transfer_source is not None
    rewritten = orjson.loads(cache_path.read_bytes())
    assert rewritten["basis"] == SUMMARY_BASIS
    assert rewritten["total_messages"] == 1
    assert rewritten["total_cost_usd"] is None
    assert [path.name for path in run_dir.glob(".*.pending")] == []


async def test_a_cache_written_under_the_current_rules_is_read_without_a_rescan(
    tmp_path: Path,
) -> None:
    """The log is unparseable, so an answer can only come from the cache."""
    run_dir = tmp_path / "smoke" / RUN_DIR_NAME
    run_dir.mkdir(parents=True)
    (run_dir / "smoke.jsonl").write_text("this is not json\n")
    cache = cache_from_an_earlier_build()
    del cache["cost_basis"]
    cache["total_cost_usd"] = None
    cache["history_transfer_source"] = None
    cache["basis"] = SUMMARY_BASIS
    (run_dir / "run_summary_cache.json").write_bytes(orjson.dumps(cache))

    summary = await summary_of(run_dir=run_dir)

    assert summary.total_messages == 999
    assert summary.total_cost_usd is None
