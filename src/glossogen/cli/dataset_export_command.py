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
from glossogen.run_export.export_limits import MAX_EXPORT_RUN_COUNT
from glossogen.run_export.export_run_record import load_export_run_records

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
            "The dataset's canary GUID, written into the card and every Parquet file. "
            "Generate it once (e.g. with uuidgen) and reuse it for every version"
        ),
    )
    parser.add_argument(
        "--max-runs",
        type=int,
        default=MAX_EXPORT_RUN_COUNT,
        help=f"Refuse a selection larger than this (default: {MAX_EXPORT_RUN_COUNT})",
    )


def _canary(raw: str) -> str:
    """The canary as a lowercase GUID, refusing a value that is not one."""
    try:
        return str(uuid.UUID(raw))
    except ValueError as exc:
        raise SystemExit(f"--canary must be a GUID, got {raw!r}") from exc


async def handle_export_dataset(args: argparse.Namespace) -> None:
    """Write the selected runs as a dataset folder at ``--out``.

    Reads the runs directory directly, so it needs no server and no database.
    """
    card_settings = CardSettings(
        pretty_name=args.pretty_name,
        license=args.license,
        canary=_canary(raw=args.canary),
    )
    out_dir = Path(args.out).resolve()
    try:
        check_dataset_folder_is_empty(out_dir=out_dir)
    except DatasetFolderNotEmpty as exc:
        raise SystemExit(str(exc)) from exc
    _, summaries = await resolved_local_runs(args=args)
    try:
        check_scenarios_loaded(
            scenario_names=sorted({summary.scenario_name for summary in summaries})
        )
    except ScenariosNotLoaded as exc:
        raise SystemExit(str(exc)) from exc
    records = await load_export_run_records(runs=summaries)
    logger.info("Writing %d runs as a dataset at %s", len(records), out_dir)
    tally = await asyncio.to_thread(
        write_dataset,
        records=records,
        out_dir=out_dir,
        card_settings=card_settings,
    )
    for table in tally.tables:
        logger.info("%s: %d rows", table.name, table.row_count)
    logger.info("Copied %d raw files", tally.raw_file_count)
    print(tally.card_path)
