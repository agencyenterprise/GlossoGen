"""Server extensions standing in for ones an installed distribution would declare.

Each one serves a route under its own ``/api/public/<name>``. The first reports the
runs directory it was handed, which is how a test sees the startup context arrive.
"""

from fastapi import APIRouter
from pydantic import BaseModel

from glossogen.server.extensions.server_extension import ServerExtension, ServerExtensionContext

FAKE_EXTENSION_ROUTE = "/runs-dir"
FAKE_EXTENSION_PATH = "/api/public/fake/runs-dir"
SECOND_EXTENSION_PATH = "/api/public/second/name"


class RunsDirResponse(BaseModel):
    """The runs directory the fake extension was handed."""

    runs_dir: str


class ExtensionNameResponse(BaseModel):
    """The name of the extension that answered."""

    name: str


class FakeServerExtension(ServerExtension):
    """Serves ``FAKE_EXTENSION_PATH``, which reports the context's runs directory."""

    def extension_name(self) -> str:
        """Return the extension's name."""
        return "fake"

    def routers(self, context: ServerExtensionContext) -> tuple[APIRouter, ...]:
        """Return a router whose route reports ``context.runs_dir``."""
        router = APIRouter()

        @router.get(FAKE_EXTENSION_ROUTE, response_model=RunsDirResponse)
        async def runs_dir() -> RunsDirResponse:  # pyright: ignore[reportUnusedFunction]
            return RunsDirResponse(runs_dir=str(context.runs_dir))

        return (router,)


class SecondFakeServerExtension(ServerExtension):
    """Serves ``SECOND_EXTENSION_PATH``, which reports the extension's name."""

    def extension_name(self) -> str:
        """Return the extension's name."""
        return "second"

    def routers(
        self, context: ServerExtensionContext  # noqa: ARG002 — contract-required
    ) -> tuple[APIRouter, ...]:
        """Return a router whose route reports the extension's name."""
        router = APIRouter()

        @router.get("/name", response_model=ExtensionNameResponse)
        async def name() -> ExtensionNameResponse:  # pyright: ignore[reportUnusedFunction]
            return ExtensionNameResponse(name=self.extension_name())

        return (router,)


class ExtensionFailingToBuild(FakeServerExtension):
    """Raises while it is built, as an extension missing its configuration would."""

    def __init__(self) -> None:
        raise RuntimeError("a required setting is missing")


class NotAnExtension:
    """Named by an entry point that should be refused for not being an extension."""
