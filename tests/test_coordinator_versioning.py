"""Unit tests for ``coordinator/versioning.py``: pure SemVer bump of manifests and CHANGELOG."""

import json

import pytest

import versioning

PLUGIN = ".claude-plugin/plugin.json"
PYPROJECT = "pyproject.toml"
PACKAGE = "package.json"
CHANGELOG = "CHANGELOG.md"
DATE = "2026-12-12"
PLUGIN_TEXT = '{\n  "name": "fabrica",\n  "version": "0.16.0",\n  "keywords": ["a",  "b"]\n}\n'
PYPROJECT_TEXT = (
    '[tool.x]\nversion = "9.9.9"\n\n[project]\nname = "demo"\nversion = "1.2.3"\n\n[tool.y]\nversion = "7.7.7"\n'
)
PACKAGE_TEXT = '{"name": "demo", "version": "2.0.9"}\n'
CHANGELOG_TEXT = (
    "# Changelog\n\n## [Sin publicar]\n\n### Agregado\n- Algo nuevo.\n\n## [0.16.0] - 2026-12-11\n\n### Agregado\n- Viejo.\n"
)


def problem_of(result):
    assert isinstance(result, versioning.VersionProblem)
    return result.reason


# ---------------------------------------------------------------- parse_version and bump


@pytest.mark.parametrize("text", ["1.0.0-beta", "1.0", "v1.0.0", "1.0.0.0", "", "a.b.c", "1.0.0\n", " 1.0.0", "-1.0.0"])
def test_parse_version_rejects_anything_but_three_integers(text):
    assert versioning.parse_version(text) is None


def test_parse_version_returns_the_three_numbers():
    assert versioning.parse_version("0.16.10") == (0, 16, 10)


def test_bump_fix_raises_the_patch():
    assert versioning.bump("0.16.0", "fix") == "0.16.1"
    assert versioning.bump("2.0.9", "fix") == "2.0.10"


def test_bump_feature_raises_the_minor_and_resets_the_patch():
    assert versioning.bump("0.16.5", "feature") == "0.17.0"


def test_bump_never_raises_the_major_and_rejects_an_unknown_kind():
    assert versioning.bump("1.9.9", "feature") == "1.10.0"
    with pytest.raises(versioning.VersionError):
        versioning.bump("1.0.0", "major")


def test_bump_rejects_an_invalid_version():
    with pytest.raises(versioning.VersionError):
        versioning.bump("1.0", "fix")


# ---------------------------------------------------------------- json manifests


def test_read_json_version_returns_the_text_of_the_top_level_version():
    assert versioning.read_json_version(PLUGIN_TEXT) == "0.16.0"


def test_read_json_version_is_none_without_the_key():
    assert versioning.read_json_version('{"name": "x"}') is None


@pytest.mark.parametrize("text", ["{", "[]", '{"version": 1}', '{"version": null}', '{"version": NaN}'])
def test_read_json_version_rejects_invalid_documents_and_non_text_versions(text):
    with pytest.raises(versioning.VersionError):
        versioning.read_json_version(text)


def test_write_json_version_replaces_only_the_value_and_keeps_the_formatting():
    result = versioning.write_json_version(PLUGIN_TEXT, "0.16.1")

    assert result == PLUGIN_TEXT.replace("0.16.0", "0.16.1")


def test_write_json_version_ignores_a_nested_version_key():
    text = '{"deps": {"version": "5.5.5"}, "version": "1.0.0"}'

    result = versioning.write_json_version(text, "1.0.1")

    assert json.loads(result) == {"deps": {"version": "5.5.5"}, "version": "1.0.1"}


def test_write_json_version_ignores_the_same_version_inside_another_string():
    text = '{"description": "\\"version\\": \\"1.0.0\\"", "version": "1.0.0"}'

    result = versioning.write_json_version(text, "1.0.1")

    assert json.loads(result) == {"description": '"version": "1.0.0"', "version": "1.0.1"}


# ---------------------------------------------------------------- pyproject


def test_read_pyproject_version_reads_only_the_project_table():
    assert versioning.read_pyproject_version(PYPROJECT_TEXT) == "1.2.3"


def test_read_pyproject_version_is_none_without_project_version():
    assert versioning.read_pyproject_version('[tool.x]\nversion = "9.9.9"\n[project]\nname = "d"\n') is None


def test_read_pyproject_version_rejects_a_non_literal_version():
    with pytest.raises(versioning.VersionError):
        versioning.read_pyproject_version('[project]\nversion = {file = "V"}\n')


def test_write_pyproject_version_changes_only_the_project_one():
    result = versioning.write_pyproject_version(PYPROJECT_TEXT, "1.2.4")

    assert result == PYPROJECT_TEXT.replace('version = "1.2.3"', 'version = "1.2.4"')


def test_write_pyproject_version_accepts_single_quotes_and_spaces():
    text = "[project]\nname = 'd'\nversion='1.0.0'  # keep\n"

    assert versioning.write_pyproject_version(text, "1.0.1") == "[project]\nname = 'd'\nversion='1.0.1'  # keep\n"


# ---------------------------------------------------------------- changelog


def test_release_changelog_moves_the_content_under_the_new_version():
    result = versioning.release_changelog(CHANGELOG_TEXT, "0.16.1", DATE)

    assert result == (
        "# Changelog\n\n## [Sin publicar]\n\n## [0.16.1] - 2026-12-12\n\n### Agregado\n- Algo nuevo.\n\n"
        "## [0.16.0] - 2026-12-11\n\n### Agregado\n- Viejo.\n"
    )


def test_release_changelog_works_when_unreleased_is_the_last_section():
    result = versioning.release_changelog("# C\n\n## [Sin publicar]\n- x\n", "1.0.1", DATE)

    assert result == "# C\n\n## [Sin publicar]\n\n## [1.0.1] - 2026-12-12\n- x\n"


@pytest.mark.parametrize(
    "text", ["# C\n\n## [0.16.0] - 2026-12-11\n", "## [Sin publicar]\n## [Sin publicar]\n", "# C\n## [Sin publicar]\n## [0.16.1] - x\n"],
)
def test_release_changelog_rejects_a_missing_duplicated_or_already_released_section(text):
    with pytest.raises(versioning.VersionError):
        versioning.release_changelog(text, "0.16.1", DATE)


def test_release_changelog_does_not_confuse_the_version_with_a_prefix():
    text = "## [Sin publicar]\n- x\n\n## [0.16.10] - 2026-01-01\n"

    assert "## [0.16.1] - 2026-12-12" in versioning.release_changelog(text, "0.16.1", DATE)


# ---------------------------------------------------------------- plan_bump


def test_plan_bump_fix_on_plugin_json_rewrites_only_the_version_and_the_changelog():
    result = versioning.plan_bump({PLUGIN: PLUGIN_TEXT, PYPROJECT: None, PACKAGE: None, CHANGELOG: CHANGELOG_TEXT}, "fix", DATE)

    assert isinstance(result, versioning.VersionBump)
    assert result.version == "0.16.1"
    assert set(result.files) == {PLUGIN, CHANGELOG}
    assert result.files[PLUGIN] == PLUGIN_TEXT.replace("0.16.0", "0.16.1")
    assert result.files[CHANGELOG] == versioning.release_changelog(CHANGELOG_TEXT, "0.16.1", DATE)


def test_plan_bump_feature_gives_the_next_minor():
    result = versioning.plan_bump({PLUGIN: PLUGIN_TEXT}, "feature", DATE)

    assert result.version == "0.17.0"


def test_plan_bump_reads_pyproject():
    result = versioning.plan_bump({PYPROJECT: PYPROJECT_TEXT}, "fix", DATE)

    assert result.version == "1.2.4"
    assert result.files == {PYPROJECT: PYPROJECT_TEXT.replace('version = "1.2.3"', 'version = "1.2.4"')}


def test_plan_bump_reads_package_json():
    result = versioning.plan_bump({PACKAGE: PACKAGE_TEXT}, "fix", DATE)

    assert result.version == "2.0.10"
    assert result.files == {PACKAGE: '{"name": "demo", "version": "2.0.10"}\n'}


def test_plan_bump_without_any_version_is_a_problem():
    reason = problem_of(versioning.plan_bump({PLUGIN: '{"name": "x"}', PYPROJECT: None, CHANGELOG: CHANGELOG_TEXT}, "fix", DATE))

    assert reason == versioning.NO_VERSION_MESSAGE


def test_plan_bump_with_no_files_is_a_problem():
    assert problem_of(versioning.plan_bump({}, "fix", DATE)) == versioning.NO_VERSION_MESSAGE


def test_plan_bump_with_conflicting_manifests_is_a_problem():
    other = '{"version": "0.15.0"}'

    reason = problem_of(versioning.plan_bump({PLUGIN: PLUGIN_TEXT, PACKAGE: other}, "fix", DATE))

    assert reason == versioning.CONFLICT_MESSAGE.format(paths=f"{PLUGIN}, {PACKAGE}")


def test_plan_bump_with_the_same_version_in_two_manifests_bumps_both():
    package = '{"version": "0.16.0"}'

    result = versioning.plan_bump({PLUGIN: PLUGIN_TEXT, PACKAGE: package}, "fix", DATE)

    assert result.version == "0.16.1"
    assert set(result.files) == {PLUGIN, PACKAGE}


@pytest.mark.parametrize("value", ['"1.0.0-beta"', '"1.0"', '"v1.0.0"', "1"])
def test_plan_bump_with_an_invalid_version_is_a_problem(value):
    reason = problem_of(versioning.plan_bump({PACKAGE: '{"version": %s}' % value}, "fix", DATE))

    assert PACKAGE in reason


def test_plan_bump_with_an_unreadable_manifest_names_the_file():
    reason = problem_of(versioning.plan_bump({PACKAGE: "{"}, "fix", DATE))

    assert PACKAGE in reason


def test_plan_bump_with_a_changelog_without_unreleased_changes_nothing():
    result = versioning.plan_bump({PLUGIN: PLUGIN_TEXT, CHANGELOG: "# C\n## [0.16.0] - x\n"}, "fix", DATE)

    assert problem_of(result).startswith(CHANGELOG) or CHANGELOG in problem_of(result)


def test_plan_bump_without_a_changelog_only_changes_the_manifest():
    result = versioning.plan_bump({PLUGIN: PLUGIN_TEXT, CHANGELOG: None}, "fix", DATE)

    assert set(result.files) == {PLUGIN}


def test_plan_bump_rejects_an_unknown_kind_as_a_problem():
    assert isinstance(versioning.plan_bump({PLUGIN: PLUGIN_TEXT}, "docs", DATE), versioning.VersionProblem)


def test_manifests_are_the_three_supported_ones():
    assert versioning.MANIFESTS == (PLUGIN, PYPROJECT, PACKAGE)
    assert versioning.CHANGELOG_PATH == CHANGELOG
