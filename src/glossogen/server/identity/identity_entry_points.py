"""Identity providers contributed by other installed distributions.

A distribution advertises a provider by declaring an entry point, under a group
naming the contract version it was written against::

    [project.entry-points."glossogen.identity_provider.v1"]
    my_provider = "my_auth.identity_provider:MyIdentityProvider"

Reading imports nothing: ``importlib.metadata`` answers from installed metadata.
Loading the class is a separate, explicit step; see
:mod:`glossogen.server.identity.identity_provider_loader`.
"""

from glossogen.server.identity.identity_api import IDENTITY_API_VERSION
from glossogen.server.versioned_entry_points import (
    VersionedDeclarations,
    read_versioned_declarations,
    versioned_group,
)

IDENTITY_ENTRY_POINT_GROUP_PREFIX = "glossogen.identity_provider.v"
IDENTITY_ENTRY_POINT_GROUP = versioned_group(
    prefix=IDENTITY_ENTRY_POINT_GROUP_PREFIX, version=IDENTITY_API_VERSION
)


def identity_provider_declarations() -> VersionedDeclarations:
    """Return every installed provider declaration, split by whether this platform reads it.

    A declaration this platform cannot read is reported rather than treated as
    absent. For an authentication contract that distinction decides whether the
    server may boot at all.
    """
    return read_versioned_declarations(
        group_prefix=IDENTITY_ENTRY_POINT_GROUP_PREFIX, current_group=IDENTITY_ENTRY_POINT_GROUP
    )
