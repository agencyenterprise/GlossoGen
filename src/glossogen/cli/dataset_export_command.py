"""The ``export-dataset`` subcommand."""

import argparse
import asyncio
import logging
import re
from pathlib import Path

from glossogen.cli.local_run_selection import add_run_selection_flags, resolved_local_runs
from glossogen.cli.subcommand_parsers import SubcommandParsers
from glossogen.dataset_export.dataset_card import CardSettings
from glossogen.dataset_export.dataset_writer import write_dataset
from glossogen.models.event import RunStatus
from glossogen.run_export.export_run_record import load_export_run_records
from glossogen.run_storage.event_parsing import run_event_parser
from glossogen.run_storage.run_summary_models import RunSummary

logger = logging.getLogger(__name__)

_GUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def add_export_dataset_parser(subparsers: SubcommandParsers) -> None:
    """Add the ``export-dataset`` subcommand and its flags."""
    parser = subparsers.add_parser(
        "export-dataset",
        help=(
            "Export many runs as a dataset folder for the Hugging Face Hub: Parquet "
            "tables, agent conversations, raw run files and a dataset card"
        ),
    )
    parser.add_argument(
        "--runs-dir",
        type=str,
        default="./runs",
        help="Directory holding the run data (default: ./runs)",
    )
    parser.add_argument(
        "--out",
        type=str,
        required=True,
        help="Folder to write the dataset into; it must be absent or empty",
    )
    add_run_selection_flags(parser=parser, verb="Export")
    parser.add_argument(
        "--pretty-name",
        type=str,
        required=True,
        help="The dataset's name, for the card's title and its pretty_name field",
    )
    parser.add_argument(
        "--license",
        type=str,
        required=True,
        help="The card's license field, as a Hugging Face license id (e.g. cc-by-4.0)",
    )
    parser.add_argument(
        "--canary",
        type=str,
        required=True,
        help=(
            "The dataset's canary GUID, written into the card. Generate it once "
            "(e.g. with uuidgen) and reuse it for every version"
        ),
    )
    parser.add_argument(
        "--include-unfinished",
        action="store_true",
        help=(
            f"Also export runs whose status is not {RunStatus.SCENARIO_COMPLETE.value}. "
            "Without it, those runs are left out of the selection"
        ),
    )


def _canary(raw: str) -> str:
    """The canary as a lowercase GUID, refusing a value that is not one."""
    canary = raw.lower()
    if _GUID_RE.fullmatch(canary) is None:
        raise SystemExit(f"--canary must be a GUID, got {raw!r}")
    return canary


def _finished_runs(summaries: list[RunSummary]) -> list[RunSummary]:
    """The runs that reached the end of their scenario, refusing a selection with none."""
    finished = [summary for summary in summaries if summary.status == RunStatus.SCENARIO_COMPLETE]
    skipped = len(summaries) - len(finished)
    if not finished:
        raise SystemExit(
            f"None of the {len(summaries)} selected runs is finished. Pass "
            "--include-unfinished to export them anyway."
        )
    if skipped:
        logger.info(
            "Leaving out %d of %d selected runs that are not finished; pass "
            "--include-unfinished to keep them",
            skipped,
            len(summaries),
        )
    return finished


def _check_destination(out_dir: Path) -> None:
    """Exit unless ``out_dir`` is absent or an empty folder."""
    if out_dir.exists() and not out_dir.is_dir():
        raise SystemExit(f"{out_dir} is a file; a dataset is written into a folder")
    if out_dir.exists() and any(out_dir.iterdir()):
        raise SystemExit(f"{out_dir} is not empty; a dataset is written into an empty folder")


def _check_scenarios(summaries: list[RunSummary]) -> None:
    """Exit unless every selected run's scenario is loaded.

    The message table reads a run's primary channels and teams through its scenario's
    code, so a scenario this process has not loaded leaves those columns empty.
    """
    scenario_names = sorted({summary.scenario_name for summary in summaries})
    missing = [
        name for name in scenario_names if not run_event_parser(scenario_name=name).scenario_loaded
    ]
    if missing:
        raise SystemExit(
            f"No scenario named {', '.join(missing)} is loaded, so the dataset cannot "
            "say which of those runs' channels are primary. Load it with --scenarios before the "
            "subcommand, or leave its runs out of the selection."
        )


async def handle_export_dataset(args: argparse.Namespace) -> None:
    """Write the selected runs as a dataset folder at ``--out``.

    Reads the runs directory directly, so it needs no server and no database. A failed
    write leaves the folder partly written.
    """
    card_settings = CardSettings(
        pretty_name=args.pretty_name,
        license=args.license,
        canary=_canary(raw=args.canary),
    )
    out_dir = Path(args.out).resolve()
    _check_destination(out_dir=out_dir)
    _, summaries = await resolved_local_runs(args=args)
    if not args.include_unfinished:
        summaries = _finished_runs(summaries=summaries)
    _check_scenarios(summaries=summaries)
    records = await load_export_run_records(runs=summaries)
    logger.info("Writing %d runs as a dataset at %s", len(records), out_dir)
    tally = await asyncio.to_thread(
        write_dataset,
        records=records,
        runs_dir=Path(args.runs_dir).resolve(),
        out_dir=out_dir,
        card_settings=card_settings,
    )
    for table in tally.tables:
        logger.info("%s: %d rows", table.name, table.row_count)
    logger.info(
        "Copied %d raw files; left out %d files in run subfolders",
        tally.raw_file_count,
        tally.raw_files_left_out,
    )
    print(tally.card_path)
