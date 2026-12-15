"""Version of the running iudb, taken from the installed package metadata (pyproject.toml)."""

from functools import cache
from importlib import metadata


@cache
def iudb_version() -> str:
    try:
        return metadata.version("iudb")
    except metadata.PackageNotFoundError:
        return "unknown"
