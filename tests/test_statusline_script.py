"""Functional tests for the bundled status line script.

Each test runs ``statusline/statusline.sh`` with a JSON payload on stdin, as
Claude Code does, and checks the rendered segments. Requires bash and jq.
"""

import json
import os
import shutil
import subprocess
import time

import pytest

REPOSITORY_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT_PATH = os.path.join(REPOSITORY_ROOT, "statusline", "statusline.sh")
RED = "\033[31m"
YELLOW = "\033[33m"
GREEN = "\033[32m"
DAY_SECONDS = 86400
HOUR_SECONDS = 3600

pytestmark = pytest.mark.skipif(shutil.which("jq") is None, reason="jq is not installed")


def render(payload):
    result = subprocess.run(
        ["bash", SCRIPT_PATH],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def make_repository(tmp_path, branch):
    repository = tmp_path / "my-project"
    repository.mkdir()
    subprocess.run(["git", "init", "-q", "-b", branch, str(repository)], check=True)
    return str(repository)


def full_payload(directory, context=42, five_hour=12.4, seven_day=55.6):
    now = int(time.time())
    return {
        "model": {"display_name": "Opus"},
        "workspace": {"current_dir": directory},
        "context_window": {"used_percentage": context},
        "cost": {"total_cost_usd": 1.5},
        "rate_limits": {
            "five_hour": {"used_percentage": five_hour, "resets_at": now + 2 * HOUR_SECONDS + 600},
            "seven_day": {"used_percentage": seven_day, "resets_at": now + 3 * DAY_SECONDS + 4 * HOUR_SECONDS + 60},
        },
    }


def test_renders_every_segment(tmp_path):
    directory = make_repository(tmp_path, "feature-x")

    output = render(full_payload(directory))

    assert "✨ Opus" in output
    assert "📁 my-project" in output
    assert "🌿 feature-x" in output
    assert "🧠 42%" in output
    assert "💰 $1.50" in output
    assert "5h " + GREEN + "12%" in output
    assert "↻ 2h 10m" in output or "↻ 2h 9m" in output
    assert "7d " + GREEN + "56%" in output
    assert "↻ 3d 4h" in output


@pytest.mark.parametrize(
    ("context", "color"),
    [(95, RED), (90, RED), (89, YELLOW), (70, YELLOW), (69, GREEN), (10, GREEN)],
)
def test_context_color_follows_the_thresholds(tmp_path, context, color):
    output = render(full_payload(str(tmp_path), context=context))

    assert color + "🧠 " + str(context) + "%" in output


def test_missing_rate_limits_render_a_dash(tmp_path):
    payload = full_payload(str(tmp_path))
    del payload["rate_limits"]

    output = render(payload)

    assert "5h \033[2m—" in output
    assert "7d \033[2m—" in output


def test_a_folder_outside_git_renders_a_dash_as_branch(tmp_path):
    output = render(full_payload(str(tmp_path)))

    assert "🌿 —" in output


def test_a_reset_in_the_past_says_now(tmp_path):
    payload = full_payload(str(tmp_path))
    payload["rate_limits"]["five_hour"]["resets_at"] = int(time.time()) - 10

    output = render(payload)

    assert "↻ ya" in output


def test_a_reset_under_an_hour_shows_minutes(tmp_path):
    payload = full_payload(str(tmp_path))
    payload["rate_limits"]["five_hour"]["resets_at"] = int(time.time()) + 25 * 60 + 50

    output = render(payload)

    assert "↻ 25m" in output


def test_empty_payload_uses_defaults():
    output = render({})

    assert "✨ Claude" in output
    assert "🧠 0%" in output
    assert "💰 $0.00" in output
