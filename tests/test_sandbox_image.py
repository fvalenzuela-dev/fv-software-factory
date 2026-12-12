"""Structural tests of the sandbox Dockerfile, its ignore file and the plugin manifest."""

import json
import re
from pathlib import Path
from typing import List

import pytest

import claude_command

REPO_ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = REPO_ROOT / "sandbox" / "Dockerfile"
DOCKERIGNORE = REPO_ROOT / "sandbox" / ".dockerignore"
MANIFEST = REPO_ROOT / ".claude-plugin" / "plugin.json"

EXPECTED_PLUGIN_NAME = "fabrica"
PRIVILEGED_USERS = ("root", "0")
SECRET_WORDS = ("TOKEN", "KEY", "SECRET", "PASSWORD")
CLAUDE_CODE_VERSION = "2.1.337"
CLAUDE_PACKAGE = "@anthropic-ai/claude-code"
REQUIRED_PACKAGES = ("git", "sqlite3", "gh", "iptables", "coreutils")
FORBIDDEN_PACKAGE = "sudo"
USERADD_PATTERN = re.compile(r"useradd\b.*-u 1000\b.*\bfactory\b")
SETUID_REMOVAL_PATTERN = re.compile(r"find / -xdev -perm /6000 -type f -exec chmod a-s \{\} \+")
SAFE_DIRECTORY_WORD = "safe.directory"
ALLOWED_IGNORE_NEGATIONS = ["!Dockerfile"]
FLOATING_TAG = "latest"
FROM_PATTERN = re.compile(r"^FROM\s+(\S+)", re.IGNORECASE)
WORD_BOUNDARY = r"(?<![A-Za-z0-9_-]){word}(?![A-Za-z0-9_-])"


def read_artifact(path: Path) -> str:
    """Return the text of ``path`` after asserting the stage created it."""
    assert path.is_file(), f"missing file: {path.relative_to(REPO_ROOT)}"
    return path.read_text(encoding="utf-8")


def instructions() -> List[str]:
    """Return the Dockerfile instructions with continuation lines joined and comments dropped."""
    joined = read_artifact(DOCKERFILE).replace("\\\n", " ")
    lines = [line.strip() for line in joined.splitlines()]
    return [line for line in lines if line and not line.startswith("#")]


def instructions_named(name: str) -> List[str]:
    """Return the instructions whose keyword is ``name`` (case-insensitive)."""
    return [line for line in instructions() if line.split()[0].upper() == name]


def mentions(word: str, text: str) -> bool:
    """Return whether ``word`` appears in ``text`` as a whole token."""
    return re.search(WORD_BOUNDARY.format(word=re.escape(word)), text) is not None


def test_last_user_is_not_root():
    users = instructions_named("USER")

    assert users, "the image must set a USER"
    assert users[-1].split()[1].split(":")[0] not in PRIVILEGED_USERS


def test_factory_user_has_uid_1000():
    useradds = [line for line in instructions() if USERADD_PATTERN.search(line)]

    assert useradds, "no useradd with uid 1000 for the factory user"


def test_final_user_is_factory():
    assert instructions_named("USER")[-1].split()[1] == "factory"


def test_env_and_arg_never_name_secrets():
    declared = instructions_named("ENV") + instructions_named("ARG")

    offenders = [
        line for line in declared if any(word in line.upper() for word in SECRET_WORDS)
    ]

    assert offenders == []


def test_from_uses_a_fixed_tag():
    sources = [FROM_PATTERN.match(line).group(1) for line in instructions_named("FROM")]

    assert sources
    for source in sources:
        assert ":" in source
        assert source.split(":")[1] != FLOATING_TAG


def test_claude_code_is_installed_with_the_pinned_version():
    installs = [line for line in instructions() if CLAUDE_PACKAGE in line]

    assert installs
    assert all(f"{CLAUDE_PACKAGE}@{CLAUDE_CODE_VERSION}" in line for line in installs)


@pytest.mark.parametrize("package", REQUIRED_PACKAGES)
def test_required_packages_are_installed(package):
    installs = " ".join(line for line in instructions() if "install" in line)

    assert mentions(package, installs)


def test_python_is_available_from_the_base_image():
    first_from = instructions_named("FROM")[0]

    assert "python" in first_from


def test_sudo_is_not_installed():
    assert not any(mentions(FORBIDDEN_PACKAGE, line) for line in instructions())


def test_no_copy_of_the_whole_build_context_and_no_add_of_urls():
    copies = instructions_named("COPY")
    adds = instructions_named("ADD")

    assert not [line for line in copies if line.split()[1] in (".", "./")]
    assert not [line for line in adds if "://" in line]


def test_workdir_and_idle_main_process():
    assert instructions_named("WORKDIR")[-1].split()[1] == "/workspace"
    assert "sleep" in instructions()[-1]
    assert "infinity" in instructions()[-1]


def test_dockerignore_excludes_everything_by_default():
    lines = read_artifact(DOCKERIGNORE).splitlines()

    assert lines[0] == "*"


def test_dockerignore_only_re_includes_the_dockerfile():
    lines = read_artifact(DOCKERIGNORE).splitlines()

    assert [line for line in lines if line.startswith("!")] == ALLOWED_IGNORE_NEGATIONS


def test_no_instruction_sets_a_global_safe_directory():
    assert not [line for line in instructions() if SAFE_DIRECTORY_WORD in line]


def test_setuid_and_setgid_bits_are_removed_before_the_final_user():
    lines = instructions()
    last_user = max(i for i, line in enumerate(lines) if line.split()[0].upper() == "USER")

    removals = [i for i, line in enumerate(lines) if SETUID_REMOVAL_PATTERN.search(line)]

    assert removals, "no instruction removes the setuid and setgid bits"
    assert min(removals) < last_user


def test_plugin_manifest_is_valid_json_with_name_and_version():
    manifest = json.loads(read_artifact(MANIFEST))

    assert manifest["name"] == claude_command.PLUGIN_NAME
    assert manifest["name"] == EXPECTED_PLUGIN_NAME
    assert re.fullmatch(r"\d+\.\d+\.\d+", manifest["version"])


PINNED_PYTHON_PACKAGES = {
    "pytest": "8.4.2",
    "pytest-cov": "7.1.0",
    "diff-cover": "10.0.0",
    "uv": "0.13.15",
}
PIP_PACKAGE_PATTERN = r"(?<![A-Za-z0-9_-]){name}(?![A-Za-z0-9_-])(\S*)"
PIN_OPERATOR = "=="


def pip_installs() -> str:
    """Return the text of every ``pip install`` instruction of the Dockerfile."""
    return " ".join(line for line in instructions_named("RUN") if "pip install" in line)


@pytest.mark.parametrize("package,version", sorted(PINNED_PYTHON_PACKAGES.items()))
def test_the_image_installs_each_python_tool_with_a_fixed_version(package: str, version: str):
    assert f"{package}=={version}" in pip_installs()


@pytest.mark.parametrize("package", sorted(PINNED_PYTHON_PACKAGES))
def test_no_pip_install_names_a_python_tool_without_its_fixed_version(package: str):
    pattern = re.compile(PIP_PACKAGE_PATTERN.format(name=re.escape(package)))

    for match in pattern.finditer(pip_installs()):
        assert match.group(1).lstrip('"').startswith(PIN_OPERATOR), match.group(0)


MUTMUT_PACKAGE = "mutmut"
MUTMUT_SUPPORTED_MAJOR = 2
MUTMUT_VERSION = "2.5.1"
MUTMUT_PYTHON = "3.13"
UV_TOOL_INSTALL = "uv tool install"
UV_PYTHON_OPTION = f"--python {MUTMUT_PYTHON}"
UV_TOOL_ENVIRONMENT = ("UV_TOOL_BIN_DIR=/usr/local/bin", "UV_TOOL_DIR=/opt/uv-tools")
UV_MANAGED_PYTHON = ("UV_PYTHON_PREFERENCE=only-managed", "UV_PYTHON_INSTALL_DIR=/opt/uv-python")
PINNED_VERSION_PATTERN = r"(?<![A-Za-z0-9_-]){name}==(\d+)\.\d+\.\d+"


def uv_tool_installs() -> str:
    """Return the text of every ``uv tool install`` instruction of the Dockerfile."""
    return " ".join(line for line in instructions_named("RUN") if UV_TOOL_INSTALL in line)


def pinned_major(package: str, text: str) -> List[int]:
    """Return the major version of every fixed ``package==X.Y.Z`` found in ``text``."""
    pattern = re.compile(PINNED_VERSION_PATTERN.format(name=re.escape(package)))
    return [int(match.group(1)) for match in pattern.finditer(text)]


def test_the_image_installs_mutmut_with_uv_tool_install_on_a_supported_python():
    installs = uv_tool_installs()

    assert f'"{MUTMUT_PACKAGE}=={MUTMUT_VERSION}"' in installs
    assert UV_PYTHON_OPTION in installs


def test_the_image_pins_mutmut_to_the_2_series():
    majors = pinned_major(MUTMUT_PACKAGE, uv_tool_installs())

    assert majors, "mutmut is not pinned in any uv tool install"
    assert set(majors) == {MUTMUT_SUPPORTED_MAJOR}


def test_the_uv_tool_install_uses_shared_readable_folders():
    installs = uv_tool_installs()

    for assignment in UV_TOOL_ENVIRONMENT:
        assert assignment in installs


def test_the_uv_tool_install_always_uses_a_python_managed_by_uv():
    installs = uv_tool_installs()

    for assignment in UV_MANAGED_PYTHON:
        assert assignment in installs


def test_no_pip_install_installs_mutmut():
    assert not mentions(MUTMUT_PACKAGE, pip_installs())


def test_pinned_major_reads_the_major_version_of_a_pinned_package():
    text = 'uv tool install "mutmut==3.3.1" "pytest==8.4.2"'

    assert pinned_major(MUTMUT_PACKAGE, text) == [3]
    assert pinned_major(MUTMUT_PACKAGE, "pip install pytest==8.4.2") == []
