"""Unit tests for ``coordinator/gates.py``: pure decisions, no git and no processes."""

import dataclasses

import pytest

import board
import evidence
import gates
import git_client
import verdicts
from git_client import ChangedPath, Commit, RepoSnapshot

BRANCH = "feature/x"
OWN_REF = "refs/heads/feature/x"
HEAD_A = "a" * 40
HEAD_B = "b" * 40
DIGEST = "digest-1"
EMPTY_ANCESTRY = git_client.Ancestry(rewritten=(), merges=())
STAGE_SCOPE = "(x-E1)"
DIRECT_SCOPE = "(x)"


def snapshot(head=HEAD_A, branch=BRANCH, refs=None, digest=DIGEST):
    base_refs = {"refs/heads/main": "m" * 40, OWN_REF: head}
    return RepoSnapshot(head=head, branch=branch, refs=base_refs if refs is None else refs, config_digest=digest)


def untouched(before=None, after=None, ancestry=EMPTY_ANCESTRY, dirty=(), allowed=True):
    return gates.check_untouched(
        before or snapshot(), after or snapshot(head=HEAD_B), BRANCH, ancestry, list(dirty), allowed,
    )


# ---------------------------------------------------------------- untouched


def test_untouched_passes_when_implementer_only_added_commits():
    result = untouched()

    assert result.name == gates.GATE_UNTOUCHED
    assert result.outcome == gates.OUTCOME_PASS
    assert result.reasons == ()
    assert result.checked


def test_untouched_passes_without_commits_when_head_is_the_same():
    result = untouched(after=snapshot(), allowed=False)

    assert result.outcome == gates.OUTCOME_PASS


def test_untouched_fails_when_read_only_agent_committed():
    result = untouched(allowed=False)

    assert result.outcome == gates.OUTCOME_FAIL
    assert any(HEAD_B[: gates.SHORT_SHA_LENGTH] in reason for reason in result.reasons)


@pytest.mark.parametrize("other", [None, "feature/otra"])
def test_untouched_fails_on_detached_head_or_other_branch(other):
    result = untouched(after=snapshot(head=HEAD_B, branch=other))

    assert result.outcome == gates.OUTCOME_FAIL
    assert len(result.reasons) == 1


def test_untouched_fails_when_foreign_ref_moved():
    refs = {"refs/heads/main": "z" * 40, OWN_REF: HEAD_B}

    result = untouched(after=snapshot(head=HEAD_B, refs=refs))

    assert result.outcome == gates.OUTCOME_FAIL
    assert "refs/heads/main" in result.reasons[0]


def test_untouched_fails_when_foreign_ref_disappeared():
    result = untouched(after=snapshot(head=HEAD_B, refs={OWN_REF: HEAD_B}))

    assert result.outcome == gates.OUTCOME_FAIL
    assert "refs/heads/main" in result.reasons[0]


def test_untouched_fails_when_a_tag_appeared():
    refs = {"refs/heads/main": "m" * 40, OWN_REF: HEAD_B, "refs/tags/v1": HEAD_B}

    result = untouched(after=snapshot(head=HEAD_B, refs=refs))

    assert result.outcome == gates.OUTCOME_FAIL
    assert "refs/tags/v1" in result.reasons[0]


def test_untouched_ignores_the_movement_of_the_own_branch():
    refs = {"refs/heads/main": "m" * 40, OWN_REF: "q" * 40}

    result = untouched(after=snapshot(head=HEAD_B, refs=refs))

    assert result.outcome == gates.OUTCOME_PASS


def test_untouched_fails_when_config_digest_changed():
    result = untouched(after=snapshot(head=HEAD_B, digest="digest-2"))

    assert result.outcome == gates.OUTCOME_FAIL
    assert len(result.reasons) == 1


def test_untouched_fails_on_rewritten_history():
    ancestry = git_client.Ancestry(rewritten=("c" * 40,), merges=())

    result = untouched(ancestry=ancestry)

    assert result.outcome == gates.OUTCOME_FAIL
    assert "c" * gates.SHORT_SHA_LENGTH in result.reasons[0]


def test_untouched_fails_on_a_merge():
    ancestry = git_client.Ancestry(rewritten=(), merges=("d" * 40,))

    result = untouched(ancestry=ancestry)

    assert result.outcome == gates.OUTCOME_FAIL
    assert "d" * gates.SHORT_SHA_LENGTH in result.reasons[0]


def test_untouched_ignores_ancestry_when_commits_are_not_allowed():
    ancestry = git_client.Ancestry(rewritten=("c" * 40,), merges=("d" * 40,))

    result = untouched(after=snapshot(), ancestry=ancestry, allowed=False)

    assert result.outcome == gates.OUTCOME_PASS


def test_untouched_returns_when_implementer_left_tracked_changes():
    result = untouched(dirty=["src/a.py"])

    assert result.outcome == gates.OUTCOME_RETURN
    assert "src/a.py" in result.reasons[0]


def test_untouched_fails_when_read_only_agent_left_tracked_changes():
    result = untouched(after=snapshot(), dirty=["src/a.py"], allowed=False)

    assert result.outcome == gates.OUTCOME_FAIL
    assert "src/a.py" in result.reasons[0]


def test_untouched_reports_every_problem_and_fail_beats_return():
    ancestry = git_client.Ancestry(rewritten=("c" * 40,), merges=())

    result = untouched(after=snapshot(head=HEAD_B, digest="digest-2"), ancestry=ancestry, dirty=["a.py"])

    assert result.outcome == gates.OUTCOME_FAIL
    assert len(result.reasons) == 3


# ---------------------------------------------------------------- tdd


def commit(sha_char, subject, files=()):
    return Commit(sha=sha_char * 40, subject=subject, files=tuple(files))


def red(scope="x-E1", extra="", files=("tests/test_a.py",), sha="1"):
    return commit(sha, f"test({scope}): 🔴 {extra}pruebas", files)


def green(scope="x-E1", extra="", kind="feat", sha="2"):
    return commit(sha, f"{kind}({scope}): 🟢 {extra}codigo", ("src/a.py",))


def tdd(commits, scope=STAGE_SCOPE, required=True, round_k=0):
    return gates.check_tdd(commits, scope, required, round_k)


def test_tdd_passes_red_then_green():
    result = tdd([red(), green()])

    assert result.name == gates.GATE_TDD
    assert result.outcome == gates.OUTCOME_PASS
    assert result.reasons == ()


def test_tdd_passes_with_a_trailing_refactor():
    result = tdd([red(), green(), commit("3", "refactor(x-E1): 🔵 limpieza", ("src/a.py",))])

    assert result.outcome == gates.OUTCOME_PASS


def test_tdd_passes_in_direct_scope():
    result = tdd([red("x"), green("x")], scope=DIRECT_SCOPE)

    assert result.outcome == gates.OUTCOME_PASS


def test_tdd_requires_the_exact_stage_scope():
    result = tdd([red("x"), green("x")])

    assert result.outcome == gates.OUTCOME_RETURN
    assert "1" * gates.SHORT_SHA_LENGTH in result.reasons[0]


def test_tdd_scope_is_literal_not_a_regex():
    result = tdd([red("aXb"), green("aXb")], scope="(a.b)")

    assert result.outcome == gates.OUTCOME_RETURN


def test_tdd_returns_without_commits():
    result = tdd([])

    assert result.outcome == gates.OUTCOME_RETURN
    assert len(result.reasons) == 1


@pytest.mark.parametrize("subject", ["wip", "style(x-E1): formato", "feat: sin ambito", "feat(x-E1) sin dos puntos"])
def test_tdd_returns_on_invalid_subject(subject):
    result = tdd([red(), green(), commit("9", subject)])

    assert result.outcome == gates.OUTCOME_RETURN
    assert "9" * gates.SHORT_SHA_LENGTH in result.reasons[0]
    assert len(result.reasons) == 1


def test_tdd_returns_on_green_without_previous_red():
    result = tdd([green(), red()])

    assert result.outcome == gates.OUTCOME_RETURN
    assert "2" * gates.SHORT_SHA_LENGTH in result.reasons[0]


def test_tdd_returns_on_red_without_green():
    result = tdd([red()])

    assert result.outcome == gates.OUTCOME_RETURN


def test_tdd_returns_on_green_without_red():
    result = tdd([green()])

    assert result.outcome == gates.OUTCOME_RETURN


def test_tdd_returns_when_red_touches_a_non_test_file():
    result = tdd([red(files=("tests/test_a.py", "src/a.py")), green()])

    assert result.outcome == gates.OUTCOME_RETURN
    assert "src/a.py" in result.reasons[0]
    assert "tests/test_a.py" not in result.reasons[0]


def test_tdd_returns_when_red_has_no_files():
    result = tdd([red(files=()), green()])

    assert result.outcome == gates.OUTCOME_RETURN
    assert "1" * gates.SHORT_SHA_LENGTH in result.reasons[0]


def test_tdd_accepts_characterization_test_without_red_marker():
    characterization = commit("4", "test(x-E1): caracterización", ("tests/test_b.py",))

    result = tdd([characterization, red(), green()])

    assert result.outcome == gates.OUTCOME_PASS


def test_tdd_accepts_fix_as_green():
    result = tdd([red(), green(kind="fix")])

    assert result.outcome == gates.OUTCOME_PASS


def test_tdd_correction_round_needs_its_own_red_and_green():
    commits = [red(), green(), red(extra="revisión 2: ", sha="3"), green(extra="revisión 2: ", sha="4")]

    result = tdd(commits, round_k=2)

    assert result.outcome == gates.OUTCOME_PASS


def test_tdd_correction_round_may_be_only_a_refactor():
    refactor = commit("3", "refactor(x-E1): 🔵 revisión 2: forma", ("src/a.py",))

    result = tdd([red(), green(), refactor], round_k=2)

    assert result.outcome == gates.OUTCOME_PASS


def test_tdd_correction_green_needs_a_red_of_the_same_round():
    commits = [red(), green(), green(kind="fix", extra="revisión 2: ", sha="3")]

    result = tdd(commits, round_k=2)

    assert result.outcome == gates.OUTCOME_RETURN
    assert "3" * gates.SHORT_SHA_LENGTH in result.reasons[0]


def test_tdd_returns_when_current_round_has_no_commits():
    result = tdd([red(), green()], round_k=2)

    assert result.outcome == gates.OUTCOME_RETURN


def test_tdd_returns_on_commit_from_a_future_round():
    commits = [red(), green(), commit("3", "refactor(x-E1): 🔵 revisión 3: forma", ("a.py",))]

    result = tdd(commits, round_k=2)

    assert result.outcome == gates.OUTCOME_RETURN
    assert "3" * gates.SHORT_SHA_LENGTH in result.reasons[0]


def test_tdd_returns_on_revision_commit_in_first_round():
    commits = [red(), green(), commit("3", "refactor(x-E1): 🔵 revisión 1: forma", ("a.py",))]

    result = tdd(commits, round_k=0)

    assert result.outcome == gates.OUTCOME_RETURN


def test_tdd_without_requirement_accepts_only_docs_and_chore():
    result = tdd([commit("1", "docs(x-E1): guía"), commit("2", "chore(x-E1): ajuste")], required=False)

    assert result.outcome == gates.OUTCOME_PASS


def test_tdd_without_requirement_rejects_code_commits():
    result = tdd([commit("1", "docs(x-E1): guía"), commit("2", "feat(x-E1): 🟢 algo")], required=False)

    assert result.outcome == gates.OUTCOME_RETURN
    assert "2" * gates.SHORT_SHA_LENGTH in result.reasons[0]


def test_tdd_direct_docs_only_does_not_need_red():
    result = tdd([commit("1", "docs(x): guía"), commit("2", "chore(x): ajuste")], scope=DIRECT_SCOPE, required=False)

    assert result.outcome == gates.OUTCOME_PASS


def test_tdd_direct_green_without_red_returns():
    result = tdd([green("x")], scope=DIRECT_SCOPE)

    assert result.outcome == gates.OUTCOME_RETURN


def test_tdd_reports_every_violation():
    result = tdd([commit("8", "wip"), commit("9", "style(x-E1): formato")])

    assert result.outcome == gates.OUTCOME_RETURN
    assert len(result.reasons) >= 2


def test_needs_tdd_is_true_when_any_commit_is_not_docs_or_chore():
    assert gates.needs_tdd([commit("1", "docs(x): a"), commit("2", "test(x): 🔴 b")]) is True
    assert gates.needs_tdd([commit("1", "docs(x): a"), commit("2", "chore(x): b")]) is False
    assert gates.needs_tdd([commit("1", "wip")]) is True
    assert gates.needs_tdd([]) is False


# ---------------------------------------------------------------- paths


def change(path, mode="100644", deleted=False):
    return ChangedPath(path=path, mode=mode, deleted=deleted)


def paths(changes, plan_files=("src/a.py",)):
    return gates.check_paths(changes, None if plan_files is None else list(plan_files))


def test_paths_pass_for_plan_files_tests_and_docs():
    result = paths([change("src/a.py"), change("tests/test_a.py"), change("README.md")])

    assert result.name == gates.GATE_PATHS
    assert result.outcome == gates.OUTCOME_PASS
    assert result.reasons == ()


def test_paths_friction_for_change_file_outside_plan():
    result = paths([change("src/otro.py"), change("src/a.py")])

    assert result.outcome == gates.OUTCOME_FRICTION
    assert len(result.reasons) == 1
    assert "src/otro.py" in result.reasons[0]


def test_paths_plan_entry_with_leading_dot_slash_matches():
    result = paths([change("src/a.py")], plan_files=("./src/a.py",))

    assert result.outcome == gates.OUTCOME_PASS


def protected(changes, allowed=(), plan_files=None):
    return gates.check_paths(changes, plan_files, allowed)


def test_protected_paths_are_the_ci_and_the_test_configuration():
    assert gates.PROTECTED_PATHS == (".github/workflows/", "pytest.ini", ".coveragerc", "tox.ini")


def test_a_modified_workflow_without_authorization_is_returned_with_its_path():
    result = protected([change(".github/workflows/ci.yml")])

    assert result.outcome == gates.OUTCOME_RETURN
    assert result.reasons == (gates.PATHS_PROTECTED_MESSAGE.format(path=".github/workflows/ci.yml"),)
    assert "Deshaz" in result.reasons[0]


def test_a_created_and_a_deleted_protected_file_give_one_reason_each():
    result = protected([change("tox.ini"), change(".coveragerc", mode="000000", deleted=True)])

    assert result.outcome == gates.OUTCOME_RETURN
    assert result.reasons == (
        gates.PATHS_PROTECTED_MESSAGE.format(path="tox.ini"),
        gates.PATHS_PROTECTED_MESSAGE.format(path=".coveragerc"),
    )


def test_an_exact_authorization_lets_a_protected_file_pass():
    result = protected([change("pytest.ini")], allowed=("pytest.ini",))

    assert result.outcome == gates.OUTCOME_PASS
    assert result.reasons == ()


@pytest.mark.parametrize("allowed", [".github/workflows", ".github/workflows/", "./.github/", ".github"])
def test_a_folder_prefix_authorizes_what_is_inside_it(allowed):
    result = protected([change(".github/workflows/ci.yml")], allowed=(allowed,))

    assert result.outcome == gates.OUTCOME_PASS


def test_an_authorization_for_another_protected_file_does_not_cover_this_one():
    result = protected([change("tox.ini")], allowed=("pytest.ini",))

    assert result.outcome == gates.OUTCOME_RETURN


@pytest.mark.parametrize("path", [".github/workflows-old/x.yml", "docs/pytest.ini", "sub/tox.ini", "tox.ini.bak"])
def test_a_path_that_only_looks_like_a_protected_one_is_not_protected(path):
    result = protected([change(path)])

    assert result.outcome == gates.OUTCOME_PASS


def test_a_prefix_authorization_matches_whole_components_only():
    result = protected([change(".github/workflows/ci.yml")], allowed=(".github/work",))

    assert result.outcome == gates.OUTCOME_RETURN


def test_a_protected_path_and_a_secret_fail_and_keep_both_reasons():
    result = protected([change("tox.ini"), change("deploy/key.pem")])

    assert result.outcome == gates.OUTCOME_FAIL
    assert gates.PATHS_PROTECTED_MESSAGE.format(path="tox.ini") in result.reasons
    assert gates.PATHS_SECRET_MESSAGE.format(path="deploy/key.pem") in result.reasons


def test_a_forbidden_protected_path_is_not_repeated_as_protected():
    result = protected([change(".github/workflows/x.yml", mode="120000")])

    assert result.outcome == gates.OUTCOME_FAIL
    assert result.reasons == (gates.PATHS_LINK_MESSAGE.format(path=".github/workflows/x.yml"),)


def test_without_an_allowed_list_the_protected_rule_does_not_apply():
    result = gates.check_paths([change("pytest.ini")], None, None)

    assert result.outcome == gates.OUTCOME_PASS
    assert gates.check_paths([change("pytest.ini")], None).outcome == gates.OUTCOME_PASS


def test_a_protected_path_gets_the_return_even_with_plan_friction():
    result = protected([change("tox.ini"), change("src/otro.py")], plan_files=["src/a.py"])

    assert result.outcome == gates.OUTCOME_RETURN
    assert gates.PATHS_PROTECTED_MESSAGE.format(path="tox.ini") in result.reasons
    assert gates.PATHS_OUTSIDE_PLAN_MESSAGE.format(path="src/otro.py") in result.reasons


def test_paths_direct_mode_does_not_check_the_plan():
    result = paths([change("anything/at/all.py")], plan_files=None)

    assert result.outcome == gates.OUTCOME_PASS


@pytest.mark.parametrize("path", [".harness/board.json", ".HARNESS/x", ".Harness/a/b.md"])
def test_paths_fail_under_harness_folder(path):
    result = paths([change(path)])

    assert result.outcome == gates.OUTCOME_FAIL
    assert path in result.reasons[0]


@pytest.mark.parametrize("path", [".git/config", "sub/.git/hooks/pre-commit", "x/.GIT/y"])
def test_paths_fail_with_a_git_component(path):
    result = paths([change(path)])

    assert result.outcome == gates.OUTCOME_FAIL


def test_paths_allow_names_that_only_look_like_git_or_harness():
    result = paths([change(".github/ci.yml"), change(".gitignore"), change("harness/a.py")], plan_files=None)

    assert result.outcome == gates.OUTCOME_PASS


@pytest.mark.parametrize("path", [".env", "config/.env.local", "deploy/key.pem", "secrets/a.txt"])
def test_paths_fail_on_secrets(path):
    result = paths([change(path)], plan_files=None)

    assert result.outcome == gates.OUTCOME_FAIL
    assert path in result.reasons[0]


def test_paths_allow_env_example_template():
    result = paths([change(".env.example")], plan_files=None)

    assert result.outcome == gates.OUTCOME_PASS


def test_paths_fail_on_a_deleted_secret():
    result = paths([change("deploy/key.pem", mode="000000", deleted=True)], plan_files=None)

    assert result.outcome == gates.OUTCOME_FAIL


@pytest.mark.parametrize("mode", ["120000", "160000"])
def test_paths_fail_on_symlinks_and_submodules(mode):
    result = paths([change("src/a.py", mode=mode)])

    assert result.outcome == gates.OUTCOME_FAIL
    assert "src/a.py" in result.reasons[0]


def test_paths_fail_and_friction_together_keep_every_reason():
    result = paths([change("src/otro.py"), change(".harness/x")])

    assert result.outcome == gates.OUTCOME_FAIL
    assert len(result.reasons) == 2


def test_paths_pass_with_no_changes():
    result = paths([])

    assert result.outcome == gates.OUTCOME_PASS


def test_paths_deleted_change_file_outside_plan_is_friction():
    result = paths([change("src/old.py", mode="000000", deleted=True)])

    assert result.outcome == gates.OUTCOME_FRICTION


# ---------------------------------------------------------------- size


def test_size_passes_when_nothing_exceeded():
    result = gates.check_size({"mode": "stage", "lines": 10, "exceeded": []}, "stage")

    assert result.name == gates.GATE_SIZE
    assert result.outcome == gates.OUTCOME_PASS
    assert result.reasons == ()


def test_size_passes_in_stage_mode_even_with_exceeded_values():
    result = gates.check_size({"mode": "stage", "lines": 900, "exceeded": ["lines"]}, "stage")

    assert result.outcome == gates.OUTCOME_PASS
    assert result.reasons == ()


def test_size_fails_in_direct_mode():
    result = gates.check_size({"mode": "direct", "change_files": 9, "exceeded": ["change_files"]}, "direct")

    assert result.outcome == gates.OUTCOME_FAIL
    assert "change_files" in result.reasons[0]


def test_size_keeps_the_measured_figures():
    measured = {"mode": "direct", "change_lines": 900, "change_files": 2, "exceeded": ["change_lines"]}

    result = gates.check_size(measured, "direct")

    assert result.data == measured


# ---------------------------------------------------------------- record_gate


class FakeTrace:
    def __init__(self):
        self.calls = []

    def gate(self, **kwargs):
        self.calls.append(kwargs)


def make_result(outcome, reasons=()):
    return gates.GateResult(name="tdd", outcome=outcome, reasons=tuple(reasons), checked="rango", data={"n": 1})


def test_record_gate_pass_has_no_reason():
    trace = FakeTrace()

    gates.record_gate(trace, make_result(gates.OUTCOME_PASS), 1, 2)

    call = trace.calls[0]
    assert call["name"] == "tdd"
    assert call["passed"] is True
    assert call["reason"] is None
    assert call["checked"] == "rango"
    assert call["data"] == {"n": 1}
    assert call["stage"] == 1
    assert call["iteration"] == 2


def test_record_gate_friction_passes_with_joined_reasons():
    trace = FakeTrace()

    gates.record_gate(trace, make_result(gates.OUTCOME_FRICTION, ["uno", "dos"]), None, None)

    call = trace.calls[0]
    assert call["passed"] is True
    assert call["reason"] == gates.REASON_SEPARATOR.join(["uno", "dos"])
    assert call["stage"] is None


@pytest.mark.parametrize("outcome", [gates.OUTCOME_RETURN, gates.OUTCOME_FAIL])
def test_record_gate_return_and_fail_do_not_pass(outcome):
    trace = FakeTrace()

    gates.record_gate(trace, make_result(outcome, ["motivo"]), 1, 1)

    assert trace.calls[0]["passed"] is False
    assert trace.calls[0]["reason"] == "motivo"


def test_gate_result_is_immutable():
    result = make_result(gates.OUTCOME_PASS)

    with pytest.raises(dataclasses.FrozenInstanceError):
        result.outcome = gates.OUTCOME_FAIL


# ---------------------------------------------------------------- literal contract (names and Spanish messages)


def test_outcome_and_gate_names_are_the_documented_values():
    assert (gates.OUTCOME_PASS, gates.OUTCOME_FRICTION, gates.OUTCOME_RETURN, gates.OUTCOME_FAIL) == (
        "pass", "friction", "return", "fail",
    )
    assert (gates.GATE_UNTOUCHED, gates.GATE_TDD, gates.GATE_PATHS, gates.GATE_SIZE) == (
        "untouched", "tdd", "paths", "size",
    )
    assert gates.SHORT_SHA_LENGTH == 7


def test_untouched_messages_are_exact():
    refs_moved = {"refs/heads/main": "z" * 40, OWN_REF: HEAD_B}
    refs_added = {"refs/heads/main": "m" * 40, OWN_REF: HEAD_B, "refs/tags/v1": HEAD_B}
    ancestry = git_client.Ancestry(rewritten=("c" * 40, "e" * 40), merges=("d" * 40,))

    assert untouched(after=snapshot(head=HEAD_B, branch=None)).reasons == (
        "HEAD no está en la rama de trabajo 'feature/x' (está en HEAD desprendido).",
    )
    assert untouched(after=snapshot(head=HEAD_B, branch="otra")).reasons == (
        "HEAD no está en la rama de trabajo 'feature/x' (está en otra).",
    )
    assert untouched(after=snapshot(head=HEAD_B, refs=refs_moved)).reasons == (
        "La referencia refs/heads/main cambió.",
    )
    assert untouched(after=snapshot(head=HEAD_B, refs={OWN_REF: HEAD_B})).reasons == (
        "La referencia refs/heads/main desapareció.",
    )
    assert untouched(after=snapshot(head=HEAD_B, refs=refs_added)).reasons == (
        "Apareció la referencia refs/tags/v1.",
    )
    assert untouched(after=snapshot(head=HEAD_B, digest="otro")).reasons == (
        "Cambió la configuración o los hooks de git.",
    )
    assert untouched(ancestry=ancestry).reasons == (
        "Se reescribió la historia: se perdieron los commits ccccccc, eeeeeee.",
        "Hay commits de merge: ddddddd.",
    )
    assert untouched(allowed=False).reasons == ("Un agente que no debía commitear movió HEAD a bbbbbbb.",)
    assert untouched(dirty=["a.py", "b.py"]).reasons == (
        "Quedaron cambios versionados sin commitear: a.py, b.py.",
    )


def test_untouched_data_and_checked_describe_the_check():
    result = untouched()

    assert result.data == {"head_before": HEAD_A, "head_after": HEAD_B}
    assert result.checked == "rama, refs ajenas, configuración de git, historia y árbol versionado"


def test_tdd_messages_are_exact():
    assert tdd([]).reasons == ("La etapa no tiene commits.",)
    assert tdd([commit("9", "wip")], required=False).reasons[0] == (
        "El commit 9999999 no tiene la forma tipo(ámbito): asunto con el ámbito (x-E1) y un tipo válido."
    )
    future = commit("3", "refactor(x-E1): 🔵 revisión 3: forma", ("a.py",))
    assert tdd([red(), green(), future], round_k=2).reasons == (
        "El commit 3333333 es de la ronda 3, pero la ronda actual es la 2.",
        "No hay commits de la ronda 2 (revisión 2:).",
    )
    assert tdd([commit("2", "feat(x-E1): 🟢 a")], required=False).reasons == (
        "El commit 2222222 cambia código, pero la etapa no lleva TDD: solo se permiten docs y chore.",
    )
    assert tdd([green(), red()]).reasons == ("El commit 2222222 (verde) no tiene un rojo anterior en su ronda.",)
    assert tdd([red(files=()), green()]).reasons == ("El commit rojo 1111111 no tiene archivos.",)
    assert tdd([red(files=("src/a.py", "src/b.py", "tests/t.py")), green()]).reasons == (
        "El commit rojo 1111111 toca archivos que no son de pruebas: src/a.py, src/b.py.",
    )
    assert tdd([commit("5", "docs(x-E1): guía")]).reasons == (
        "La primera ronda no tiene un commit rojo.",
        "La primera ronda no tiene un commit verde.",
    )
    assert gates.TDD_CHECKED == "asuntos, ámbitos, rondas y archivos de los commits de la etapa"


def test_tdd_data_counts_commits_and_round():
    result = tdd([red(), green(), commit("3", "refactor(x-E1): 🔵 revisión 2: f", ("a.py",))], round_k=2)

    assert result.data == {"commits": 3, "round": 2}


def test_tdd_two_reds_and_two_greens_in_a_round_pass():
    commits = [red(sha="1"), red(sha="3"), green(sha="2"), green(kind="fix", sha="4")]

    assert tdd(commits).outcome == gates.OUTCOME_PASS


def test_tdd_green_needs_a_red_marker_not_only_a_test_commit():
    unmarked_test = commit("3", "test(x-E1): sin marca", ("tests/test_a.py",))

    result = tdd([unmarked_test, green()])

    assert result.reasons[0] == "El commit 2222222 (verde) no tiene un rojo anterior en su ronda."


def test_tdd_a_marked_non_test_commit_is_not_red():
    marked_feat = commit("3", "feat(x-E1): 🔴 no es una prueba", ("src/a.py",))

    result = tdd([marked_feat])

    assert result.reasons == (
        "El commit 3333333 (verde) no tiene un rojo anterior en su ronda.",
        "La primera ronda no tiene un commit rojo.",
    )


def test_paths_messages_are_exact():
    assert paths([change(".harness/x")]).reasons == ("Se tocó una ruta del harness: .harness/x.",)
    assert paths([change("a/.git/x")]).reasons == ("Se tocó una ruta con un componente .git: a/.git/x.",)
    assert paths([change("deploy/key.pem")]).reasons == (
        "Se tocó un archivo que puede contener secretos (S-01): deploy/key.pem.",
    )
    assert paths([change("l", mode="120000")]).reasons == (
        "Se agregó o cambió un enlace simbólico o un submódulo: l.",
    )
    assert paths([change("src/otro.py")]).reasons == ("El archivo src/otro.py no está en la lista del plan.",)
    assert gates.PATHS_CHECKED == "rutas cambiadas frente a las prohibidas y al plan"


def test_paths_data_counts_the_files():
    assert paths([change("src/a.py"), change("README.md")]).data == {"files": 2}


def test_paths_harness_only_counts_as_the_first_component():
    assert paths([change("docs/.harness/x.md")], plan_files=None).outcome == gates.OUTCOME_PASS


def test_paths_a_forbidden_file_outside_the_plan_is_only_a_fail():
    result = paths([change(".harness/x")])

    assert result.outcome == gates.OUTCOME_FAIL
    assert len(result.reasons) == 1


def test_size_messages_are_exact():
    result = gates.check_size({"exceeded": ["change_lines", "change_files"]}, "direct")

    assert result.reasons == ("Se superó el umbral de: change_lines, change_files.",)
    assert result.checked == "tamaño del cambio frente a los umbrales"


def test_record_gate_joins_reasons_with_the_documented_separator():
    trace = FakeTrace()

    gates.record_gate(trace, make_result(gates.OUTCOME_FAIL, ["uno", "dos"]), 1, 1)

    assert trace.calls[0]["reason"] == "uno | dos"


def test_record_gate_without_data_sends_none():
    trace = FakeTrace()
    result = gates.GateResult(name="size", outcome=gates.OUTCOME_PASS, reasons=(), checked="c")

    gates.record_gate(trace, result, None, None)

    assert trace.calls[0]["data"] is None
    assert result.data == {}


def test_a_default_result_does_not_share_its_data_between_instances():
    first = gates.GateResult(name="a", outcome=gates.OUTCOME_PASS, reasons=(), checked="c")
    second = gates.GateResult(name="b", outcome=gates.OUTCOME_PASS, reasons=(), checked="c")

    first.data["x"] = 1

    assert second.data == {}


def test_tdd_keeps_evaluating_after_an_invalid_or_future_commit():
    invalid = commit("8", "wip")
    future = commit("7", "refactor(x-E1): 🔵 revisión 3: forma", ("a.py",))
    orphan_green = commit("2", "feat(x-E1): 🟢 sin rojo", ("src/a.py",))
    bad_red = commit("1", "test(x-E1): 🔴 rojo con código", ("src/a.py",))

    result = tdd([invalid, future, orphan_green, bad_red], round_k=2)

    joined = " ".join(result.reasons)
    for sha_char in "8721":
        assert sha_char * gates.SHORT_SHA_LENGTH in joined



# ---------------------------------------------------------------- verdict gate

REVIEWER = "reviewer"


def reading(result=board.VERDICT_APPROVED, confidence=0.9, reviewer=REVIEWER, observations=(), doubts=None):
    verdict = verdicts.Verdict(result, confidence, reviewer, tuple(observations), doubts)
    return verdicts.VerdictReading(verdict, ())


def blocking(text="falta algo"):
    return verdicts.Observation(verdicts.TAG_BLOCKING, text)


def minor(text="sugerencia"):
    return verdicts.Observation(verdicts.TAG_MINOR, text)


def test_verdict_gate_passes_a_coherent_approval():
    given = reading(observations=[minor()])

    check = gates.check_verdict(given, REVIEWER)

    assert check.gate.name == gates.GATE_VERDICT
    assert check.gate.outcome == gates.OUTCOME_PASS
    assert check.gate.reasons == ()
    assert check.gate.checked == gates.VERDICT_CHECKED
    assert check.effective == given.verdict


def test_verdict_gate_turns_an_approval_with_blocking_into_a_rejection():
    given = reading(confidence=0.9, observations=[blocking(), minor()])

    check = gates.check_verdict(given, REVIEWER)

    assert check.gate.outcome == gates.OUTCOME_RETURN
    assert check.gate.reasons == (gates.VERDICT_APPROVED_WITH_BLOCKING_MESSAGE,)
    assert check.effective.result == board.VERDICT_REJECTED
    assert check.effective.confidence == 0.9
    assert check.effective.observations == given.verdict.observations
    assert given.verdict.result == board.VERDICT_APPROVED


def test_verdict_gate_passes_a_rejection_with_blocking():
    check = gates.check_verdict(reading(board.VERDICT_REJECTED, observations=[blocking()]), REVIEWER)

    assert check.gate.outcome == gates.OUTCOME_PASS
    assert check.effective.result == board.VERDICT_REJECTED


def test_verdict_gate_notes_a_rejection_without_blocking():
    check = gates.check_verdict(reading(board.VERDICT_REJECTED, observations=[minor()]), REVIEWER)

    assert check.gate.outcome == gates.OUTCOME_FRICTION
    assert check.gate.reasons == (gates.VERDICT_REJECTED_WITHOUT_BLOCKING_MESSAGE,)
    assert check.effective.result == board.VERDICT_REJECTED


def test_verdict_gate_keeps_a_manual_review_with_blocking():
    check = gates.check_verdict(reading(board.VERDICT_MANUAL_REVIEW, 0.5, observations=[blocking()], doubts="x"), REVIEWER)

    assert check.gate.outcome == gates.OUTCOME_FRICTION
    assert check.gate.reasons == (gates.VERDICT_MANUAL_WITH_BLOCKING_MESSAGE,)
    assert check.effective.result == board.VERDICT_MANUAL_REVIEW


def test_verdict_gate_passes_a_manual_review_without_blocking():
    check = gates.check_verdict(reading(board.VERDICT_MANUAL_REVIEW, 0.5, doubts="duda"), REVIEWER)

    assert check.gate.outcome == gates.OUTCOME_PASS


def test_verdict_gate_notes_low_confidence_without_doubts():
    check = gates.check_verdict(reading(confidence=0.6), REVIEWER)

    assert check.gate.outcome == gates.OUTCOME_FRICTION
    assert check.gate.reasons == (gates.VERDICT_NO_DOUBTS_MESSAGE,)
    assert check.effective.confidence == 0.6


def test_verdict_gate_passes_low_confidence_with_doubts():
    check = gates.check_verdict(reading(confidence=0.6, doubts="No pude verificar"), REVIEWER)

    assert check.gate.outcome == gates.OUTCOME_PASS


def test_verdict_gate_passes_the_exact_minimum_confidence_without_doubts():
    check = gates.check_verdict(reading(confidence=board.MIN_APPROVAL_CONFIDENCE), REVIEWER)

    assert check.gate.outcome == gates.OUTCOME_PASS


@pytest.mark.parametrize("declared, message", [
    (None, gates.VERDICT_REVIEWER_MISSING_MESSAGE),
    ("reviewer-x", gates.VERDICT_REVIEWER_MISMATCH_MESSAGE.format(declared="reviewer-x", launched=REVIEWER)),
])
def test_verdict_gate_notes_a_missing_or_different_reviewer(declared, message):
    given = reading(reviewer=declared)

    check = gates.check_verdict(given, REVIEWER)

    assert check.gate.outcome == gates.OUTCOME_FRICTION
    assert check.gate.reasons == (message,)
    assert check.effective == given.verdict


def test_verdict_gate_unreadable_is_omitted_with_the_reading_problems():
    given = verdicts.VerdictReading(None, ("uno", "dos"))

    check = gates.check_verdict(given, REVIEWER)

    assert check.gate.outcome == gates.OUTCOME_OMITTED
    assert check.gate.reasons == ("uno", "dos")
    assert check.effective is None
    assert check.gate.data == {
        "reviewer": REVIEWER, "declared": None, "effective": None, "confidence": None, "blocking": 0, "minor": 0,
    }


def test_verdict_gate_adds_up_problems_and_keeps_the_most_serious_outcome():
    given = reading(reviewer="reviewer-x", observations=[blocking()])

    check = gates.check_verdict(given, REVIEWER)

    assert check.gate.outcome == gates.OUTCOME_RETURN
    assert check.gate.reasons == (
        gates.VERDICT_APPROVED_WITH_BLOCKING_MESSAGE,
        gates.VERDICT_REVIEWER_MISMATCH_MESSAGE.format(declared="reviewer-x", launched=REVIEWER),
    )


def test_verdict_gate_data_has_figures_and_never_the_observation_text():
    given = reading(observations=[blocking("secreto-uno"), minor("secreto-dos"), minor()])

    check = gates.check_verdict(given, REVIEWER)

    assert check.gate.data == {
        "reviewer": REVIEWER,
        "declared": board.VERDICT_APPROVED,
        "effective": board.VERDICT_REJECTED,
        "confidence": 0.9,
        "blocking": 1,
        "minor": 2,
    }
    assert "secreto" not in repr(check.gate.data)


def test_verdict_check_is_immutable():
    check = gates.check_verdict(reading(), REVIEWER)

    with pytest.raises(dataclasses.FrozenInstanceError):
        check.effective = None


def test_record_gate_omitted_does_not_pass_and_carries_the_reasons():
    trace = FakeTrace()

    gates.record_gate(trace, make_result(gates.OUTCOME_OMITTED, ["a", "b"]), 1, 1)

    assert trace.calls[0]["passed"] is False
    assert trace.calls[0]["reason"] == gates.REASON_SEPARATOR.join(["a", "b"])


def test_omitted_is_a_distinct_outcome_that_is_not_passing():
    assert gates.OUTCOME_OMITTED == "omitted"
    assert gates.OUTCOME_OMITTED not in gates.PASSING_OUTCOMES


def test_decide_ranks_omitted_above_the_other_outcomes():
    result = gates._decide("n", "c", ["f"], ["r"], ["x"], omitted=["o"])

    assert result.outcome == gates.OUTCOME_OMITTED
    assert result.reasons == ("o", "f", "r", "x")


@pytest.mark.parametrize("fail, returned, friction, outcome", [
    (["f"], ["r"], ["x"], gates.OUTCOME_FAIL),
    ([], ["r"], ["x"], gates.OUTCOME_RETURN),
    ([], [], ["x"], gates.OUTCOME_FRICTION),
    ([], [], [], gates.OUTCOME_PASS),
])
def test_decide_keeps_the_original_order_without_omitted(fail, returned, friction, outcome):
    result = gates._decide("n", "c", fail, returned, friction, {"k": 1})

    assert result.outcome == outcome
    assert result.reasons == tuple(fail + returned + friction)
    assert result.data == {"k": 1}


# ---------------------------------------------------------------- explorer gate


def test_check_explorer_passes_with_a_readable_report():
    report = verdicts.read_explorer("## Respuesta corta\nSí.\n\n## Hallazgos\n- Algo — `a.py:1`\n")

    result = gates.check_explorer(report)

    assert result.name == gates.GATE_EXPLORER
    assert result.outcome == gates.OUTCOME_PASS
    assert result.reasons == ()
    assert result.checked == gates.EXPLORER_CHECKED


def test_check_explorer_gives_friction_with_the_problems_when_unreadable():
    report = verdicts.read_explorer("Solo prosa.\n")

    result = gates.check_explorer(report)

    assert result.outcome == gates.OUTCOME_FRICTION
    assert result.reasons == (
        gates.EXPLORER_UNREADABLE_MESSAGE.format(problems=gates.REASON_SEPARATOR.join(report.problems)),
    )
    assert "La corrida sigue sin hallazgos del explorer" in result.reasons[0]
    assert all(problem in result.reasons[0] for problem in report.problems)


def test_check_explorer_never_fails_or_returns():
    for text in (None, "", "Solo prosa.\n", "```\n## Hallazgos\n```"):
        assert gates.check_explorer(verdicts.read_explorer(text)).outcome in gates.PASSING_OUTCOMES


def test_record_gate_registers_the_explorer_friction_as_passed():
    trace = FakeTrace()

    gates.record_gate(trace, gates.check_explorer(verdicts.read_explorer(None)), None, None)

    assert trace.calls[0]["name"] == gates.GATE_EXPLORER
    assert trace.calls[0]["passed"] is True
    assert "La corrida sigue sin hallazgos del explorer" in trace.calls[0]["reason"]


# ---------------------------------------------------------------- suite

GREEN = evidence.STATUS_GREEN
COVERAGE = evidence.Coverage(lines_percent=96.78, branches_percent=95.12)


def diff_coverage(percent, changed_lines=10):
    return evidence.DiffCoverage(
        percent=percent, changed_lines=changed_lines, violations=(evidence.FileMisses(path="a.py", lines=(3,)),),
    )


def suite_report(status=GREEN, reason=None, coverage=COVERAGE, diff=None, failures=None):
    extra = {} if failures is None else {"failures": failures}
    return evidence.SuiteReport(status, reason, coverage, diff, **extra)


RED = evidence.STATUS_RED


def red_report(*failures):
    return suite_report(status=RED, failures=tuple(failures))


def test_check_suite_passes_a_green_suite_with_enough_diff_coverage():
    result = gates.check_suite(suite_report(diff=diff_coverage(85.0)))

    assert result.name == gates.GATE_SUITE
    assert result.outcome == gates.OUTCOME_PASS
    assert result.reasons == ()
    assert result.checked == gates.SUITE_CHECKED


def test_check_suite_returns_the_work_when_the_suite_is_red():
    result = gates.check_suite(suite_report(status=evidence.STATUS_RED, diff=diff_coverage(100.0)))

    assert result.outcome == gates.OUTCOME_RETURN
    assert result.reasons == (gates.SUITE_RED_MESSAGE,)


def test_check_suite_is_friction_with_the_reason_when_not_measured():
    report = suite_report(status=evidence.STATUS_NOT_MEASURED, reason="tiempo agotado", coverage=None)

    result = gates.check_suite(report)

    assert result.outcome == gates.OUTCOME_FRICTION
    assert result.reasons == (gates.SUITE_NOT_MEASURED_MESSAGE.format(reason="tiempo agotado"),)


def test_check_suite_is_friction_when_the_diff_coverage_is_below_the_minimum():
    result = gates.check_suite(suite_report(diff=diff_coverage(79.99)))

    assert result.outcome == gates.OUTCOME_FRICTION
    assert result.reasons == (gates.SUITE_LOW_DIFF_MESSAGE.format(percent=79.99, minimum=evidence.MIN_DIFF_COVERAGE),)


def test_check_suite_passes_with_exactly_the_minimum():
    result = gates.check_suite(suite_report(diff=diff_coverage(80.0)))

    assert result.outcome == gates.OUTCOME_PASS


def test_check_suite_passes_a_green_suite_without_diff_measurement():
    assert gates.check_suite(suite_report(diff=None)).outcome == gates.OUTCOME_PASS


def test_check_suite_uses_the_given_minimum():
    result = gates.check_suite(suite_report(diff=diff_coverage(85.0)), min_diff_percent=90.0)

    assert result.outcome == gates.OUTCOME_FRICTION


def test_check_suite_default_minimum_is_the_single_constant_of_evidence():
    assert evidence.MIN_DIFF_COVERAGE == 80.0


def test_check_suite_data_has_the_figures_and_never_the_pytest_output():
    report = suite_report(diff=diff_coverage(85.0, changed_lines=8))

    result = gates.check_suite(report)

    assert result.data == {
        "status": GREEN,
        "lines_percent": 96.78,
        "branches_percent": 95.12,
        "diff_percent": 85.0,
        "changed_lines": 8,
        "new_failures": None,
        "previous_failures": None,
    }


def test_check_suite_data_without_measurements_has_none_values():
    result = gates.check_suite(suite_report(status=evidence.STATUS_NOT_MEASURED, reason="x", coverage=None))

    assert result.data == {
        "status": evidence.STATUS_NOT_MEASURED,
        "lines_percent": None,
        "branches_percent": None,
        "diff_percent": None,
        "changed_lines": None,
        "new_failures": None,
        "previous_failures": None,
    }


def test_check_suite_with_only_previous_failures_is_friction_that_names_them():
    result = gates.check_suite(red_report("t::a"), base=red_report("t::a"))

    assert result.outcome == gates.OUTCOME_FRICTION
    assert result.reasons == (gates.SUITE_PREVIOUS_FAILURES_MESSAGE.format(tests="t::a"),)
    assert "fallas previas, no atribuibles a la etapa" in result.reasons[0]


def test_check_suite_with_a_new_failure_returns_and_names_only_the_new_one():
    result = gates.check_suite(red_report("t::a", "t::b"), base=red_report("t::a"))

    assert result.outcome == gates.OUTCOME_RETURN
    assert result.reasons == (gates.SUITE_NEW_FAILURES_MESSAGE.format(tests="t::b"),)
    assert "t::a" not in result.reasons[0]


def test_check_suite_with_a_green_base_returns_the_failures_as_new():
    result = gates.check_suite(red_report("t::a"), base=suite_report(failures=()))

    assert result.outcome == gates.OUTCOME_RETURN
    assert result.reasons == (gates.SUITE_NEW_FAILURES_MESSAGE.format(tests="t::a"),)


INCOMPARABLE_BASES = {
    "not_measured": lambda: suite_report(status=evidence.STATUS_NOT_MEASURED, reason="x"),
    "no_list": lambda: suite_report(status=RED, failures=None),
    "no_base": lambda: None,
}


@pytest.mark.parametrize("make_base", INCOMPARABLE_BASES.values(), ids=INCOMPARABLE_BASES.keys())
def test_check_suite_without_a_comparable_base_keeps_the_red_message(make_base):
    result = gates.check_suite(red_report("t::a"), base=make_base())

    assert result.outcome == gates.OUTCOME_RETURN
    assert result.reasons == (gates.SUITE_RED_MESSAGE,)


def test_check_suite_with_an_unreadable_failure_list_in_head_keeps_the_red_message():
    result = gates.check_suite(suite_report(status=RED, failures=None), base=red_report("t::a"))

    assert result.outcome == gates.OUTCOME_RETURN
    assert result.reasons == (gates.SUITE_RED_MESSAGE,)


def test_check_suite_with_a_red_head_and_an_empty_failure_list_keeps_the_red_message():
    result = gates.check_suite(red_report(), base=red_report("t::a"))

    assert result.reasons == (gates.SUITE_RED_MESSAGE,)


def test_check_suite_green_head_passes_even_if_the_base_was_red():
    result = gates.check_suite(suite_report(failures=()), base=red_report("t::a"))

    assert result.outcome == gates.OUTCOME_PASS


def test_check_suite_data_has_the_counts_of_the_failures_and_never_their_text():
    result = gates.check_suite(red_report("t::a", "t::b", "t::c"), base=red_report("t::a"))

    assert result.data["new_failures"] == 2
    assert result.data["previous_failures"] == 1
    assert "t::a" not in str(result.data)


def test_check_suite_previous_failures_keep_the_low_diff_friction_too():
    result = gates.check_suite(
        suite_report(status=RED, failures=("t::a",), diff=diff_coverage(10.0)), base=red_report("t::a"),
    )

    assert result.outcome == gates.OUTCOME_FRICTION
    assert len(result.reasons) == 2


def test_check_suite_ids_with_line_breaks_stay_on_one_line():
    result = gates.check_suite(red_report("t::a\nforged"), base=suite_report(failures=()))

    assert "\n" not in result.reasons[0]


def test_check_suite_red_with_low_diff_still_returns_and_keeps_both_reasons():
    result = gates.check_suite(suite_report(status=evidence.STATUS_RED, diff=diff_coverage(10.0)))

    assert result.outcome == gates.OUTCOME_RETURN
    assert result.reasons[0] == gates.SUITE_RED_MESSAGE
    assert len(result.reasons) == 2


def test_record_gate_registers_the_suite_friction_as_passed():
    trace = FakeTrace()

    gates.record_gate(trace, gates.check_suite(suite_report(diff=diff_coverage(10.0))), None, 1)

    assert trace.calls[0]["name"] == gates.GATE_SUITE
    assert trace.calls[0]["passed"] is True


def test_suite_gate_messages_are_readable_spanish():
    red = gates.check_suite(suite_report(status=evidence.STATUS_RED))
    unmeasured = gates.check_suite(suite_report(status=evidence.STATUS_NOT_MEASURED, reason="tiempo agotado"))
    low = gates.check_suite(suite_report(diff=diff_coverage(50.0)))

    assert red.reasons == ("La suite falla en HEAD.",)
    assert unmeasured.reasons == ("La suite no se midió: tiempo agotado",)
    assert low.reasons == ("La cobertura sobre el diff es 50.0 %, menor que el mínimo de 80.0 %.",)
    assert "cobertura sobre el diff" in red.checked


# ---------------------------------------------------------------- phase_pairs


def pairs(commits, scope=STAGE_SCOPE, round_k=0):
    return gates.phase_pairs(commits, scope, round_k)


def test_phase_pairs_matches_red_with_green_and_collects_the_files_after_it():
    red_commit = red()
    green_commit = green()
    refactor = commit("3", "refactor(x-E1): 🔵 limpieza", ("src/b.py", "src/c.py"))

    result = pairs([red_commit, green_commit, refactor])

    assert result == [evidence.PhasePair(red_commit, green_commit, ("src/b.py", "src/c.py"))]


def test_phase_pairs_collects_the_files_of_every_later_commit_not_only_the_next():
    first = commit("3", "docs(x-E1): notas", ("README.md",))
    second = commit("4", "refactor(x-E1): 🔵 limpieza", ("src/b.py",))

    result = pairs([red(), green(), first, second])

    assert result[0].later_files == ("README.md", "src/b.py")


def test_phase_pairs_keeps_only_the_current_round():
    old_red = red(sha="1")
    old_green = green(sha="2")
    new_red = commit("3", "test(x-E1): 🔴 revisión 2: pruebas", ("tests/test_b.py",))
    new_green = commit("4", "fix(x-E1): 🟢 revisión 2: codigo", ("src/a.py",))
    later = commit("5", "refactor(x-E1): 🔵 revisión 2: limpieza", ("src/z.py",))

    result = pairs([old_red, old_green, new_red, new_green, later], round_k=2)

    assert result == [evidence.PhasePair(new_red, new_green, ("src/z.py",))]


def test_phase_pairs_red_without_green_has_no_green_and_no_later_files():
    only_red = red()

    result = pairs([only_red])

    assert result == [evidence.PhasePair(only_red, None, ())]


def test_phase_pairs_two_reds_share_the_same_green():
    first = red(sha="1")
    second = red(sha="2", files=("tests/test_b.py",))
    green_commit = green(sha="3")

    result = pairs([first, second, green_commit])

    assert [pair.red for pair in result] == [first, second]
    assert [pair.green for pair in result] == [green_commit, green_commit]


def test_phase_pairs_each_red_takes_the_first_green_after_it():
    first_red, first_green = red(sha="1"), green(sha="2")
    second_red, second_green = red(sha="3"), green(sha="4", kind="fix")

    result = pairs([first_red, first_green, second_red, second_green])

    assert [pair.green for pair in result] == [first_green, second_green]
    assert result[0].later_files == ("tests/test_a.py", "src/a.py")


def test_phase_pairs_ignores_a_characterization_test_without_the_red_mark():
    characterization = commit("1", "test(x-E1): caracterización", ("tests/test_a.py",))

    assert pairs([characterization, green()]) == []


def test_phase_pairs_ignores_commits_of_another_scope():
    other = red(scope="otro-E1")

    assert pairs([other, green(scope="otro-E1")]) == []


def test_phase_pairs_ignores_a_green_of_another_scope():
    red_commit = red()

    result = pairs([red_commit, green(scope="otro-E1")])

    assert result == [evidence.PhasePair(red_commit, None, ())]


def test_phase_pairs_ignores_a_green_of_another_round():
    red_commit = red()
    other_round = commit("2", "feat(x-E1): 🟢 revisión 1: codigo", ("src/a.py",))

    result = pairs([red_commit, other_round])

    assert result[0].green is None


def test_phase_pairs_works_in_the_direct_scope_and_with_no_commits():
    direct = "(x)"

    assert pairs([], scope=direct) == []
    assert len(pairs([red(scope="x"), green(scope="x")], scope=direct)) == 1


def test_phase_pairs_skips_a_commit_that_does_not_count_before_a_valid_red():
    other = commit("9", "docs(otro-E1): notas", ("README.md",))
    red_commit, green_commit = red(), green()

    result = pairs([other, red_commit, green_commit])

    assert result == [evidence.PhasePair(red_commit, green_commit, ())]


# ---------------------------------------------------------------- plan


def plan_gate(errors=(), blockers=(), tdd=True, critical=False, files=("a.py", "b.py")):
    return gates.check_plan(errors, blockers, tdd, critical, files)


def test_plan_gate_with_errors_returns_the_work_with_those_reasons():
    result = plan_gate(errors=("stage: falta", "id: distinto"), tdd=None, critical=None, files=())

    assert result.name == gates.GATE_PLAN
    assert result.outcome == gates.OUTCOME_RETURN
    assert result.reasons == ("stage: falta", "id: distinto")
    assert result.checked == gates.PLAN_CHECKED
    assert result.data["errors"] == 2


def test_plan_gate_with_blockers_fails_and_keeps_all_of_them_in_the_reason():
    result = plan_gate(blockers=("falta X", "decide Y"))

    assert result.outcome == gates.OUTCOME_FAIL
    assert len(result.reasons) == 1
    assert "falta X" in result.reasons[0]
    assert "decide Y" in result.reasons[0]
    assert result.reasons[0] == gates.PLAN_BLOCKED_MESSAGE.format(blockers=gates.REASON_SEPARATOR.join(["falta X", "decide Y"]))
    assert result.data["blockers"] == 2


def test_plan_gate_with_a_valid_plan_passes_with_figures_and_no_plan_text():
    result = plan_gate(tdd=True, critical=True)

    assert result.outcome == gates.OUTCOME_PASS
    assert result.reasons == ()
    assert result.data == {"errors": 0, "blockers": 0, "tdd": True, "critical": True, "files": 2}


def test_plan_gate_data_never_carries_the_text_of_the_plan():
    result = plan_gate(blockers=("secreto-del-plan",))

    assert "secreto-del-plan" not in repr(result.data)


def test_plan_gate_errors_win_over_blockers():
    result = plan_gate(errors=("mal",), blockers=("falta",))

    assert result.outcome == gates.OUTCOME_RETURN


@pytest.mark.parametrize("outcome", [gates.OUTCOME_RETURN, gates.OUTCOME_FAIL])
def test_plan_gate_is_recorded_as_not_passed_when_it_returns_or_fails(outcome):
    trace = FakeTrace()
    result = plan_gate(errors=("mal",)) if outcome == gates.OUTCOME_RETURN else plan_gate(blockers=("falta",))

    gates.record_gate(trace, result, None, None)

    assert trace.calls[0]["passed"] is False
    assert trace.calls[0]["name"] == gates.GATE_PLAN


def test_plan_gate_literal_contract():
    assert gates.GATE_PLAN == "plan"
    assert gates.PLAN_CHECKED == "forma, esquema, id, rama y bloqueos del plan"
    assert gates.PLAN_BLOCKED_MESSAGE == "El plan declara bloqueos: {blockers}"
    assert plan_gate(errors=("mal",)).checked == "forma, esquema, id, rama y bloqueos del plan"
    assert plan_gate(blockers=("falta",)).reasons == ("El plan declara bloqueos: falta",)
