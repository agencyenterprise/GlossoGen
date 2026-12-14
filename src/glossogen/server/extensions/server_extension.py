"""The contract a server extension implements.

A server extension is a separate installed distribution that adds public routes to
the server. It declares a :class:`ServerExtension` subclass under the entry-point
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
    """Contributes routers that the server serves to anyone, under ``/api/public/<name>``."""

    @abstractmethod
    def extension_name(self) -> str:
        """Return the extension's name: lowercase letters and digits, joined by single hyphens.

        The server serves the extension's routes under ``/api/public/<name>`` and names
        the extension in its startup logs. Two installed extensions may not share a name.
        """

    @abstractmethod
    def routers(self, context: ServerExtensionContext) -> tuple[APIRouter, ...]:
        """Return the routers the extension adds to the server.

        The server includes each one under ``/api/public/<name>``, so a route declared
        at ``/runs`` is served at ``/api/public/<name>/runs``. Every route there skips
        the identity check. Called once, while the app is built.
        """
