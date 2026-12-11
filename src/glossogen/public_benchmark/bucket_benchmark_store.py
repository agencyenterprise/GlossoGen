"""The public benchmark in an S3-compatible bucket, such as a Railway storage bucket.

The bucket stays private: only the server and the publishing machine hold its
credentials, and the public reads the benchmark through the server's routes. Keys
follow the filesystem store's layout, so a bucket and a folder hold the same tree.

Each operation opens its own client, so the store holds no connection between
requests and needs no shutdown.
"""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from aiobotocore.config import AioConfig
from aiobotocore.session import AioSession
from types_aiobotocore_s3.client import S3Client

from glossogen.public_benchmark.benchmark_bucket_settings import BenchmarkBucketSettings
from glossogen.public_benchmark.benchmark_run_id import PublishedRunId
from glossogen.public_benchmark.benchmark_snapshot_models import BenchmarkSnapshot
from glossogen.public_benchmark.benchmark_store import (
    SNAPSHOT_FILE_NAME,
    BenchmarkStore,
    stored_event_log_path,
)

S3ClientFactory = Callable[[], AbstractAsyncContextManager[S3Client]]
"""Opens an S3 client for one operation; tests pass one that opens a fake."""


def s3_client_factory(settings: BenchmarkBucketSettings, session: AioSession) -> S3ClientFactory:
    """Return a factory opening an aiobotocore S3 client on the configured bucket's endpoint."""

    def open_client() -> AbstractAsyncContextManager[S3Client]:
        # The stubs type every service's overload, and only the S3 one is installed.
        return session.create_client(  # pyright: ignore[reportUnknownMemberType]
            "s3",
            region_name=settings.region,
            endpoint_url=settings.endpoint_url,
            aws_access_key_id=settings.access_key_id,
            aws_secret_access_key=settings.secret_access_key,
            config=AioConfig(s3={"addressing_style": settings.addressing_style.value}),
        )

    return open_client


class BucketBenchmarkStore(BenchmarkStore):
    """The snapshot and the event logs as objects in one bucket."""

    def __init__(self, bucket_name: str, endpoint_url: str, open_client: S3ClientFactory) -> None:
        self._bucket_name = bucket_name
        self._endpoint_url = endpoint_url
        self._open_client = open_client

    async def write_snapshot(self, snapshot: BenchmarkSnapshot) -> None:
        """Upload the snapshot object, replacing the previous one."""
        await self._put(
            key=SNAPSHOT_FILE_NAME,
            content=snapshot.model_dump_json(indent=2).encode("utf-8"),
            content_type="application/json",
        )

    async def read_snapshot(self) -> BenchmarkSnapshot | None:
        """Download the snapshot object, or return ``None`` when there is none."""
        content = await self._get(key=SNAPSHOT_FILE_NAME)
        if content is None:
            return None
        return BenchmarkSnapshot.model_validate_json(content)

    async def write_event_log(self, run_id: PublishedRunId, content: bytes) -> None:
        """Upload a run's event log, replacing any previous copy."""
        await self._put(
            key=stored_event_log_path(run_id=run_id).as_posix(),
            content=content,
            content_type="application/x-ndjson",
        )

    async def read_event_log(self, run_id: PublishedRunId) -> bytes | None:
        """Download a run's event log, or return ``None`` when it was never uploaded."""
        return await self._get(key=stored_event_log_path(run_id=run_id).as_posix())

    def describe(self) -> str:
        """Return the bucket and endpoint the store writes to."""
        return f"bucket {self._bucket_name} at {self._endpoint_url}"

    async def _put(self, key: str, content: bytes, content_type: str) -> None:
        """Upload ``content`` under ``key``."""
        async with self._open_client() as client:
            await client.put_object(
                Bucket=self._bucket_name, Key=key, Body=content, ContentType=content_type
            )

    async def _get(self, key: str) -> bytes | None:
        """Download the object under ``key``, or return ``None`` when the bucket has none.

        Whether the key exists is asked with a listing, so an absent object is an
        answer rather than an error to catch.
        """
        async with self._open_client() as client:
            listing = await client.list_objects_v2(Bucket=self._bucket_name, Prefix=key, MaxKeys=1)
            listed_keys = [entry.get("Key") for entry in listing.get("Contents", [])]
            if key not in listed_keys:
                return None
            response = await client.get_object(Bucket=self._bucket_name, Key=key)
            async with response["Body"] as body:
                return await body.read()
