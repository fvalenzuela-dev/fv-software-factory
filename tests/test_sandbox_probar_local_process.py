"""Process test of the local mode of ``probar``: a real git repo and a real minimal HTTP server.

The app is ``python -m http.server`` on a free loopback port; ``--terminar`` must stop its whole
process group and leave ``HEAD`` on the original branch.
"""

import json
import socket
import sys
import urllib.request
from pathlib import Path

import board
import launch
import probar_local
from launch_support import git_in, project  # noqa: F401 - ``project`` is a fixture used by name

BRANCH = "feature/servidor"
READY_PATH = "/"
HTTP_OK = 200


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def make_server_branch(project: Path, port: int) -> None:
    contract = {"command": f"{sys.executable} -m http.server {port} --bind 127.0.0.1", "port": port}
    git_in(project, "checkout", "-q", "-b", BRANCH)
    (project / ".fabrica").mkdir()
    (project / ".fabrica" / "probar.json").write_text(json.dumps(contract), encoding="utf-8")
    git_in(project, "add", ".fabrica/probar.json")
    git_in(project, "commit", "-q", "-m", "contract")
    git_in(project, "checkout", "-q", "main")


def head_of(project: Path) -> str:
    return board.run_git(str(project), ["rev-parse", "--abbrev-ref", "HEAD"]).strip()


def test_real_server_comes_up_answers_and_terminate_restores_the_branch(project):
    port = free_port()
    make_server_branch(project, port)
    terminated = False
    try:
        code = launch.main(["probar", BRANCH, "--repo", str(project)])
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{READY_PATH}", timeout=5) as response:
            status = response.status
        on_branch = head_of(project)
        terminate_code = launch.main(["probar", "--terminar", "--repo", str(project)])
        terminated = True
    finally:
        if not terminated:
            launch.main(["probar", "--terminar", "--repo", str(project)])

    assert code == 0
    assert status == HTTP_OK
    assert on_branch == BRANCH
    assert terminate_code == 0
    assert head_of(project) == "main"
    assert probar_local.system_port_is_free(port)
    assert not (project / ".harness" / "probar" / "local.json").exists()
