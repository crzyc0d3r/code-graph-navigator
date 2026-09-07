"""Text-search baseline versus graph answers, and the CLI wiring."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from codegraph import Graph
from codegraph.cli import main
from codegraph.compare import compare
from codegraph.textsearch import merge_locations, Location, text_search
from tests.conftest import SAMPLE


def test_text_search_is_noisier_and_costlier(graph: Graph) -> None:
    result = compare(SAMPLE, graph, "total")
    hits = text_search(SAMPLE, "total")
    assert len(hits) > len(result.answer.references)
    assert result.text_cost.tokens > result.graph_cost.tokens
    assert len(result.answer.definitions) == 4


def test_implementations_are_invisible_to_text_search(graph: Graph) -> None:
    result = compare(SAMPLE, graph, "PaymentGateway")
    hit_lines = {(h.file, h.line) for h in text_search(SAMPLE, "PaymentGateway")}
    sandbox = next(i for i in result.answer.implementations if i.node.name == "SandboxStripeGateway")
    assert (sandbox.node.file, sandbox.node.line) not in hit_lines
    assert result.invisible_facts >= 2


def test_merge_locations_joins_overlaps() -> None:
    merged = merge_locations([Location("a.py", 1, 10), Location("a.py", 5, 20), Location("a.py", 40, 50)])
    assert merged == {"a.py": [(1, 20), (40, 50)]}


def test_cli_commands(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    out = tmp_path / "graph.json"
    assert main(["build", str(SAMPLE), "--out", str(out)]) == 0
    assert json.loads(out.read_text())["nodes"]

    assert main(["query", str(SAMPLE), "--graph", str(out), "--impls", "PaymentGateway"]) == 0
    captured = capsys.readouterr().out
    assert "SandboxStripeGateway" in captured and "inherits as 'Base'" in captured

    assert main(["compare", str(SAMPLE), "--name", "charge"]) == 0
    assert "estimated tokens to read" in capsys.readouterr().out
