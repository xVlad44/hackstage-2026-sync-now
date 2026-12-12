"""Where files live. Every path in a JSON shape (see CONTRACTS.md) is relative to the data directory."""
from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def data_dir() -> Path:
    """The data directory: $SYNC_NOW_DATA if set, otherwise <repo>/data. Created if missing."""
    d = Path(os.environ.get("SYNC_NOW_DATA") or REPO_ROOT / "data")
    d.mkdir(parents=True, exist_ok=True)
    return d


def to_abs(path: str | os.PathLike) -> Path:
    """A path from a JSON shape (relative to the data directory) as an absolute path."""
    p = Path(path)
    return p if p.is_absolute() else data_dir() / p


def to_rel(path: str | os.PathLike) -> str:
    """An absolute path under the data directory as the relative string the JSON shapes use."""
    p = Path(path).resolve()
    try:
        return p.relative_to(data_dir().resolve()).as_posix()
    except ValueError:
        return p.as_posix()
