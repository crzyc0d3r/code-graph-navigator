"""Shared fixtures: the sample project graph is built once per session."""
from __future__ import annotations

from pathlib import Path

import pytest

from codegraph import Graph, build_graph

SAMPLE = Path(__file__).resolve().parent.parent / "sample_project"


@pytest.fixture(scope="session")
def graph() -> Graph:
    return build_graph(SAMPLE)
