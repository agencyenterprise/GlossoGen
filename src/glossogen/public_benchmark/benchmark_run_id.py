"""``PublishedRunId``, the identifier of a run on the public benchmark.

A run id is ``<scenario>/<run_number>``, the same shape the runs directory uses.
Both parts are checked against a strict pattern, because the id becomes part of a
file path or a bucket key and arrives in a public URL.
"""

import re
from typing import NamedTuple

from glossogen.run_storage.run_identity import compose_run_id

SCENARIO_NAME_PATTERN = r"^[a-z][a-z0-9_]*$"
"""What a scenario name in a published run id may look like."""

RUN_NUMBER_PATTERN = r"^[0-9]+$"
"""What a run directory name in a published run id may look like."""

_SCENARIO_NAME = re.compile(SCENARIO_NAME_PATTERN)
_RUN_NUMBER = re.compile(RUN_NUMBER_PATTERN)


class InvalidRunId(ValueError):
    """A run id that is not ``<scenario>/<run_number>`` with both parts well formed."""


class PublishedRunId(NamedTuple):
    """A run on the benchmark: its scenario and its run directory's name."""

    scenario_name: str
    run_number: str

    def as_text(self) -> str:
        """Return the ``<scenario>/<run_number>`` form."""
        return compose_run_id(scenario_name=self.scenario_name, run_dir_name=self.run_number)


def run_id_problem(text: str) -> str | None:
    """Return what is wrong with ``text`` as a ``<scenario>/<run_number>`` run id, or ``None``."""
    parts = text.split("/")
    if len(parts) != 2:
        return f"{text!r} is not <scenario>/<run_number>"
    if _SCENARIO_NAME.fullmatch(parts[0]) is None:
        return f"{parts[0]!r} is not a scenario name"
    if _RUN_NUMBER.fullmatch(parts[1]) is None:
        return f"{parts[1]!r} is not a run number"
    return None


def parse_run_id(text: str) -> PublishedRunId:
    """Parse ``<scenario>/<run_number>``, raising ``InvalidRunId`` when it is malformed."""
    problem = run_id_problem(text=text)
    if problem is not None:
        raise InvalidRunId(problem)
    scenario_name, run_number = text.split("/")
    return PublishedRunId(scenario_name=scenario_name, run_number=run_number)


def published_run_id(scenario_name: str, run_number: str) -> PublishedRunId:
    """Build a run id from its two parts, raising ``InvalidRunId`` when either is malformed."""
    return parse_run_id(text=compose_run_id(scenario_name=scenario_name, run_dir_name=run_number))
