"""Reading summary caches written before the fork-at-round rename.

A cache in the pre-rename shape carries ``resume_at_round_source`` and boundary
fields named ``round_start``. Like every cache written before the current
summary rules, it carries no ``basis``, so the reader rescans the run's log
instead of translating the old fields.
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import orjson

from glossogen.models.event import RunStatus, SimulationEnded, SimulationStarted
from glossogen.run_storage.replace_manifest import REPLACE_MANIFEST_FILENAME, ReplaceManifest
from glossogen.run_storage.run_discovery import build_summary

RUN_DIR_NAME = "1700000000"


def _legacy_cache() -> dict[str, Any]:
    """A cache in the pre-rename shape, complete with every then-required field."""
    return {
        "scenario_name": "smoke",
        "scenario_description": "cached run",
        "scenario_config": {"round_count": 25},
        "provider": "anthropic",
        "total_messages": 999,
        "total_cost_usd": 1.5,
        "duration_seconds": 60.0,
        "status": "scenario_complete",
        "models": ["claude-sonnet-4-6"],
        "agent_models": [],
        "current_round": 25,
        "round_results": [],
        "fork_source": None,
        "replace_agent_source": None,
        "cross_run_replace_agent_source": None,
        "resume_at_round_source": {
            "source_run_id": "smoke/1",
            "round_start": 16,
            "rounds_after_resume": 10,
            "target_event_id": "e-1",
            "resumed_at": "2026-06-15T12:00:00Z",
        },
    }


def _write_fork_at_round_manifest(run_dir: Path) -> None:
    """The manifest a fork-at-round run carries: entry round 16, ten rounds past it."""
    manifest = ReplaceManifest(
        source_run_id="smoke/1",
        source_run_dir="/elsewhere/smoke/1",
        round_start=16,
        rounds_after_swap=10,
        target_event_id="e-1",
        replaced_agent_id=None,
        replacement_model=None,
        replacement_provider=None,
        channels_with_visible_history=[],
        blocked_tool_call_channels=[],
        replaced_at=datetime(2026, 6, 15, 12, tzinfo=UTC).timestamp(),
    )
    (run_dir / REPLACE_MANIFEST_FILENAME).write_text(manifest.model_dump_json())


async def test_an_old_fork_cache_is_rescanned_from_the_log_and_manifest(tmp_path: Path) -> None:
    """round_start=16 in the manifest reads back as after_round=15 (+11)."""
    run_dir = tmp_path / RUN_DIR_NAME
    run_dir.mkdir()
    events = [
        SimulationStarted(
            round_number=0,
            run_id=f"smoke/{RUN_DIR_NAME}",
            scenario_name="smoke",
            scenario_description="rescanned run",
            channel_ids=["link"],
            provider="anthropic",
            scenario_config={"round_count": 25},
        ),
        SimulationEnded(
            round_number=25,
            reason=RunStatus.SCENARIO_COMPLETE,
            total_messages=999,
            total_cost_usd=1.5,
        ),
    ]
    (run_dir / "smoke.jsonl").write_bytes(
        b"\n".join(event.model_dump_json().encode() for event in events) + b"\n"
    )
    _write_fork_at_round_manifest(run_dir=run_dir)
    cache_path = run_dir / "run_summary_cache.json"
    cache_path.write_bytes(orjson.dumps(_legacy_cache()))

    summary = await build_summary(
        scenario_name="smoke", timestamp_dir=run_dir, evaluation_content_hash=None
    )

    assert summary is not None
    assert summary.scenario_description == "rescanned run"
    assert summary.total_messages == 0
    assert summary.fork_at_round_source is not None
    assert summary.fork_at_round_source.after_round == 15
    assert summary.fork_at_round_source.rounds_after == 11
    rewritten = orjson.loads(cache_path.read_bytes())
    assert "resume_at_round_source" not in rewritten
    assert rewritten["fork_at_round_source"]["after_round"] == 15


async def test_an_old_cache_beside_an_unreadable_log_gives_no_summary(tmp_path: Path) -> None:
    """The old cache's values are not served when the log cannot be rescanned."""
    run_dir = tmp_path / RUN_DIR_NAME
    run_dir.mkdir()
    (run_dir / "smoke.jsonl").write_text("this is not json\n")
    (run_dir / "run_summary_cache.json").write_bytes(orjson.dumps(_legacy_cache()))

    summary = await build_summary(
        scenario_name="smoke", timestamp_dir=run_dir, evaluation_content_hash=None
    )

    assert summary is None
