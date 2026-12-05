"""Unit tests for the version logic of check_plugin_update."""

import json

import pytest

from check_plugin_update import is_newer, parse_version, read_installed_version


@pytest.mark.parametrize(
    "text, expected",
    [
        ("0.1.0", (0, 1, 0)),
        ("0.10.0", (0, 10, 0)),
        ("12.345.6789", (12, 345, 6789)),
    ],
)
def test_parse_version_returns_integer_tuple_for_valid_text(text, expected):
    assert parse_version(text) == expected


@pytest.mark.parametrize(
    "text",
    ["", None, "1.0", "1.0.0.0", "v1.0.0", "1.a.0", "1.0.0-beta", 1, 1.0, "1.0.0\n", " 1.0.0"],
)
def test_parse_version_returns_none_for_invalid_input(text):
    assert parse_version(text) is None


def test_parse_version_accepts_components_of_nine_digits():
    assert parse_version("999999999.0.1") == (999999999, 0, 1)


def test_parse_version_returns_none_for_component_of_ten_digits():
    assert parse_version("1" + "0" * 9 + ".0.0") is None


def test_parse_version_returns_none_for_component_of_five_thousand_digits():
    assert parse_version("1" * 5000 + ".0.0") is None


@pytest.mark.parametrize(
    "remote, installed",
    [("0.10.0", "0.9.0"), ("1.0.0", "0.99.99"), ("0.1.1", "0.1.0"), ("2.0.0", "1.9.9")],
)
def test_is_newer_is_true_when_remote_is_greater(remote, installed):
    assert is_newer(remote, installed) is True


@pytest.mark.parametrize(
    "remote, installed",
    [("0.1.0", "0.1.0"), ("0.9.0", "0.10.0"), ("0.99.99", "1.0.0")],
)
def test_is_newer_is_false_when_equal_or_lower(remote, installed):
    assert is_newer(remote, installed) is False


@pytest.mark.parametrize(
    "remote, installed",
    [("bad", "0.1.0"), ("0.2.0", "bad"), (None, "0.1.0"), ("0.2.0", None)],
)
def test_is_newer_is_false_when_any_version_is_invalid(remote, installed):
    assert is_newer(remote, installed) is False


def write_manifest(plugin_root, content):
    """Create ``.claude-plugin/plugin.json`` under ``plugin_root`` with ``content``."""
    manifest_dir = plugin_root / ".claude-plugin"
    manifest_dir.mkdir()
    (manifest_dir / "plugin.json").write_text(content, encoding="utf-8")


def test_read_installed_version_returns_version_from_manifest(tmp_path):
    write_manifest(tmp_path, json.dumps({"name": "harness", "version": "0.1.0"}))

    assert read_installed_version(str(tmp_path)) == "0.1.0"


def test_read_installed_version_returns_none_when_manifest_is_missing(tmp_path):
    assert read_installed_version(str(tmp_path)) is None


def test_read_installed_version_returns_none_when_json_is_broken(tmp_path):
    write_manifest(tmp_path, "{not json")

    assert read_installed_version(str(tmp_path)) is None


def test_read_installed_version_returns_none_when_json_is_not_an_object(tmp_path):
    write_manifest(tmp_path, "[1, 2]")

    assert read_installed_version(str(tmp_path)) is None


def test_read_installed_version_returns_none_when_version_key_is_missing(tmp_path):
    write_manifest(tmp_path, json.dumps({"name": "harness"}))

    assert read_installed_version(str(tmp_path)) is None


@pytest.mark.parametrize("version", ["1.0", 5, None, "1.0.0-beta"])
def test_read_installed_version_returns_none_when_version_is_invalid(tmp_path, version):
    write_manifest(tmp_path, json.dumps({"version": version}))

    assert read_installed_version(str(tmp_path)) is None
