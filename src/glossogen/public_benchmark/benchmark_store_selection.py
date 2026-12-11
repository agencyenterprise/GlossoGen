"""Choosing where the public benchmark lives.

The bucket store when the bucket is configured, the filesystem store under the
runs directory when it is not. The publish command and the server both choose
here, so they agree on where the benchmark is.
"""

from pathlib import Path

from aiobotocore.session import get_session

from glossogen.public_benchmark.benchmark_bucket_settings import BenchmarkBucketSettings
from glossogen.public_benchmark.benchmark_store import BenchmarkStore
from glossogen.public_benchmark.bucket_benchmark_store import (
    BucketBenchmarkStore,
    s3_client_factory,
)
from glossogen.public_benchmark.filesystem_benchmark_store import (
    FilesystemBenchmarkStore,
    local_benchmark_dir,
)


def benchmark_store_for(bucket: BenchmarkBucketSettings | None, runs_dir: Path) -> BenchmarkStore:
    """Return the store on ``bucket``, or the filesystem store under ``runs_dir`` without one."""
    if bucket is None:
        return FilesystemBenchmarkStore(root=local_benchmark_dir(runs_dir=runs_dir))
    return BucketBenchmarkStore(
        bucket_name=bucket.bucket_name,
        endpoint_url=bucket.endpoint_url,
        open_client=s3_client_factory(settings=bucket, session=get_session()),
    )
