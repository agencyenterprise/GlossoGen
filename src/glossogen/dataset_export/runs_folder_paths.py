"""Removing the exporting machine's runs folder from the paths a dataset copies.

Run files record paths on the machine that wrote them. A derived run's manifest names
its source run's folder, an evaluation file names the files it read, and an agent
harness's transcripts name its workspace, sometimes in their file names. A dataset is
read on other machines, so every occurrence of the runs folder's absolute path and the
slash that follows it is removed. That leaves each such path relative to the runs
folder: ``veyru/1797426214`` rather than ``/home/me/runs/veyru/1797426214``.

Some tools name a folder after a path by turning every character other than a letter
or a digit into a dash. That form of the runs folder's path is removed the same way.

A path outside the runs folder is left as it is.
"""

import re
from pathlib import Path


class RunsFolderPaths:
    """Removes one runs folder's absolute path, in both forms, from text and bytes."""

    def __init__(self, runs_dir: Path) -> None:
        root = str(runs_dir.resolve())
        self._prefixes = [f"{root}/", re.sub(r"[^A-Za-z0-9]", "-", root) + "-"]
        self._byte_prefixes = [prefix.encode("utf-8") for prefix in self._prefixes]

    def text(self, value: str) -> str:
        """``value`` with every occurrence of the runs folder's path removed."""
        for prefix in self._prefixes:
            value = value.replace(prefix, "")
        return value

    def data(self, value: bytes) -> bytes:
        """``value``, bytes of any encoding compatible with UTF-8, with the path removed."""
        for prefix in self._byte_prefixes:
            value = value.replace(prefix, b"")
        return value
