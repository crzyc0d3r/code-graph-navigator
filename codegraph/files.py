"""File discovery helpers shared by the graph builder and the text baseline."""
from __future__ import annotations

from pathlib import Path

SKIP_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        "build",
        "dist",
        ".mypy_cache",
        ".pytest_cache",
        ".tox",
        ".eggs",
    }
)


def iter_python_files(root: Path) -> list[Path]:
    """Return every ``.py`` file under ``root`` (or ``root`` itself if a file)."""
    if root.is_file():
        return [root]
    found: list[Path] = []
    for path in sorted(root.rglob("*.py")):
        parents = path.relative_to(root).parts[:-1]
        if any(part in SKIP_DIRS or part.endswith(".egg-info") for part in parents):
            continue
        found.append(path)
    return found


def relative_posix(path: Path, root: Path) -> str:
    """``path`` relative to ``root`` with forward slashes (stable across OSes)."""
    base = root if root.is_dir() else root.parent
    return path.relative_to(base).as_posix()


def read_text(path: Path) -> str:
    """Read a source file, replacing undecodable bytes instead of failing."""
    return path.read_text(encoding="utf-8", errors="replace")
