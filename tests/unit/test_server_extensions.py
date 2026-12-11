"""Server extensions: which declarations load, and which paths they open on the server.

Every declaration that cannot be honoured stops the server, so each refusal is
pinned below. The routing tests install a fake identity provider, so a path an
extension does not open answers 401 without a credential.
"""

from importlib.metadata import EntryPoint
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from starlette.routing import Mount, Route

from glossogen.db.local_tenant import LOCAL_GROUP_ID
from glossogen.server.app_factory import create_app
from glossogen.server.extensions.server_extension import ServerExtension
from glossogen.server.extensions.server_extension_loader import (
    SERVER_EXTENSION_ENTRY_POINT_GROUP,
    ServerExtensionNotLoadable,
    load_server_extensions,
)
from glossogen.server.extensions.server_extension_routes import (
    refuse_prefixes_opening_other_routes,
)
from glossogen.server.feature_flags import FeatureFlags
from glossogen.server.server_runtime_config import ServerRuntimeConfig
from tests.fakes.db_pool import CountingPool
from tests.fakes.identity_provider import FakeIdentityProvider
from tests.fakes.installed_entry_points import declare_in_groups
from tests.fakes.server_extension import (
    FAKE_EXTENSION_PATH,
    SECOND_EXTENSION_PATH,
    FakeServerExtension,
    GroupRouteOpeningExtension,
    HealthRouteOpeningExtension,
    SecondFakeServerExtension,
)

FAKE_MODULE = "tests.fakes.server_extension"


def entry_point(name: str, attr: str, group: str) -> EntryPoint:
    """Build an entry point naming something in the fakes module."""
    return EntryPoint(name=name, value=f"{FAKE_MODULE}:{attr}", group=group)


def declare(monkeypatch: pytest.MonkeyPatch, declared: list[tuple[str, str]]) -> None:
    """Declare each ``(name, attr)`` pair under the group this platform reads."""
    declare_in_groups(
        monkeypatch=monkeypatch,
        groups={
            SERVER_EXTENSION_ENTRY_POINT_GROUP: [
                entry_point(name=name, attr=attr, group=SERVER_EXTENSION_ENTRY_POINT_GROUP)
                for name, attr in declared
            ]
        },
    )


def build_app(tmp_path: Path, server_extensions: tuple[ServerExtension, ...]) -> FastAPI:
    """Build an app with a fake identity provider, MCP off, and ``server_extensions``."""
    app = create_app(
        identity_provider=FakeIdentityProvider(),
        server_extensions=server_extensions,
        runtime_config=ServerRuntimeConfig(
            runs_dir=tmp_path / "runs",
            oauth_issuer_url=None,
            allowed_origins=("http://localhost:3000",),
            feature_flags=FeatureFlags(evaluations_enabled=True),
        ),
    )
    # The lifespan is what normally settles these, and it needs a real database.
    app.state.db_pool = CountingPool().as_db_pool()
    app.state.local_group_id = LOCAL_GROUP_ID
    return app


def client_for(app: FastAPI) -> httpx.AsyncClient:
    """Return a client speaking ASGI directly to ``app``."""
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://ext.test")


def test_nothing_declared_loads_no_extension(monkeypatch: pytest.MonkeyPatch) -> None:
    declare_in_groups(monkeypatch=monkeypatch, groups={})

    assert load_server_extensions() == ()


def test_a_declared_extension_is_built(monkeypatch: pytest.MonkeyPatch) -> None:
    declare(monkeypatch=monkeypatch, declared=[("fake", "FakeServerExtension")])

    [extension] = load_server_extensions()

    assert isinstance(extension, FakeServerExtension)


def test_two_declared_extensions_are_built_in_name_order(monkeypatch: pytest.MonkeyPatch) -> None:
    declare(
        monkeypatch=monkeypatch,
        declared=[("second", "SecondFakeServerExtension"), ("fake", "FakeServerExtension")],
    )

    extensions = load_server_extensions()

    assert [type(extension) for extension in extensions] == [
        FakeServerExtension,
        SecondFakeServerExtension,
    ]


def test_two_declarations_under_one_name_refuse_to_start(monkeypatch: pytest.MonkeyPatch) -> None:
    declare(
        monkeypatch=monkeypatch,
        declared=[("fake", "FakeServerExtension"), ("fake", "SecondFakeServerExtension")],
    )

    with pytest.raises(ServerExtensionNotLoadable, match="under one name") as raised:
        load_server_extensions()

    assert "SecondFakeServerExtension" in str(raised.value)


@pytest.mark.parametrize("group", ["glossogen.server_extension.v99", "glossogen.server_extension"])
def test_an_extension_under_a_group_this_platform_does_not_read_refuses_to_start(
    monkeypatch: pytest.MonkeyPatch, group: str
) -> None:
    declare_in_groups(
        monkeypatch=monkeypatch,
        groups={group: [entry_point(name="fake", attr="FakeServerExtension", group=group)]},
    )

    with pytest.raises(ServerExtensionNotLoadable) as raised:
        load_server_extensions()

    assert group in str(raised.value)
    assert SERVER_EXTENSION_ENTRY_POINT_GROUP in str(raised.value)


@pytest.mark.parametrize(
    ("attr", "reason"),
    [
        ("NoSuchAttribute", "failed to import"),
        ("NotAnExtension", "not a ServerExtension subclass"),
        ("ExtensionFailingToBuild", "failed to build: a required setting is missing"),
    ],
)
def test_a_broken_extension_refuses_to_start(
    monkeypatch: pytest.MonkeyPatch, attr: str, reason: str
) -> None:
    declare(monkeypatch=monkeypatch, declared=[("fake", attr)])

    with pytest.raises(ServerExtensionNotLoadable, match=reason):
        load_server_extensions()


async def test_an_extension_route_needs_no_credential_and_reads_the_runs_dir(
    tmp_path: Path,
) -> None:
    app = build_app(tmp_path=tmp_path, server_extensions=(FakeServerExtension(),))

    async with client_for(app) as client:
        response = await client.get(FAKE_EXTENSION_PATH)

    assert response.status_code == 200
    assert response.json() == {"runs_dir": str(tmp_path / "runs")}


async def test_every_installed_extension_is_served(tmp_path: Path) -> None:
    app = build_app(
        tmp_path=tmp_path,
        server_extensions=(FakeServerExtension(), SecondFakeServerExtension()),
    )

    async with client_for(app) as client:
        first = await client.get(FAKE_EXTENSION_PATH)
        second = await client.get(SECOND_EXTENSION_PATH)

    assert [first.status_code, second.status_code] == [200, 200]
    assert second.json() == {"name": "second"}


@pytest.mark.parametrize(
    "path", ["/api/fake-extension", "/api/fake-extensions/runs-dir", "/api/g/team-a/runs"]
)
async def test_a_path_outside_the_declared_prefixes_still_needs_a_credential(
    tmp_path: Path, path: str
) -> None:
    app = build_app(tmp_path=tmp_path, server_extensions=(FakeServerExtension(),))

    async with client_for(app) as client:
        response = await client.get(path)

    assert response.status_code == 401


def test_a_prefix_covering_a_platform_route_refuses_to_start(tmp_path: Path) -> None:
    with pytest.raises(ServerExtensionNotLoadable, match="covers routes it does not own"):
        build_app(tmp_path=tmp_path, server_extensions=(GroupRouteOpeningExtension(),))


def test_a_prefix_covering_a_route_registered_after_the_extensions_refuses_to_start(
    tmp_path: Path,
) -> None:
    with pytest.raises(ServerExtensionNotLoadable, match="/api/health"):
        build_app(tmp_path=tmp_path, server_extensions=(HealthRouteOpeningExtension(),))


async def unused_endpoint() -> None:
    """Stands in for an endpoint in a route list that is only inspected."""


@pytest.mark.parametrize("prefix", ["/mc", "/mcp", "/mcp/runs"])
def test_a_prefix_covering_part_of_a_mount_is_refused(prefix: str) -> None:
    class MountOpeningExtension(FakeServerExtension):
        def unauthenticated_path_prefixes(self) -> tuple[str, ...]:
            return (prefix,)

    routes = [Mount("/mcp", routes=[]), Route("/api/public/x", endpoint=unused_endpoint)]
    with pytest.raises(ServerExtensionNotLoadable, match="/mcp"):
        refuse_prefixes_opening_other_routes(
            routes=routes,
            other_routers=(),
            extensions=(MountOpeningExtension(),),
            extension_paths=frozenset({"/api/public/x"}),
        )
