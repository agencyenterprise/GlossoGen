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
from typing import Any, NamedTuple

import orjson

from glossogen.run_storage.event_parsing import run_event_parser

EVENT_SCHEMAS_DIR_NAME = "event_schemas"


class EventTypeDoc(NamedTuple):
    """One event type and the first line of its docstring."""

    event_type: str
    summary: str


class ScenarioEventSchema(NamedTuple):
    """Where one scenario's schema was written, and the event types it lists."""

    scenario_name: str
    path: Path
    event_types: list[EventTypeDoc]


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


def write_event_schemas(dataset_dir: Path, scenario_names: list[str]) -> list[ScenarioEventSchema]:
    """Write ``event_schemas/<scenario_name>.schema.json`` for each scenario."""
    schema_dir = dataset_dir / EVENT_SCHEMAS_DIR_NAME
    schema_dir.mkdir(parents=True, exist_ok=True)
    written: list[ScenarioEventSchema] = []
    for scenario_name in scenario_names:
        schema = run_event_parser(scenario_name=scenario_name).adapter.json_schema()
        path = schema_dir / f"{scenario_name}.schema.json"
        path.write_bytes(orjson.dumps(schema, option=orjson.OPT_INDENT_2 | orjson.OPT_SORT_KEYS))
        written.append(
            ScenarioEventSchema(
                scenario_name=scenario_name,
                path=path,
                event_types=_event_type_docs(schema=schema),
            )
        )
    return written


def _event_type_docs(schema: dict[str, Any]) -> list[EventTypeDoc]:
    """Each event type the schema's union admits, with its docstring's first line."""
    docs: list[EventTypeDoc] = []
    for definition in schema["$defs"].values():
        event_type = definition.get("properties", {}).get("event_type", {}).get("const")
        if not isinstance(event_type, str):
            continue
        description = str(definition.get("description", ""))
        docs.append(EventTypeDoc(event_type=event_type, summary=description.split("\n", 1)[0]))
    return sorted(docs)
