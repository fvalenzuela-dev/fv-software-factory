"""Unit tests for the daily check cache of check_plugin_update."""

import json
import os
import stat
import tempfile

import pytest

from check_plugin_update import (
    CACHE_FILE_NAME,
    CHECK_INTERVAL_SECONDS,
    is_check_due,
    load_cache,
    save_cache,
)

NOW = 1_700_000_000


def write_cache_text(data_dir, text):
    """Write raw ``text`` as the cache file inside ``data_dir``."""
    (data_dir / CACHE_FILE_NAME).write_text(text, encoding="utf-8")


def test_is_check_due_when_there_is_no_cache():
    assert is_check_due(None, NOW) is True


def test_is_check_due_is_false_one_minute_before_the_interval():
    cache = {"checked_at": NOW - (CHECK_INTERVAL_SECONDS - 60), "remote_version": None}

    assert is_check_due(cache, NOW) is False


def test_is_check_due_is_true_at_exactly_the_interval():
    cache = {"checked_at": NOW - CHECK_INTERVAL_SECONDS, "remote_version": None}

    assert is_check_due(cache, NOW) is True


def test_is_check_due_is_true_after_the_interval():
    cache = {"checked_at": NOW - CHECK_INTERVAL_SECONDS - 1, "remote_version": "0.2.0"}

    assert is_check_due(cache, NOW) is True


def test_is_check_due_is_true_when_checked_at_is_in_the_future():
    cache = {"checked_at": NOW + 10, "remote_version": "0.2.0"}

    assert is_check_due(cache, NOW) is True


def test_is_check_due_is_false_when_checked_at_equals_now():
    cache = {"checked_at": NOW, "remote_version": None}

    assert is_check_due(cache, NOW) is False


def test_load_cache_returns_none_when_file_is_missing(tmp_path):
    assert load_cache(str(tmp_path)) is None


def test_load_cache_returns_none_when_directory_is_missing(tmp_path):
    assert load_cache(str(tmp_path / "missing")) is None


@pytest.mark.parametrize(
    "text",
    [
        "{not json",
        "",
        "[]",
        "null",
        '"text"',
        "{}",
        '{"checked_at": 1}',
        '{"remote_version": "0.2.0"}',
        '{"checked_at": "1", "remote_version": null}',
        '{"checked_at": null, "remote_version": null}',
        '{"checked_at": true, "remote_version": null}',
        '{"checked_at": 1, "remote_version": 2}',
        '{"checked_at": 1, "remote_version": ["0.2.0"]}',
        "[" * 100000,
        '{"checked_at": NaN, "remote_version": null}',
        '{"checked_at": Infinity, "remote_version": null}',
        '{"checked_at": -Infinity, "remote_version": null}',
    ],
)
def test_load_cache_returns_none_for_corrupt_or_malformed_content(tmp_path, text):
    write_cache_text(tmp_path, text)

    assert load_cache(str(tmp_path)) is None


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity"])
def test_check_is_due_when_cache_has_non_finite_timestamp(tmp_path, token):
    write_cache_text(tmp_path, '{"checked_at": %s, "remote_version": null}' % token)

    assert is_check_due(load_cache(str(tmp_path)), NOW) is True


def test_check_is_due_when_cache_has_huge_integer_timestamp(tmp_path):
    write_cache_text(tmp_path, '{"checked_at": 1' + "0" * 400 + ', "remote_version": null}')

    assert is_check_due(load_cache(str(tmp_path)), NOW) is True


@pytest.mark.parametrize("now", [NOW, float(NOW)])
def test_is_check_due_is_true_when_checked_at_is_a_huge_negative_integer(now):
    cache = {"checked_at": -(10**400), "remote_version": None}

    assert is_check_due(cache, now) is True


def test_load_cache_returns_none_for_non_utf8_file(tmp_path):
    (tmp_path / CACHE_FILE_NAME).write_bytes(b"\xff\xfe\x00")

    assert load_cache(str(tmp_path)) is None


def test_load_cache_returns_none_when_cache_path_is_a_directory(tmp_path):
    (tmp_path / CACHE_FILE_NAME).mkdir()

    assert load_cache(str(tmp_path)) is None


def test_load_cache_accepts_float_timestamp(tmp_path):
    write_cache_text(tmp_path, '{"checked_at": 12.5, "remote_version": "0.2.0"}')

    assert load_cache(str(tmp_path)) == {"checked_at": 12.5, "remote_version": "0.2.0"}


def test_save_cache_then_load_cache_keeps_remote_version(tmp_path):
    save_cache(str(tmp_path), NOW, "0.2.0")

    assert load_cache(str(tmp_path)) == {"checked_at": NOW, "remote_version": "0.2.0"}


def test_save_cache_then_load_cache_keeps_null_remote_version(tmp_path):
    save_cache(str(tmp_path), NOW, None)

    assert load_cache(str(tmp_path)) == {"checked_at": NOW, "remote_version": None}


def test_save_cache_creates_missing_directory(tmp_path):
    data_dir = tmp_path / "nested" / "data"

    save_cache(str(data_dir), NOW, "0.2.0")

    assert json.loads((data_dir / CACHE_FILE_NAME).read_text(encoding="utf-8")) == {
        "checked_at": NOW,
        "remote_version": "0.2.0",
    }


def test_save_cache_overwrites_previous_content_and_leaves_no_temp_files(tmp_path):
    save_cache(str(tmp_path), NOW, "0.2.0")

    save_cache(str(tmp_path), NOW + 5, None)

    assert load_cache(str(tmp_path)) == {"checked_at": NOW + 5, "remote_version": None}
    assert os.listdir(tmp_path) == [CACHE_FILE_NAME]


def test_save_cache_uses_os_replace_for_atomic_write(tmp_path, monkeypatch):
    replaced = []
    real_replace = os.replace

    def spy_replace(source, destination):
        replaced.append((source, destination))
        real_replace(source, destination)

    monkeypatch.setattr(os, "replace", spy_replace)

    save_cache(str(tmp_path), NOW, "0.2.0")

    assert len(replaced) == 1
    assert replaced[0][0] != replaced[0][1]
    assert replaced[0][1] == str(tmp_path / CACHE_FILE_NAME)


def test_save_cache_does_not_raise_when_temp_file_cannot_be_created(tmp_path, monkeypatch):
    def failing_mkstemp(*args, **kwargs):
        raise OSError("mkstemp failed")

    monkeypatch.setattr(tempfile, "mkstemp", failing_mkstemp)

    save_cache(str(tmp_path), NOW, "0.2.0")

    assert os.listdir(tmp_path) == []


def test_save_cache_does_not_raise_when_cleanup_remove_fails(tmp_path, monkeypatch):
    def failing_replace(source, destination):
        raise OSError("replace failed")

    def failing_remove(path):
        raise OSError("remove failed")

    monkeypatch.setattr(os, "replace", failing_replace)
    monkeypatch.setattr(os, "remove", failing_remove)

    save_cache(str(tmp_path), NOW, "0.2.0")

    assert load_cache(str(tmp_path)) is None


def test_save_cache_closes_descriptor_when_fdopen_fails(tmp_path, monkeypatch):
    closed = []
    real_close = os.close

    def failing_fdopen(descriptor, *args, **kwargs):
        raise OSError("fdopen failed")

    def spy_close(descriptor):
        closed.append(descriptor)
        real_close(descriptor)

    monkeypatch.setattr(os, "fdopen", failing_fdopen)
    monkeypatch.setattr(os, "close", spy_close)

    save_cache(str(tmp_path), NOW, "0.2.0")

    assert len(closed) == 1
    assert os.listdir(tmp_path) == []


@pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="POSIX permissions are not enforced for root or on Windows",
)
def test_save_cache_does_not_raise_when_directory_is_read_only(tmp_path):
    data_dir = tmp_path / "readonly"
    data_dir.mkdir()
    data_dir.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        save_cache(str(data_dir), NOW, "0.2.0")
        remaining = os.listdir(data_dir)
    finally:
        data_dir.chmod(stat.S_IRWXU)

    assert remaining == []


def test_save_cache_does_not_raise_when_data_dir_is_a_file(tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")

    save_cache(str(blocker), NOW, "0.2.0")

    assert blocker.read_text(encoding="utf-8") == "x"


def test_save_cache_removes_temp_file_when_replace_fails(tmp_path, monkeypatch):
    def failing_replace(source, destination):
        raise OSError("replace failed")

    monkeypatch.setattr(os, "replace", failing_replace)

    save_cache(str(tmp_path), NOW, "0.2.0")

    assert os.listdir(tmp_path) == []


def test_save_cache_does_not_raise_for_unserializable_value(tmp_path):
    save_cache(str(tmp_path), NOW, object())

    assert os.listdir(tmp_path) == []
