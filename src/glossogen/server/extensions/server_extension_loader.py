"""Finding and building the installed server extensions.

Returns an empty tuple when nothing is declared. Every declaration that cannot be
honoured stops the server instead of being skipped: an operator who installed an
extension expects its routes to be served, and a server that starts without them
says nothing about why.
"""

import logging
from importlib.metadata import EntryPoint

from glossogen.server.extensions.server_extension import ServerExtension
from glossogen.server.versioned_entry_points import read_versioned_declarations, versioned_group

logger = logging.getLogger(__name__)

SERVER_EXTENSION_API_VERSION = 1
"""The version of the server-extension contract this platform reads.

It is written into the entry-point group name, so a distribution records the
version it was built against in its own metadata.
"""

SERVER_EXTENSION_ENTRY_POINT_GROUP_PREFIX = "glossogen.server_extension.v"
SERVER_EXTENSION_ENTRY_POINT_GROUP = versioned_group(
    prefix=SERVER_EXTENSION_ENTRY_POINT_GROUP_PREFIX, version=SERVER_EXTENSION_API_VERSION
)


class ServerExtensionNotLoadable(Exception):
    """A server extension is declared but cannot be used as declared."""


def load_server_extensions() -> tuple[ServerExtension, ...]:
    """Build every declared server extension, in name order.

    Raises :class:`ServerExtensionNotLoadable` when a declaration sits under a group
    this platform does not read, when two declarations share a name, or when a
    declaration fails to import, names something that is not a
    :class:`ServerExtension` subclass, or fails to build.
    """
    declarations = read_versioned_declarations(
        group_prefix=SERVER_EXTENSION_ENTRY_POINT_GROUP_PREFIX,
        current_group=SERVER_EXTENSION_ENTRY_POINT_GROUP,
    )
    if declarations.other_groups:
        described = ", ".join(
            f"{name!r} under {group!r}" for name, group in sorted(declarations.other_groups.items())
        )
        raise ServerExtensionNotLoadable(
            f"Server extension declared under a group this platform does not read: {described}. "
            f"This platform reads {SERVER_EXTENSION_ENTRY_POINT_GROUP!r}."
        )
    if declarations.repeated:
        described = "; ".join(
            f"{name!r} by {', '.join(values)}"
            for name, values in sorted(declarations.repeated.items())
        )
        raise ServerExtensionNotLoadable(
            f"Several server extensions are declared under one name in "
            f"{SERVER_EXTENSION_ENTRY_POINT_GROUP!r}: {described}."
        )
    if not declarations.current:
        logger.info("No server extension installed")
        return ()
    return tuple(
        _instantiate(name=name, entry_point=entry_point)
        for name, entry_point in sorted(declarations.current.items())
    )


def _instantiate(name: str, entry_point: EntryPoint) -> ServerExtension:
    """Import what an entry point names, check it is an extension class, and build one."""
    try:
        loaded: object = entry_point.load()
    except Exception as exc:
        logger.exception("Server extension entry point failed to import")
        raise ServerExtensionNotLoadable(
            f"Server extension {name!r} ({entry_point.value}) failed to import: {exc}"
        ) from exc
    if not isinstance(loaded, type) or not issubclass(loaded, ServerExtension):
        raise ServerExtensionNotLoadable(
            f"Server extension {name!r} ({entry_point.value}) is not a ServerExtension subclass"
        )
    try:
        extension = loaded()
    except Exception as exc:
        logger.exception("Server extension failed to build")
        raise ServerExtensionNotLoadable(
            f"Server extension {name!r} ({entry_point.value}) failed to build: {exc}"
        ) from exc
    logger.info("Server extension loaded: %s (%s)", extension.extension_name(), entry_point.value)
    return extension
