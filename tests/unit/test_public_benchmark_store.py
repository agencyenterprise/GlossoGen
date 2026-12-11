"""The public benchmark stores, and how the bucket is configured.

The bucket store is driven against an in-memory stand-in for an aiobotocore S3
client, so no request leaves the process.
"""

from collections.abc import AsyncGenerator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest
from aiobotocore.session import get_session
from botocore.awsrequest import AWSPreparedRequest
from types_aiobotocore_s3.client import S3Client

from glossogen.public_benchmark.benchmark_bucket_settings import (
    BenchmarkBucketSettings,
    BucketAddressingStyle,
    InvalidBucketSettings,
    bucket_settings_from_environment,
)
from glossogen.public_benchmark.benchmark_run_id import PublishedRunId
from glossogen.public_benchmark.benchmark_snapshot_models import BenchmarkSnapshot
from glossogen.public_benchmark.benchmark_store import BenchmarkStore
from glossogen.public_benchmark.benchmark_store_selection import benchmark_store_for
from glossogen.public_benchmark.bucket_benchmark_store import (
    BucketBenchmarkStore,
    s3_client_factory,
)
from glossogen.public_benchmark.filesystem_benchmark_store import FilesystemBenchmarkStore

RUN_ID = PublishedRunId(scenario_name="veyru", run_number="1797003498")
SNAPSHOT = BenchmarkSnapshot(
    title="Benchmark",
    published_at=datetime(2026, 12, 11, tzinfo=UTC),
    glossogen_commit="a4a2f251f13865558206980719a5eb1f5b774272",
    settings=[],
)
BUCKET_ENVIRONMENT = {
    "BENCHMARK_BUCKET_NAME": "benchmark",
    "BENCHMARK_BUCKET_ENDPOINT_URL": "https://storage.example",
    "BENCHMARK_BUCKET_REGION": "auto",
    "BENCHMARK_BUCKET_ACCESS_KEY_ID": "key-id",
    "BENCHMARK_BUCKET_SECRET_ACCESS_KEY": "secret",
    "BENCHMARK_BUCKET_ADDRESSING_STYLE": "virtual",
}


class FakeBody:
    """The streaming body ``get_object`` returns, over bytes held in memory."""

    def __init__(self, content: bytes) -> None:
        self._content = content

    async def __aenter__(self) -> FakeBody:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        return None

    async def read(self) -> bytes:
        return self._content


class InMemoryS3Client:
    """The three S3 calls the bucket store makes, on a dict of objects per bucket."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}

    async def put_object(self, Bucket: str, Key: str, Body: bytes, ContentType: str) -> None:
        _ = ContentType
        self.objects[(Bucket, Key)] = Body

    async def list_objects_v2(self, Bucket: str, Prefix: str, MaxKeys: int) -> dict[str, object]:
        keys = sorted(key for bucket, key in self.objects if bucket == Bucket)
        matching = [key for key in keys if key.startswith(Prefix)][:MaxKeys]
        return {"Contents": [{"Key": key} for key in matching]}

    async def get_object(self, Bucket: str, Key: str) -> dict[str, FakeBody]:
        return {"Body": FakeBody(content=self.objects[(Bucket, Key)])}


def bucket_store_on(client: InMemoryS3Client) -> BucketBenchmarkStore:
    """A bucket store whose every operation opens ``client``."""

    @asynccontextmanager
    async def open_client() -> AsyncGenerator[S3Client]:
        yield cast(S3Client, client)

    def factory() -> AbstractAsyncContextManager[S3Client]:
        return open_client()

    return BucketBenchmarkStore(
        bucket_name="benchmark", endpoint_url="https://storage.example", open_client=factory
    )


async def round_trip(store: BenchmarkStore) -> None:
    """Check that a store reads back what it wrote, and reads nothing before."""
    assert await store.read_snapshot() is None
    assert await store.read_event_log(run_id=RUN_ID) is None

    await store.write_snapshot(snapshot=SNAPSHOT)
    await store.write_event_log(run_id=RUN_ID, content=b'{"event_type":"simulation_started"}\n')
    await store.write_event_log(run_id=RUN_ID, content=b"replaced\n")

    assert await store.read_snapshot() == SNAPSHOT
    assert await store.read_event_log(run_id=RUN_ID) == b"replaced\n"
    other_run = PublishedRunId(scenario_name="veyru", run_number="17970034")
    assert await store.read_event_log(run_id=other_run) is None


async def test_the_filesystem_store_reads_back_what_it_wrote(tmp_path: Path) -> None:
    store = FilesystemBenchmarkStore(root=tmp_path / "benchmark")

    await round_trip(store=store)

    assert (tmp_path / "benchmark" / "runs" / "veyru" / "1797003498" / "veyru.jsonl").is_file()
    assert sorted(path.name for path in (tmp_path / "benchmark").iterdir()) == [
        "benchmark_snapshot.json",
        "runs",
    ]


async def test_the_bucket_store_reads_back_what_it_wrote() -> None:
    client = InMemoryS3Client()

    await round_trip(store=bucket_store_on(client=client))

    assert sorted(key for _, key in client.objects) == [
        "benchmark_snapshot.json",
        "runs/veyru/1797003498/veyru.jsonl",
    ]


class RequestStopped(Exception):
    """Raised in place of sending a request, after its URL was noted."""


@pytest.mark.parametrize(
    ("style", "expected_url"),
    [
        ("virtual", "https://benchmark.storage.example/?list-type=2"),
        ("path", "https://storage.example/benchmark?list-type=2"),
    ],
)
async def test_the_real_client_addresses_the_bucket_in_the_configured_style(
    style: str, expected_url: str
) -> None:
    settings = bucket_settings_from_environment(
        environ=BUCKET_ENVIRONMENT | {"BENCHMARK_BUCKET_ADDRESSING_STYLE": style}
    )
    assert settings is not None
    open_client = s3_client_factory(settings=settings, session=get_session())
    urls: list[str] = []

    def stop_before_sending(request: AWSPreparedRequest, **_: object) -> None:
        urls.append(request.url.split("&")[0])
        raise RequestStopped()

    @asynccontextmanager
    async def open_stopped_client() -> AsyncGenerator[S3Client]:
        async with open_client() as client:
            client.meta.events.register("before-send.s3", stop_before_sending)
            yield client

    store = BucketBenchmarkStore(
        bucket_name="benchmark",
        endpoint_url="https://storage.example",
        open_client=open_stopped_client,
    )
    with pytest.raises(RequestStopped):
        await store.read_snapshot()

    assert urls == [expected_url]


def test_no_bucket_variable_means_the_filesystem() -> None:
    assert bucket_settings_from_environment(environ={"BENCHMARK_BUCKET_NAME": " "}) is None


def test_every_bucket_variable_names_the_bucket() -> None:
    assert bucket_settings_from_environment(environ=BUCKET_ENVIRONMENT) == BenchmarkBucketSettings(
        bucket_name="benchmark",
        endpoint_url="https://storage.example",
        region="auto",
        access_key_id="key-id",
        secret_access_key="secret",
        addressing_style=BucketAddressingStyle.VIRTUAL,
    )


def test_a_partly_configured_bucket_is_refused() -> None:
    environment = dict(BUCKET_ENVIRONMENT)
    del environment["BENCHMARK_BUCKET_SECRET_ACCESS_KEY"]

    with pytest.raises(InvalidBucketSettings) as refusal:
        bucket_settings_from_environment(environ=environment)

    assert "BENCHMARK_BUCKET_SECRET_ACCESS_KEY" in str(refusal.value)


def test_an_unknown_addressing_style_is_refused() -> None:
    environment = BUCKET_ENVIRONMENT | {"BENCHMARK_BUCKET_ADDRESSING_STYLE": "dns"}

    with pytest.raises(InvalidBucketSettings) as refusal:
        bucket_settings_from_environment(environ=environment)

    assert "BENCHMARK_BUCKET_ADDRESSING_STYLE" in str(refusal.value)


def test_the_store_follows_the_bucket_settings(tmp_path: Path) -> None:
    settings = bucket_settings_from_environment(environ=BUCKET_ENVIRONMENT)

    bucket_store = benchmark_store_for(bucket=settings, runs_dir=tmp_path)
    local_store = benchmark_store_for(bucket=None, runs_dir=tmp_path)

    assert bucket_store.describe() == "bucket benchmark at https://storage.example"
    assert local_store.describe() == f"folder {tmp_path / '_public_benchmark'}"
