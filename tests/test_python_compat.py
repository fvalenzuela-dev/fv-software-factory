"""Structural check: evaluated annotations avoid ``X | Y``, which breaks the Python 3.9 the project promises."""

import ast
from pathlib import Path
from typing import Iterator, List

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCANNED_DIRS = ["coordinator", "board", "sandbox", "hooks/scripts", "tests"]
DEFERRED_ANNOTATIONS_IMPORT = "annotations"


def python_files() -> List[Path]:
    """Return every ``.py`` file under the scanned directories."""
    return sorted(path for directory in SCANNED_DIRS for path in (REPO_ROOT / directory).rglob("*.py"))


def has_deferred_annotations(tree: ast.Module) -> bool:
    """Return whether the module declares ``from __future__ import annotations``."""
    return any(
        isinstance(node, ast.ImportFrom)
        and node.module == "__future__"
        and any(alias.name == DEFERRED_ANNOTATIONS_IMPORT for alias in node.names)
        for node in ast.walk(tree)
    )


def annotations_of(tree: ast.Module) -> Iterator[ast.expr]:
    """Yield every annotation expression: arguments, returns and annotated assignments."""
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            arguments = node.args
            every_argument = arguments.posonlyargs + arguments.args + arguments.kwonlyargs
            every_argument += [argument for argument in (arguments.vararg, arguments.kwarg) if argument]
            for argument in every_argument:
                if argument.annotation:
                    yield argument.annotation
            if node.returns:
                yield node.returns
        elif isinstance(node, ast.AnnAssign):
            yield node.annotation


def pipe_annotations(path: Path) -> List[int]:
    """Return the line numbers of ``X | Y`` annotations in a file without deferred annotations."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    if has_deferred_annotations(tree):
        return []
    return [
        sub.lineno
        for annotation in annotations_of(tree)
        for sub in ast.walk(annotation)
        if isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.BitOr)
    ]


def test_detects_pipe_annotation_in_a_sample(tmp_path):
    sample = tmp_path / "sample.py"
    sample.write_text("def run(value: str | None) -> int | None:\n    return None\n", encoding="utf-8")

    assert pipe_annotations(sample) == [1, 1]


def test_ignores_pipe_annotation_with_deferred_annotations(tmp_path):
    sample = tmp_path / "sample.py"
    sample.write_text("from __future__ import annotations\n\ndef run(value: str | None) -> None: ...\n", encoding="utf-8")

    assert pipe_annotations(sample) == []


@pytest.mark.parametrize("path", python_files(), ids=lambda path: str(path.relative_to(REPO_ROOT)))
def test_annotations_avoid_pipe_unions(path):
    assert pipe_annotations(path) == []
