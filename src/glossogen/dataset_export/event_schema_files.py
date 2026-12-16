"""The JSON Schema of each scenario's event log, written beside the raw runs.

A run's event log holds the platform's events and the events its scenario declares,
one JSON object per line. The schema is the one the run readers validate those lines
with, so each event's fields, types and docstring are as this glossogen version reads
them. Older logs can lack a field that the schema marks as required, since the
readers fill some fields in on such lines.

A scenario that this process has not loaded has no schema for its own events, so a
dataset holding its runs is refused rather than written with a partial schema.
"""

from pathlib import Path

import orjson

from glossogen.run_storage.event_parsing import run_event_parser

EVENT_SCHEMAS_DIR_NAME = "event_schemas"


class ScenariosNotLoaded(Exception):
    """Raised when a dataset would hold runs of scenarios this process has not loaded."""


def check_scenarios_loaded(scenario_names: list[str]) -> None:
    """Raise :class:`ScenariosNotLoaded` naming every scenario in ``scenario_names`` not loaded."""
    missing = [
        name for name in scenario_names if not run_event_parser(scenario_name=name).scenario_loaded
    ]
    if missing:
        raise ScenariosNotLoaded(
            f"No scenario named {', '.join(missing)} is loaded, so the dataset cannot "
            "describe those runs' own events. Load it with --scenarios before the "
            "subcommand, or leave its runs out of the selection."
        )


def write_event_schemas(dataset_dir: Path, scenario_names: list[str]) -> None:
    """Write ``event_schemas/<scenario_name>.schema.json`` for each scenario."""
    schema_dir = dataset_dir / EVENT_SCHEMAS_DIR_NAME
    schema_dir.mkdir(parents=True, exist_ok=True)
    for scenario_name in scenario_names:
        schema = run_event_parser(scenario_name=scenario_name).adapter.json_schema()
        path = schema_dir / f"{scenario_name}.schema.json"
        path.write_bytes(orjson.dumps(schema, option=orjson.OPT_INDENT_2 | orjson.OPT_SORT_KEYS))
