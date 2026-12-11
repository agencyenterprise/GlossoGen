"""The contract a server extension implements.

A server extension is a separate installed distribution that adds routes to the
server. It declares a :class:`ServerExtension` subclass under the entry-point
group ``glossogen.server_extension.v1``::

    [project.entry-points."glossogen.server_extension.v1"]
    my_extension = "my_package.extension:MyExtension"

The platform builds each declared class with no arguments when the server starts,
and hands it a :class:`ServerExtensionContext` when it asks for the routers. Any
number of extensions may be installed, and none is the usual case.
"""

from abc import ABC, abstractmethod
from pathlib import Path
from typing import NamedTuple

from fastapi import APIRouter


class ServerExtensionContext(NamedTuple):
    """What the server knows at startup that an extension's routes may read.

    ``runs_dir`` is the runs directory the server serves.
    """

    runs_dir: Path


class ServerExtension(ABC):
    """Contributes routers to the server, and names the paths among them that need no identity."""

    @abstractmethod
    def extension_name(self) -> str:
        """Return a short name for the extension, reported in startup logs."""

    @abstractmethod
    def unauthenticated_path_prefixes(self) -> tuple[str, ...]:
        """Return the path prefixes the extension serves with no identity.

        A request whose path starts with one of these skips the identity check
        entirely, in single-tenant and in multi-tenant mode. The server refuses to
        start when a prefix covers a route the platform or the identity provider
        registered, so a prefix can open only the extension's own routes.
        """

    @abstractmethod
    def routers(self, context: ServerExtensionContext) -> tuple[APIRouter, ...]:
        """Return the routers the extension adds to the server.

        Called once, while the app is built.
        """
