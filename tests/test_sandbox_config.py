"""Unit tests for the sandbox configuration and its validation."""

import math
from pathlib import Path
from typing import Tuple

import pytest

import sandbox_config


@pytest.fixture
def dirs(tmp_path: Path) -> Tuple[Path, Path]:
    """Create an existing host repo directory and plugin snapshot directory."""
    repo = tmp_path / "repo"
    snapshot = tmp_path / "plugin"
    repo.mkdir()
    snapshot.mkdir()
    return repo, snapshot


def make_config(dirs: Tuple[Path, Path], **overrides) -> "sandbox_config.SandboxConfig":
    """Build a config over ``dirs`` with optional field overrides."""
    repo, snapshot = dirs
    return sandbox_config.SandboxConfig(
        repo_path=repo, plugin_snapshot=snapshot, **overrides
    )


def test_defaults_match_provisional_limits(dirs):
    config = make_config(dirs)

    assert config.cpus == 2
    assert config.memory == "4g"
    assert config.timeout_s == 600
    assert config.budget_usd == 0.5
    assert config.viewer_port is None


def test_default_rescue_dir_is_under_repo_harness(dirs):
    config = make_config(dirs)

    assert config.rescue_dir == dirs[0] / ".harness" / "corridas"


def test_explicit_rescue_dir_is_kept(dirs, tmp_path):
    rescue = tmp_path / "rescue"

    config = make_config(dirs, rescue_dir=rescue)

    assert config.rescue_dir == rescue


@pytest.mark.parametrize("cpus", [0, -1, -0.5, 9, 100])
def test_invalid_cpus_raise(dirs, cpus):
    with pytest.raises(ValueError, match="cpus"):
        make_config(dirs, cpus=cpus)


@pytest.mark.parametrize("cpus", [0.5, 1, 8])
def test_valid_cpus_accepted(dirs, cpus):
    assert make_config(dirs, cpus=cpus).cpus == cpus


@pytest.mark.parametrize("memory", ["4gb", "-1g", "", "g", "0g", "4", "4.5g", "4g "])
def test_invalid_memory_raises(dirs, memory):
    with pytest.raises(ValueError, match="memory"):
        make_config(dirs, memory=memory)


@pytest.mark.parametrize("memory", ["512m", "4g"])
def test_valid_memory_accepted(dirs, memory):
    assert make_config(dirs, memory=memory).memory == memory


@pytest.mark.parametrize("timeout_s", [0, -5])
def test_invalid_timeout_raises(dirs, timeout_s):
    with pytest.raises(ValueError, match="timeout"):
        make_config(dirs, timeout_s=timeout_s)


@pytest.mark.parametrize("budget_usd", [0, -0.1])
def test_invalid_budget_raises(dirs, budget_usd):
    with pytest.raises(ValueError, match="budget"):
        make_config(dirs, budget_usd=budget_usd)


@pytest.mark.parametrize("port", [0, 1023, 65536, -1])
def test_viewer_port_out_of_range_raises(dirs, port):
    with pytest.raises(ValueError, match="port"):
        make_config(dirs, viewer_port=port)


@pytest.mark.parametrize("port", [1024, 8765, 65535])
def test_viewer_port_in_range_accepted(dirs, port):
    assert make_config(dirs, viewer_port=port).viewer_port == port


def test_missing_repo_raises(dirs, tmp_path):
    with pytest.raises(ValueError, match="repo"):
        sandbox_config.SandboxConfig(
            repo_path=tmp_path / "missing", plugin_snapshot=dirs[1]
        )


def test_repo_that_is_a_file_raises(dirs, tmp_path):
    not_a_dir = tmp_path / "file.txt"
    not_a_dir.write_text("x")

    with pytest.raises(ValueError, match="repo"):
        sandbox_config.SandboxConfig(repo_path=not_a_dir, plugin_snapshot=dirs[1])


def test_missing_plugin_snapshot_raises(dirs, tmp_path):
    with pytest.raises(ValueError, match="plugin"):
        sandbox_config.SandboxConfig(
            repo_path=dirs[0], plugin_snapshot=tmp_path / "missing"
        )


@pytest.mark.parametrize("name", ["", "has space", "-leading", "semi;colon"])
def test_invalid_container_name_raises(dirs, name):
    with pytest.raises(ValueError, match="container"):
        make_config(dirs, container_name=name)


def test_default_container_and_image_names(dirs):
    config = make_config(dirs)

    assert config.container_name == sandbox_config.DEFAULT_CONTAINER_NAME
    assert config.image == sandbox_config.DEFAULT_IMAGE


def test_relative_paths_are_stored_as_absolute_resolved_paths(dirs, monkeypatch):
    monkeypatch.chdir(dirs[0].parent)

    config = sandbox_config.SandboxConfig(
        repo_path=Path("repo"), plugin_snapshot=Path("plugin")
    )

    assert config.repo_path == dirs[0].resolve()
    assert config.plugin_snapshot == dirs[1].resolve()
    assert config.repo_path.is_absolute()
    assert config.plugin_snapshot.is_absolute()


def test_default_rescue_dir_uses_the_resolved_repo_path(dirs, monkeypatch):
    monkeypatch.chdir(dirs[0].parent)

    config = sandbox_config.SandboxConfig(
        repo_path=Path("repo"), plugin_snapshot=Path("plugin")
    )

    assert config.rescue_dir == dirs[0].resolve() / ".harness" / "corridas"


@pytest.mark.parametrize(
    "image", ["", "-leading", "has space", "name=value", "semi;colon", "--privileged"]
)
def test_invalid_image_raises(dirs, image):
    with pytest.raises(ValueError, match="image"):
        make_config(dirs, image=image)


@pytest.mark.parametrize(
    "image", ["fabrica-sandbox", "registry.local:5000/team/img:1.2", "img@sha256:ab12"]
)
def test_valid_image_references_accepted(dirs, image):
    assert make_config(dirs, image=image).image == image


@pytest.mark.parametrize("timeout", [math.inf, math.nan, True])
def test_non_finite_or_boolean_timeout_raises(dirs, timeout):
    with pytest.raises(ValueError, match="timeout"):
        make_config(dirs, timeout_s=timeout)


@pytest.mark.parametrize("budget", [math.inf, math.nan, True])
def test_non_finite_or_boolean_budget_raises(dirs, budget):
    with pytest.raises(ValueError, match="budget"):
        make_config(dirs, budget_usd=budget)


HUGE_MESSAGE = "must be a finite positive number"


@pytest.mark.parametrize("value", [10**400, -(10**400)])
def test_check_positive_number_rejects_huge_integers_with_value_error(value):
    with pytest.raises(ValueError) as caught:
        sandbox_config.check_positive_number(value, HUGE_MESSAGE)

    assert str(caught.value) == HUGE_MESSAGE


def test_check_positive_number_accepts_a_large_convertible_integer():
    sandbox_config.check_positive_number(10**300, HUGE_MESSAGE)


def test_huge_integer_budget_raises_value_error(dirs):
    with pytest.raises(ValueError, match="budget"):
        make_config(dirs, budget_usd=10**400)
