"""Tests of the correction run in the launcher: ``continue_branch`` checks, publish base, ``corregir`` and ``probar --mal``.

The host repo is a real temporary git repo; ``origin`` is simulated with a ``refs/remotes/origin/*`` ref.
Docker is never reached: ``--check`` and the validation errors stop before it.
"""

import json
import subprocess
from pathlib import Path

import pytest

import board
import experiments
import factory_experiments
import launch
import probar_local
import request
from launch_support import (  # noqa: F401 - ``project`` is a fixture used by name
    BRANCH,
    JOB_ID,
    LaunchRunner,
    git_in,
    launch_main,
    project,
)
from sandbox_support import ENVIRON

CORRECTION_ID = f"{JOB_ID}-c1"
OBSERVATION = "falta validar el campo"
STATE_BRANCH = BRANCH
EXIT_USAGE = 2
REMOTE_REF = f"refs/remotes/origin/{BRANCH}"
LOCAL_REF = f"refs/heads/{BRANCH}"
SUMMARY_PATH = f"docs/tareas/{CORRECTION_ID}.md"


def correction_data(**changes):
    data = dict(factory_experiments.DIRECT_REQUEST, slug=CORRECTION_ID, continue_branch=BRANCH)
    data.update(changes)
    return data


def rev(project, ref):
    return board.run_git(str(project), ["rev-parse", ref]).strip()


def commit_on(project, branch, name="work.txt"):
    git_in(project, "switch", "-q", branch)
    (project / name).write_text(name, encoding="utf-8")
    git_in(project, "add", name)
    git_in(project, "commit", "-q", "-m", f"work {name}")
    git_in(project, "switch", "-q", "main")


@pytest.fixture
def synced(project):
    """A host on ``main`` with ``feature/humo-directo`` local and equal to its ``origin`` ref."""
    git_in(project, "branch", BRANCH)
    commit_on(project, BRANCH)
    git_in(project, "update-ref", REMOTE_REF, rev(project, LOCAL_REF))
    return project


def check(tmp_path, project, data=None, capsys=None):
    runner = LaunchRunner()
    code = launch_main(tmp_path, project, runner, data=correction_data() if data is None else data, extra=["--check"])
    assert runner.calls == []
    return code


# ---------------------------------------------------------------- check_continue_branch through --check


def test_check_accepts_a_correction_of_a_synced_branch(tmp_path, synced, capsys):
    code = check(tmp_path, synced)

    assert code == 0
    assert "Pedido válido" in capsys.readouterr().out


def test_check_rejects_a_branch_that_is_not_in_origin(tmp_path, synced, capsys):
    git_in(synced, "update-ref", "-d", REMOTE_REF)

    code = check(tmp_path, synced)

    assert code == EXIT_USAGE
    err = capsys.readouterr().err
    assert BRANCH in err and "origin" in err


def test_check_rejects_a_branch_without_a_local_copy(tmp_path, synced, capsys):
    git_in(synced, "branch", "-q", "-D", BRANCH)

    code = check(tmp_path, synced)

    assert code == EXIT_USAGE
    assert "copia local" in capsys.readouterr().err


@pytest.mark.parametrize("shape", ["behind", "ahead", "diverged"])
def test_check_rejects_a_local_copy_different_from_origin(tmp_path, synced, capsys, shape):
    if shape == "behind":
        commit_on(synced, BRANCH, "more.txt")
        git_in(synced, "update-ref", REMOTE_REF, rev(synced, LOCAL_REF) + "~1")
    elif shape == "ahead":
        commit_on(synced, BRANCH, "more.txt")
    else:
        git_in(synced, "switch", "-q", "-c", "side", f"{LOCAL_REF}~1")
        (synced / "side.txt").write_text("s", encoding="utf-8")
        git_in(synced, "add", "side.txt")
        git_in(synced, "commit", "-q", "-m", "side")
        git_in(synced, "update-ref", REMOTE_REF, rev(synced, "refs/heads/side"))
        git_in(synced, "switch", "-q", "main")

    code = check(tmp_path, synced)

    assert code == EXIT_USAGE
    assert "distinta" in capsys.readouterr().err


def test_check_rejects_the_branch_that_is_checked_out_in_the_host(tmp_path, synced, capsys):
    git_in(synced, "switch", "-q", BRANCH)

    code = check(tmp_path, synced)

    assert code == EXIT_USAGE
    assert "cambie de rama" in capsys.readouterr().err


def test_check_rejects_a_summary_that_already_exists_in_the_tip(tmp_path, synced, capsys):
    git_in(synced, "switch", "-q", BRANCH)
    (synced / "docs" / "tareas").mkdir(parents=True)
    (synced / SUMMARY_PATH).write_text("# resumen\n", encoding="utf-8")
    git_in(synced, "add", SUMMARY_PATH)
    git_in(synced, "commit", "-q", "-m", "summary")
    git_in(synced, "switch", "-q", "main")
    git_in(synced, "update-ref", REMOTE_REF, rev(synced, LOCAL_REF))

    code = check(tmp_path, synced)

    assert code == EXIT_USAGE
    assert SUMMARY_PATH in capsys.readouterr().err


def test_a_launch_of_an_unsynced_correction_exits_2_before_docker(tmp_path, synced, capsys):
    git_in(synced, "update-ref", "-d", REMOTE_REF)
    runner = LaunchRunner()

    code = launch_main(tmp_path, synced, runner, data=correction_data())

    assert code == EXIT_USAGE
    assert runner.calls == []


def test_a_request_without_continue_branch_still_needs_a_free_branch(tmp_path, synced, capsys):
    data = dict(factory_experiments.DIRECT_REQUEST)

    code = check(tmp_path, synced, data=data)

    assert code == EXIT_USAGE
    assert BRANCH in capsys.readouterr().err


# ---------------------------------------------------------------- publish plan and recovery


def test_publish_plan_of_a_correction_uses_the_tip_of_the_branch_as_base(synced):
    git_in(synced, "remote", "add", "origin", "https://github.com/owner/repo.git")
    environ = {experiments.GITHUB_TOKEN_NAME: "x"}

    plan = launch.build_publish_plan(synced, environ, board.run_git, BRANCH)

    assert plan.base_sha == rev(synced, LOCAL_REF)
    assert plan.base_sha != rev(synced, "HEAD")
    assert plan.base_branch == "main"


def test_publish_plan_without_a_branch_keeps_the_head_as_base(synced):
    git_in(synced, "remote", "add", "origin", "https://github.com/owner/repo.git")

    plan = launch.build_publish_plan(synced, {experiments.GITHUB_TOKEN_NAME: "x"}, board.run_git)

    assert plan.base_sha == rev(synced, "HEAD")


def make_record(project, start_tip=None):
    return launch.RunRecord(None, project, project / "run", "run-1", CORRECTION_ID, BRANCH, {}, None, start_tip)


def test_recover_branch_of_a_correction_brings_the_bundle_when_the_branch_did_not_move(synced, monkeypatch):
    tip = rev(synced, LOCAL_REF)
    home = launch.BranchHome(True, True, Path("b.bundle"))
    calls = []
    monkeypatch.setattr(launch, "bring_branch_home", lambda *args: calls.append(args) or home)

    result = launch.recover_branch(make_record(synced, start_tip=tip), board.run_git)

    assert result == home
    assert len(calls) == 1


def test_recover_branch_of_a_correction_is_home_when_the_branch_already_moved(synced, monkeypatch):
    old_tip = rev(synced, LOCAL_REF)
    commit_on(synced, BRANCH, "newer.txt")
    monkeypatch.setattr(launch, "bring_branch_home", lambda *args: pytest.fail("must not bring the bundle"))

    result = launch.recover_branch(make_record(synced, start_tip=old_tip), board.run_git)

    assert result == launch.BranchHome(exists=True, fetched=True)


def test_recover_branch_of_a_normal_run_still_trusts_an_existing_branch(synced, monkeypatch):
    monkeypatch.setattr(launch, "bring_branch_home", lambda *args: pytest.fail("must not bring the bundle"))

    result = launch.recover_branch(make_record(synced), board.run_git)

    assert result == launch.BranchHome(exists=True, fetched=True)


# ---------------------------------------------------------------- corregir


class Terminate:
    """``run_terminate`` double: records the calls and returns a fixed code."""

    def __init__(self, code=0):
        self.code = code
        self.calls = []

    def __call__(self, repo, borders):
        self.calls.append(repo)
        return self.code


def run_launcher(project, *arguments, pr_branch=BRANCH, terminate=None, monkeypatch=None):
    if monkeypatch is not None and terminate is not None:
        monkeypatch.setattr(probar_local, "run_terminate", terminate)
    local = probar_local.LocalBorders(
        git=board.run_git, run_gh=lambda args, cwd: json.dumps({"headRefName": pr_branch}),
    )
    return launch.main([*arguments, "--repo", str(project)], environ=ENVIRON, git=board.run_git, local=local)


def pedidos(project):
    return project / ".harness" / "pedidos"


def test_corregir_writes_the_correction_request_and_prints_its_path(synced, capsys, monkeypatch):
    terminate = Terminate()

    code = run_launcher(synced, "corregir", "12", OBSERVATION, terminate=terminate, monkeypatch=monkeypatch)

    path = pedidos(synced) / f"{CORRECTION_ID}.json"
    assert code == 0
    assert terminate.calls == [synced]
    assert capsys.readouterr().out.strip().splitlines()[-1] == str(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["continue_branch"] == BRANCH
    assert data["slug"] == CORRECTION_ID
    assert data["description"].startswith(OBSERVATION)
    assert request.parse_request(data).branch == BRANCH


def test_corregir_accepts_a_branch_name_as_target(synced, monkeypatch):
    code = run_launcher(synced, "corregir", BRANCH, OBSERVATION, terminate=Terminate(), monkeypatch=monkeypatch)

    assert code == 0
    assert (pedidos(synced) / f"{CORRECTION_ID}.json").is_file()


def test_corregir_uses_the_original_request_when_it_is_in_pedidos(synced, monkeypatch):
    pedidos(synced).mkdir(parents=True)
    original = dict(factory_experiments.DIRECT_REQUEST, slug=JOB_ID, ticket="LLT-7")
    (pedidos(synced) / f"{JOB_ID}.json").write_text(json.dumps(original), encoding="utf-8")

    code = run_launcher(synced, "corregir", BRANCH, OBSERVATION, terminate=Terminate(), monkeypatch=monkeypatch)

    written = [path for path in pedidos(synced).iterdir() if path.name != f"{JOB_ID}.json"]
    assert code == 0
    assert len(written) == 1
    data = json.loads(written[0].read_text(encoding="utf-8"))
    assert data["ticket"] == "LLT-7"
    assert factory_experiments.DIRECT_REQUEST["title"] in data["description"]


def test_corregir_takes_the_next_free_suffix(synced, monkeypatch):
    pedidos(synced).mkdir(parents=True)
    (pedidos(synced) / f"{CORRECTION_ID}.json").write_text("{}", encoding="utf-8")

    code = run_launcher(synced, "corregir", BRANCH, OBSERVATION, terminate=Terminate(), monkeypatch=monkeypatch)

    assert code == 0
    assert (pedidos(synced) / f"{JOB_ID}-c2.json").is_file()
    assert (pedidos(synced) / f"{CORRECTION_ID}.json").read_text(encoding="utf-8") == "{}"


def test_corregir_creates_the_local_copy_from_origin_without_switching(synced, monkeypatch):
    tip = rev(synced, LOCAL_REF)
    git_in(synced, "branch", "-q", "-D", BRANCH)

    code = run_launcher(synced, "corregir", BRANCH, OBSERVATION, terminate=Terminate(), monkeypatch=monkeypatch)

    assert code == 0
    assert rev(synced, LOCAL_REF) == tip
    assert board.run_git(str(synced), ["rev-parse", "--abbrev-ref", "HEAD"]).strip() == "main"
    configured = subprocess.run(
        ["git", "-C", str(synced), "config", "--get", f"branch.{BRANCH}.remote"], capture_output=True,
    )
    assert configured.returncode != 0


def test_corregir_never_moves_an_existing_local_branch(synced, monkeypatch):
    commit_on(synced, BRANCH, "ahead.txt")
    ahead = rev(synced, LOCAL_REF)

    run_launcher(synced, "corregir", BRANCH, OBSERVATION, terminate=Terminate(), monkeypatch=monkeypatch)

    assert rev(synced, LOCAL_REF) == ahead


def test_corregir_fails_when_the_branch_is_nowhere(synced, capsys, monkeypatch):
    git_in(synced, "branch", "-q", "-D", BRANCH)
    git_in(synced, "update-ref", "-d", REMOTE_REF)

    code = run_launcher(synced, "corregir", BRANCH, OBSERVATION, terminate=Terminate(), monkeypatch=monkeypatch)

    assert code == EXIT_USAGE
    assert not pedidos(synced).exists()
    assert BRANCH in capsys.readouterr().err


def test_corregir_stops_with_the_code_of_run_terminate_and_writes_nothing(synced, monkeypatch):
    terminate = Terminate(code=2)

    code = run_launcher(synced, "corregir", BRANCH, OBSERVATION, terminate=terminate, monkeypatch=monkeypatch)

    assert code == 2
    assert terminate.calls == [synced]
    assert not pedidos(synced).exists()


@pytest.mark.parametrize("observation", ["", "   "])
def test_corregir_rejects_a_blank_observation_without_touching_anything(synced, monkeypatch, observation):
    terminate = Terminate()

    code = run_launcher(synced, "corregir", BRANCH, observation, terminate=terminate, monkeypatch=monkeypatch)

    assert code == EXIT_USAGE
    assert terminate.calls == []
    assert not pedidos(synced).exists()


# ---------------------------------------------------------------- probar --mal


def write_probe(project, branch=STATE_BRANCH):
    probar_local.write_state(
        project,
        {
            "branch": branch, "previous": "main", "detached": False, "pid": 4242, "pgid": 4242,
            "start": "s", "port": 8123, "log": "local.log", "url": "http://127.0.0.1:8123",
        },
    )


def test_probar_mal_ends_the_probe_and_writes_the_correction_of_its_branch(synced, monkeypatch):
    write_probe(synced)
    terminate = Terminate()

    code = run_launcher(synced, "probar", "--mal", OBSERVATION, terminate=terminate, monkeypatch=monkeypatch)

    assert code == 0
    assert terminate.calls == [synced]
    data = json.loads((pedidos(synced) / f"{CORRECTION_ID}.json").read_text(encoding="utf-8"))
    assert data["continue_branch"] == BRANCH
    assert data["description"].startswith(OBSERVATION)


def test_probar_mal_without_a_probe_in_progress_exits_2(synced, capsys, monkeypatch):
    terminate = Terminate()

    code = run_launcher(synced, "probar", "--mal", OBSERVATION, terminate=terminate, monkeypatch=monkeypatch)

    assert code == EXIT_USAGE
    assert terminate.calls == []
    assert not pedidos(synced).exists()
    assert capsys.readouterr().err


def test_probar_mal_with_an_unreadable_state_exits_2(synced, monkeypatch):
    path = probar_local.state_path(synced)
    path.parent.mkdir(parents=True)
    path.write_text("{no es json", encoding="utf-8")

    code = run_launcher(synced, "probar", "--mal", OBSERVATION, terminate=Terminate(), monkeypatch=monkeypatch)

    assert code == EXIT_USAGE
    assert not pedidos(synced).exists()


def test_probar_mal_with_a_blank_observation_exits_2_and_keeps_the_probe(synced, monkeypatch):
    write_probe(synced)
    terminate = Terminate()

    code = run_launcher(synced, "probar", "--mal", "  ", terminate=terminate, monkeypatch=monkeypatch)

    assert code == EXIT_USAGE
    assert terminate.calls == []
    assert not pedidos(synced).exists()


def test_probar_mal_stops_with_the_code_of_run_terminate(synced, monkeypatch):
    write_probe(synced)

    code = run_launcher(synced, "probar", "--mal", OBSERVATION, terminate=Terminate(code=2), monkeypatch=monkeypatch)

    assert code == 2
    assert not pedidos(synced).exists()


def test_parse_probe_arguments_reads_mal_without_a_target():
    options = launch.parse_probe_arguments(["--mal", OBSERVATION])

    assert options.mal == OBSERVATION
    assert options.target is None


def test_parse_probe_arguments_has_no_mal_by_default():
    assert launch.parse_probe_arguments(["feature/x"]).mal is None


@pytest.mark.parametrize(
    "arguments",
    [["12", "--mal", "x"], ["--mal", "x", "--aislado"], ["--mal", "x", "--terminar"], ["--mal"]],
)
def test_parse_probe_arguments_rejects_mal_with_a_target_aislado_or_terminar(arguments):
    with pytest.raises(SystemExit) as caught:
        launch.parse_probe_arguments(arguments)

    assert caught.value.code == EXIT_USAGE


def commit_summary(project, job_id):
    git_in(project, "switch", "-q", BRANCH)
    (project / "docs" / "tareas").mkdir(parents=True, exist_ok=True)
    (project / "docs" / "tareas" / f"{job_id}.md").write_text("# resumen\n", encoding="utf-8")
    git_in(project, "add", f"docs/tareas/{job_id}.md")
    git_in(project, "commit", "-q", "-m", f"summary {job_id}")
    git_in(project, "switch", "-q", "main")
    git_in(project, "update-ref", REMOTE_REF, rev(project, LOCAL_REF))


def test_corregir_skips_a_suffix_whose_summary_is_in_the_tip_even_without_its_request_file(synced, monkeypatch):
    commit_summary(synced, CORRECTION_ID)
    assert not pedidos(synced).exists()

    code = run_launcher(synced, "corregir", BRANCH, OBSERVATION, terminate=Terminate(), monkeypatch=monkeypatch)

    assert code == 0
    assert (pedidos(synced) / f"{JOB_ID}-c2.json").is_file()
    assert not (pedidos(synced) / f"{CORRECTION_ID}.json").exists()


def test_summary_exists_is_true_only_for_a_summary_in_the_tip_of_the_branch(synced):
    commit_summary(synced, CORRECTION_ID)

    assert launch.summary_exists(synced, BRANCH, CORRECTION_ID, board.run_git) is True
    assert launch.summary_exists(synced, BRANCH, f"{JOB_ID}-c2", board.run_git) is False
