"""The S3-compatible bucket the public benchmark is published to, read from the environment.

Six variables name it. With none set, the benchmark lives on the filesystem. With
some but not all set, reading them fails, because a half-configured bucket would
otherwise publish to the filesystem without saying so.
"""

from collections.abc import Mapping
from enum import StrEnum

from pydantic import BaseModel

BUCKET_NAME_VARIABLE = "BENCHMARK_BUCKET_NAME"
BUCKET_ENDPOINT_URL_VARIABLE = "BENCHMARK_BUCKET_ENDPOINT_URL"
BUCKET_REGION_VARIABLE = "BENCHMARK_BUCKET_REGION"
BUCKET_ACCESS_KEY_ID_VARIABLE = "BENCHMARK_BUCKET_ACCESS_KEY_ID"
BUCKET_SECRET_ACCESS_KEY_VARIABLE = "BENCHMARK_BUCKET_SECRET_ACCESS_KEY"
BUCKET_ADDRESSING_STYLE_VARIABLE = "BENCHMARK_BUCKET_ADDRESSING_STYLE"

_BUCKET_VARIABLES = (
    BUCKET_NAME_VARIABLE,
    BUCKET_ENDPOINT_URL_VARIABLE,
    BUCKET_REGION_VARIABLE,
    BUCKET_ACCESS_KEY_ID_VARIABLE,
    BUCKET_SECRET_ACCESS_KEY_VARIABLE,
    BUCKET_ADDRESSING_STYLE_VARIABLE,
)


class BucketAddressingStyle(StrEnum):
    """Where an S3 request puts the bucket name.

    ``virtual`` puts it in the host (``https://<bucket>.<endpoint>/<key>``) and
    ``path`` in the path (``https://<endpoint>/<bucket>/<key>``). The bucket's
    provider says which one it accepts.
    """

    VIRTUAL = "virtual"
    PATH = "path"


class InvalidBucketSettings(ValueError):
    """The bucket variables are partly set, or one holds a value it cannot take."""


class BenchmarkBucketSettings(BaseModel):
    """Where the bucket is, how requests address it, and the credentials that reach it."""

    bucket_name: str
    endpoint_url: str
    region: str
    access_key_id: str
    secret_access_key: str
    addressing_style: BucketAddressingStyle


def bucket_settings_from_environment(environ: Mapping[str, str]) -> BenchmarkBucketSettings | None:
    """Return the bucket settings, or ``None`` when no bucket variable is set.

    A variable set to an empty string counts as unset. Raises
    ``InvalidBucketSettings`` naming the missing variables when only some are set,
    and when the addressing style is neither ``virtual`` nor ``path``.
    """
    values = {name: environ.get(name, "").strip() for name in _BUCKET_VARIABLES}
    missing = [name for name, value in values.items() if not value]
    if len(missing) == len(_BUCKET_VARIABLES):
        return None
    if missing:
        raise InvalidBucketSettings(
            "The public benchmark bucket is partly configured. Set these too, or unset "
            f"every BENCHMARK_BUCKET_* variable: {', '.join(missing)}"
        )
    styles = [style.value for style in BucketAddressingStyle]
    addressing_style = values[BUCKET_ADDRESSING_STYLE_VARIABLE]
    if addressing_style not in styles:
        raise InvalidBucketSettings(
            f"{BUCKET_ADDRESSING_STYLE_VARIABLE} is {addressing_style!r}, "
            f"and it must be one of {styles}"
        )
    return BenchmarkBucketSettings(
        bucket_name=values[BUCKET_NAME_VARIABLE],
        endpoint_url=values[BUCKET_ENDPOINT_URL_VARIABLE],
        region=values[BUCKET_REGION_VARIABLE],
        access_key_id=values[BUCKET_ACCESS_KEY_ID_VARIABLE],
        secret_access_key=values[BUCKET_SECRET_ACCESS_KEY_VARIABLE],
        addressing_style=BucketAddressingStyle(addressing_style),
    )
