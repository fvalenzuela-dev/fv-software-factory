"""Unit tests for ``coordinator/closing.py``: what is published and how (no ``gh``, ``claude`` or network)."""

import json
from pathlib import Path

import pytest

import board
import closing
import gates
import git_client
import process_runner
import request
import review_support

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
    assert ("merges", (REPO, BASE_SHA, "HEAD")) in git.calls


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


@pytest.mark.parametrize(
    "args",
    [
        ["gh", "pr", "merge", "12"],
        ["gh", "pr", "create", "merge"],
        ["gh", "pr", "create", "--auto"],
        ["gh", "pr", "create", "--admin"],
        ["gh", "pr", "create", "--force-with-lease"],
        ["gh", "pr", "create", "-f"],
        ["gh", "pr", "create", "-d"],
        ["gh", "pr", "create", "--delete"],
        ["gh", "pr", "create", "--mirror"],
        ["gh", "pr", "create", "--all"],
        ["gh", "pr", "create", "--tags"],
        ["gh", "repo", "delete"],
        ["gh", "pr"],
        ["gh"],
        ["git", "push", "--force", "origin"],
        ["git", "push", "-f", "origin"],
        ["git", "push", "--mirror"],
        ["git", "push", "--delete", "origin", "x"],
        ["git", "push", "--tags"],
        ["git", "push", "--force-if-includes"],
    ],
)
def test_check_arguments_rejects_forbidden_tokens_and_commands(args):
    with pytest.raises(ValueError):
        closing.check_arguments(args)


@pytest.mark.parametrize(
    "args",
    [
        ["gh", "pr", "create", "--title=fusionar merge de listas"],
        ["gh", "pr", "create", "--head=feature/merge-x"],
        ["gh", "pr", "create", "--title=--force --admin --auto"],
        ["gh", "pr", "create", "--base=main", "--body-file", "-"],
    ],
)
def test_check_arguments_accepts_words_inside_values(args):
    closing.check_arguments(args)


def test_check_arguments_accepts_the_push_command_of_a_branch_that_says_merge():
    closing.check_arguments(git_client.push_args(REPO, "feature/merge-listas"))


def test_check_arguments_error_names_the_forbidden_token():
    with pytest.raises(ValueError, match="--admin"):
        closing.check_arguments(["gh", "pr", "create", "--admin"])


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


def test_check_arguments_messages_are_the_expected_texts():
    with pytest.raises(ValueError) as forbidden:
        closing.check_arguments(["gh", "pr", "create", "--admin"])
    with pytest.raises(ValueError) as wrong_command:
        closing.check_arguments(["gh", "pr", "view", "12", "extra"])

    assert str(forbidden.value) == "forbidden argument: --admin"
    assert str(wrong_command.value) == "only 'gh pr create' is allowed, got: gh pr view"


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
