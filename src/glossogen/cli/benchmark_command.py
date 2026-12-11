"""The ``benchmark`` subcommand: ``glossogen benchmark publish`` writes the public benchmark.

Publishing reads the runs a manifest lists from a runs directory, refuses unless
every one qualifies, and uploads their event logs and the snapshot to the store
the environment selects: the bucket when every ``BENCHMARK_BUCKET_*`` variable is
set, ``<runs-dir>/_public_benchmark`` when none is.
"""

import argparse
import logging
import os
from datetime import UTC, datetime
from pathlib import Path

from glossogen.cli.subcommand_parsers import SubcommandParsers
from glossogen.public_benchmark.benchmark_bucket_settings import (
    InvalidBucketSettings,
    bucket_settings_from_environment,
)
from glossogen.public_benchmark.benchmark_publication import publish_benchmark
from glossogen.public_benchmark.benchmark_publish_refusal import PublishRefused
from glossogen.public_benchmark.benchmark_snapshot_models import BenchmarkSnapshot
from glossogen.public_benchmark.benchmark_store_selection import benchmark_store_for

logger = logging.getLogger(__name__)

PUBLISH_ACTION = "publish"


def add_benchmark_parser(subparsers: SubcommandParsers) -> None:
    """Add the ``benchmark`` subcommand and its ``publish`` action."""
    benchmark_parser = subparsers.add_parser(
        "benchmark",
        help="Publish the public benchmark page's snapshot from finished, evaluated runs.",
    )
    actions = benchmark_parser.add_subparsers(dest="benchmark_action", required=True)
    publish_parser = actions.add_parser(
        PUBLISH_ACTION,
        help=(
            "Check the manifest's runs, then upload their event logs and the snapshot to "
            "the bucket named by BENCHMARK_BUCKET_*, or to <runs-dir>/_public_benchmark "
            "when no bucket is configured."
        ),
    )
    publish_parser.add_argument(
        "--runs-dir",
        dest="runs_dir",
        type=str,
        required=True,
        help="Root directory of the runs the manifest lists.",
    )
    publish_parser.add_argument(
        "--manifest",
        dest="manifest",
        type=str,
        required=True,
        help="Text file with one run id (<scenario>/<run_number>) per line; # starts a comment.",
    )
    publish_parser.add_argument(
        "--title",
        dest="title",
        type=str,
        required=True,
        help="The benchmark's title, shown at the top of the page.",
    )


async def handle_benchmark(args: argparse.Namespace) -> None:
    """Drive the ``glossogen benchmark`` subcommand."""
    if args.benchmark_action != PUBLISH_ACTION:
        raise SystemExit(f"Unknown benchmark action {args.benchmark_action!r}.")
    if not args.title.strip():
        raise SystemExit("--title must not be empty.")
    runs_dir = Path(args.runs_dir)
    try:
        bucket = bucket_settings_from_environment(environ=os.environ)
    except InvalidBucketSettings as incomplete:
        logger.exception("The benchmark bucket is partly configured")
        raise SystemExit(str(incomplete)) from incomplete
    store = benchmark_store_for(bucket=bucket, runs_dir=runs_dir)
    try:
        snapshot = await publish_benchmark(
            runs_dir=runs_dir,
            manifest_path=Path(args.manifest),
            title=args.title.strip(),
            published_at=datetime.now(tz=UTC),
            store=store,
        )
    except PublishRefused as refusal:
        logger.exception("The benchmark was not published")
        listed = "\n".join(f"  - {reason}" for reason in refusal.reasons)
        raise SystemExit(f"Nothing was published:\n{listed}") from refusal
    print(f"Published to {store.describe()}.")
    _print_summary(snapshot=snapshot)


def _print_summary(snapshot: BenchmarkSnapshot) -> None:
    """Print each setting with its models and run counts, so the publisher can check them."""
    print(f"{snapshot.title}, glossogen commit {snapshot.glossogen_commit}")
    for setting in snapshot.settings:
        knobs = ", ".join(f"{knob.name}={knob.value}" for knob in setting.setting_knobs)
        print(f"{setting.scenario_name} {knobs}".rstrip())
        for model in setting.models:
            print(
                f"  {model.provider}:{model.model} thinking={model.thinking} runs={len(model.runs)}"
            )
