"""Tests of ``--publish`` of the launcher: the publication step, its token, its modes and its exit codes.

Docker, ``gh``, Claude and the host bundle steps are simulated (``launch_support``); the host repo is a real
temporary git repo. ``GH_TOKEN`` must reach only the ``docker exec`` of ``publish.py``.
"""

import json
import subprocess
from pathlib import Path

import pytest

import board
import experiments
import factory_experiments
import launch
import rescue
from launch_support import (
    BRANCH,
    GITHUB_ALIAS_VALUE,
    CONTAINER,
    RUN_ID,
    FakeGit,
    LaunchRunner,
    assert_in_order,
    git_in,
    github_alias_environ,
    is_bundle_cp,
    is_bundle_create,
    is_bundle_verify,
    is_branch_check,
    is_cleanup,
    is_host_fetch,
    is_remove,
    is_run_script,
    is_stop,
    is_traces_cp,
    launch_main,
    project,  # noqa: F401 - fixture used by name
    rescue_main,
    result_json,
    run_folder,
)
from sandbox_support import CLAUDE_TOKEN, CLAUDE_VALUE, ENVIRON, GITHUB_TOKEN, GITHUB_VALUE, is_backup, is_exec

PUBLISH_SCRIPT = "/factory/coordinator/publish.py"
TIP = "d" * 40
PR_URL = "https://github.com/owner/repo/pull/12"
ORIGIN = "git@github.com:owner/repo.git"
NORMAL_ORIGIN = "https://github.com/owner/repo.git"
PUBLISHED = json.dumps({"pushed": True, "pr_url": PR_URL, "problems": []})
PUSHED_ONLY = json.dumps({"pushed": True, "pr_url": None, "problems": []})


def is_publish_script(args):
    return is_exec(args) and PUBLISH_SCRIPT in args


class PublishLaunchRunner(LaunchRunner):
    """Also answers the ``docker exec`` of ``publish.py``."""

    def __init__(self, publish_stdout=PUBLISHED, publish_code=0, publish_stderr="", **kwargs):
        super().__init__(**kwargs)
        self.publish_stdout = publish_stdout
        self.publish_code = publish_code
        self.publish_stderr = publish_stderr

    def answer_other(self, arguments):
        if is_publish_script(arguments):
            if self.interrupt_when is not None and self.interrupt_when(arguments):
                raise KeyboardInterrupt
            if self.crash_when is not None and self.crash_when(arguments):
                raise RuntimeError(f"boom {CLAUDE_VALUE}")
            return experiments.CommandOutput(self.publish_code, self.publish_stdout, self.publish_stderr)
        return super().answer_other(arguments)


class PublishGit(FakeGit):
    """Fake host git that knows the tip of the branch only after the bundle was fetched."""

    def __init__(self, runner, **kwargs):
        super().__init__(runner, **kwargs)
        self.fetched = False

    def __call__(self, root, args):
        if "fetch" in args:
            self.fetched = True
        if args[:1] == ["rev-parse"] and f"refs/heads/{BRANCH}" in args:
            if not self.fetched:
                raise board.BoardError("no such branch yet")
            return TIP + "\n"
        return super().__call__(root, args)


def with_origin(project_path, url=ORIGIN):
    git_in(project_path, "remote", "add", "origin", url)


def publish_main(tmp_path, project_path, runner, origin=ORIGIN, environ=None, git=None, extra=()):
    if origin is not None:
        with_origin(project_path, origin)
    return launch_main(
        tmp_path, project_path, runner, environ=environ, git=PublishGit(runner) if git is None else git,
        extra=["--publish", *extra],
    )


def head_of(project_path):
    return subprocess.run(
        ["git", "-C", str(project_path), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()


# ---------------------------------------------------------------- preconditions of --publish


def test_publish_without_gh_token_exits_two_before_docker_and_creates_no_folder(tmp_path, project, capsys):
    runner = PublishLaunchRunner()
    environ = {key: value for key, value in ENVIRON.items() if key != GITHUB_TOKEN}

    code = publish_main(tmp_path, project, runner, environ=environ)

    assert code == 2
    assert runner.calls == []
    assert not (project / ".harness").exists()
    assert launch.missing_token_message(GITHUB_TOKEN) in capsys.readouterr().err


@pytest.mark.parametrize("empty", [""])
def test_publish_with_an_empty_gh_token_exits_two(tmp_path, project, empty):
    runner = PublishLaunchRunner()

    code = publish_main(tmp_path, project, runner, environ={**ENVIRON, GITHUB_TOKEN: empty})

    assert code == 2 and runner.calls == []


def test_publish_without_an_origin_exits_two_before_docker(tmp_path, project, capsys):
    runner = PublishLaunchRunner()

    code = publish_main(tmp_path, project, runner, origin=None)

    assert code == 2
    assert runner.calls == []
    assert not (project / ".harness").exists()
    assert launch.NO_ORIGIN_MESSAGE in capsys.readouterr().err


@pytest.mark.parametrize("origin", ["https://gitlab.com/o/r.git", "https://user:pw@github.com/o/r.git", "/some/path"])
def test_publish_with_an_origin_that_is_not_github_exits_two_before_docker(tmp_path, project, capsys, origin):
    runner = PublishLaunchRunner()

    code = publish_main(tmp_path, project, runner, origin=origin)

    assert code == 2
    assert runner.calls == []
    assert "pw@" not in capsys.readouterr().err


def test_publish_with_a_detached_head_exits_two_before_docker(tmp_path, project, capsys):
    git_in(project, "checkout", "-q", "--detach")
    runner = PublishLaunchRunner()

    code = publish_main(tmp_path, project, runner)

    assert code == 2
    assert runner.calls == []
    assert launch.DETACHED_HEAD_MESSAGE in capsys.readouterr().err


# ---------------------------------------------------------------- the token reaches only publish.py


def test_without_publish_no_call_carries_gh_token_and_the_result_says_it_was_not_requested(tmp_path, project):
    runner = PublishLaunchRunner()

    code = launch_main(tmp_path, project, runner)

    assert code == 0
    assert runner.matching(is_publish_script) == []
    assert all(GITHUB_TOKEN not in call.forwarded for call in runner.calls)
    assert all(GITHUB_VALUE not in call.env.values() for call in runner.calls)
    assert result_json(project)["publish"] == {"requested": False}


def test_with_publish_the_run_script_call_does_not_carry_gh_token(tmp_path, project):
    runner = PublishLaunchRunner()

    publish_main(tmp_path, project, runner)

    run_call = runner.matching(is_run_script)[0]
    assert run_call.forwarded == [CLAUDE_TOKEN]
    assert GITHUB_VALUE not in run_call.env.values()
    assert GITHUB_TOKEN not in run_call.args


def test_with_publish_only_the_publication_call_carries_gh_token_by_name_as_root(tmp_path, project):
    runner = PublishLaunchRunner()

    publish_main(tmp_path, project, runner)

    carriers = [call for call in runner.calls if GITHUB_TOKEN in call.forwarded]
    assert len(carriers) == 1
    call = carriers[0]
    assert call is runner.matching(is_publish_script)[0]
    assert call.args[:6] == ["docker", "exec", "-i", "-u", "root", "-e"]
    assert call.args[6] == GITHUB_TOKEN
    assert call.forwarded == [GITHUB_TOKEN]
    assert CLAUDE_TOKEN not in call.forwarded
    assert call.env[GITHUB_TOKEN] == GITHUB_VALUE
    assert CLAUDE_TOKEN not in call.env and CLAUDE_VALUE not in call.env.values()
    assert not any(GITHUB_VALUE in part for call in runner.calls for part in call.args)


def test_the_publication_command_carries_what_the_host_read(tmp_path, project):
    runner = PublishLaunchRunner()
    base = head_of(project)

    publish_main(tmp_path, project, runner)

    call = runner.matching(is_publish_script)[0]
    assert call.args[7:] == [
        CONTAINER,
        rescue.CONTAINER_PYTHON,
        "-I",
        PUBLISH_SCRIPT,
        "--bundle=/tmp/rescue/rama.bundle",
        f"--remote-url={NORMAL_ORIGIN}",
        f"--base-sha={base}",
        "--base-branch=main",
        f"--expected-head={TIP}",
        "--pull-request",
    ]


def test_the_publication_receives_the_validated_request_by_stdin(tmp_path, project):
    runner = PublishLaunchRunner()

    publish_main(tmp_path, project, runner)

    stdin = runner.matching(is_publish_script)[0].stdin
    assert json.loads(stdin) == factory_experiments.DIRECT_REQUEST


def test_the_publication_runs_after_the_branch_came_home_and_before_the_rescue(tmp_path, project):
    runner = PublishLaunchRunner()

    publish_main(tmp_path, project, runner)

    assert_in_order(
        runner,
        [
            is_run_script, is_branch_check, is_bundle_create, is_bundle_cp, is_bundle_verify, is_host_fetch,
            is_publish_script, is_cleanup, is_backup, is_traces_cp, is_stop, is_remove,
        ],
    )


def test_the_publication_waits_at_most_twice_the_publish_timeout_plus_a_margin(tmp_path, project):
    runner = PublishLaunchRunner()

    publish_main(tmp_path, project, runner)

    assert runner.matching(is_publish_script)[0].timeout == launch.PUBLISH_HOST_TIMEOUT_S
    assert launch.PUBLISH_HOST_TIMEOUT_S > 2 * launch.closing.PUBLISH_TIMEOUT_S


# ---------------------------------------------------------------- what is published depends on the ending


@pytest.mark.parametrize("run_code", [0, 4])
def test_an_accepted_run_pushes_and_opens_the_pull_request(tmp_path, project, run_code):
    runner = PublishLaunchRunner(run_code=run_code)

    code = publish_main(tmp_path, project, runner)

    assert code == run_code
    assert "--pull-request" in runner.matching(is_publish_script)[0].args


def test_a_not_accepted_run_only_pushes(tmp_path, project):
    runner = PublishLaunchRunner(run_code=1, publish_stdout=PUSHED_ONLY)

    code = publish_main(tmp_path, project, runner)

    assert code == 1
    assert "--pull-request" not in runner.matching(is_publish_script)[0].args
    assert result_json(project)["publish"]["mode"] == launch.MODE_PUSH


@pytest.mark.parametrize("run_code", [2, 3])
def test_a_run_that_did_not_create_work_or_was_cut_is_not_published(tmp_path, project, run_code):
    runner = PublishLaunchRunner(run_code=run_code)

    publish_main(tmp_path, project, runner)

    assert runner.matching(is_publish_script) == []
    assert result_json(project)["publish"]["mode"] == launch.MODE_NONE
    assert all(GITHUB_TOKEN not in call.forwarded for call in runner.calls)


def test_a_host_timeout_is_not_published(tmp_path, project):
    runner = PublishLaunchRunner(raises=subprocess.TimeoutExpired("x", 1))

    code = publish_main(tmp_path, project, runner)

    assert code == 3
    assert runner.matching(is_publish_script) == []


def test_a_branch_that_did_not_come_home_is_not_published(tmp_path, project):
    runner = PublishLaunchRunner()
    git = PublishGit(runner, fail_on="verify")

    code = publish_main(tmp_path, project, runner, git=git)

    assert code == 5
    assert runner.matching(is_publish_script) == []


# ---------------------------------------------------------------- publish_mode


def home(fetched=True, bundle=Path("/x/rama.bundle")):
    return launch.BranchHome(True, fetched, bundle if fetched else None)


@pytest.mark.parametrize(
    "run_code, expected",
    [
        (0, launch.MODE_PULL_REQUEST), (4, launch.MODE_PULL_REQUEST), (1, launch.MODE_PUSH), (2, launch.MODE_NONE),
        (3, launch.MODE_NONE), (5, launch.MODE_NONE), (None, launch.MODE_NONE), (-1, launch.MODE_NONE),
    ],
)
def test_publish_mode_by_exit_code_of_the_run(run_code, expected):
    assert launch.publish_mode(launch.RunOutcome(run_code=run_code), home()) == expected


@pytest.mark.parametrize("stopped_by", ["timeout", "interrupt"])
def test_publish_mode_is_none_when_the_host_cut_the_run(stopped_by):
    outcome = launch.RunOutcome(run_code=0, stopped_by=stopped_by)

    assert launch.publish_mode(outcome, home()) == launch.MODE_NONE


def test_publish_mode_is_none_when_the_branch_did_not_come_back():
    assert launch.publish_mode(launch.RunOutcome(run_code=0), home(fetched=False)) == launch.MODE_NONE


def test_publish_mode_is_none_when_the_branch_already_existed_on_the_host():
    assert launch.publish_mode(launch.RunOutcome(run_code=0), launch.BranchHome(True, True, None)) == launch.MODE_NONE


# ---------------------------------------------------------------- exit code and result


def test_an_accepted_run_whose_publication_failed_exits_four_and_closes_the_container(tmp_path, project, capsys):
    bad = json.dumps({"pushed": False, "pr_url": None, "problems": [f"fallo con {GITHUB_VALUE}"]})
    runner = PublishLaunchRunner(publish_stdout=bad, publish_code=1)

    code = publish_main(tmp_path, project, runner)

    assert code == 4
    assert runner.has(is_remove)
    result = result_json(project)
    assert result["publish"]["requested"] is True and result["publish"]["pushed"] is False
    assert result["publish"]["problems"] and GITHUB_VALUE not in json.dumps(result)
    output = capsys.readouterr().out
    assert launch.PUBLISHED_LINE.format(answer=launch.ANSWER_NO) in output
    assert launch.PUSH_HINT_LINE.format(branch=BRANCH) in output
    assert GITHUB_VALUE not in output


def test_a_not_accepted_run_with_a_failed_push_stays_one(tmp_path, project):
    bad = json.dumps({"pushed": False, "pr_url": None, "problems": ["no"]})
    runner = PublishLaunchRunner(run_code=1, publish_stdout=bad, publish_code=1)

    assert publish_main(tmp_path, project, runner) == 1


def test_an_opened_pull_request_exits_zero_and_is_in_the_notice_and_the_result(tmp_path, project, capsys):
    runner = PublishLaunchRunner()

    code = publish_main(tmp_path, project, runner)

    assert code == 0
    assert result_json(project)["publish"] == {
        "requested": True, "mode": launch.MODE_PULL_REQUEST, "pushed": True, "pr_url": PR_URL, "problems": [],
    }
    output = capsys.readouterr().out
    assert launch.PUBLISHED_LINE.format(answer=launch.ANSWER_YES) in output
    assert launch.PR_LINE.format(url=PR_URL) in output
    assert launch.PUSH_HINT_LINE.format(branch=BRANCH) not in output


def test_a_pull_request_that_was_asked_for_but_has_no_url_is_a_failed_publication(tmp_path, project):
    runner = PublishLaunchRunner(publish_stdout=json.dumps({"pushed": True, "pr_url": None, "problems": ["gh falló"]}))

    code = publish_main(tmp_path, project, runner)

    assert code == 4
    assert result_json(project)["publish"]["problems"] == ["gh falló"]


@pytest.mark.parametrize(
    "stdout",
    [
        "", "not json", "[]", json.dumps({"pushed": "yes", "pr_url": None, "problems": []}),
        json.dumps({"pushed": True, "pr_url": 5, "problems": []}),
        json.dumps({"pushed": True, "pr_url": "http://evil.example/x", "problems": []}),
        json.dumps({"pushed": True, "pr_url": None, "problems": "x"}),
        json.dumps({"pushed": True, "pr_url": None, "problems": [1]}),
        json.dumps({"pushed": True, "pr_url": None, "problems": ["y" * 100_000]}),
        '{"pushed": NaN}',
    ],
)
def test_an_unreadable_publication_output_is_a_problem_and_an_accepted_run_exits_four(tmp_path, project, stdout):
    runner = PublishLaunchRunner(publish_stdout=stdout)

    code = publish_main(tmp_path, project, runner)

    assert code == 4
    publication = result_json(project)["publish"]
    assert publication["pushed"] is False and publication["pr_url"] is None
    assert publication["problems"] == [launch.PUBLISH_UNREADABLE_MESSAGE.format(code=0)]


def test_the_publication_takes_the_last_line_of_the_output(tmp_path, project):
    runner = PublishLaunchRunner(publish_stdout="warning\n" + PUBLISHED + "\n")

    assert publish_main(tmp_path, project, runner) == 0


def test_a_host_timeout_of_the_publication_is_a_problem_and_the_rescue_goes_on(tmp_path, project):
    runner = PublishLaunchRunner(raise_when=lambda args, stdin: is_publish_script(args))

    code = publish_main(tmp_path, project, runner)

    assert code == 4
    assert result_json(project)["publish"]["problems"] == [launch.PUBLISH_TIMEOUT_MESSAGE]
    assert runner.has(is_traces_cp) and runner.has(is_remove)


def test_a_ctrl_c_during_the_publication_is_noted_and_the_rescue_still_closes_the_container(tmp_path, project):
    runner = PublishLaunchRunner(interrupt_when=is_publish_script)

    code = publish_main(tmp_path, project, runner)

    assert code == 4
    assert result_json(project)["publish"]["problems"] == [launch.PUBLISH_INTERRUPTED_MESSAGE]
    assert runner.has(is_traces_cp) and runner.has(is_remove)


def test_an_unexpected_error_in_the_publication_is_a_masked_problem(tmp_path, project):
    runner = PublishLaunchRunner(crash_when=is_publish_script)

    code = publish_main(tmp_path, project, runner)

    assert code == 4
    problems = result_json(project)["publish"]["problems"]
    assert len(problems) == 1 and "RuntimeError" in problems[0] and CLAUDE_VALUE not in problems[0]
    assert runner.has(is_remove)


def test_the_host_cannot_read_the_tip_of_the_branch_is_a_problem_without_a_docker_call(tmp_path, project):
    runner = PublishLaunchRunner()

    class NoTip(PublishGit):
        def __call__(self, root, args):
            if self.fetched and args[:1] == ["rev-parse"] and f"refs/heads/{BRANCH}" in args:
                raise board.BoardError("cannot read")
            return super().__call__(root, args)

    code = publish_main(tmp_path, project, runner, git=NoTip(runner))

    assert code == 4
    assert runner.matching(is_publish_script) == []
    publication = result_json(project)["publish"]
    assert len(publication["problems"]) == 1
    assert publication["pushed"] is False and publication["pr_url"] is None


# ---------------------------------------------------------------- pure pieces


def test_exit_code_for_keeps_the_codes_of_run_py_without_a_publication():
    rescued = rescue.RescueResult(0, "ok", None)

    assert launch.exit_code_for(launch.RunOutcome(run_code=0), launch.BranchHome(True, True), rescued) == 0
    assert launch.exit_code_for(launch.RunOutcome(run_code=4), launch.BranchHome(True, True), rescued) == 4


@pytest.mark.parametrize(
    "run_code, publication, expected",
    [
        (0, launch.Publication(True, launch.MODE_PULL_REQUEST, True, PR_URL, ()), 0),
        (0, launch.Publication(True, launch.MODE_PULL_REQUEST, False, None, ("x",)), 4),
        (0, launch.Publication(True, launch.MODE_PULL_REQUEST, True, None, ("x",)), 4),
        (4, launch.Publication(True, launch.MODE_PULL_REQUEST, False, None, ("x",)), 4),
        (1, launch.Publication(True, launch.MODE_PUSH, False, None, ("x",)), 1),
        (1, launch.Publication(True, launch.MODE_PUSH, True, None, ()), 1),
        (0, launch.Publication(True, launch.MODE_NONE), 0),
    ],
)
def test_exit_code_for_applies_the_publication(run_code, publication, expected):
    rescued = rescue.RescueResult(0, "ok", None)

    code = launch.exit_code_for(launch.RunOutcome(run_code=run_code), launch.BranchHome(True, True), rescued, publication)

    assert code == expected


def test_a_publication_never_changes_a_cut_or_an_infrastructure_failure():
    failed = launch.Publication(True, launch.MODE_PULL_REQUEST, False, None, ("x",))
    rescued = rescue.RescueResult(0, "ok", None)

    cut = launch.exit_code_for(launch.RunOutcome(run_code=0, stopped_by="timeout"), launch.BranchHome(True, True), rescued, failed)
    infra = launch.exit_code_for(launch.RunOutcome(run_code=0), launch.BranchHome(True, problem="x"), rescued, failed)

    assert (cut, infra) == (3, 5)


def test_a_publication_that_was_not_requested_serializes_as_not_requested():
    assert launch.Publication().payload() == {"requested": False}


# ---------------------------------------------------------------- rescatar never publishes


def test_rescatar_never_runs_publish_py_even_if_the_result_says_it_was_requested(tmp_path, project):
    folder = run_folder(project)
    folder.mkdir(parents=True)
    stored = {
        "run_id": RUN_ID, "job_id": "humo-directo", "branch": BRANCH, "publish": {"requested": True},
        "status": "running", "exit_code": None,
    }
    (folder / "resultado.json").write_text(json.dumps(stored), encoding="utf-8")
    runner = PublishLaunchRunner()

    rescue_main(project, runner, git=PublishGit(runner))

    assert runner.matching(is_publish_script) == []
    assert all(GITHUB_TOKEN not in call.forwarded for call in runner.calls)
    assert result_json(project)["publish"] == {"requested": False}


def test_publish_branch_without_a_plan_launches_nothing_and_is_not_requested(tmp_path, project):
    runner = PublishLaunchRunner()
    launch_main(tmp_path, project, runner)
    record = launch.RunRecord(None, project, run_folder(project), RUN_ID, "humo-directo", BRANCH, {})

    publication = launch.publish_branch(record, launch.MODE_PULL_REQUEST, {}, lambda root, args: "")

    assert publication == launch.Publication()
    assert runner.matching(is_publish_script) == []


# ---------------------------------------------------------------- defaults, limits and notice (characterization)


def test_a_publication_that_was_not_requested_has_every_field_empty():
    publication = launch.Publication()

    assert publication.requested is False
    assert publication.mode == launch.MODE_NONE
    assert publication.pushed is False
    assert publication.pr_url is None
    assert publication.problems == ()
    assert publication.failed is False


def test_a_requested_publication_without_a_mode_to_run_is_not_a_failure_and_serializes_its_fields():
    publication = launch.Publication(requested=True)

    assert publication.failed is False
    assert publication.payload() == {
        "requested": True, "mode": launch.MODE_NONE, "pushed": False, "pr_url": None, "problems": [],
    }


def test_the_output_of_exactly_the_size_limit_is_read_and_one_more_character_is_not(tmp_path, project):
    base = json.dumps({"pushed": True, "pr_url": PR_URL, "problems": []})
    exact = base + " " * (launch.PUBLISH_OUTPUT_LIMIT - len(base))
    assert len(exact) == launch.PUBLISH_OUTPUT_LIMIT

    accepted = publish_main(tmp_path, project, PublishLaunchRunner(publish_stdout=exact))

    assert accepted == 0


def test_the_output_one_character_over_the_size_limit_is_unreadable(tmp_path, project):
    base = json.dumps({"pushed": True, "pr_url": PR_URL, "problems": []})
    over = base + " " * (launch.PUBLISH_OUTPUT_LIMIT + 1 - len(base))

    code = publish_main(tmp_path, project, PublishLaunchRunner(publish_stdout=over))

    assert code == 4
    assert result_json(project)["publish"]["problems"] == [launch.PUBLISH_UNREADABLE_MESSAGE.format(code=0)]


@pytest.mark.parametrize("failure", ["interrupt", "timeout", "crash"])
def test_a_publication_that_did_not_run_to_the_end_says_nothing_was_pushed(tmp_path, project, failure):
    if failure == "interrupt":
        runner = PublishLaunchRunner(interrupt_when=is_publish_script)
    elif failure == "timeout":
        runner = PublishLaunchRunner(raise_when=lambda args, stdin: is_publish_script(args))
    else:
        runner = PublishLaunchRunner(crash_when=is_publish_script)

    publish_main(tmp_path, project, runner)

    publication = result_json(project)["publish"]
    assert publication["pushed"] is False and publication["pr_url"] is None and publication["requested"] is True
    assert publication["mode"] == launch.MODE_PULL_REQUEST


def test_the_request_goes_to_publish_py_without_escaping_non_ascii_text(tmp_path, project):
    data = {**factory_experiments.DIRECT_REQUEST, "title": "Agregar el ñandú"}
    runner = PublishLaunchRunner()
    with_origin(project)

    launch_main(tmp_path, project, runner, data=data, git=PublishGit(runner), extra=["--publish"])

    stdin = runner.matching(is_publish_script)[0].stdin
    assert "Agregar el ñandú" in stdin and "\\u00f1" not in stdin


def test_the_notice_of_a_run_that_is_not_published_says_so_without_a_push_hint(tmp_path, project, capsys):
    runner = PublishLaunchRunner(run_code=3)

    publish_main(tmp_path, project, runner)

    output = capsys.readouterr().out
    assert launch.PUBLISHED_LINE.format(answer=launch.ANSWER_NO) in output
    assert launch.NOT_PUBLISHED_LINE in output
    assert launch.PUSH_HINT_LINE.format(branch=BRANCH) not in output


def test_the_notice_of_a_pushed_branch_without_pull_request_does_not_ask_for_a_manual_push(tmp_path, project, capsys):
    runner = PublishLaunchRunner(
        publish_stdout=json.dumps({"pushed": True, "pr_url": None, "problems": ["gh falló"]}), publish_code=1
    )

    publish_main(tmp_path, project, runner)

    output = capsys.readouterr().out
    assert launch.PUBLISHED_LINE.format(answer=launch.ANSWER_YES) in output
    assert launch.NOT_PUBLISHED_LINE not in output
    assert launch.PUSH_HINT_LINE.format(branch=BRANCH) not in output
    assert "error: gh falló" in output


# ---------------------------------------------------------------- the GitHub token alias


def test_check_publish_with_only_the_github_alias_exits_0_and_never_prints_its_value(tmp_path, project, capsys):
    runner = PublishLaunchRunner()

    code = publish_main(tmp_path, project, runner, environ=github_alias_environ(), extra=["--check"])

    captured = capsys.readouterr()
    assert code == 0
    assert GITHUB_ALIAS_VALUE not in captured.out + captured.err
    assert runner.calls == []


def test_check_publish_without_any_github_token_exits_two_naming_both_and_never_touches_docker(
    tmp_path, project, capsys
):
    runner = PublishLaunchRunner()
    environ = {key: value for key, value in ENVIRON.items() if key != GITHUB_TOKEN}

    code = publish_main(tmp_path, project, runner, environ=environ, extra=["--check"])

    err = capsys.readouterr().err
    assert code == 2
    assert launch.missing_token_message(GITHUB_TOKEN) in err
    assert experiments.GITHUB_TOKEN_ALIAS_NAME in err
    assert runner.calls == []


def test_a_publication_with_only_the_github_alias_forwards_gh_token_by_name_and_never_the_alias(
    tmp_path, project, capsys
):
    runner = PublishLaunchRunner()

    code = publish_main(tmp_path, project, runner, environ=github_alias_environ())

    publication = runner.matching(is_publish_script)[0]
    assert code == 0
    assert publication.forwarded == [GITHUB_TOKEN]
    assert publication.env[GITHUB_TOKEN] == GITHUB_ALIAS_VALUE
    for call in runner.calls:
        joined = " ".join(call.args)
        assert GITHUB_ALIAS_VALUE not in joined
        assert experiments.GITHUB_TOKEN_ALIAS_NAME not in joined
        assert experiments.GITHUB_TOKEN_ALIAS_NAME not in call.env
        if call is not publication:
            assert GITHUB_TOKEN not in call.env and GITHUB_TOKEN not in call.forwarded
    captured = capsys.readouterr()
    stored = (run_folder(project) / "resultado.json").read_text(encoding="utf-8")
    for text in (stored, captured.out, captured.err):
        assert GITHUB_ALIAS_VALUE not in text


def test_with_gh_token_and_its_alias_the_publication_uses_the_standard_value(tmp_path, project):
    runner = PublishLaunchRunner()

    publish_main(tmp_path, project, runner, environ=github_alias_environ(standard=GITHUB_VALUE))

    publication = runner.matching(is_publish_script)[0]
    assert publication.env[GITHUB_TOKEN] == GITHUB_VALUE
    assert all(experiments.GITHUB_TOKEN_ALIAS_NAME not in call.env for call in runner.calls)


def test_without_publish_the_missing_github_token_is_not_mentioned(tmp_path, project, capsys):
    runner = PublishLaunchRunner()
    environ = {key: value for key, value in ENVIRON.items() if key != GITHUB_TOKEN}

    code = launch_main(tmp_path, project, runner, environ=environ)

    assert code == 0
    assert experiments.GITHUB_TOKEN_ALIAS_NAME not in capsys.readouterr().err


def is_run_end(args):
    return is_exec(args) and "run-end" in args


def test_with_publish_the_run_end_carries_the_pull_request_url_before_the_rescue(tmp_path, project):
    runner = PublishLaunchRunner()

    code = publish_main(tmp_path, project, runner)

    end = runner.matching(is_run_end)[0]
    assert code == 0
    assert f"--pr-url={PR_URL}" in end.args
    assert runner.find(is_publish_script) < runner.find(is_run_end) < runner.find(is_backup)
