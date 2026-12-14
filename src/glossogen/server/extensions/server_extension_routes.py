"""Where the server extensions' routes are served.

The platform reserves ``/api/public/`` for server extensions and registers none of
its own routes there. Each extension gets ``/api/public/<name>``: the platform
includes the extension's routers under that prefix, and the identity middleware
lets requests under it through with no credential. An extension therefore cannot
serve a route anywhere else, and its name cannot open a platform route.
"""

import re
from typing import NamedTuple

from fastapi import FastAPI

from glossogen.server.extensions.server_extension import ServerExtension, ServerExtensionContext
from glossogen.server.extensions.server_extension_loader import ServerExtensionNotLoadable

PUBLIC_EXTENSION_ROOT = "/api/public"
"""The path under which every server extension's routes are served."""

_EXTENSION_NAME_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class PublicExtension(NamedTuple):
    """An installed extension and the path prefix its routes are served under."""

    extension: ServerExtension
    path_prefix: str


def public_extensions_of(extensions: tuple[ServerExtension, ...]) -> tuple[PublicExtension, ...]:
    """Give each extension its prefix, ``/api/public/<name>``.

    Raises :class:`ServerExtensionNotLoadable` when a name is not lowercase letters and
    digits joined by single hyphens, or when two extensions share a name.
    """
    named = tuple((extension, extension.extension_name()) for extension in extensions)
    for _, name in named:
        if _EXTENSION_NAME_PATTERN.match(name) is None:
            raise ServerExtensionNotLoadable(
                f"Server extension name {name!r} is not lowercase letters and digits "
                "joined by single hyphens"
            )
    names = [name for _, name in named]
    repeated = sorted({name for name in names if names.count(name) > 1})
    if repeated:
        raise ServerExtensionNotLoadable(
            f"Several installed server extensions share a name: {', '.join(repeated)}"
        )
    return tuple(
        PublicExtension(extension=extension, path_prefix=f"{PUBLIC_EXTENSION_ROOT}/{name}")
        for extension, name in named
    )


def include_extension_routers(
    app: FastAPI,
    public_extensions: tuple[PublicExtension, ...],
    context: ServerExtensionContext,
) -> None:
    """Include every extension's routers in ``app``, each under the extension's prefix."""
    for public_extension in public_extensions:
        for router in public_extension.extension.routers(context=context):
            app.include_router(router, prefix=public_extension.path_prefix)
