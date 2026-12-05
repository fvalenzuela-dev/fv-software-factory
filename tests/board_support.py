"""Helpers shared by the ``board.py`` test modules."""

import json

import board


def run(root, *args):
    """Run ``board.main`` for ``root`` and return its exit code."""
    return board.main(["--root", str(root), *args])


def board_path(root):
    return root / ".harness" / "board.json"


def load(root):
    return json.loads(board_path(root).read_text(encoding="utf-8"))
