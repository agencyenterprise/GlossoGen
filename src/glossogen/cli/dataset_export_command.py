"""The ``export-dataset`` subcommand."""

import argparse
import asyncio
import logging
import uuid
from pathlib import Path

from glossogen.cli.local_run_selection import add_run_selection_flags, resolved_local_runs
from glossogen.cli.subcommand_parsers import SubcommandParsers
from glossogen.dataset_export.dataset_card import CardSettings
from glossogen.dataset_export.dataset_writer import (
    DatasetFolderNotEmpty,
    check_dataset_folder_is_empty,
    write_dataset,
)
from glossogen.dataset_export.event_schema_files import ScenariosNotLoaded, check_scenarios_loaded
from glossogen.models.event import RunStatus
from glossogen.run_export.export_run_record import load_export_run_records
from glossogen.run_storage.run_summary_models import RunSummary

logger = logging.getLogger(__name__)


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
    try:
        return str(uuid.UUID(raw))
    except ValueError as exc:
        logger.exception("--canary is not a GUID")
        raise SystemExit(f"--canary must be a GUID, got {raw!r}") from exc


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
    """Exit cleanly unless ``out_dir`` is absent or an empty folder."""
    try:
        check_dataset_folder_is_empty(out_dir=out_dir)
    except DatasetFolderNotEmpty as exc:
        logger.exception("Refusing to write the dataset into %s", out_dir)
        raise SystemExit(str(exc)) from exc


def _check_scenarios(summaries: list[RunSummary]) -> None:
    """Exit cleanly unless every selected run's scenario is loaded."""
    try:
        check_scenarios_loaded(
            scenario_names=sorted({summary.scenario_name for summary in summaries})
        )
    except ScenariosNotLoaded as exc:
        logger.exception("A selected run's scenario is not loaded")
        raise SystemExit(str(exc)) from exc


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
    logger.info("Copied %d raw files", tally.raw_file_count)
    print(tally.card_path)
