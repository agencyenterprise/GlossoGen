"""Reading plug-in declarations from entry-point groups whose names carry a contract version.

A distribution declares a plug-in under a group such as
``glossogen.identity_provider.v1``. The number at the end is the version of the
contract the plug-in was written against. :func:`read_versioned_declarations` reads
every group with one prefix in a single pass over installed metadata, and splits
the declarations into those under the group this platform reads and those under
any other version. A group with the prefix but no version, such as
``glossogen.identity_provider``, counts as another version.

Reading imports nothing: ``importlib.metadata`` answers from installed metadata.
Loading a declared class is the caller's step.
"""

import logging
import re
from collections.abc import Iterable
from importlib.metadata import EntryPoint, entry_points
from typing import NamedTuple

logger = logging.getLogger(__name__)


class VersionedDeclarations(NamedTuple):
    """Every installed declaration under one prefix, split by whether this platform reads it.

    ``current`` maps each name declared under the group this platform reads to its
    first declaration. ``repeated`` maps each name declared more than once in that
    group to the value of every declaration. ``other_groups`` maps a name to the
    group it was declared under instead, so a caller can explain a declaration it
    cannot read rather than treat it as absent.
    """

    current: dict[str, EntryPoint]
    repeated: dict[str, list[str]]
    other_groups: dict[str, str]


def versioned_group(prefix: str, version: int) -> str:
    """Return the group name for ``version``, such as ``glossogen.server_extension.v1``."""
    return f"{prefix}{version}"


def read_versioned_declarations(group_prefix: str, current_group: str) -> VersionedDeclarations:
    """Return the declarations under every group starting with ``group_prefix``.

    ``group_prefix`` ends with ``.v``, and ``current_group`` is the group this
    platform reads, ``group_prefix`` followed by a version number.
    """
    unversioned_group = group_prefix.removesuffix(".v")
    versioned = re.compile(rf"^{re.escape(group_prefix)}\d+$")
    installed = entry_points()
    current: dict[str, EntryPoint] = {}
    repeated: dict[str, list[str]] = {}
    other_groups: dict[str, str] = {}
    for group in installed.groups:
        if group != unversioned_group and versioned.match(group) is None:
            continue
        declared = list(installed.select(group=group))
        if group == current_group:
            current = by_name(declared=declared, group=group)
            repeated = _repeated_names(declared=declared)
            continue
        for entry_point in declared:
            other_groups[entry_point.name] = group
    # A name declared under both the read group and another is readable, so it is
    # not a problem to report. That combination is what a half-finished migration
    # looks like: the new group added, the old one not yet removed.
    for name in current:
        other_groups.pop(name, None)
    return VersionedDeclarations(current=current, repeated=repeated, other_groups=other_groups)


def by_name(declared: Iterable[EntryPoint], group: str) -> dict[str, EntryPoint]:
    """Key entry points by name, keeping the first of any repeated name and logging the rest."""
    found: dict[str, EntryPoint] = {}
    for entry_point in declared:
        existing = found.get(entry_point.name)
        if existing is not None:
            logger.warning(
                "Two installed distributions declare %r in %s (%s and %s); keeping %s",
                entry_point.name,
                group,
                existing.value,
                entry_point.value,
                existing.value,
            )
            continue
        found[entry_point.name] = entry_point
    return found


def _repeated_names(declared: list[EntryPoint]) -> dict[str, list[str]]:
    """Return each name declared more than once, with the value of every declaration."""
    values_by_name: dict[str, list[str]] = {}
    for entry_point in declared:
        values_by_name.setdefault(entry_point.name, []).append(entry_point.value)
    return {name: values for name, values in values_by_name.items() if len(values) > 1}
