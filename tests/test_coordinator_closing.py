"""Unit tests for ``coordinator/closing.py``: what is published and how (no ``gh``, ``claude`` or network)."""

import dataclasses
import datetime
import json
from pathlib import Path

import pytest

import board
import closing
import gates
import git_client
import pricing
import process_runner
import request
import review_support
import spending
import summary
import versioning

ROOT = Path(__file__).resolve().parent.parent
REQUEST_FIXTURE = ROOT / "tests" / "fixtures" / "request_valid.json"
HOSTILE_FIXTURE = ROOT / "tests" / "fixtures" / "closing" / "hostile_texts.json"
REPO = "/repo"
BASE_SHA = "a" * 40
HEAD_SHA = "b" * 40
OTHER_SHA = "c" * 40
DIGEST = "digest"
BASE_BRANCH = "main"
SECRET = "ghp_" + "a" * 36
PR_URL = "https://github.com/owner/repo/pull/12"
BODY = "# resumen\n\n- Resultado: aceptada\n"
FORBIDDEN_TOKENS = ("merge", "--force", "--auto", "--admin", "--mirror", "--all", "--tags", "--delete", "-f", "-d")
ENV_FILE = "." + "env"


def make_request(**overrides):
    data = json.loads(REQUEST_FIXTURE.read_text(encoding="utf-8"))
    data.update(overrides)
    return request.parse_request(data)


def snapshot(head=HEAD_SHA, branch="feature/campo-telefono", digest=DIGEST):
    return git_client.RepoSnapshot(head=head, branch=branch, refs={}, config_digest=digest)


def make_git(**snapshot_overrides):
    return review_support.FakeGit(snapshot(**snapshot_overrides))


def checks(git, req=None, digest=DIGEST, expected=HEAD_SHA):
    return closing.publish_checks(req or make_request(), BASE_SHA, digest, REPO, expected, git=git)


def outcome(stdout="", returncode=0, stderr="", timed_out=False):
    return process_runner.ProcessOutcome(returncode=returncode, stdout=stdout, stderr=stderr, pid=1, timed_out=timed_out)


def hostile_titles():
    return json.loads(HOSTILE_FIXTURE.read_text(encoding="utf-8"))["titles"]


def change(path, mode="100644", deleted=False):
    return git_client.ChangedPath(path=path, mode=mode, deleted=deleted)


# ---------------------------------------------------------------- publish_checks


def test_publish_checks_passes_when_everything_is_in_order():
    git = make_git()
    git.changes = [change("src/a.py"), change("docs/tareas/campo-telefono.md")]

    result = checks(git)

    assert result.name == "publish_checks"
    assert result.outcome == gates.OUTCOME_PASS
    assert result.reasons == ()
    assert result.checked == closing.PUBLISH_CHECKED
    assert ("changed_paths", (REPO, BASE_SHA)) in git.calls
    assert ("merges", (REPO, BASE_SHA, HEAD_SHA)) in git.calls


def test_publish_checks_fails_when_the_current_branch_is_not_the_requested_one():
    result = checks(make_git(branch="feature/otra"))

    assert result.outcome == gates.OUTCOME_FAIL
    assert len(result.reasons) == 1
    assert "feature/otra" in result.reasons[0]
    assert "feature/campo-telefono" in result.reasons[0]


def test_publish_checks_fails_on_a_detached_head():
    result = checks(make_git(branch=None))

    assert result.outcome == gates.OUTCOME_FAIL


@pytest.mark.parametrize("branch", list(board.PROTECTED_BRANCHES))
def test_publish_checks_fails_on_a_protected_branch(branch):
    result = checks(make_git(branch=branch))

    assert result.outcome == gates.OUTCOME_FAIL
    assert any("protegida" in reason for reason in result.reasons)


@pytest.mark.parametrize("start_digest", ["otra", None])
def test_publish_checks_fails_when_the_config_changed_or_there_is_no_first_photo(start_digest):
    result = checks(make_git(), digest=start_digest)

    assert result.outcome == gates.OUTCOME_FAIL
    assert len(result.reasons) == 1


def test_publish_checks_tells_a_missing_first_photo_from_a_changed_config():
    missing = checks(make_git(), digest=None).reasons[0]
    changed = checks(make_git(), digest="otra").reasons[0]

    assert missing == closing.NO_START_DIGEST_MESSAGE
    assert changed == closing.CONFIG_CHANGED_MESSAGE
    assert missing != changed


@pytest.mark.parametrize(
    "path", [ENV_FILE, "config/" + ENV_FILE + ".local", ".harness/board.json", ".git/hooks/pre-push", "keys/id_rsa"]
)
def test_publish_checks_fails_on_a_forbidden_path_in_the_range(path):
    git = make_git()
    git.changes = [change("src/a.py"), change(path)]

    result = checks(git)

    assert result.outcome == gates.OUTCOME_FAIL
    assert any(path in reason for reason in result.reasons)


def test_publish_checks_fails_on_a_symbolic_link():
    git = make_git()
    git.changes = [change("link", mode="120000")]

    assert checks(git).outcome == gates.OUTCOME_FAIL


def test_publish_checks_does_not_complain_about_files_outside_a_plan():
    git = make_git()
    git.changes = [change("anything/else.py")]

    assert checks(git).outcome == gates.OUTCOME_PASS


def test_publish_checks_fails_on_a_merge_commit():
    git = make_git()
    git.ancestry_result = git_client.Ancestry(rewritten=(), merges=(OTHER_SHA,))

    result = checks(git)

    assert result.outcome == gates.OUTCOME_FAIL
    assert OTHER_SHA[:gates.SHORT_SHA_LENGTH] in result.reasons[0]
    assert "merge" in result.reasons[0]


def test_publish_checks_fails_when_head_is_not_the_expected_commit():
    result = checks(make_git(head=OTHER_SHA))

    assert result.outcome == gates.OUTCOME_FAIL
    assert len(result.reasons) == 1
    assert OTHER_SHA[:gates.SHORT_SHA_LENGTH] in result.reasons[0]
    assert HEAD_SHA[:gates.SHORT_SHA_LENGTH] in result.reasons[0]


@pytest.mark.parametrize("method", ["changed_paths", "merges"])
def test_publish_checks_fails_on_a_git_error_in_a_read(method):
    git = make_git()
    git.errors[method] = git_client.GitError("git roto")

    result = checks(git)

    assert result.outcome == gates.OUTCOME_FAIL
    assert any("git roto" in reason for reason in result.reasons)


def test_publish_checks_fails_on_a_git_error_in_the_photo_and_still_reads_the_rest():
    git = make_git()
    git.fail_snapshot_at = 0
    git.ancestry_result = git_client.Ancestry(rewritten=(), merges=(OTHER_SHA,))

    result = checks(git)

    assert result.outcome == gates.OUTCOME_FAIL
    assert any("fake git failure" in reason for reason in result.reasons)
    assert any("merge" in reason for reason in result.reasons)


def test_publish_checks_gives_every_reason_at_once():
    git = make_git(head=OTHER_SHA, branch="main", digest="otra")
    git.changes = [change(ENV_FILE)]
    git.ancestry_result = git_client.Ancestry(rewritten=(), merges=(OTHER_SHA,))

    result = checks(git, digest=DIGEST)

    assert result.outcome == gates.OUTCOME_FAIL
    assert len(result.reasons) == 6


def test_publish_checks_masks_a_secret_inside_a_git_error():
    git = make_git()
    git.errors["merges"] = git_client.GitError(f"fallo {SECRET}")

    result = checks(git)

    assert SECRET not in " ".join(result.reasons)


# ---------------------------------------------------------------- check_arguments


def test_closing_check_arguments_is_the_one_of_command_guard():
    import command_guard

    assert closing.check_arguments is command_guard.check_arguments


# ---------------------------------------------------------------- pull_request_args


def test_pull_request_args_builds_the_exact_command():
    req = make_request()

    args = closing.pull_request_args(req, BASE_BRANCH)

    assert args == [
        "gh", "pr", "create", "--base=main", "--head=feature/campo-telefono",
        "--title=campo-telefono: Agregar el campo teléfono", "--body-file", "-",
    ]


@pytest.mark.parametrize("title", ["uno\n--body x", "uno\r\n## dos", "`código`", "con ghp_" + "a" * 36, "uno dos"])
def test_pull_request_args_keeps_a_hostile_title_as_one_masked_line(title):
    args = closing.pull_request_args(make_request(title=title), BASE_BRANCH)

    titles = [token for token in args if token.startswith("--title=")]
    assert len(titles) == 1
    assert len(args) == 8
    assert "\n" not in titles[0] and "\r" not in titles[0] and " " not in titles[0]
    assert SECRET not in titles[0]
    assert args[-2:] == ["--body-file", "-"]
    closing.check_arguments(args)


def test_pull_request_args_masks_the_secret_and_flattens_each_hostile_fixture_title():
    for title in hostile_titles():
        args = closing.pull_request_args(make_request(title=title[:200]), BASE_BRANCH)

        closing.check_arguments(args)
        assert SECRET not in "".join(args)
        assert not any("\n" in token for token in args)


def test_pull_request_args_trims_a_long_title():
    args = closing.pull_request_args(make_request(title="x" * 190 + " " + "y" * 300), BASE_BRANCH)

    title = args[5]
    assert title.startswith("--title=campo-telefono: ")
    assert len(title) < len("--title=") + closing.PR_TITLE_LIMIT + 40
    assert "[recortado" in title
    assert closing.PR_TITLE_LIMIT == 200


@pytest.mark.parametrize("base", ["", "-x", "--force", "a..b", "a b", "a:b", "a\nb"])
def test_pull_request_args_rejects_a_malformed_base(base):
    with pytest.raises(ValueError):
        closing.pull_request_args(make_request(), base)


def test_pull_request_args_accepts_a_protected_base_because_it_is_not_a_push_target():
    args = closing.pull_request_args(make_request(), "develop")

    assert "--base=develop" in args


# ---------------------------------------------------------------- open_pull_request


def run_pr(runner, body=BODY, base=BASE_BRANCH, timeout=45):
    return closing.open_pull_request(make_request(), base, body, REPO, timeout, runner=runner)


def test_open_pull_request_sends_the_summary_and_the_footer_by_stdin():
    runner = review_support.FakeRunner(outcome(stdout=PR_URL + "\n"))

    url, problems = run_pr(runner)

    assert (url, problems) == (PR_URL, ())
    assert len(runner.calls) == 1
    call = runner.calls[0]
    assert call["args"] == closing.pull_request_args(make_request(), BASE_BRANCH)
    assert call["stdin"] == BODY + closing.PR_FOOTER
    assert call["cwd"] == REPO
    assert call["timeout_s"] == 45
    assert call["env"] is None
    assert "Abierto por la fábrica" in closing.PR_FOOTER
    assert "únalo a mano" in closing.PR_FOOTER


def test_open_pull_request_does_not_pass_the_body_as_an_argument():
    runner = review_support.FakeRunner(outcome(stdout=PR_URL))

    run_pr(runner, body="--admin --auto merge\n## falso")

    assert all(isinstance(token, str) for token in runner.calls[0]["args"])
    assert not any("--admin" in token for token in runner.calls[0]["args"])
    assert runner.calls[0]["stdin"].startswith("--admin --auto merge")


def test_open_pull_request_reads_the_url_from_the_last_line():
    runner = review_support.FakeRunner(outcome(stdout=f"Creating pull request...\n\n{PR_URL}\n\n"))

    assert run_pr(runner) == (PR_URL, ())


@pytest.mark.parametrize(
    "stdout",
    [
        "", "creado", "https://evil/x", "javascript:alert(1)", "http://github.com/o/r/pull/1",
        PR_URL + " y más", PR_URL + "\nluego otra cosa", "https://github.com/o/r/pull/abc",
        "https://github.com/o/pull/1", "https://github.com/o/r/pull/1/files",
    ],
)
def test_open_pull_request_rejects_an_output_without_a_valid_url(stdout):
    url, problems = run_pr(review_support.FakeRunner(outcome(stdout=stdout)))

    assert url is None
    assert problems == (closing.NO_URL_MESSAGE,)


def test_open_pull_request_reports_a_failed_gh_with_a_masked_one_line_reason():
    stderr = f"error\n{SECRET}\n" + "x" * 1000
    url, problems = run_pr(review_support.FakeRunner(outcome(returncode=1, stderr=stderr)))

    assert url is None
    assert len(problems) == 1
    assert problems[0].startswith("gh pr create falló (código 1): error")
    assert "\n" not in problems[0]
    assert SECRET not in problems[0]
    assert len(problems[0]) < 400


def test_open_pull_request_does_not_trust_a_url_when_the_code_is_not_zero():
    url, problems = run_pr(review_support.FakeRunner(outcome(returncode=1, stdout=PR_URL, stderr="mal")))

    assert url is None
    assert problems == ("gh pr create falló (código 1): mal",)


def test_open_pull_request_reports_a_missing_gh():
    assert run_pr(review_support.FakeRunner(outcome(returncode=127))) == (None, ("gh no está disponible.",))


def test_open_pull_request_reports_a_timeout():
    runner = review_support.FakeRunner(outcome(stdout=PR_URL, timed_out=True))

    assert run_pr(runner) == (None, ("Se agotó el tiempo de gh pr create.",))


def test_open_pull_request_turns_a_runner_value_error_into_a_reason():
    runner = review_support.FakeRunner(outcome(), error=ValueError("cwd is not a directory: /repo"))

    url, problems = run_pr(runner)

    assert url is None
    assert problems == ("No se pudo abrir el PR: cwd is not a directory: /repo",)


def test_open_pull_request_does_not_launch_anything_for_a_malformed_base():
    runner = review_support.FakeRunner(outcome(stdout=PR_URL))

    url, problems = run_pr(runner, base="-x")

    assert url is None
    assert len(problems) == 1
    assert problems[0].startswith("No se pudo abrir el PR: ")
    assert runner.calls == []


def test_open_pull_request_runs_check_arguments_before_launching(monkeypatch):
    runner = review_support.FakeRunner(outcome(stdout=PR_URL))

    def refuse(args):
        raise ValueError("refused")

    monkeypatch.setattr(closing, "check_arguments", refuse)

    url, problems = run_pr(runner)

    assert url is None
    assert problems == ("No se pudo abrir el PR: refused",)
    assert runner.calls == []


def test_open_pull_request_never_launches_a_forbidden_token_whatever_the_text():
    for title in hostile_titles():
        runner = review_support.FakeRunner(outcome(stdout=PR_URL))

        closing.open_pull_request(make_request(title=title[:200]), BASE_BRANCH, title, REPO, 30, runner=runner)

        assert len(runner.calls) == 1
        for call in runner.calls:
            assert isinstance(call["args"], list)
            assert not set(call["args"]) & set(FORBIDDEN_TOKENS)
            assert call["env"] is None


def test_publish_timeout_is_two_minutes():
    assert closing.PUBLISH_TIMEOUT_S == 120


# ---------------------------------------------------------------- the texts a person reads stay fixed


def test_publish_checks_reasons_are_the_expected_texts():
    git = make_git(head=OTHER_SHA, branch="main")
    git.ancestry_result = git_client.Ancestry(rewritten=(), merges=(OTHER_SHA, "d" * 40))
    git.errors["changed_paths"] = git_client.GitError("git roto")

    result = checks(git, digest=None)

    assert result.reasons == (
        "La rama actual es 'main' y la del pedido es 'feature/campo-telefono'.",
        "La rama actual 'main' es protegida.",
        "No hay foto inicial de la configuración de git.",
        "HEAD es ccccccc y se esperaba bbbbbbb.",
        "No se pudo leer git: git roto",
        "La rama tiene commits de merge: ccccccc, ddddddd.",
    )
    assert result.checked == "rama de trabajo, configuración de git, rutas prohibidas, merges y HEAD esperado"


def test_publish_checks_says_when_the_configuration_changed():
    result = checks(make_git(), digest="otra")

    assert result.reasons == ("La configuración de git cambió desde el inicio de la corrida.",)


def test_pull_request_args_message_for_a_bad_base_is_the_expected_text():
    with pytest.raises(ValueError) as error:
        closing.pull_request_args(make_request(), "-x")

    assert str(error.value) == "invalid base branch: La rama '-x' no es un nombre válido para publicar."


def test_pull_request_footer_and_missing_url_texts_are_fixed():
    assert closing.PR_FOOTER == "\n\nAbierto por la fábrica: revíselo y únalo a mano.\n"
    assert closing.NO_URL_MESSAGE == "gh pr create no devolvió la URL del PR."


def test_open_pull_request_cuts_the_stderr_at_exactly_three_hundred_characters():
    runner = review_support.FakeRunner(outcome(returncode=1, stderr="x" * 1000))

    _, problems = run_pr(runner)

    assert problems == ("gh pr create falló (código 1): " + "x" * 300 + "…[recortado 700]",)


def test_publish_checks_cuts_a_git_error_at_exactly_three_hundred_characters():
    git = make_git()
    git.errors["merges"] = git_client.GitError("y" * 1000)

    result = checks(git)

    assert result.reasons == ("No se pudo leer git: " + "y" * 300 + "…[recortado 700]",)


# ---------------------------------------------------------------- close_run

PRICES = ROOT / "tests" / "fixtures" / "prices_valid.json"
NOT_ACCEPTED = summary.RESULT_NOT_ACCEPTED
TRACKED = "docs/tareas/campo-telefono.md"
LOCAL = ".harness/trabajos/campo-telefono/resumen.md"
COMMIT_MESSAGE = "docs(campo-telefono-E1): resumen de la tarea"
COMMIT_SHA = "d" * 40
VERSION_SHA = "e" * 40
PLUGIN_PATH = ".claude-plugin/plugin.json"
CHANGELOG_PATH = "CHANGELOG.md"
PLUGIN_TEXT = '{\n  "name": "fabrica",\n  "version": "0.16.0"\n}\n'
CHANGELOG_TEXT = "# Changelog\n\n## [Sin publicar]\n\n### Agregado\n- Algo.\n\n## [0.16.0] - 2026-12-11\n"
TODAY = "2026-12-12"
NOT_BUMPED = "No se subió la versión: " + versioning.NO_VERSION_MESSAGE
VERSION_MESSAGE = "chore(campo-telefono-E1): versión 0.17.0"
FULL_JOURNAL = [
    "phase", "commit_files", "commits", "changed_paths", "commit_file", "snapshot", "changed_paths", "merges", "push", "gh",
    "close", "totals",
]


def watch(journal, target, *names):
    """Make each named method of ``target`` write its name in ``journal`` before it runs."""
    for name in names:
        original = getattr(target, name)

        def wrapper(*args, _original=original, _name=name, **kwargs):
            journal.append(_name)
            return _original(*args, **kwargs)

        setattr(target, name, wrapper)


def make_ending(result=board.RESULT_APPROVED, reason=None, detail=(), head=HEAD_SHA):
    return summary.RunEnding(result, reason, tuple(detail), 1, 0, head, ())


class Scene:
    """A closing with its doubles: git, board, trace, runner and a real ``RunMeter``, all in one journal."""

    def __init__(
        self, tmp_path, req=None, ending=None, publish=True, base_branch=BASE_BRANCH, digest=DIGEST,
        plugin_text=PLUGIN_TEXT, changelog_text=CHANGELOG_TEXT, **runner,
    ):
        self.root = str(tmp_path)
        if plugin_text is not None:
            (tmp_path / PLUGIN_PATH).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / PLUGIN_PATH).write_text(plugin_text, encoding="utf-8")
        if changelog_text is not None:
            (tmp_path / CHANGELOG_PATH).write_text(changelog_text, encoding="utf-8")
        self.request = req or make_request()
        self.ending = ending or make_ending()
        self.journal = []
        self.git = make_git()
        self.board = review_support.FakeBoard(self.root)
        self.trace = review_support.FakeTrace()
        self.runner = review_support.PublishRunner(journal=self.journal, **runner)
        self.meter = spending.RunMeter(self.request.limits, pricing.load_price_table(str(PRICES)))
        watch(self.journal, self.git, "commits", "changed_paths", "commit_file", "commit_files", "snapshot", "merges")
        watch(self.journal, self.board, "close")
        watch(self.journal, self.trace, "phase", "totals")
        self.setup = closing.CloseSetup(
            request=self.request, base_sha=BASE_SHA, base_branch=base_branch, start_config_digest=digest,
            verification=("pytest",), publish=publish,
        )
        self.tools = closing.CloseTools(
            board=self.board, trace=self.trace, meter=self.meter, root=self.root, runner=self.runner, git=self.git,
            today=lambda: TODAY,
        )

    def close(self):
        return closing.close_run(self.setup, self.ending, self.tools)

    def gate_results(self):
        return [(item["name"], item["passed"]) for item in self.trace.gates]


@pytest.fixture
def scene(tmp_path):
    return lambda **options: Scene(tmp_path, **options)


def test_close_run_of_an_accepted_run_publishes_and_opens_the_pull_request(scene):
    run = scene()

    result = run.close()

    assert run.journal == FULL_JOURNAL
    assert ("commits", (run.root, BASE_SHA)) in run.git.calls
    assert ("commit_file", (run.root, TRACKED, COMMIT_MESSAGE)) in run.git.calls
    assert result.ending is run.ending
    assert result.branch == "feature/campo-telefono"
    assert result.summary_tracked == TRACKED
    assert result.summary_local == LOCAL
    assert result.summary_commit == COMMIT_SHA
    assert result.pushed is True
    assert result.pr_url == PR_URL
    assert result.board_closed is True
    assert result.problems == ()
    assert result.spent_usd == run.meter.spent_usd
    assert result.budget_usd == run.request.limits.budget_usd
    assert run.board.named("close") == [{"job_id": "campo-telefono", "result": board.RESULT_APPROVED}]
    assert run.trace.phases == [("closing", None, None)]
    assert run.trace.totals_calls == [run.meter]


def test_close_run_gives_gh_the_summary_that_was_committed(scene):
    run = scene()

    run.close()

    text = (Path(run.root) / TRACKED).read_text(encoding="utf-8")
    assert text.startswith("# campo-telefono")
    assert (Path(run.root) / LOCAL).read_text(encoding="utf-8") == text
    assert run.runner.named("gh")[0]["stdin"] == text + closing.PR_FOOTER


def test_close_run_traces_each_step_as_a_passed_gate(scene):
    run = scene()

    run.close()

    assert run.gate_results() == [
        ("version_bump", True), ("summary_commit", True), ("publish_checks", True), ("push", True),
        ("pull_request", True),
    ]
    assert all(item["checked"] for item in run.trace.gates)


def test_close_run_publishes_the_commit_of_the_summary_and_not_the_last_reviewed_head(scene):
    run = scene()
    run.git.commit_sha = OTHER_SHA

    result = run.close()

    assert result.summary_commit == OTHER_SHA
    assert result.pushed is True
    assert result.problems == ()


def test_close_run_of_a_direct_request_uses_the_direct_scope(scene):
    run = scene(req=make_request(path="directo"))

    run.close()

    assert ("commit_file", (run.root, TRACKED, "docs(campo-telefono): resumen de la tarea")) in run.git.calls


@pytest.mark.parametrize("reason", [board.REASON_THREE_REJECTIONS, "tope de gasto"])
def test_close_run_of_a_not_accepted_run_publishes_the_branch_without_a_pull_request(scene, reason):
    run = scene(ending=make_ending(NOT_ACCEPTED, reason))

    result = run.close()

    assert run.journal == [name for name in FULL_JOURNAL if name not in ("gh", "commit_files")]
    assert result.pushed is True
    assert result.pr_url is None
    assert result.problems == ()
    assert run.board.named("close") == [{"job_id": "campo-telefono", "result": board.RESULT_ESCALATED}]
    assert run.gate_results() == [("summary_commit", True), ("publish_checks", True), ("push", True)]


def test_close_run_of_a_stopped_run_only_commits_the_summary(scene):
    run = scene(ending=make_ending(board.RESULT_STOPPED, "cortada desde fuera"))

    result = run.close()

    assert run.journal == ["phase", "commits", "changed_paths", "commit_file", "close", "totals"]
    assert result.summary_commit == COMMIT_SHA
    assert result.pushed is False
    assert result.pr_url is None
    assert result.problems == ()
    assert run.runner.calls == []
    assert run.board.named("close") == [{"job_id": "campo-telefono", "result": board.RESULT_STOPPED}]
    assert run.gate_results() == [("summary_commit", True)]


@pytest.mark.parametrize("result", [board.RESULT_APPROVED, NOT_ACCEPTED])
def test_close_run_without_publication_only_commits_and_it_is_not_a_problem(scene, result):
    run = scene(ending=make_ending(result), publish=False)

    closed = run.close()

    expected = ["phase", "commits", "changed_paths", "commit_file", "close", "totals"]
    if result == board.RESULT_APPROVED:
        expected.insert(1, "commit_files")
    assert run.journal == expected
    assert closed.pushed is False
    assert closed.pr_url is None
    assert closed.problems == ()
    assert run.runner.calls == []


@pytest.mark.parametrize("digest", [None, "otra"])
def test_close_run_does_not_push_when_the_checks_fail_and_keeps_the_result(scene, digest):
    run = scene(digest=digest)

    result = run.close()

    assert run.runner.calls == []
    assert result.pushed is False
    assert result.pr_url is None
    assert result.ending is run.ending
    assert len(result.problems) == 1
    assert result.problems[0].startswith("No se publicó la rama: ")
    assert ("publish_checks", False) in run.gate_results()
    assert run.board.named("close")[0]["result"] == board.RESULT_APPROVED
    assert run.trace.totals_calls == [run.meter]


def test_close_run_does_not_push_a_forbidden_path_of_the_range(scene):
    run = scene()
    run.git.changes = [change(ENV_FILE)]

    result = run.close()

    assert run.runner.calls == []
    assert any(ENV_FILE in problem for problem in result.problems)
    assert run.gate_results()[-1] == ("publish_checks", False)


def test_close_run_keeps_the_result_when_the_push_fails_and_masks_the_secret(scene):
    run = scene(push=outcome(returncode=1, stderr="fatal: " + SECRET + "\nrechazado"))

    result = run.close()

    assert run.runner.named("gh") == []
    assert result.pushed is False
    assert result.pr_url is None
    assert result.ending is run.ending
    assert len(result.problems) == 1
    assert result.problems[0].startswith("git push falló (código 1")
    assert SECRET not in result.problems[0]
    assert "\n" not in result.problems[0]
    assert run.gate_results()[-1] == ("push", False)
    assert run.board.named("close")[0]["result"] == board.RESULT_APPROVED


@pytest.mark.parametrize(
    "gh_outcome, message",
    [
        (outcome(returncode=1, stderr="boom"), closing.PR_FAILED_MESSAGE.format(code=1, detail="boom")),
        (outcome(returncode=127), closing.PR_UNAVAILABLE_MESSAGE),
        (outcome(timed_out=True, returncode=-9), closing.PR_TIMEOUT_MESSAGE),
    ],
)
def test_close_run_keeps_the_result_when_gh_fails(scene, gh_outcome, message):
    run = scene(gh=gh_outcome)

    result = run.close()

    assert result.pushed is True
    assert result.pr_url is None
    assert result.problems == (message,)
    assert run.gate_results()[-1] == ("pull_request", False)
    assert run.board.named("close")[0]["result"] == board.RESULT_APPROVED
    assert run.trace.totals_calls == [run.meter]


def test_close_run_pushes_but_opens_no_pull_request_without_a_base_branch(scene):
    run = scene(base_branch=None)

    result = run.close()

    assert result.pushed is True
    assert run.runner.named("gh") == []
    assert result.problems == (closing.NO_BASE_BRANCH_MESSAGE,)
    assert run.board.named("close")[0]["result"] == board.RESULT_APPROVED


def test_close_run_without_a_base_branch_is_fine_when_there_is_no_pull_request_to_open(scene):
    run = scene(base_branch=None, ending=make_ending(NOT_ACCEPTED, board.REASON_MANUAL_REVIEW))

    result = run.close()

    assert result.pushed is True
    assert result.problems == ()


def test_close_run_keeps_the_local_copy_and_the_last_head_when_the_commit_fails(scene):
    run = scene()
    run.git.errors["commit_file"] = git_client.GitError("sin identidad " + SECRET)

    result = run.close()

    assert result.summary_commit is None
    assert result.summary_tracked == TRACKED
    assert (Path(run.root) / LOCAL).is_file()
    assert result.pushed is True
    assert result.pr_url == PR_URL
    assert len(result.problems) == 1
    assert "sin identidad" in result.problems[0]
    assert SECRET not in result.problems[0]
    assert ("summary_commit", False) in run.gate_results()


def test_close_run_goes_on_when_a_link_stops_the_tracked_summary(scene, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (tmp_path / "docs").symlink_to(elsewhere)
    run = scene()

    result = run.close()

    assert result.summary_tracked is None
    assert result.summary_local == LOCAL
    assert (tmp_path / LOCAL).is_file()
    assert list(elsewhere.iterdir()) == []
    assert not [call for call in run.git.calls if call[0] == "commit_file"]
    assert result.summary_commit is None
    assert result.pushed is True
    assert len(result.problems) == 1
    assert "docs/tareas/campo-telefono.md" in result.problems[0]
    assert run.gate_results() == [
        ("version_bump", True), ("publish_checks", True), ("push", True), ("pull_request", True),
    ]


@pytest.mark.parametrize(
    "method, text",
    [("commits", summary.COMMITS_UNREADABLE_TEXT), ("changed_paths", summary.FILES_UNREADABLE_TEXT)],
)
def test_close_run_writes_the_summary_even_when_git_cannot_be_read(scene, method, text):
    run = scene()
    run.git.errors[method] = git_client.GitError("git roto " + SECRET)

    result = run.close()

    written = (Path(run.root) / TRACKED).read_text(encoding="utf-8")
    assert text in written
    assert any("git roto" in problem for problem in result.problems)
    assert SECRET not in "".join(result.problems)
    assert "close" in run.journal and "totals" in run.journal


def test_close_run_reports_a_failed_board_close_and_still_records_the_totals(scene):
    run = scene()
    error = review_support.board_error("close")
    run.board.errors["close"] = error

    result = run.close()

    assert run.trace.board_errors == [error]
    assert result.board_closed is False
    assert len(result.problems) == 1
    assert "fake failure" in result.problems[0]
    assert run.trace.totals_calls == [run.meter]
    assert result.pushed is True


def test_close_run_does_not_close_a_result_that_the_board_does_not_know(scene):
    run = scene(ending=make_ending("raro"))

    result = run.close()

    assert run.board.named("close") == []
    assert result.board_closed is False
    assert result.problems == (closing.UNKNOWN_RESULT_MESSAGE.format(result="raro"),)
    assert run.trace.totals_calls == [run.meter]
    assert result.ending is run.ending


def raiser(error):
    def fail(*args, **kwargs):
        raise error

    return fail


UNEXPECTED_FAILURES = {
    "push-os": lambda run, monkeypatch: run.runner.errors.update(push=OSError("disco " + SECRET)),
    "push-runtime": lambda run, monkeypatch: run.runner.errors.update(push=RuntimeError("roto")),
    "gh-runtime": lambda run, monkeypatch: run.runner.errors.update(gh=RuntimeError("roto")),
    "phase": lambda run, monkeypatch: setattr(run.trace, "phase", raiser(RuntimeError("fase"))),
    "gate": lambda run, monkeypatch: setattr(run.trace, "gate", raiser(RuntimeError("gate"))),
    "commits": lambda run, monkeypatch: setattr(run.git, "commits", raiser(RuntimeError("commits"))),
    "changed_paths": lambda run, monkeypatch: setattr(run.git, "changed_paths", raiser(RuntimeError("paths"))),
    "commit_file": lambda run, monkeypatch: setattr(run.git, "commit_file", raiser(ValueError("commit"))),
    "snapshot": lambda run, monkeypatch: setattr(run.git, "snapshot", raiser(RuntimeError("foto"))),
    "render": lambda run, monkeypatch: monkeypatch.setattr(summary, "render_summary", raiser(RuntimeError("render"))),
    "write": lambda run, monkeypatch: monkeypatch.setattr(summary, "write_summary", raiser(RuntimeError("write"))),
    "close": lambda run, monkeypatch: setattr(run.board, "close", raiser(RuntimeError("cerrar"))),
    "totals": lambda run, monkeypatch: setattr(run.trace, "totals", raiser(RuntimeError("totales"))),
}


@pytest.mark.parametrize("failure", sorted(UNEXPECTED_FAILURES))
def test_close_run_never_raises_on_an_unexpected_failure_and_tries_close_and_totals(scene, monkeypatch, failure):
    run = scene()
    calls = []
    UNEXPECTED_FAILURES[failure](run, monkeypatch)
    original_close = run.board.close
    original_totals = run.trace.totals
    run.board.close = lambda *a, **k: (calls.append("close"), original_close(*a, **k))[1]
    run.trace.totals = lambda meter: (calls.append("totals"), original_totals(meter))[1]

    result = run.close()

    assert isinstance(result, closing.CloseOutcome)
    assert result.ending is run.ending
    assert result.problems
    assert all("\n" not in problem and SECRET not in problem for problem in result.problems)
    assert "close" in calls and "totals" in calls


@pytest.mark.parametrize("target", ["push", "gh", "git"])
def test_close_run_lets_a_keyboard_interrupt_through(scene, target):
    run = scene()
    if target == "git":
        run.git.commits = raiser(KeyboardInterrupt())
    else:
        run.runner.errors[target] = KeyboardInterrupt()

    with pytest.raises(KeyboardInterrupt):
        run.close()


def test_close_run_lets_a_system_exit_through(scene):
    run = scene()
    run.git.commits = raiser(SystemExit(3))

    with pytest.raises(SystemExit):
        run.close()


def test_close_run_gives_the_push_and_gh_the_publish_timeout(scene):
    run = scene()
    run.setup = dataclasses.replace(run.setup, publish_timeout_s=77)

    run.close()

    assert [call["timeout_s"] for call in run.runner.calls] == [77, 77]


def test_close_run_uses_the_default_publish_timeout(scene):
    run = scene()

    run.close()

    assert [call["timeout_s"] for call in run.runner.calls] == [closing.PUBLISH_TIMEOUT_S] * 2


SAFE_SCENES = {
    "accepted": {},
    "not-accepted": {"ending": make_ending(NOT_ACCEPTED, board.REASON_THREE_REJECTIONS)},
    "stopped": {"ending": make_ending(board.RESULT_STOPPED, "cortada desde fuera")},
    "push-fails": {"push": outcome(returncode=1, stderr="x")},
    "gh-fails": {"gh": outcome(returncode=1, stderr="x")},
    "no-base": {"base_branch": None},
    "hostile-title": {"req": make_request(title="--force merge --admin --auto")},
}


@pytest.mark.parametrize("name", sorted(SAFE_SCENES))
def test_every_command_of_the_closing_is_a_safe_list_without_merge_or_force(scene, name):
    run = scene(**SAFE_SCENES[name])

    run.close()

    for call in run.runner.calls:
        args = call["args"]
        assert isinstance(args, list)
        assert call["env"] is None
        assert call["cwd"] == run.root
        assert all(isinstance(token, str) for token in args)
        for token in args:
            assert token != "merge"
            assert not token.startswith(("--force", "--auto", "--admin"))
    for call in run.runner.named("gh"):
        assert call["args"][:3] == ["gh", "pr", "create"]
    assert len(run.runner.named("gh")) <= 1


@pytest.mark.parametrize("module", ["closing.py", "git_client.py"])
def test_the_publishing_code_never_reads_the_token_or_the_environment(module):
    source = (ROOT / "coordinator" / module).read_text(encoding="utf-8")

    for forbidden in ("GH_TOKEN", "os.environ", "getenv", "shell=True"):
        assert forbidden not in source


# ---------------------------------------------------------------- the types of the closing


def make_setup(**overrides):
    values = dict(
        request=make_request(), base_sha=BASE_SHA, base_branch="main", start_config_digest=DIGEST, verification=(),
    )
    values.update(overrides)
    return closing.CloseSetup(**values)


def test_close_setup_publishes_by_default_with_the_publish_timeout():
    setup = make_setup()

    assert setup.publish is True
    assert setup.publish_timeout_s == closing.PUBLISH_TIMEOUT_S


def test_the_closing_types_are_frozen():
    setup = make_setup()

    with pytest.raises(dataclasses.FrozenInstanceError):
        setup.publish = False


def test_close_tools_default_to_the_real_runner_and_git():
    tools = closing.CloseTools(board=None, trace=None, meter=None, root=REPO)

    assert tools.runner is process_runner.run_process
    assert tools.git is git_client


def test_close_result_by_ending_uses_the_constants_of_the_board_and_the_summary():
    assert closing.CLOSE_RESULT_BY_ENDING == {
        board.RESULT_APPROVED: board.RESULT_APPROVED,
        summary.RESULT_NOT_ACCEPTED: board.RESULT_ESCALATED,
        board.RESULT_STOPPED: board.RESULT_STOPPED,
    }
    assert set(closing.CLOSE_RESULT_BY_ENDING.values()) <= set(board.CLOSE_RESULTS)


# ---------------------------------------------------------------- CloseOutcome.report


def make_outcome(**overrides):
    values = dict(
        ending=make_ending(), branch="feature/campo-telefono", summary_local=LOCAL, summary_tracked=TRACKED,
        summary_commit=COMMIT_SHA, pushed=True, pr_url=PR_URL, board_closed=True, spent_usd=1.5, budget_usd=5.0,
        problems=(),
    )
    values.update(overrides)
    return closing.CloseOutcome(**values)


def test_report_of_an_accepted_run_lists_the_facts_in_order():
    lines = make_outcome().report()

    assert lines == [
        "Resultado: aceptada",
        "Rama: feature/campo-telefono",
        "Publicada: sí",
        "PR: " + PR_URL,
        "Resumen: " + TRACKED,
        "Gasto: 1.50 USD de 5.00 USD",
    ]


def test_report_of_a_stopped_run_says_it_was_not_published_and_why():
    stopped = make_ending(board.RESULT_STOPPED, "cortada desde fuera")

    lines = make_outcome(ending=stopped, pushed=False, pr_url=None).report()

    assert lines[0] == "Resultado: cortada"
    assert lines[1] == "Motivo: " + summary.REASON_TEXTS["cortada desde fuera"]
    assert "Publicada: no" in lines
    assert "PR: sin PR" in lines


def test_report_names_the_local_copy_when_the_tracked_summary_was_not_written():
    lines = make_outcome(summary_tracked=None).report()

    assert "Resumen: " + LOCAL in lines


def test_report_says_when_no_summary_was_written():
    lines = make_outcome(summary_tracked=None, summary_local=None).report()

    assert "Resumen: no se escribió" in lines


def test_report_has_one_line_for_each_problem():
    lines = make_outcome(problems=("uno", "dos")).report()

    assert lines[-2:] == ["Problema: uno", "Problema: dos"]
    assert sum(line.startswith("Problema: ") for line in lines) == 2


def test_report_puts_an_unknown_reason_and_a_hostile_problem_on_one_masked_line():
    hostile = make_ending(NOT_ACCEPTED, "raro\n## falso " + SECRET)

    lines = make_outcome(ending=hostile, problems=("a\nb " + SECRET,)).report()

    assert all("\n" not in line and SECRET not in line for line in lines)
    assert lines[1].startswith("Motivo: raro ## falso ")
    assert lines[-1].startswith("Problema: a b ")


def test_report_puts_an_unknown_result_on_one_masked_line():
    lines = make_outcome(ending=make_ending("x\n" + SECRET)).report()

    assert lines[0].startswith("Resultado: x ")
    assert SECRET not in lines[0]
    assert "\n" not in lines[0]


def test_report_has_no_reason_line_without_a_reason():
    assert not [line for line in make_outcome().report() if line.startswith("Motivo")]


# ---------------------------------------------------------------- mutation: texts, limits and bordes

STEP_PROBLEMS = {
    "phase": ("el aviso de la fase de cierre", "fase"),
    "commits": ("la lectura de los commits", "commits"),
    "changed_paths": ("la lectura de los archivos cambiados", "paths"),
    "render": ("el armado del resumen", "render"),
    "write": ("la escritura del resumen", "write"),
    "commit_file": ("el commit del resumen", "commit"),
    "snapshot": ("la compuerta de publicación", "foto"),
    "gate": ("el registro de una compuerta", "gate"),
    "push-os": ("el push de la rama", "disco " + SECRET),
    "gh-runtime": ("la apertura del PR", "roto"),
    "close": ("el cierre del trabajo en board.json", "cerrar"),
    "totals": ("el registro de los totales", "totales"),
}


@pytest.mark.parametrize("failure", sorted(STEP_PROBLEMS))
def test_close_run_names_the_step_that_failed_in_the_problem(scene, monkeypatch, failure):
    run = scene()
    UNEXPECTED_FAILURES[failure](run, monkeypatch)
    step, error = STEP_PROBLEMS[failure]

    result = run.close()

    assert any(problem.startswith("Falló " + step + ": " + error.split(" ")[0]) for problem in result.problems)


def test_close_run_names_the_step_of_the_trace_of_a_board_error(scene):
    run = scene()
    run.board.errors["close"] = review_support.board_error("close")
    run.trace.board_error = raiser(RuntimeError("traza"))

    result = run.close()

    assert result.problems[0] == "Falló el registro del error de board.py: traza"
    assert result.problems[1].startswith("Falló el cierre del trabajo en board.json: ")


def test_close_run_cuts_a_problem_at_exactly_five_hundred_characters(scene):
    run = scene()
    run.runner.errors["push"] = OSError("x" * 600)

    result = run.close()

    cut = "x" * 500 + "…[recortado 100]"
    assert result.problems[0] == "Falló el push de la rama: " + cut


def test_close_run_gate_texts_say_what_each_gate_checked(scene):
    run = scene()

    run.close()

    checked = {item["name"]: item["checked"] for item in run.trace.gates}
    assert checked["summary_commit"] == "commit del resumen en la rama de trabajo"
    assert checked["push"] == "git push de la rama de trabajo a origin"
    assert checked["pull_request"] == "gh pr create con el resumen como cuerpo"
    assert checked["publish_checks"] == closing.PUBLISH_CHECKED


def test_close_run_texts_for_a_missing_base_and_an_unknown_result_are_fixed(scene):
    missing = scene(base_branch=None).close()
    unknown = scene(ending=make_ending("raro")).close()

    assert missing.problems == ("No se abrió el PR: no se conoce la rama base.",)
    assert unknown.problems == (
        "No se cerró el trabajo: el resultado 'raro' no tiene equivalente en el tablero.",
    )


def test_close_run_does_not_publish_when_the_checks_cannot_be_evaluated(scene):
    run = scene()
    run.git.snapshot = raiser(RuntimeError("foto"))

    result = run.close()

    assert result.pushed is False
    assert result.pr_url is None
    assert run.runner.calls == []


def test_close_run_traces_a_pull_request_that_raised_as_a_failed_gate(scene):
    run = scene()
    run.runner.errors["gh"] = RuntimeError("roto")

    result = run.close()

    assert result.pushed is True
    assert result.pr_url is None
    assert run.gate_results()[-1] == ("pull_request", False)


def test_close_run_gives_gh_an_empty_summary_when_the_summary_could_not_be_rendered(scene, monkeypatch):
    run = scene()
    monkeypatch.setattr(summary, "render_summary", raiser(RuntimeError("render")))

    result = run.close()

    assert result.pr_url == PR_URL
    assert run.runner.named("gh")[0]["stdin"] == closing.PR_FOOTER


@pytest.mark.parametrize("name", ["CloseTools", "CloseOutcome"])
def test_the_other_closing_types_are_frozen_too(name):
    tools = closing.CloseTools(board=None, trace=None, meter=None, root=REPO)
    outcome_ = make_outcome()
    target, attribute = {"CloseTools": (tools, "root"), "CloseOutcome": (outcome_, "pushed")}[name]

    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(target, attribute, None)


# ---------------------------------------------------------------- run_step (public, shared with publish.py)


def test_run_step_returns_the_result_of_the_call():
    problems = []

    result = closing.run_step(problems, "the step", lambda a, b: a + b, 1, 2)

    assert result == 3
    assert problems == []


def test_run_step_turns_an_exception_into_a_one_line_problem_and_returns_none():
    problems = []

    def boom():
        raise RuntimeError("line one\nline two")

    result = closing.run_step(problems, "the step", boom)

    assert result is None
    assert problems == [closing.STEP_FAILED_MESSAGE.format(step="the step", error="line one line two")]


@pytest.mark.parametrize("interruption", [KeyboardInterrupt, SystemExit])
def test_run_step_lets_an_interruption_go_through(interruption):
    def interrupt():
        raise interruption()

    with pytest.raises(interruption):
        closing.run_step([], "the step", interrupt)


# ---------------------------------------------------------------- close_run: version bump


def test_close_run_commits_the_bumped_version_and_the_changelog_of_a_feature(scene):
    run = scene()

    result = run.close()

    assert ("commit_files", (run.root, (PLUGIN_PATH, CHANGELOG_PATH), VERSION_MESSAGE)) in run.git.calls
    assert '"version": "0.17.0"' in (Path(run.root) / PLUGIN_PATH).read_text(encoding="utf-8")
    changelog = (Path(run.root) / CHANGELOG_PATH).read_text(encoding="utf-8")
    assert "## [Sin publicar]\n\n## [0.17.0] - 2026-12-12\n\n### Agregado\n- Algo." in changelog
    assert result.version_commit == VERSION_SHA
    assert result.version == "0.17.0"
    assert result.problems == ()


def test_close_run_bumps_the_patch_for_a_fix(scene):
    run = scene(req=make_request(kind="fix"))

    run.close()

    expected = (run.root, (PLUGIN_PATH, CHANGELOG_PATH), "chore(campo-telefono-E1): versión 0.16.1")
    assert ("commit_files", expected) in run.git.calls


def test_close_run_commits_the_version_before_reading_git_and_before_the_summary(scene):
    run = scene()

    run.close()

    names = [call[0] for call in run.git.calls]
    assert names.index("commit_files") < names.index("commits") < names.index("commit_file")


def test_close_run_publishes_the_version_commit_when_there_is_no_summary_commit(scene):
    run = scene()
    run.git.errors["commit_file"] = git_client.GitError("sin identidad")

    result = run.close()

    assert result.summary_commit is None
    assert result.version_commit == VERSION_SHA
    assert result.pushed is True
    assert len(result.problems) == 1


@pytest.mark.parametrize(
    "ending", [make_ending(NOT_ACCEPTED, board.REASON_THREE_REJECTIONS), make_ending(board.RESULT_STOPPED, "cortada desde fuera")],
)
def test_close_run_of_a_run_that_is_not_accepted_never_bumps_the_version(scene, ending):
    run = scene(ending=ending)

    result = run.close()

    assert not [call for call in run.git.calls if call[0] == "commit_files"]
    assert (Path(run.root) / PLUGIN_PATH).read_text(encoding="utf-8") == PLUGIN_TEXT
    assert (Path(run.root) / CHANGELOG_PATH).read_text(encoding="utf-8") == CHANGELOG_TEXT
    assert result.version_commit is None
    assert "version_bump" not in [name for name, _ in run.gate_results()]


def test_close_run_bumps_the_version_even_without_publication(scene):
    run = scene(publish=False)

    result = run.close()

    assert result.version_commit == VERSION_SHA
    assert result.pushed is False


def test_close_run_without_a_recognizable_version_goes_on_and_says_so_in_the_summary(scene):
    run = scene(plugin_text=None)

    result = run.close()

    assert not [call for call in run.git.calls if call[0] == "commit_files"]
    assert result.version_commit is None
    assert result.pr_url == PR_URL
    assert result.problems == (NOT_BUMPED,)
    assert ("version_bump", False) in run.gate_results()
    text = (Path(run.root) / TRACKED).read_text(encoding="utf-8")
    assert "## Problemas del cierre" in text
    assert NOT_BUMPED in text


def test_close_run_with_a_changelog_without_unreleased_does_not_touch_any_file(scene):
    run = scene(changelog_text="# Changelog\n")

    result = run.close()

    assert (Path(run.root) / PLUGIN_PATH).read_text(encoding="utf-8") == PLUGIN_TEXT
    assert result.version_commit is None
    assert len(result.problems) == 1
    assert versioning.CHANGELOG_PATH in result.problems[0]


def test_close_run_keeps_the_result_when_the_version_commit_fails(scene):
    run = scene()
    run.git.errors["commit_files"] = git_client.GitError("sin identidad " + SECRET)

    result = run.close()

    assert result.version_commit is None
    assert result.ending.result == board.RESULT_APPROVED
    assert result.summary_commit == COMMIT_SHA
    assert result.pr_url == PR_URL
    assert len(result.problems) == 1
    assert SECRET not in result.problems[0]
    assert ("version_bump", False) in run.gate_results()


PYPROJECT_PATH = "pyproject.toml"
UV_LOCK_PATH = "uv.lock"
PYPROJECT_TEXT = '[project]\nname = "demo"\nversion = "0.16.0"\n'
UV_LOCK_TEXT = '[[package]]\nname = "demo"\nversion = "{version}"\nsource = {{ editable = "." }}\n'


def python_scene(scene, tmp_path, lock_text):
    """A scene whose project is a ``pyproject.toml`` with the given ``uv.lock`` text (bytes allowed)."""
    run = scene(plugin_text=None)
    (tmp_path / PYPROJECT_PATH).write_text(PYPROJECT_TEXT, encoding="utf-8")
    if isinstance(lock_text, bytes):
        (tmp_path / UV_LOCK_PATH).write_bytes(lock_text)
    else:
        (tmp_path / UV_LOCK_PATH).write_text(lock_text, encoding="utf-8")
    return run


def test_close_run_commits_the_manifest_the_lockfile_and_the_changelog_together(scene, tmp_path):
    run = python_scene(scene, tmp_path, UV_LOCK_TEXT.format(version="0.16.0"))

    result = run.close()

    expected = (run.root, (PYPROJECT_PATH, UV_LOCK_PATH, CHANGELOG_PATH), VERSION_MESSAGE)
    assert [call for call in run.git.calls if call[0] == "commit_files"] == [("commit_files", expected)]
    assert (tmp_path / UV_LOCK_PATH).read_text(encoding="utf-8") == UV_LOCK_TEXT.format(version="0.17.0")
    assert result.version_commit == VERSION_SHA


def test_close_run_does_not_bump_when_the_lockfile_is_out_of_step(scene, tmp_path):
    run = python_scene(scene, tmp_path, UV_LOCK_TEXT.format(version="0.15.0"))

    result = run.close()

    assert not [call for call in run.git.calls if call[0] == "commit_files"]
    assert result.version_commit is None
    assert result.problems[0].startswith("No se subió la versión: uv.lock: ")
    assert (tmp_path / PYPROJECT_PATH).read_text(encoding="utf-8") == PYPROJECT_TEXT


@pytest.mark.parametrize("kind", ["too_big", "not_utf8", "link"])
def test_close_run_reports_a_lockfile_it_cannot_read_instead_of_skipping_it(scene, tmp_path, kind):
    run = python_scene(scene, tmp_path, b"")
    lock = tmp_path / UV_LOCK_PATH
    if kind == "too_big":
        lock.write_text("#" * (closing.MAX_VERSION_FILE_BYTES + 1), encoding="utf-8")
    elif kind == "not_utf8":
        lock.write_bytes(b"\xff\xfe")
    else:
        target = tmp_path.parent / (tmp_path.name + "-lock")
        target.write_text(UV_LOCK_TEXT.format(version="0.16.0"), encoding="utf-8")
        lock.unlink()
        lock.symlink_to(target)

    result = run.close()

    assert not [call for call in run.git.calls if call[0] == "commit_files"]
    assert result.version_commit is None
    assert result.problems[0].startswith("No se subió la versión: uv.lock: ")


def test_close_run_does_not_follow_a_link_in_place_of_a_manifest(scene, tmp_path):
    outside = tmp_path.parent / (tmp_path.name + "-outside.json")
    outside.write_text('{"version": "0.16.0"}', encoding="utf-8")
    run = scene(plugin_text=None)
    (tmp_path / PLUGIN_PATH).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / PLUGIN_PATH).symlink_to(outside)

    result = run.close()

    assert result.version_commit is None
    assert outside.read_text(encoding="utf-8") == '{"version": "0.16.0"}'
    assert result.problems[0] == NOT_BUMPED


def test_close_run_ignores_a_manifest_bigger_than_the_limit(scene):
    run = scene(plugin_text='{"version": "0.16.0", "x": "' + "a" * closing.MAX_VERSION_FILE_BYTES + '"}')

    result = run.close()

    assert result.version_commit is None
    assert result.problems[0] == NOT_BUMPED


def test_close_outcome_report_shows_the_version_when_it_was_bumped(scene):
    assert "Versión: 0.17.0" in scene().close().report()


def test_close_outcome_report_has_no_version_line_when_it_was_not_bumped(scene):
    report = scene(plugin_text=None).close().report()

    assert not [line for line in report if line.startswith("Versión")]


def test_close_tools_default_clock_gives_a_iso_date():
    tools = closing.CloseTools(board=None, trace=None, meter=None, root="/r")

    assert datetime.date.fromisoformat(tools.today()) == datetime.date.today()


def test_close_run_does_not_trust_a_manifest_inside_a_linked_folder(scene, tmp_path):
    outside = tmp_path.parent / (tmp_path.name + "-folder")
    outside.mkdir()
    (outside / "plugin.json").write_text('{"version": "0.16.0"}', encoding="utf-8")
    run = scene(plugin_text=None)
    (tmp_path / ".claude-plugin").symlink_to(outside)

    result = run.close()

    assert result.version_commit is None
    assert (outside / "plugin.json").read_text(encoding="utf-8") == '{"version": "0.16.0"}'
    assert result.problems[0] == NOT_BUMPED


# ---------------------------------------------------------------- issue link

ISSUE_NUMBER = 123
CLOSES_LINE = "Closes #123"


def test_open_pull_request_adds_the_closes_line_between_the_body_and_the_footer():
    runner = review_support.FakeRunner(outcome(stdout=PR_URL))
    req = make_request(issue=ISSUE_NUMBER)

    closing.open_pull_request(req, BASE_BRANCH, BODY, REPO, 45, runner=runner)

    call = runner.calls[0]
    assert call["stdin"] == BODY + "\n\n" + CLOSES_LINE + closing.PR_FOOTER
    assert not any("Closes" in token for token in call["args"])


@pytest.mark.parametrize("overrides", [{}, {"issue": None}])
def test_open_pull_request_without_issue_keeps_body_and_footer_only(overrides):
    runner = review_support.FakeRunner(outcome(stdout=PR_URL))

    closing.open_pull_request(make_request(**overrides), BASE_BRANCH, BODY, REPO, 45, runner=runner)

    assert runner.calls[0]["stdin"] == BODY + closing.PR_FOOTER


def test_close_run_with_issue_opens_the_pull_request_with_closes(scene):
    run = scene(req=make_request(issue=7))

    run.close()

    stdin = run.runner.named("gh")[0]["stdin"]
    assert "\nCloses #7\n" in stdin
    assert stdin.endswith(closing.PR_FOOTER)


def step_results(run):
    return [(step["name"], step["result"]) for step in run.trace.steps]


def test_close_run_records_a_step_for_summary_commits_push_and_pull_request(scene):
    run = scene()

    run.close()

    assert step_results(run) == [
        ("version_commit", "ok"), ("summary", "ok"), ("summary_commit", "ok"), ("push", "ok"),
        ("pull_request", "ok"),
    ]


def test_close_run_leaves_the_push_step_failed_when_the_push_is_refused(scene):
    run = scene(push=outcome(returncode=1, stderr="rechazado"))

    result = run.close()

    assert ("push", "failed") in step_results(run)
    assert "pull_request" not in [name for name, _ in step_results(run)]
    assert result.ending is run.ending
    assert run.board.named("close")[0]["result"] == board.RESULT_APPROVED


def test_close_run_leaves_the_pull_request_step_failed_when_gh_fails(scene):
    run = scene(gh=outcome(returncode=1, stderr="boom"))

    run.close()

    assert step_results(run)[-1] == ("pull_request", "failed")


def test_close_run_leaves_the_version_step_failed_when_there_is_no_version(scene):
    run = scene(plugin_text=None)

    run.close()

    assert ("version_commit", "failed") in step_results(run)


def test_close_run_without_publication_records_no_push_step(scene):
    run = scene(publish=False)

    run.close()

    names = [name for name, _ in step_results(run)]
    assert "push" not in names
    assert "pull_request" not in names


def test_the_pull_request_step_detail_is_the_reason_of_gh_and_not_an_earlier_problem(scene):
    run = scene(gh=outcome(returncode=1, stderr="boom"), plugin_text=None)

    run.close()

    [step] = [item for item in run.trace.steps if item["name"] == "pull_request"]
    assert step["result"] == "failed"
    assert "boom" in step["detail"]


# ---------------------------------------------------------------- protected paths and modified tests


def test_publish_checks_does_not_fail_for_a_protected_path():
    git = make_git()
    git.changes = [change("tox.ini"), change(".github/workflows/ci.yml")]

    result = checks(git)

    assert result.outcome == gates.OUTCOME_PASS
    assert result.reasons == ()


def test_close_run_passes_the_modified_existing_tests_to_the_summary(scene):
    run = scene()
    run.git.modified_tests = ["tests/test_a.py"]

    result = run.close()

    text = (Path(run.root) / TRACKED).read_text(encoding="utf-8")
    assert "## " + summary.HEADING_MODIFIED_TESTS in text
    assert "`tests/test_a.py`" in text
    assert ("modified_existing_tests", (run.root, BASE_SHA)) in run.git.calls
    assert result.problems == ()


def test_close_run_without_modified_tests_has_no_section(scene):
    run = scene()

    run.close()

    text = (Path(run.root) / TRACKED).read_text(encoding="utf-8")
    assert summary.HEADING_MODIFIED_TESTS not in text


def test_a_git_error_reading_the_modified_tests_is_a_problem_and_the_close_goes_on(scene):
    run = scene()
    run.git.errors["modified_existing_tests"] = git_client.GitError("git roto")

    result = run.close()

    assert any("git roto" in problem for problem in result.problems)
    assert result.board_closed is True
    assert (Path(run.root) / TRACKED).exists()


# ---------------------------------------------------------------- correction run on an existing branch

CORRECTION_BRANCH = "feature/campo-telefono"
LIST_PREFIX = ["gh", "pr", "list"]
EXISTING_PR_URL = "https://github.com/owner/repo/pull/7"


def correction_request(**overrides):
    return make_request(slug="campo-telefono-c1", continue_branch=CORRECTION_BRANCH, **overrides)


def test_publish_checks_of_a_correction_fails_when_the_initial_tip_is_not_an_ancestor():
    git = make_git()
    git.ancestry_result = git_client.Ancestry(rewritten=(OTHER_SHA,), merges=())

    result = checks(git, req=correction_request())

    assert result.outcome == gates.OUTCOME_FAIL
    assert closing.REWRITTEN_MESSAGE.format(shas=OTHER_SHA[:gates.SHORT_SHA_LENGTH]) in result.reasons
    assert ("rewritten", (REPO, BASE_SHA, HEAD_SHA)) in git.calls


def test_publish_checks_of_a_correction_passes_when_the_history_only_grew():
    git = make_git()

    result = checks(git, req=correction_request())

    assert result.outcome == gates.OUTCOME_PASS


def test_publish_checks_of_a_normal_run_does_not_look_for_rewritten_commits():
    git = make_git()

    checks(git)

    assert "rewritten" not in [name for name, _ in git.calls]


def test_open_pull_request_url_asks_gh_for_the_open_pull_request_of_the_branch():
    runner = review_support.FakeRunner(outcome(stdout=EXISTING_PR_URL + "\n"))

    url, problems = closing.open_pull_request_url(CORRECTION_BRANCH, REPO, 45, runner=runner)

    assert (url, problems) == (EXISTING_PR_URL, ())
    call = runner.calls[0]
    assert call["args"][:3] == LIST_PREFIX
    assert f"--head={CORRECTION_BRANCH}" in call["args"]
    assert "--state=open" in call["args"]
    assert call["cwd"] == REPO
    assert call["timeout_s"] == 45


@pytest.mark.parametrize("stdout", ["", "\n"])
def test_open_pull_request_url_is_none_without_problems_when_there_is_no_pull_request(stdout):
    runner = review_support.FakeRunner(outcome(stdout=stdout))

    assert closing.open_pull_request_url(CORRECTION_BRANCH, REPO, 45, runner=runner) == (None, ())


@pytest.mark.parametrize("stdout", ["null", "no es una url", "https://evil.example/x"])
def test_open_pull_request_url_reports_an_output_that_is_not_a_pull_request_url(stdout):
    runner = review_support.FakeRunner(outcome(stdout=stdout))

    url, problems = closing.open_pull_request_url(CORRECTION_BRANCH, REPO, 45, runner=runner)

    assert url is None
    assert problems == (closing.LIST_NO_URL_MESSAGE,)


def test_open_pull_request_url_reports_a_failed_gh_with_a_masked_reason():
    runner = review_support.FakeRunner(outcome(returncode=1, stderr="fatal " + SECRET))

    url, problems = closing.open_pull_request_url(CORRECTION_BRANCH, REPO, 45, runner=runner)

    assert url is None
    assert len(problems) == 1
    assert SECRET not in problems[0]
    assert "gh pr list" in problems[0]


def test_open_pull_request_url_reports_a_timeout_and_a_missing_gh():
    timeout = review_support.FakeRunner(outcome(timed_out=True))
    missing = review_support.FakeRunner(outcome(returncode=process_runner.COMMAND_NOT_FOUND_CODE))

    assert closing.open_pull_request_url(CORRECTION_BRANCH, REPO, 45, runner=timeout)[1] == (
        closing.LIST_TIMEOUT_MESSAGE,
    )
    assert closing.open_pull_request_url(CORRECTION_BRANCH, REPO, 45, runner=missing)[1] == (
        closing.PR_UNAVAILABLE_MESSAGE,
    )


def test_close_run_of_a_correction_with_an_open_pull_request_only_pushes(scene):
    run = scene(req=correction_request(), listing=outcome(stdout=EXISTING_PR_URL + "\n"))

    result = run.close()

    assert result.pushed is True
    assert result.pr_url == EXISTING_PR_URL
    assert result.problems == ()
    assert run.runner.named("gh") == []
    assert len(run.runner.named("gh_list")) == 1
    assert run.journal.index("push") < run.journal.index("gh_list")


def test_close_run_of_a_correction_without_a_pull_request_opens_one(scene):
    run = scene(req=correction_request(), listing=outcome(stdout=""))

    result = run.close()

    assert result.pr_url == PR_URL
    assert len(run.runner.named("gh")) == 1
    assert result.problems == ()


def test_close_run_of_a_correction_whose_base_branch_is_the_same_branch_opens_nothing(scene):
    run = scene(req=correction_request(), base_branch=CORRECTION_BRANCH)

    result = run.close()

    assert result.pushed is True
    assert result.pr_url is None
    assert run.runner.named("gh") == []
    assert result.problems == (closing.SAME_BRANCH_MESSAGE.format(branch=CORRECTION_BRANCH),)


@pytest.mark.parametrize("listing", [outcome(returncode=1, stderr="boom"), outcome(stdout="basura")])
def test_close_run_of_a_correction_does_not_open_a_duplicate_when_gh_pr_list_fails(scene, listing):
    run = scene(req=correction_request(), listing=listing)

    result = run.close()

    assert result.pushed is True
    assert result.pr_url is None
    assert run.runner.named("gh") == []
    assert len(result.problems) == 1


def test_close_run_of_a_normal_run_never_calls_gh_pr_list(scene):
    run = scene()

    run.close()

    assert run.runner.named("gh_list") == []
