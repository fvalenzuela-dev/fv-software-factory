"""Unit tests for ``backlog.py``, the reader and marker of ``.harness/backlog.md``.

Every test runs ``backlog.main`` against a temporary project folder. ``next`` must
report the first pending item (exit ``0``) or exit ``3`` when there is none, and
``mark`` must change only the checkbox of one line, leaving every other byte as is.
"""

import backlog
import pytest

SUCCESS_EXIT_CODE = 0
INVALID_USAGE_EXIT_CODE = 2
EMPTY_EXIT_CODE = 3
JOB_ID = "fabrica-visual"
OTHER_JOB_ID = "otro-trabajo"
NO_PENDING_MESSAGE = "no hay ítems pendientes"
MIXED_BACKLOG = (
    "# Cola\n"
    "- [x] listo — job-0\n"
    "- [~] en curso — job-1\n"
    "- [ ] primero pendiente\n"
    "- [ ] segundo pendiente\n"
)
NO_PENDING_BACKLOG = "- [x] listo\n- [~] en curso — job-1\n"
BYTE_EXACT_BACKLOG = "título ñ\r\n\r\n- [ ] uno\r\n  * [~] dos — job-1\r\ntexto suelto\r\n- [ ] tres"


def backlog_path(root):
    return root / ".harness" / "backlog.md"


def write_backlog(root, content):
    backlog_path(root).parent.mkdir(exist_ok=True)
    backlog_path(root).write_bytes(content.encode("utf-8"))


def read_backlog(root):
    return backlog_path(root).read_bytes().decode("utf-8")


def run_backlog(root, *args):
    """Run ``backlog.main`` for ``root`` and return its exit code."""
    return backlog.main(["--root", str(root), *args])


def mark(root, line, status, job_id=JOB_ID):
    return run_backlog(root, "mark", "--line", str(line), "--status", status, "--id", job_id)


def mark_by_id(root, status, job_id):
    """Mark by job id, without ``--line``."""
    return run_backlog(root, "mark", "--status", status, "--id", job_id)


def test_next_returns_the_first_pending_item_with_its_line_number(tmp_path, capsys):
    write_backlog(tmp_path, MIXED_BACKLOG)

    exit_code = run_backlog(tmp_path, "next")

    assert exit_code == SUCCESS_EXIT_CODE
    assert capsys.readouterr().out.splitlines() == ["4: primero pendiente"]


def test_next_does_not_modify_the_backlog(tmp_path):
    write_backlog(tmp_path, MIXED_BACKLOG)

    exit_code = run_backlog(tmp_path, "next")

    assert exit_code == SUCCESS_EXIT_CODE
    assert read_backlog(tmp_path) == MIXED_BACKLOG


def test_next_without_pending_items_exits_3_with_a_message(tmp_path, capsys):
    write_backlog(tmp_path, NO_PENDING_BACKLOG)

    exit_code = run_backlog(tmp_path, "next")

    assert exit_code == EMPTY_EXIT_CODE
    assert NO_PENDING_MESSAGE in capsys.readouterr().out
    assert read_backlog(tmp_path) == NO_PENDING_BACKLOG


def test_next_creates_a_missing_backlog_with_header_and_commented_example(tmp_path, capsys):
    exit_code = run_backlog(tmp_path, "next")

    created = read_backlog(tmp_path)
    assert exit_code == EMPTY_EXIT_CODE
    assert NO_PENDING_MESSAGE in capsys.readouterr().out
    assert created.startswith("# ")
    assert "<!--" in created and "-->" in created
    assert "- [ ]" in created


def test_next_on_the_created_backlog_still_finds_no_item_and_keeps_it(tmp_path):
    run_backlog(tmp_path, "next")
    created = read_backlog(tmp_path)

    exit_code = run_backlog(tmp_path, "next")

    assert exit_code == EMPTY_EXIT_CODE
    assert read_backlog(tmp_path) == created


def test_next_excludes_the_harness_folder_from_git_when_it_creates_the_backlog(tmp_path):
    (tmp_path / ".git").mkdir()

    exit_code = run_backlog(tmp_path, "next")

    exclude = (tmp_path / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert exit_code == EMPTY_EXIT_CODE
    assert exclude.splitlines().count(".harness/") == 1


def test_next_excludes_the_harness_folder_from_git_for_an_existing_backlog(tmp_path):
    (tmp_path / ".git").mkdir()
    write_backlog(tmp_path, MIXED_BACKLOG)

    first_exit_code = run_backlog(tmp_path, "next")
    second_exit_code = run_backlog(tmp_path, "next")

    exclude = (tmp_path / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert (first_exit_code, second_exit_code) == (SUCCESS_EXIT_CODE, SUCCESS_EXIT_CODE)
    assert exclude.splitlines().count(".harness/") == 1


@pytest.mark.parametrize("line", ["  - [ ] con sangría", "\t- [ ] con tabulación", "* [ ] con asterisco", "   *   [ ]   espacios"])
def test_next_recognizes_indented_and_asterisk_items(tmp_path, capsys, line):
    write_backlog(tmp_path, "# Cola\n" + line + "\n")

    exit_code = run_backlog(tmp_path, "next")

    assert exit_code == SUCCESS_EXIT_CODE
    assert capsys.readouterr().out.startswith("2: ")


def test_next_trims_the_checkbox_spacing_from_the_item_text(tmp_path, capsys):
    write_backlog(tmp_path, "   *   [ ]   texto con espacios   \n")

    exit_code = run_backlog(tmp_path, "next")

    assert exit_code == SUCCESS_EXIT_CODE
    assert capsys.readouterr().out.splitlines() == ["1: texto con espacios"]


@pytest.mark.parametrize(
    "line",
    ["texto con [ ] en medio", "- texto [ ] después del guion", "[ ] sin viñeta", "-[ ] sin espacio", "- [ ]", "- [ ]   ", "<!-- - [ ] ejemplo -->", "- [X] mayúscula"],
)
def test_next_ignores_lines_that_are_not_pending_items(tmp_path, capsys, line):
    write_backlog(tmp_path, line + "\n")

    exit_code = run_backlog(tmp_path, "next")

    assert exit_code == EMPTY_EXIT_CODE
    assert NO_PENDING_MESSAGE in capsys.readouterr().out


def test_next_reports_the_text_without_the_carriage_return_of_windows_files(tmp_path, capsys):
    write_backlog(tmp_path, "# Cola\r\n- [ ] item\r\n")

    exit_code = run_backlog(tmp_path, "next")

    assert exit_code == SUCCESS_EXIT_CODE
    assert capsys.readouterr().out.splitlines() == ["2: item"]


def test_mark_in_progress_changes_the_box_and_appends_the_job_id(tmp_path):
    write_backlog(tmp_path, MIXED_BACKLOG)

    exit_code = mark(tmp_path, 4, "in_progress")

    assert exit_code == SUCCESS_EXIT_CODE
    assert read_backlog(tmp_path) == MIXED_BACKLOG.replace(
        "- [ ] primero pendiente", "- [~] primero pendiente — %s" % JOB_ID
    )


def test_next_skips_an_item_after_it_is_marked_in_progress(tmp_path, capsys):
    write_backlog(tmp_path, MIXED_BACKLOG)
    mark(tmp_path, 4, "in_progress")

    exit_code = run_backlog(tmp_path, "next")

    assert exit_code == SUCCESS_EXIT_CODE
    assert capsys.readouterr().out.splitlines() == ["5: segundo pendiente"]


def test_mark_done_changes_the_box_and_keeps_a_single_job_id(tmp_path):
    write_backlog(tmp_path, MIXED_BACKLOG)

    exit_code = mark(tmp_path, 3, "done", "job-1")

    assert exit_code == SUCCESS_EXIT_CODE
    assert read_backlog(tmp_path) == MIXED_BACKLOG.replace("- [~] en curso — job-1", "- [x] en curso — job-1")


def test_mark_done_rejects_a_line_that_does_not_end_with_the_job_id(tmp_path, capsys):
    write_backlog(tmp_path, MIXED_BACKLOG)

    exit_code = mark(tmp_path, 3, "done", OTHER_JOB_ID)

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert OTHER_JOB_ID in capsys.readouterr().err
    assert read_backlog(tmp_path) == MIXED_BACKLOG


def test_mark_done_does_not_close_the_in_progress_item_of_another_job(tmp_path, capsys):
    other_backlog = "- [~] Otro trabajo — otro-id\n- [~] Mi trabajo — mi-tarea\n"
    write_backlog(tmp_path, other_backlog)

    exit_code = mark(tmp_path, 1, "done", "mi-tarea")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "mi-tarea" in capsys.readouterr().err
    assert read_backlog(tmp_path) == other_backlog


def test_mark_done_without_a_line_finds_the_in_progress_item_that_ends_with_the_job_id(tmp_path):
    write_backlog(tmp_path, MIXED_BACKLOG)

    exit_code = mark_by_id(tmp_path, "done", "job-1")

    assert exit_code == SUCCESS_EXIT_CODE
    assert read_backlog(tmp_path) == MIXED_BACKLOG.replace("- [~] en curso — job-1", "- [x] en curso — job-1")


def test_mark_done_without_a_line_picks_the_right_item_among_several_in_progress(tmp_path):
    several = "- [~] uno — job-a\n- [~] dos — job-b\n"
    write_backlog(tmp_path, several)

    exit_code = mark_by_id(tmp_path, "done", "job-b")

    assert exit_code == SUCCESS_EXIT_CODE
    assert read_backlog(tmp_path) == "- [~] uno — job-a\n- [x] dos — job-b\n"


def test_mark_done_without_a_line_fails_when_no_in_progress_item_ends_with_the_job_id(tmp_path, capsys):
    write_backlog(tmp_path, MIXED_BACKLOG)

    exit_code = mark_by_id(tmp_path, "done", OTHER_JOB_ID)

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert OTHER_JOB_ID in capsys.readouterr().err
    assert read_backlog(tmp_path) == MIXED_BACKLOG


def test_mark_done_without_a_line_fails_when_several_items_end_with_the_job_id(tmp_path, capsys):
    duplicated = "- [~] uno — job-a\n- [~] dos — job-a\n"
    write_backlog(tmp_path, duplicated)

    exit_code = mark_by_id(tmp_path, "done", "job-a")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "job-a" in capsys.readouterr().err
    assert read_backlog(tmp_path) == duplicated


def test_mark_in_progress_without_a_line_fails(tmp_path, capsys):
    write_backlog(tmp_path, MIXED_BACKLOG)

    exit_code = mark_by_id(tmp_path, "in_progress", JOB_ID)

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "--line" in capsys.readouterr().err
    assert read_backlog(tmp_path) == MIXED_BACKLOG


@pytest.mark.parametrize("job_id", ["", " ", "dos palabras", "salto\nde línea", "tab\tulador", "nulo\x00", "ctrl\x1b[0m", "fin\n", "..", ".", "../x", "a/b", "a\\b"])
@pytest.mark.parametrize("status", ["in_progress", "done"])
def test_mark_rejects_a_job_id_with_blanks_or_control_characters(tmp_path, capsys, status, job_id):
    write_backlog(tmp_path, "- [ ] pendiente\n- [~] en curso — x\n")
    expected = read_backlog(tmp_path)
    line = 1 if status == "in_progress" else 2

    exit_code = mark(tmp_path, line, status, job_id)

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "--id" in capsys.readouterr().err
    assert read_backlog(tmp_path) == expected


def test_next_fails_with_a_message_when_the_git_exclude_cannot_be_written(tmp_path, capsys):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "info").write_text("not a folder", encoding="utf-8")
    write_backlog(tmp_path, MIXED_BACKLOG)

    exit_code = run_backlog(tmp_path, "next")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    error = capsys.readouterr().err
    assert "No se pudo escribir" in error
    assert str(tmp_path / ".git" / "info" / "exclude") in error
    assert "backlog.md" not in error
    assert read_backlog(tmp_path) == MIXED_BACKLOG


def test_mark_keeps_the_indentation_and_asterisk_of_the_item(tmp_path):
    write_backlog(tmp_path, "  * [ ] anidado\n")

    exit_code = mark(tmp_path, 1, "in_progress")

    assert exit_code == SUCCESS_EXIT_CODE
    assert read_backlog(tmp_path) == "  * [~] anidado — %s\n" % JOB_ID


def test_mark_leaves_the_rest_of_the_file_identical_byte_for_byte(tmp_path):
    write_backlog(tmp_path, BYTE_EXACT_BACKLOG)

    exit_code = mark(tmp_path, 6, "in_progress")

    assert exit_code == SUCCESS_EXIT_CODE
    assert read_backlog(tmp_path) == BYTE_EXACT_BACKLOG.replace("- [ ] tres", "- [~] tres — %s" % JOB_ID)


def test_mark_keeps_the_carriage_return_of_the_marked_line(tmp_path):
    write_backlog(tmp_path, BYTE_EXACT_BACKLOG)

    exit_code = mark(tmp_path, 3, "in_progress")

    assert exit_code == SUCCESS_EXIT_CODE
    assert read_backlog(tmp_path) == BYTE_EXACT_BACKLOG.replace("- [ ] uno\r\n", "- [~] uno — %s\r\n" % JOB_ID)


@pytest.mark.parametrize(
    ("line", "status"),
    [
        (1, "in_progress"),
        (2, "in_progress"),
        (3, "in_progress"),
        (4, "done"),
        (2, "done"),
        (6, "in_progress"),
        (0, "in_progress"),
        (-1, "in_progress"),
        (99, "done"),
    ],
)
def test_mark_rejects_invalid_lines_and_leaves_the_file_unchanged(tmp_path, capsys, line, status):
    write_backlog(tmp_path, MIXED_BACKLOG)

    exit_code = mark(tmp_path, line, status)

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert str(line) in capsys.readouterr().err
    assert read_backlog(tmp_path) == MIXED_BACKLOG


def test_mark_with_an_unknown_status_fails_and_leaves_the_file_unchanged(tmp_path, capsys):
    write_backlog(tmp_path, MIXED_BACKLOG)

    exit_code = mark(tmp_path, 4, "finished")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "finished" in capsys.readouterr().err
    assert read_backlog(tmp_path) == MIXED_BACKLOG


def test_mark_without_a_backlog_fails_without_creating_it(tmp_path, capsys):
    exit_code = mark(tmp_path, 1, "in_progress")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "backlog.md" in capsys.readouterr().err
    assert not backlog_path(tmp_path).exists()


def test_mark_without_required_options_fails(tmp_path, capsys):
    write_backlog(tmp_path, MIXED_BACKLOG)

    exit_code = run_backlog(tmp_path, "mark", "--line", "4")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "--status" in capsys.readouterr().err
    assert read_backlog(tmp_path) == MIXED_BACKLOG


def test_mark_with_a_non_numeric_line_fails(tmp_path, capsys):
    write_backlog(tmp_path, MIXED_BACKLOG)

    exit_code = run_backlog(tmp_path, "mark", "--line", "abc", "--status", "done", "--id", JOB_ID)

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "--line" in capsys.readouterr().err
    assert read_backlog(tmp_path) == MIXED_BACKLOG


def test_next_and_mark_fail_on_a_backlog_that_is_not_utf8(tmp_path, capsys):
    backlog_path(tmp_path).parent.mkdir()
    invalid_bytes = b"- [ ] \xff\xfe\n"
    backlog_path(tmp_path).write_bytes(invalid_bytes)

    next_exit_code = run_backlog(tmp_path, "next")
    mark_exit_code = mark(tmp_path, 1, "in_progress")

    assert (next_exit_code, mark_exit_code) == (INVALID_USAGE_EXIT_CODE, INVALID_USAGE_EXIT_CODE)
    assert "UTF-8" in capsys.readouterr().err
    assert backlog_path(tmp_path).read_bytes() == invalid_bytes


def test_next_fails_when_the_backlog_path_is_a_folder(tmp_path, capsys):
    backlog_path(tmp_path).mkdir(parents=True)

    exit_code = run_backlog(tmp_path, "next")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "backlog.md" in capsys.readouterr().err


def mark_done_either_way(root, job_id, line):
    """Close ``line`` with ``--line`` or by id alone, as the two ways to call ``mark``."""
    if line is None:
        return mark_by_id(root, "done", job_id)
    return mark(root, line, "done", job_id)


@pytest.mark.parametrize("line", [1, None])
@pytest.mark.parametrize(
    "content",
    [
        "- [~] algo — otra-tarea\n",
        "- [~] algo — tarea y más texto\n",
        "- [~] algo —tarea\n",
        "- [~] algo - tarea\n",
        "- [~] algo — TAREA\n",
    ],
)
def test_mark_done_requires_the_exact_suffix_at_the_end_of_the_item_text(tmp_path, capsys, content, line):
    write_backlog(tmp_path, content)

    exit_code = mark_done_either_way(tmp_path, "tarea", line)

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "tarea" in capsys.readouterr().err
    assert read_backlog(tmp_path) == content


@pytest.mark.parametrize("line", [1, None])
def test_mark_done_ignores_trailing_spaces_after_the_suffix(tmp_path, line):
    write_backlog(tmp_path, "- [~] algo — tarea   \n")

    exit_code = mark_done_either_way(tmp_path, "tarea", line)

    assert exit_code == SUCCESS_EXIT_CODE
    assert read_backlog(tmp_path) == "- [x] algo — tarea   \n"


def test_mark_done_without_a_line_closes_only_the_in_progress_item_among_other_boxes(tmp_path):
    content = "- [ ] x — ID\n- [x] y — ID\n- [~] z — ID\n"
    write_backlog(tmp_path, content)

    exit_code = mark_by_id(tmp_path, "done", "ID")

    assert exit_code == SUCCESS_EXIT_CODE
    assert read_backlog(tmp_path) == "- [ ] x — ID\n- [x] y — ID\n- [x] z — ID\n"


@pytest.mark.parametrize("content", ["- [ ] x — ID\n", "- [x] y — ID\n", "- [ ] x — ID\n- [x] y — ID\n"])
def test_mark_done_without_a_line_fails_when_the_matching_items_are_not_in_progress(tmp_path, capsys, content):
    write_backlog(tmp_path, content)

    exit_code = mark_by_id(tmp_path, "done", "ID")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "no hay ningún ítem [~]" in capsys.readouterr().err
    assert read_backlog(tmp_path) == content


def test_mark_in_progress_does_not_repeat_a_job_id_the_item_already_ends_with(tmp_path):
    write_backlog(tmp_path, "- [ ] algo — %s\n" % JOB_ID)

    exit_code = mark(tmp_path, 1, "in_progress")

    assert exit_code == SUCCESS_EXIT_CODE
    assert read_backlog(tmp_path) == "- [~] algo — %s\n" % JOB_ID


@pytest.mark.parametrize("status", ["in_progress", "done"])
def test_mark_rejects_a_line_with_a_checkbox_in_the_middle_that_is_not_an_item(tmp_path, capsys, status):
    content = "texto con [ ] en medio — %s\n" % JOB_ID
    write_backlog(tmp_path, content)

    exit_code = mark(tmp_path, 1, status)

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "no es un ítem" in capsys.readouterr().err
    assert read_backlog(tmp_path) == content
