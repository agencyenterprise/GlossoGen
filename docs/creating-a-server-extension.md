# Creating a server extension

A server extension is a separately installed Python package that adds public API
routes to the GlossoGen server. The server serves the extension's routes under
`/api/public/<name>`, where `<name>` is the string that the extension's
`extension_name()` returns. Anyone can call them with no credential. (In
[single-tenant mode](deployment.md#authentication), which has no identity provider,
the server checks no credential on any route.) The package declares one entry point for each extension that it holds:

```toml
[project.entry-points."glossogen.server_extension.v1"]
run_count = "my_package.run_count_extension:RunCountExtension"
```

The class that it names subclasses `ServerExtension`:

```python
from fastapi import APIRouter
from pydantic import BaseModel

from glossogen.server.extensions.server_extension import ServerExtension, ServerExtensionContext


class RunCountResponse(BaseModel):
    run_count: int


class RunCountExtension(ServerExtension):
    def extension_name(self) -> str:
        return "run-count"

    def routers(self, context: ServerExtensionContext) -> tuple[APIRouter, ...]:
        router = APIRouter()

        @router.get("/total", response_model=RunCountResponse)
        async def total() -> RunCountResponse:
            return RunCountResponse(run_count=sum(1 for _ in context.runs_dir.glob("*/*")))

        return (router,)
```

The entry-point name, `run_count` here, is separate from the name that
`extension_name()` returns, `run-count`. Two installed extensions may not share an
entry-point name, and the entry-point name does not appear in the URL. The package lists `glossogen` among
its dependencies and is installed into the Python environment that runs the server.
The server then answers `GET /api/public/run-count/total`. The platform ships no
extension.

## The contract

`ServerExtension` is imported from `glossogen.server.extensions.server_extension`.

| Member | Returns |
|---|---|
| `extension_name()` | The extension's name: lowercase letters and digits, joined by single hyphens, such as `run-count`. The server serves the extension's routes under `/api/public/<name>` |
| `routers(context)` | The routers the extension adds. The server calls it once, while it builds the app |

`context.runs_dir` is the runs directory that the server serves. It holds one folder
per scenario, and each scenario folder holds one folder per run.

The server builds the class with no arguments when it starts. An extension that
needs configuration reads it in `__init__`, from environment variables for example.
If `__init__` raises, the server does not start. The server logs
`Server extension loaded:` with the name of each extension it built, and
`No server extension installed` when there is none.

## Where the routes are served

The server includes each of the extension's routers under `/api/public/<name>`.
A route declared at `/total` is served at `/api/public/<name>/total`, and a route
declared at `""` is served at `/api/public/<name>` itself. The routers that an
extension returns are served only under that prefix.

The identity middleware is the part of the server that checks a request's
credential. It skips that check for `/api/public/<name>` and for every path below
it. A request under `/api/public/` that matches no installed extension's prefix still
needs a credential. The platform adds none of its own routes under `/api/public/`.

**Serve only what anyone may read.** Every route of an extension is public. The
middleware puts an `Identity`, the caller's user and group, on each request that it
authenticates. It puts none on a request to an extension's route, so the route
cannot tell who is calling.

## When the server refuses to start

| Cause | Example |
|---|---|
| A declaration in another version of the entry-point group, or in the group with no version. The server reads these groups only to refuse them | `glossogen.server_extension.v2`, `glossogen.server_extension` |
| Two declarations with the same entry-point name | two packages declaring `run_count` |
| Two extensions returning the same `extension_name()` | two classes returning `run-count` |
| A name that is not lowercase letters and digits joined by single hyphens | `Run-Count`, `run_count`, `run/count`, `run--count` |
| A declaration that fails to import, names a class that is not a `ServerExtension`, or raises while it is built | an `ImportError` from the extension's module |

## Serving runs

| Need | Where |
|---|---|
| Read a run's event log into its detail | `load_run_detail(log_path, children)` in `glossogen.server.runs.detail_reader`. It returns a `RunDetailResponse`, which holds the cost. `children` lists the runs derived from this one by forks and agent swaps. Pass `children=[]` to list none |
| Find a run's event log | `event_log_path(run_dir, scenario_name)` in `glossogen.run_storage.run_file_paths` |
| Leave out the cost, the evaluation report and the derived runs | `RunDetailFields` from `glossogen.server.runs.models` is the run detail without those fields. Declare the route's response model as a subclass of it with no fields of its own, and build the response with `MyRunDetail.model_validate(detail, from_attributes=True)` |

**Review every field of a run detail model before serving it.** `RunDetailFields`
holds the run's agents and their system prompts, the messages, the reasoning, the
tool calls, the scenario config, the labels and the note. A platform release that
adds a field to `RunDetailFields` adds it to every route whose response model
subclasses `RunDetailFields`. Add a
test that compares the model's fields with a reviewed list, so that the test fails
when that happens.

## The frontend

The platform has no frontend contract for extensions. To show a page for an
extension's routes, add the page to the frontend source before you build the
frontend.
`make gen-api-types` writes the frontend's API types, `api.gen.ts`, from an app
built with no extension. Define the TypeScript types for the extension's routes in
the page.

## Testing an extension

Build the app around the extension with `create_app`, and call it in process.
`create_app` reads the scenario catalog, so the tests load the built-in scenarios
once first:

```python
from pathlib import Path

import httpx
import pytest

from glossogen.scenario_contract.catalog import built_in_scenario_sources, load_scenario_catalog
from glossogen.server.app_factory import create_app
from glossogen.server.feature_flags import FeatureFlags
from glossogen.server.server_runtime_config import ServerRuntimeConfig
from my_package.run_count_extension import RunCountExtension


@pytest.fixture(autouse=True, scope="session")
def built_in_scenarios_loaded() -> None:
    load_scenario_catalog(sources=built_in_scenario_sources())


async def test_the_total_needs_no_credential(tmp_path: Path) -> None:
    app = create_app(
        identity_provider=None,
        server_extensions=(RunCountExtension(),),
        runtime_config=ServerRuntimeConfig(
            runs_dir=tmp_path,
            oauth_issuer_url=None,
            allowed_origins=("http://localhost:3000",),
            feature_flags=FeatureFlags(evaluations_enabled=True),
        ),
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/public/run-count/total")

    assert response.json() == {"run_count": 0}
```

The test is `async`. It runs as written under pytest-asyncio's
`asyncio_mode = "auto"`, and otherwise needs `@pytest.mark.asyncio`.

`identity_provider=None` builds a single-tenant app. To see multi-tenant behaviour,
pass an `IdentityProvider` instead and send no `Authorization` header. A platform
route then answers 401, and the extension's route answers 200.
[Creating an identity provider](creating-an-identity-provider.md) lists the members
a provider implements.

The example passes the extension to `create_app` directly, so it does not check the
entry point. With the package installed, `load_server_extensions()` from
`glossogen.server.extensions.server_extension_loader` builds the extensions that the
entry points declare, as the server does at startup.

## Next

- [Creating an identity provider](creating-an-identity-provider.md), the other
  package a deployment installs into the server
- [Deployment](deployment.md#authentication), for single-tenant and multi-tenant mode
