"""Helpers of the end-to-end tests: a local git repository, a request, a scripted ``claude`` and the run.

The scripted ``claude`` (``tests/fake_claude.py``) is written as an executable in a folder that goes first in
``PATH``, so ``coordinator/run.py`` (a real process, ``python3 -I``) launches it like the real one. A ``gh``
stub records any call, which must never happen with ``--no-publish``.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
RUN_SCRIPT = ROOT / "coordinator" / "run.py"
FAKE_CLAUDE = Path(__file__).resolve().parent / "fake_claude.py"
RUN_TIMEOUT_S = 25
GIT_NAME = "E2E Test"
GIT_EMAIL = "e2e@example.invalid"
GH_CALLS_NAME = "gh_calls.txt"
LOG_NAME = "calls.jsonl"
SCRIPT_NAME = "script.json"
SECRET_MARKS = ("TOKEN", "API_KEY")
EXECUTABLE_MODE = 0o755
WRAPPER_FORMAT = (
    "#!{python}\n"
    "import os\nimport runpy\nimport sys\n"
    "os.environ[{env!r}] = {script!r}\n"
    "sys.argv[0] = {fake!r}\n"
    "runpy.run_path({fake!r}, run_name=\"__main__\")\n"
)
GH_STUB_FORMAT = "#!/bin/sh\necho \"$@\" >> \"{calls}\"\nexit 1\n"
DEFAULT_VERDICTS = {"reviewer": "APROBADA", "test-reviewer": "APROBADA"}
MANIFEST_PATH = ".claude-plugin/plugin.json"
MANIFEST_TEXT = "{\"name\": \"scratch\", \"version\": \"0.1.0\"}\n"
CHANGELOG_PATH = "CHANGELOG.md"
CHANGELOG_TEXT = "# Changelog\n\n## [Sin publicar]\n\n### Agregado\n\n- A first entry.\n"
REQUEST_TITLE = "Add a greeting"
REQUEST_DESCRIPTION = "The project needs a greeting that says hello."
REQUEST_ACCEPTANCE = ["The greeting says hello."]


def git_env() -> Dict[str, str]:
    """Return an environment where git has its own author and ignores any global or system configuration."""
    env = {key: value for key, value in os.environ.items() if not any(mark in key for mark in SECRET_MARKS)}
    env.update({
        "GIT_AUTHOR_NAME": GIT_NAME, "GIT_AUTHOR_EMAIL": GIT_EMAIL,
        "GIT_COMMITTER_NAME": GIT_NAME, "GIT_COMMITTER_EMAIL": GIT_EMAIL,
        "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
    })
    return env


def git(root: Path, *args: str) -> str:
    """Run git in ``root`` with the environment of the tests and return its standard output."""
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True, env=git_env(),
    ).stdout


def make_repo(root: Path) -> None:
    """Create a repository with one commit that ignores ``.harness/``, so the working tree is clean.

    The repository has a version manifest and a ``CHANGELOG.md`` with an entry: without them an accepted run
    cannot bump the version and ends with problems in the closing (exit code 4) instead of 0.
    """
    root.mkdir()
    (root / MANIFEST_PATH).parent.mkdir()
    (root / MANIFEST_PATH).write_text(MANIFEST_TEXT, encoding="utf-8")
    (root / CHANGELOG_PATH).write_text(CHANGELOG_TEXT, encoding="utf-8")
    git(root, "init", "-q")
    (root / ".gitignore").write_text(".harness/\n", encoding="utf-8")
    (root / "README.md").write_text("# Scratch project\n", encoding="utf-8")
    git(root, "add", ".gitignore", "README.md", MANIFEST_PATH, CHANGELOG_PATH)
    git(root, "commit", "-q", "-m", "first")


def write_request(path: Path, slug: str, request_path: str) -> Path:
    """Write a valid request for ``slug`` that goes through ``request_path`` (``directo`` or ``completo``)."""
    request = {
        "schema_version": 1,
        "slug": slug,
        "kind": "feature",
        "title": REQUEST_TITLE,
        "description": REQUEST_DESCRIPTION,
        "acceptance": REQUEST_ACCEPTANCE,
        "path": request_path,
    }
    path.write_text(json.dumps(request), encoding="utf-8")
    return path


def write_fake_claude(bin_dir: Path, verdicts: Optional[Dict[str, str]] = None) -> Path:
    """Write the scripted ``claude`` and a recording ``gh`` in ``bin_dir`` and return the log of the calls.

    Args:
        bin_dir: Folder to create; it goes first in ``PATH`` of the run.
        verdicts: Result each reviewer gives; the reviewers not named approve.

    Returns:
        The path of the file where every agent call is recorded (it exists after the first call).
    """
    bin_dir.mkdir()
    log = bin_dir / LOG_NAME
    script = bin_dir / SCRIPT_NAME
    script.write_text(
        json.dumps({"log": str(log), "verdicts": {**DEFAULT_VERDICTS, **(verdicts or {})}}), encoding="utf-8",
    )
    claude = bin_dir / "claude"
    claude.write_text(
        WRAPPER_FORMAT.format(python=sys.executable, env="FAKE_CLAUDE_SCRIPT", script=str(script), fake=str(FAKE_CLAUDE)),
        encoding="utf-8",
    )
    claude.chmod(EXECUTABLE_MODE)
    gh = bin_dir / "gh"
    gh.write_text(GH_STUB_FORMAT.format(calls=bin_dir / GH_CALLS_NAME), encoding="utf-8")
    gh.chmod(EXECUTABLE_MODE)
    return log


def read_calls(log: Path) -> List[Dict[str, object]]:
    """Return the agent calls the scripted ``claude`` recorded, oldest first (empty if there were none)."""
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line]


def run_coordinator(repo: Path, request: Path, bin_dir: Path) -> "subprocess.CompletedProcess[str]":
    """Run ``coordinator/run.py`` as ``python -I`` with ``--no-publish`` and ``bin_dir`` first in ``PATH``."""
    env = git_env()
    env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    return subprocess.run(
        [sys.executable, "-I", str(RUN_SCRIPT), "--repo", str(repo), "--request", str(request), "--no-publish"],
        capture_output=True, text=True, timeout=RUN_TIMEOUT_S, cwd=str(ROOT), env=env,
    )
