"""Adding the server extensions' routers to the app, and collecting the paths they open.

An extension's unauthenticated prefix must cover none of the routes registered
before the extensions' own: the platform's and the identity provider's. A prefix
such as ``/api/`` would otherwise let every group route skip the identity check.
"""

from fastapi import APIRouter, FastAPI
from starlette.routing import BaseRoute, Mount, Route

from glossogen.server.extensions.server_extension import ServerExtension, ServerExtensionContext
from glossogen.server.extensions.server_extension_loader import ServerExtensionNotLoadable


def extension_path_prefixes(extensions: tuple[ServerExtension, ...]) -> tuple[str, ...]:
    """Return every unauthenticated path prefix the extensions declare."""
    return tuple(
        prefix for extension in extensions for prefix in extension.unauthenticated_path_prefixes()
    )


def include_extension_routers(
    app: FastAPI,
    extensions: tuple[ServerExtension, ...],
    context: ServerExtensionContext,
    registered_routers: tuple[APIRouter, ...],
) -> None:
    """Include every extension's routers in ``app``.

    ``registered_routers`` are the routers already included in ``app``. Raises
    :class:`ServerExtensionNotLoadable` when an extension's unauthenticated prefix
    covers one of their routes or a route declared on ``app`` itself.
    """
    registered = _route_paths(routes=app.routes) + [
        path for router in registered_routers for path in _route_paths(routes=router.routes)
    ]
    for extension in extensions:
        for prefix in extension.unauthenticated_path_prefixes():
            covered = [path for path in registered if path.startswith(prefix)]
            if covered:
                raise ServerExtensionNotLoadable(
                    f"Server extension {extension.extension_name()!r} declares the "
                    f"unauthenticated prefix {prefix!r}, which covers routes it does not "
                    f"own: {', '.join(sorted(covered))}"
                )
    for extension in extensions:
        for router in extension.routers(context=context):
            app.include_router(router)


def _route_paths(routes: list[BaseRoute]) -> list[str]:
    """Return the path of each route and mount in ``routes``.

    An included router appears in ``app.routes`` as one entry with no path, which is
    why the caller reads each registered router's own routes as well.
    """
    return [route.path for route in routes if isinstance(route, Route | Mount)]
