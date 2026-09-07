"""The baseline: grep-style search plus a crude reading-cost estimate.

An agent that only has text search must open every matched region to decide
whether a hit is relevant. We approximate the cost of that as the characters
of every matched region (``context`` lines around each hit, overlapping
regions merged) divided by four, the usual chars-per-token rule of thumb.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .files import iter_python_files, read_text, relative_posix


@dataclass(frozen=True)
class Hit:
    """One matching line."""

    file: str
    line: int
    text: str


@dataclass(frozen=True)
class Location:
    """An inclusive line range inside a file."""

    file: str
    start: int
    end: int


@dataclass(frozen=True)
class ReadingCost:
    """How much source an agent has to read to consume a result set."""

    files: int
    items: int
    lines: int
    chars: int

    @property
    def tokens(self) -> int:
        """Rough token count (chars / 4)."""
        return self.chars // 4


def text_search(root: Path, name: str, whole_word: bool = True) -> list[Hit]:
    """Return every line under ``root`` containing ``name``."""
    pattern = re.compile(rf"\b{re.escape(name)}\b" if whole_word else re.escape(name))
    hits: list[Hit] = []
    for path in iter_python_files(root):
        rel = relative_posix(path, root)
        for number, text in enumerate(read_text(path).splitlines(), start=1):
            if pattern.search(text):
                hits.append(Hit(rel, number, text.strip()))
    return hits


def hit_windows(hits: Iterable[Hit], context: int) -> list[Location]:
    """The ``context``-line window an agent would read around each hit."""
    before = context // 2
    after = context - before
    return [Location(h.file, max(1, h.line - before), h.line + after - 1) for h in hits]


def merge_locations(locations: Iterable[Location]) -> dict[str, list[tuple[int, int]]]:
    """Merge overlapping line ranges per file."""
    by_file: dict[str, list[tuple[int, int]]] = {}
    for loc in sorted(locations, key=lambda l: (l.file, l.start, l.end)):
        ranges = by_file.setdefault(loc.file, [])
        if ranges and loc.start <= ranges[-1][1] + 1:
            ranges[-1] = (ranges[-1][0], max(ranges[-1][1], loc.end))
        else:
            ranges.append((loc.start, loc.end))
    return by_file


def reading_cost(root: Path, locations: list[Location]) -> ReadingCost:
    """Characters/lines an agent reads to cover ``locations`` (merged)."""
    base = root if root.is_dir() else root.parent
    merged = merge_locations(locations)
    lines = chars = 0
    for file, ranges in merged.items():
        source = read_text(base / file).splitlines()
        for start, end in ranges:
            chunk = source[start - 1 : min(end, len(source))]
            lines += len(chunk)
            chars += sum(len(line) + 1 for line in chunk)
    return ReadingCost(files=len(merged), items=len(locations), lines=lines, chars=chars)


def search_cost(root: Path, hits: list[Hit], context: int = 40) -> ReadingCost:
    """Reading cost of a text-search result set."""
    return reading_cost(root, hit_windows(hits, context))
