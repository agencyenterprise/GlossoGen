"""The paginated listing and the export listing agree on what a filter means.

Both call `_apply_descriptor_filters`, and both then apply the enriched filters on
their own. That shared helper is the reason the two are supposed to agree, and this
is the test that says they do: for each filter, the run-id set the runs list would
show is the set an export of the same filter covers.

Without it the extraction is only an intention. The export router's tests stub
resolution out, so nothing else reaches this.

Driven with `pool=None`, which is the no-database path: descriptors come from a
filesystem walk of the runs directory built here. The test of rows for runs kept
in another runs directory stubs the database query instead.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple, cast
from uuid import UUID, uuid4

import orjson
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from glossogen.db.pool import DbPool
from glossogen.db.rows import RunRow
from glossogen.models.agent_model_settings import AgentModelSettings
from glossogen.models.event import (
    AgentRegistered,
    RunStatus,
    SimulationEnded,
    SimulationStarted,
)
from glossogen.run_storage.knob_filter import KnobFilter, parse_knob_filters
from glossogen.run_storage.run_discovery import build_summary
from glossogen.run_storage.run_summary_models import RunSummary
from glossogen.server.identity.identity_model import Identity
from glossogen.server.runs import listing
from glossogen.server.runs.listing import (
    list_all_labels_for_group,
    list_runs_matching_filters,
    list_runs_page,
)
from glossogen.server.runs.router import router

SCENARIOS = ("veyru", "spot_the_difference")
GROUP_ID = uuid4()


@pytest.mark.parametrize("limit", [0, -1, 10_001])
def test_the_runs_endpoint_refuses_an_invalid_page_size(limit: int) -> None:
    app = FastAPI()
    app.include_router(router)

    response = TestClient(app).get(f"/api/g/local/runs?limit={limit}")

    assert response.status_code == 422


def started(
    run_id: str,
    scenario_name: str,
    scenario_config: dict[str, object],
) -> SimulationStarted:
    """The first event of a run."""
    return SimulationStarted(
        round_number=0,
        run_id=run_id,
        scenario_name=scenario_name,
        scenario_description="",
        channel_ids=["link"],
        provider="anthropic",
        scenario_config=scenario_config,
    )


ENDED = SimulationEnded(
    round_number=15,
    reason=RunStatus.SCENARIO_COMPLETE,
    total_messages=3,
    total_cost_usd=0.5,
)


def registered(agent_id: str) -> AgentRegistered:
    """One agent registration, so `contains_agent_id` has something to match."""
    return AgentRegistered(
        round_number=0,
        agent_id=agent_id,
        role_name=agent_id.replace("_", " ").title(),
        model="opus",
        provider="anthropic",
        system_prompt="",
        channel_ids=["link"],
        tool_names=["read_channel"],
        model_settings=AgentModelSettings(max_tokens=16384),
    )


def write_run(
    runs_dir: Path,
    scenario_name: str,
    run_dir_name: str,
    labels: list[str],
    agent_id: str,
    finished: bool,
    scenario_config: dict[str, object],
) -> None:
    """Write one run directory the discovery walk can read."""
    run_dir = runs_dir / scenario_name / run_dir_name
    run_dir.mkdir(parents=True)
    events = [
        started(
            run_id=run_dir_name,
            scenario_name=scenario_name,
            scenario_config=scenario_config,
        )
        .model_dump_json()
        .encode(),
        registered(agent_id=agent_id).model_dump_json().encode(),
    ]
    if finished:
        events.append(ENDED.model_dump_json().encode())
    (run_dir / f"{scenario_name}.jsonl").write_bytes(b"\n".join(events) + b"\n")
    (run_dir / "labels.json").write_bytes(orjson.dumps(labels))


@pytest.fixture(name="runs_dir")
def runs_dir_fixture(tmp_path: Path) -> Path:
    """Runs across two scenarios, two label sets, two agents, two statuses, two configs."""
    runs_dir = tmp_path / "runs"
    write_run(
        runs_dir=runs_dir,
        scenario_name="veyru",
        run_dir_name="1000000001",
        labels=["baseline_oss", "budget=800"],
        agent_id="field_observer",
        finished=True,
        scenario_config={
            "round_count": 15,
            "round_time_budget_seconds": 800,
            "postmortem_enabled": True,
        },
    )
    write_run(
        runs_dir=runs_dir,
        scenario_name="veyru",
        run_dir_name="1000000002",
        labels=["baseline_oss"],
        agent_id="stabilization_engineer",
        finished=False,
        scenario_config={
            "round_count": 15,
            "round_time_budget_seconds": 150,
            "postmortem_enabled": False,
        },
    )
    write_run(
        runs_dir=runs_dir,
        scenario_name="spot_the_difference",
        run_dir_name="1000000003",
        labels=["budget=800"],
        agent_id="field_observer",
        finished=True,
        scenario_config={
            "round_count": 15,
            "round_time_budget_seconds": 800,
            "postmortem_enabled": True,
        },
    )
    return runs_dir


class Filters(NamedTuple):
    """One filter set, spelled out, so both listings are called identically."""

    name: str
    scenarios: list[str]
    labels: list[str]
    run_id_contains: str | None
    status: RunStatus | None
    contains_agent_id: str | None
    knob_filters: list[KnobFilter]


def filters(
    name: str,
    scenarios: list[str] | None = None,
    labels: list[str] | None = None,
    run_id_contains: str | None = None,
    status: RunStatus | None = None,
    contains_agent_id: str | None = None,
    knobs: list[str] | None = None,
) -> Filters:
    """Build a filter set, leaving the ones not named empty."""
    return Filters(
        name=name,
        scenarios=scenarios if scenarios is not None else [],
        labels=labels if labels is not None else [],
        run_id_contains=run_id_contains,
        status=status,
        contains_agent_id=contains_agent_id,
        knob_filters=parse_knob_filters(raw_filters=knobs if knobs is not None else []),
    )


FILTERS: list[Filters] = [
    filters(name="none"),
    filters(name="one-scenario", scenarios=["veyru"]),
    filters(name="two-scenarios", scenarios=list(SCENARIOS)),
    filters(name="one-label", labels=["baseline_oss"]),
    filters(name="label-and", labels=["baseline_oss", "budget=800"]),
    filters(name="substring", run_id_contains="spot"),
    filters(name="substring-uppercase", run_id_contains="SPOT"),
    filters(name="substring-digits", run_id_contains="0000000"),
    filters(name="status-complete", status=RunStatus.SCENARIO_COMPLETE),
    filters(name="status-running", status=RunStatus.IN_PROGRESS),
    filters(name="agent", contains_agent_id="field_observer"),
    filters(name="agent-other", contains_agent_id="stabilization_engineer"),
    filters(name="scenario-and-label", scenarios=["veyru"], labels=["baseline_oss"]),
    filters(name="scenario-and-status", scenarios=["veyru"], status=RunStatus.SCENARIO_COMPLETE),
    filters(name="label-and-agent", labels=["budget=800"], contains_agent_id="field_observer"),
    filters(name="knob-ge", knobs=["round_time_budget_seconds>=200"]),
    filters(name="knob-lt", knobs=["round_time_budget_seconds<200"]),
    filters(name="knob-eq", knobs=["round_count=15"]),
    filters(name="knob-ne", knobs=["round_time_budget_seconds!=800"]),
    filters(name="knob-bool-true", knobs=["postmortem_enabled=true"]),
    filters(name="knob-bool-false", knobs=["postmortem_enabled=false"]),
    filters(name="knob-absent", knobs=["no_such_knob=1"]),
    filters(
        name="knob-and",
        knobs=["round_time_budget_seconds>=200", "postmortem_enabled=true"],
    ),
    filters(
        name="knob-and-scenario",
        scenarios=["veyru"],
        knobs=["round_time_budget_seconds>=200"],
    ),
    filters(
        name="knob-and-label",
        labels=["baseline_oss"],
        knobs=["postmortem_enabled=false"],
    ),
]


@pytest.mark.parametrize("chosen", FILTERS, ids=lambda f: f.name)
async def test_the_two_listings_select_the_same_runs(runs_dir: Path, chosen: Filters) -> None:
    """Any selection the runs list can show is one an export of it reproduces."""
    page = await list_runs_page(
        pool=None,
        runs_dir=runs_dir,
        group_id=GROUP_ID,
        scenarios=chosen.scenarios,
        labels=chosen.labels,
        run_id_contains=chosen.run_id_contains,
        status=chosen.status,
        contains_agent_id=chosen.contains_agent_id,
        knob_filters=chosen.knob_filters,
        cursor=None,
        limit=100,
    )
    exported = await list_runs_matching_filters(
        pool=None,
        runs_dir=runs_dir,
        group_id=GROUP_ID,
        scenarios=chosen.scenarios,
        labels=chosen.labels,
        run_id_contains=chosen.run_id_contains,
        status=chosen.status,
        contains_agent_id=chosen.contains_agent_id,
        knob_filters=chosen.knob_filters,
    )

    assert {run.run_id for run in page.runs} == {run.run_id for run in exported}
    assert page.total == len(exported)


# The three runs the fixture writes, by the knob values they recorded:
#   veyru/1000000001              budget 800, postmortem on
#   veyru/1000000002              budget 150, postmortem off
#   spot_the_difference/…003      budget 800, postmortem on
KNOB_SELECTIONS: list[tuple[str, list[str], set[str]]] = [
    (
        "ge-keeps-the-two-at-800",
        ["round_time_budget_seconds>=200"],
        {"veyru/1000000001", "spot_the_difference/1000000003"},
    ),
    ("lt-keeps-the-one-below", ["round_time_budget_seconds<200"], {"veyru/1000000002"}),
    (
        "bool-true-keeps-the-two-with-postmortem",
        ["postmortem_enabled=true"],
        {"veyru/1000000001", "spot_the_difference/1000000003"},
    ),
    ("bool-false-keeps-the-one-without", ["postmortem_enabled=false"], {"veyru/1000000002"}),
    (
        "and-narrows-to-the-intersection",
        ["round_time_budget_seconds>=200", "postmortem_enabled=true"],
        {"veyru/1000000001", "spot_the_difference/1000000003"},
    ),
    ("contradictory-conditions-keep-nothing", ["round_count=15", "round_count=16"], set()),
    ("a-knob-no-run-recorded-keeps-nothing", ["no_such_knob=1"], set()),
    ("an-ordering-operator-on-a-bool-keeps-nothing", ["postmortem_enabled>=1"], set()),
]


@pytest.mark.parametrize(
    ("raw_filters", "expected"),
    [(raw, expected) for _, raw, expected in KNOB_SELECTIONS],
    ids=[name for name, _, _ in KNOB_SELECTIONS],
)
async def test_a_knob_filter_selects_the_runs_recording_that_value(
    runs_dir: Path,
    raw_filters: list[str],
    expected: set[str],
) -> None:
    """Pins which runs each condition keeps.

    The agreement test above is satisfied by any filter both listings read the
    same way, including one that wrongly matches nothing. This says what the
    right answer is.
    """
    page = await list_runs_page(
        pool=None,
        runs_dir=runs_dir,
        group_id=GROUP_ID,
        scenarios=[],
        labels=[],
        run_id_contains=None,
        status=None,
        contains_agent_id=None,
        knob_filters=parse_knob_filters(raw_filters=raw_filters),
        cursor=None,
        limit=100,
    )
    assert {run.run_id for run in page.runs} == expected


# An empty log is what `claim_run_dir` leaves behind between creating the
# directory and the first event landing, so a simulation launched while a filter
# is applied is briefly in this state. A killed process leaves the other two.
ALL_RUN_IDS = {
    "veyru/1000000001",
    "veyru/1000000002",
    "spot_the_difference/1000000003",
}

BROKEN_LOGS: list[tuple[str, bytes]] = [
    ("an empty log", b""),
    ("a line that is not json", b"not json\n"),
    ("a line of truncated json", b'{"event_type": "simulation_st\n'),
    ("a line that is json but not an event", b'{"nothing": "here"}\n'),
]


@pytest.mark.parametrize(
    ("raw_filters", "expected"),
    [
        # Every run the fixture writes records round_count 15, so the condition
        # keeps all three and the broken one is the only thing that drops.
        (["round_count=15"], ALL_RUN_IDS),
        (["round_time_budget_seconds<200"], {"veyru/1000000002"}),
        ([], ALL_RUN_IDS),
    ],
    ids=["a-condition-every-run-meets", "a-condition-one-run-meets", "no-condition"],
)
@pytest.mark.parametrize(
    "payload",
    [payload for _, payload in BROKEN_LOGS],
    ids=[label for label, _ in BROKEN_LOGS],
)
async def test_a_run_whose_log_cannot_be_read_is_skipped_not_fatal(
    runs_dir: Path,
    payload: bytes,
    raw_filters: list[str],
    expected: set[str],
) -> None:
    """One unreadable run directory drops out; it does not fail the listing.

    Reading the config to filter on it has to be as forgiving as building a
    summary is, or a knob condition turns a half-written run directory into a
    500 for the whole page.
    """
    broken = runs_dir / "veyru" / "1000000009"
    broken.mkdir(parents=True)
    (broken / "veyru.jsonl").write_bytes(payload)

    knob_filters = parse_knob_filters(raw_filters=raw_filters)
    page = await list_runs_page(
        pool=None,
        runs_dir=runs_dir,
        group_id=GROUP_ID,
        scenarios=[],
        labels=[],
        run_id_contains=None,
        status=None,
        contains_agent_id=None,
        knob_filters=knob_filters,
        cursor=None,
        limit=100,
    )
    exported = await list_runs_matching_filters(
        pool=None,
        runs_dir=runs_dir,
        group_id=GROUP_ID,
        scenarios=[],
        labels=[],
        run_id_contains=None,
        status=None,
        contains_agent_id=None,
        knob_filters=knob_filters,
    )

    assert {run.run_id for run in page.runs} == expected
    assert {run.run_id for run in exported} == expected


async def test_the_export_listing_is_newest_first(runs_dir: Path) -> None:
    """It shares the paginated listing's order, so a caller can rely on either."""
    exported = await list_runs_matching_filters(
        pool=None,
        runs_dir=runs_dir,
        group_id=GROUP_ID,
        scenarios=[],
        labels=[],
        run_id_contains=None,
        status=None,
        contains_agent_id=None,
        knob_filters=[],
    )
    timestamps = [run.timestamp for run in exported]
    assert timestamps == sorted(timestamps, reverse=True)


async def test_a_filter_matching_nothing_returns_nothing(runs_dir: Path) -> None:
    """The empty result is a real answer, and both paths have to give it."""
    missing = ["no_such_label"]
    page = await list_runs_page(
        pool=None,
        runs_dir=runs_dir,
        group_id=GROUP_ID,
        scenarios=[],
        labels=missing,
        run_id_contains=None,
        status=None,
        contains_agent_id=None,
        knob_filters=[],
        cursor=None,
        limit=100,
    )
    exported = await list_runs_matching_filters(
        pool=None,
        runs_dir=runs_dir,
        group_id=GROUP_ID,
        scenarios=[],
        labels=missing,
        run_id_contains=None,
        status=None,
        contains_agent_id=None,
        knob_filters=[],
    )

    assert page.runs == []
    assert exported == []


async def test_the_label_union_ignores_a_labels_file_that_is_not_a_list(runs_dir: Path) -> None:
    """Before the shared reader, an object's keys leaked into the filesystem-mode union."""
    (runs_dir / "spot_the_difference" / "1000000003" / "labels.json").write_bytes(
        orjson.dumps({"leaked_key": ["budget=800"]})
    )
    app = SimpleNamespace(state=SimpleNamespace(runs_dir=runs_dir, db_pool=None))
    request = Request(scope={"type": "http", "method": "GET", "headers": [], "app": app})
    request.state.identity = Identity(
        user_id="local-user", active_group_id=uuid4(), is_local_mode=True
    )

    labels = await list_all_labels_for_group(request=request)

    assert labels == ["baseline_oss", "budget=800"]


ENRICHED_FILTERS = [chosen for chosen in FILTERS if chosen.status or chosen.contains_agent_id]


@pytest.mark.parametrize("chosen", ENRICHED_FILTERS, ids=lambda f: f.name)
async def test_the_enriched_filters_select_what_the_summaries_report(
    runs_dir: Path, chosen: Filters
) -> None:
    """The status and agent filters answer a completed run from its summary cache.

    The first listing writes the caches; the agreement test above never gets
    past it. This lists once to write them, then checks both listings against
    the unfiltered summaries, selected by the fields a summary reports.
    """
    everything = await list_runs_matching_filters(
        pool=None,
        runs_dir=runs_dir,
        group_id=GROUP_ID,
        scenarios=chosen.scenarios,
        labels=chosen.labels,
        run_id_contains=chosen.run_id_contains,
        status=None,
        contains_agent_id=None,
        knob_filters=chosen.knob_filters,
    )
    assert (runs_dir / "veyru" / "1000000001" / "run_summary_cache.json").exists()
    expected = [
        run
        for run in everything
        if (chosen.status is None or run.status == chosen.status)
        and (
            chosen.contains_agent_id is None
            or chosen.contains_agent_id in {agent.agent_id for agent in run.agent_models}
        )
    ]

    page = await list_runs_page(
        pool=None,
        runs_dir=runs_dir,
        group_id=GROUP_ID,
        scenarios=chosen.scenarios,
        labels=chosen.labels,
        run_id_contains=chosen.run_id_contains,
        status=chosen.status,
        contains_agent_id=chosen.contains_agent_id,
        knob_filters=chosen.knob_filters,
        cursor=None,
        limit=100,
    )
    exported = await list_runs_matching_filters(
        pool=None,
        runs_dir=runs_dir,
        group_id=GROUP_ID,
        scenarios=chosen.scenarios,
        labels=chosen.labels,
        run_id_contains=chosen.run_id_contains,
        status=chosen.status,
        contains_agent_id=chosen.contains_agent_id,
        knob_filters=chosen.knob_filters,
    )

    assert page.runs == expected
    assert exported == expected
    assert page.total == len(expected)


async def test_a_status_filter_builds_summaries_only_for_the_page(
    runs_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Completed runs are matched from their caches; only the page is enriched.

    The fixture's unfinished run has no cache, so matching builds its summary
    too. A regression to enriching every candidate builds all of them.
    """
    for second in range(4, 10):
        write_run(
            runs_dir=runs_dir,
            scenario_name="veyru",
            run_dir_name=f"100000000{second}",
            labels=[],
            agent_id="field_observer",
            finished=True,
            scenario_config={"round_count": 15},
        )
    await list_runs_matching_filters(
        pool=None,
        runs_dir=runs_dir,
        group_id=GROUP_ID,
        scenarios=[],
        labels=[],
        run_id_contains=None,
        status=None,
        contains_agent_id=None,
        knob_filters=[],
    )
    built: list[Path] = []

    async def counting_build_summary(
        scenario_name: str, timestamp_dir: Path, evaluation_content_hash: str | None
    ) -> RunSummary | None:
        built.append(timestamp_dir)
        return await build_summary(
            scenario_name=scenario_name,
            timestamp_dir=timestamp_dir,
            evaluation_content_hash=evaluation_content_hash,
        )

    monkeypatch.setattr(listing, "build_summary", counting_build_summary)

    first = await list_runs_page(
        pool=None,
        runs_dir=runs_dir,
        group_id=GROUP_ID,
        scenarios=[],
        labels=[],
        run_id_contains=None,
        status=RunStatus.SCENARIO_COMPLETE,
        contains_agent_id=None,
        knob_filters=[],
        cursor=None,
        limit=3,
    )
    second = await list_runs_page(
        pool=None,
        runs_dir=runs_dir,
        group_id=GROUP_ID,
        scenarios=[],
        labels=[],
        run_id_contains=None,
        status=RunStatus.SCENARIO_COMPLETE,
        contains_agent_id=None,
        knob_filters=[],
        cursor=first.next_cursor,
        limit=3,
    )

    unfinished = runs_dir / "veyru" / "1000000002"
    expected = [
        unfinished,
        *(Path(run.run_dir) for run in first.runs),
        unfinished,
        *(Path(run.run_dir) for run in second.runs),
    ]
    assert sorted(built) == sorted(expected)
    assert first.total == second.total == 8
    assert [run.run_id for run in first.runs] == [
        "veyru/1000000009",
        "veyru/1000000008",
        "veyru/1000000007",
    ]
    assert [run.run_id for run in second.runs] == [
        "veyru/1000000006",
        "veyru/1000000005",
        "veyru/1000000004",
    ]


async def test_an_export_status_filter_builds_summaries_only_for_its_matches(
    runs_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The export listing matches completed runs from their caches before enriching.

    Only the unfinished run, which has no cache, is built to decide; no
    completed run is killed, so nothing else is.
    """
    await list_runs_matching_filters(
        pool=None,
        runs_dir=runs_dir,
        group_id=GROUP_ID,
        scenarios=[],
        labels=[],
        run_id_contains=None,
        status=None,
        contains_agent_id=None,
        knob_filters=[],
    )
    built: list[Path] = []

    async def counting_build_summary(
        scenario_name: str, timestamp_dir: Path, evaluation_content_hash: str | None
    ) -> RunSummary | None:
        built.append(timestamp_dir)
        return await build_summary(
            scenario_name=scenario_name,
            timestamp_dir=timestamp_dir,
            evaluation_content_hash=evaluation_content_hash,
        )

    monkeypatch.setattr(listing, "build_summary", counting_build_summary)

    exported = await list_runs_matching_filters(
        pool=None,
        runs_dir=runs_dir,
        group_id=GROUP_ID,
        scenarios=[],
        labels=[],
        run_id_contains=None,
        status=RunStatus.KILLED,
        contains_agent_id=None,
        knob_filters=[],
    )

    assert exported == []
    assert built == [runs_dir / "veyru" / "1000000002"]


class _OneConnectionPool:
    """Stands in for the Postgres pool; the stubbed query never reads the connection."""

    @asynccontextmanager
    async def connection(self) -> AsyncGenerator[None]:
        yield None


def _runs_row(run_dir_name: str, scenario_name: str, labels: list[str]) -> RunRow:
    """A ``runs`` row created at the second its run directory name encodes."""
    return RunRow(
        id=int(run_dir_name),
        group_id=GROUP_ID,
        scenario=scenario_name,
        run_dir_name=run_dir_name,
        status="scenario_complete",
        created_at=datetime.fromtimestamp(int(run_dir_name), tz=UTC),
        created_by_user_id=None,
        source_run_scenario=None,
        source_run_dir_name=None,
        evaluation_content_hash=None,
        labels=labels,
    )


async def test_pages_skip_runs_rows_whose_run_directory_is_elsewhere(
    runs_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rows for runs written to another runs directory leave no page short or empty.

    The two newest rows name runs that are not under ``runs_dir``. Paged two at
    a time, the listing still returns the three runs that are, and its total
    counts only those three.
    """
    rows = [
        _runs_row(run_dir_name="1000000005", scenario_name="veyru", labels=[]),
        _runs_row(run_dir_name="1000000004", scenario_name="veyru", labels=[]),
        _runs_row(
            run_dir_name="1000000003",
            scenario_name="spot_the_difference",
            labels=["budget=800"],
        ),
        _runs_row(run_dir_name="1000000002", scenario_name="veyru", labels=["baseline_oss"]),
        _runs_row(
            run_dir_name="1000000001",
            scenario_name="veyru",
            labels=["baseline_oss", "budget=800"],
        ),
    ]

    async def list_rows(
        conn: object, group_id: UUID, scenario: str | None, limit: int, offset: int
    ) -> list[RunRow]:
        assert conn is None
        assert group_id == GROUP_ID
        assert scenario is None
        return rows[offset : offset + limit]

    monkeypatch.setattr(listing, "db_list_runs_for_group", list_rows)

    pages: list[list[str]] = []
    totals: list[int] = []
    cursor: str | None = None
    while True:
        page = await list_runs_page(
            pool=cast(DbPool, _OneConnectionPool()),
            runs_dir=runs_dir,
            group_id=GROUP_ID,
            scenarios=[],
            labels=[],
            run_id_contains=None,
            status=None,
            contains_agent_id=None,
            knob_filters=[],
            cursor=cursor,
            limit=2,
        )
        pages.append([run.run_id for run in page.runs])
        totals.append(page.total)
        cursor = page.next_cursor
        if cursor is None:
            break

    assert pages == [
        ["spot_the_difference/1000000003", "veyru/1000000002"],
        ["veyru/1000000001"],
    ]
    assert totals == [3, 3]
