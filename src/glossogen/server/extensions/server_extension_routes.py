"""Adding the server extensions' routers to the app, and checking the paths they open.

An extension's unauthenticated prefix must open none of the routes that the
extensions did not add: the platform's, the identity provider's, the OAuth and MCP
endpoints and the health check. A prefix such as ``/api/`` would otherwise let every
group route skip the identity check. The check runs once every route and mount is
registered, so it sees the routes added after the extensions' own as well.
"""

from collections.abc import Sequence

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
) -> frozenset[str]:
    """Include every extension's routers in ``app`` and return the paths their routes serve."""
    paths: set[str] = set()
    for extension in extensions:
        for router in extension.routers(context=context):
            app.include_router(router)
            paths.update(route.path for route in router.routes if isinstance(route, Route))
    return frozenset(paths)


def refuse_prefixes_opening_other_routes(
    routes: Sequence[BaseRoute],
    other_routers: tuple[APIRouter, ...],
    extensions: tuple[ServerExtension, ...],
    extension_paths: frozenset[str],
) -> None:
    """Raise :class:`ServerExtensionNotLoadable` when a prefix opens a route no extension added.

    ``routes`` are the app's own routes and mounts once everything is registered. An
    included router appears there as one entry that exposes no path, so
    ``other_routers`` lists every router the app included besides the extensions'.
    ``extension_paths`` are the paths :func:`include_extension_routers` returned. A
    prefix opens a route when the route's path starts with it, and opens a mount when
    either path starts with the other, because a mount serves every path beneath its
    own.
    """
    all_routes = list(routes) + [route for router in other_routers for route in router.routes]
    for extension in extensions:
        for prefix in extension.unauthenticated_path_prefixes():
            opened = _opened_paths(
                prefix=prefix, routes=all_routes, extension_paths=extension_paths
            )
            if opened:
                raise ServerExtensionNotLoadable(
                    f"Server extension {extension.extension_name()!r} declares the "
                    f"unauthenticated prefix {prefix!r}, which covers routes it does not "
                    f"own: {', '.join(sorted(opened))}"
                )


def _opened_paths(
    prefix: str, routes: Sequence[BaseRoute], extension_paths: frozenset[str]
) -> list[str]:
    """Return the paths of the routes and mounts in ``routes`` that ``prefix`` opens."""
    opened: list[str] = []
    for route in routes:
        if isinstance(route, Mount):
            if route.path.startswith(prefix) or prefix.startswith(route.path):
                opened.append(route.path)
        elif isinstance(route, Route):
            if route.path not in extension_paths and route.path.startswith(prefix):
                opened.append(route.path)
    return opened
