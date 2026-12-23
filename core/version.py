"""Version of the running iudb: the package version (pyproject.toml) and the git commit.

The commit is set at build time (build argument ``IUDB_COMMIT``, see Dockerfile); an image built
without it, or a checkout run directly, reports none."""

import os
import re
from functools import cache
from importlib import metadata


@cache
def iudb_version() -> str:
    try:
        return metadata.version("iudb")
    except metadata.PackageNotFoundError:
        return "unknown"


@cache
def iudb_commit() -> str:
    """Short git commit the image was built from, or "" if unknown."""
    commit = os.environ.get("IUDB_COMMIT", "").strip().lower()
    return commit[:7] if re.fullmatch(r"[0-9a-f]{7,40}", commit) else ""
