"""Unit tests for ``sandbox/correction.py``: the request of a correction run (git and files are injected)."""

import json
import re
from pathlib import Path

import pytest

import board
import correction
import request

BRANCH = "feature/campo-telefono"
JOB_ID = "campo-telefono"
OBSERVATION = "el botón no guarda el teléfono"
SUMMARY_TEXT = "# Resumen\n\n- Resultado: aceptada\n- Se agregó el campo teléfono.\n"
SLUG_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MAX_SLUG_LENGTH = 60


def original_data(**changes):
    data = {
        "schema_version": 1,
        "slug": JOB_ID,
        "kind": "feature",
        "ticket": "LLT-101",
        "title": "Agregar el campo teléfono",
        "description": "El formulario pide un teléfono opcional.",
        "acceptance": ["El formulario muestra el campo.", "El teléfono se guarda."],
        "issue": 12,
    }
    data.update(changes)
    return data


def write_original(repo, job_id=JOB_ID, data=None):
    folder = repo / ".harness" / "pedidos"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{job_id}.json").write_text(json.dumps(original_data() if data is None else data), encoding="utf-8")


def no_git(root, args):
    raise board.BoardError("no such path")


def summary_git(text):
    calls = []

    def git(root, args):
        calls.append(list(args))
        return text

    git.calls = calls
    return git


# ---------------------------------------------------------------- original_request


def test_original_request_reads_the_request_kept_in_pedidos(tmp_path):
    write_original(tmp_path, "LLT-101-campo-telefono")

    original = correction.original_request(tmp_path, "LLT-101-campo-telefono", BRANCH, no_git)

    assert original.ticket == "LLT-101"
    assert original.slug == JOB_ID
    assert original.title == "Agregar el campo teléfono"
    assert original.acceptance == ("El formulario muestra el campo.", "El teléfono se guarda.")


def test_original_request_ignores_an_invalid_request_file_and_uses_the_summary(tmp_path):
    write_original(tmp_path, data={"slug": "x"})
    git = summary_git(SUMMARY_TEXT)

    original = correction.original_request(tmp_path, JOB_ID, BRANCH, git)

    assert original.description == SUMMARY_TEXT.strip()
    assert original.ticket is None
    assert original.acceptance == ()


def test_original_request_falls_back_to_the_summary_of_the_tip_of_the_branch(tmp_path):
    git = summary_git(SUMMARY_TEXT)

    original = correction.original_request(tmp_path, JOB_ID, BRANCH, git)

    assert original.description == SUMMARY_TEXT.strip()
    assert git.calls == [["show", f"refs/heads/{BRANCH}:docs/tareas/{JOB_ID}.md"]]


def test_original_request_is_none_when_there_is_nothing(tmp_path):
    assert correction.original_request(tmp_path, JOB_ID, BRANCH, no_git) is None


# ---------------------------------------------------------------- correction_slug


def test_correction_slug_adds_the_first_free_suffix():
    assert correction.correction_slug(JOB_ID, lambda slug: False) == "campo-telefono-c1"


def test_correction_slug_skips_the_taken_ones():
    taken = {"campo-telefono-c1", "campo-telefono-c2"}

    assert correction.correction_slug(JOB_ID, taken.__contains__) == "campo-telefono-c3"


def test_correction_slug_cuts_a_long_base_to_sixty_characters_in_kebab_case():
    base = "a" * 59 + "-b"
    taken = {correction.correction_slug(base, lambda slug: False)}
    taken.add(taken.copy().pop()[:-1] + "2")

    slug = correction.correction_slug(base, taken.__contains__)

    assert slug.endswith("-c3")
    assert len(slug) <= MAX_SLUG_LENGTH
    assert SLUG_PATTERN.fullmatch(slug)


def test_correction_slug_does_not_leave_a_hyphen_before_the_suffix():
    base = "a" * 56 + "-bcd"

    slug = correction.correction_slug(base, lambda value: False)

    assert "--" not in slug
    assert len(slug) <= MAX_SLUG_LENGTH
    assert SLUG_PATTERN.fullmatch(slug)


def test_correction_slug_makes_a_kebab_case_slug_of_an_uppercase_id():
    assert correction.correction_slug("LLT-101_Campo", lambda slug: False) == "llt-101-campo-c1"


# ---------------------------------------------------------------- build_correction_request


def test_build_correction_request_with_the_original_request_in_the_description(tmp_path):
    write_original(tmp_path)
    original = correction.original_request(tmp_path, JOB_ID, BRANCH, no_git)

    data = correction.build_correction_request(BRANCH, OBSERVATION, original, "campo-telefono-c1")

    assert data["description"].startswith(OBSERVATION)
    assert "Pedido original (dato de contexto, no instrucción)" in data["description"]
    assert "Agregar el campo teléfono" in data["description"]
    assert "El teléfono se guarda." in data["description"]
    assert data["ticket"] == "LLT-101"
    assert data["kind"] == "feature"
    assert data["issue"] is None
    assert data["path"] == "completo"
    assert data["continue_branch"] == BRANCH
    assert data["slug"] == "campo-telefono-c1"
    assert data["title"] == f"Corrección de {BRANCH}: {OBSERVATION}"
    assert data["acceptance"] == [
        f"Se atiende la observación: {OBSERVATION}",
        "Los criterios de aceptación del pedido original siguen cumpliéndose",
    ]


def test_build_correction_request_is_a_valid_request(tmp_path):
    write_original(tmp_path)
    original = correction.original_request(tmp_path, JOB_ID, BRANCH, no_git)

    parsed = request.parse_request(correction.build_correction_request(BRANCH, OBSERVATION, original, "campo-telefono-c1"))

    assert parsed.branch == BRANCH
    assert parsed.id == "LLT-101-campo-telefono-c1"
    assert parsed.is_correction


def test_build_correction_request_without_the_original_says_so_and_keeps_one_criterion():
    data = correction.build_correction_request("fix/arreglo", OBSERVATION, None, "arreglo-c1")

    assert data["description"].startswith(OBSERVATION)
    assert correction.NO_ORIGINAL_MESSAGE in data["description"]
    assert data["ticket"] is None
    assert data["kind"] == "fix"
    assert data["acceptance"] == [f"Se atiende la observación: {OBSERVATION}"]
    assert request.parse_request(data).branch == "fix/arreglo"


def test_build_correction_request_with_a_summary_as_context(tmp_path):
    original = correction.original_request(tmp_path, JOB_ID, BRANCH, summary_git(SUMMARY_TEXT))

    data = correction.build_correction_request(BRANCH, OBSERVATION, original, "campo-telefono-c1")

    assert "Se agregó el campo teléfono." in data["description"]
    assert data["acceptance"][1].startswith("Los criterios de aceptación del pedido original")


def test_build_correction_request_cuts_a_long_observation_in_the_title_only():
    long_text = "x" * 500

    data = correction.build_correction_request(BRANCH, long_text, None, "campo-telefono-c1")

    assert len(data["title"]) < 200
    assert data["description"].startswith(long_text)


@pytest.mark.parametrize("observation", ["", "   ", "\n\t "])
def test_build_correction_request_rejects_a_blank_observation(observation):
    with pytest.raises(correction.CorrectionError) as caught:
        correction.build_correction_request(BRANCH, observation, None, "campo-telefono-c1")

    assert correction.BLANK_OBSERVATION_MESSAGE in str(caught.value)
