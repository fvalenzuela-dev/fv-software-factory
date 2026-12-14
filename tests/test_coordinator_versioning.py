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


@pytest.mark.parametrize(
    "text",
    [
        "# C\n\n## [Sin publicar]\n\n## [0.16.0] - 2026-12-11\n\n### Agregado\n- Viejo.\n",
        "# C\n\n## [Sin publicar]\n\n### Agregado\n\n### Corregido\n\n## [0.16.0] - 2026-12-11\n- Viejo.\n",
        "# C\n\n## [Sin publicar]\n",
        "# C\n\n## [Sin publicar]\n\n### Agregado\n",
    ],
    ids=["nothing-below", "only-subtitles", "empty-at-end", "subtitle-at-end"],
)
def test_release_changelog_rejects_an_unreleased_section_without_entries(text):
    with pytest.raises(versioning.VersionError, match="no tiene entradas bajo '## \\[Sin publicar\\]'"):
        versioning.release_changelog(text, "0.16.1", DATE)


@pytest.mark.parametrize("bullet", ["- x", "* x", "  - x", "\t* x"])
def test_release_changelog_accepts_any_bullet_style_as_an_entry(bullet):
    text = f"## [Sin publicar]\n\n### Agregado\n{bullet}\n"

    assert "## [1.0.1] - 2026-12-12" in versioning.release_changelog(text, "1.0.1", DATE)


def test_plan_bump_with_an_empty_unreleased_section_returns_a_problem_naming_the_file():
    text = "# C\n\n## [Sin publicar]\n\n## [0.16.0] - 2026-12-11\n- Viejo.\n"

    result = versioning.plan_bump({PLUGIN: PLUGIN_TEXT, CHANGELOG: text}, "fix", DATE)

    reason = problem_of(result)
    assert reason.startswith(CHANGELOG + ": ")
    assert "no tiene entradas" in reason


def test_plan_bump_with_an_unreleased_entry_bumps_manifest_and_changelog():
    result = versioning.plan_bump({PLUGIN: PLUGIN_TEXT, CHANGELOG: CHANGELOG_TEXT}, "fix", DATE)

    assert result.version == "0.16.1"
    assert "## [0.16.1] - 2026-12-12\n\n### Agregado\n- Algo nuevo." in result.files[CHANGELOG]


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

    assert problem_of(result).startswith(CHANGELOG + ": ")


def test_plan_bump_without_a_changelog_only_changes_the_manifest():
    result = versioning.plan_bump({PLUGIN: PLUGIN_TEXT, CHANGELOG: None}, "fix", DATE)

    assert set(result.files) == {PLUGIN}


def test_plan_bump_rejects_an_unknown_kind_as_a_problem():
    assert isinstance(versioning.plan_bump({PLUGIN: PLUGIN_TEXT}, "docs", DATE), versioning.VersionProblem)


def test_manifests_are_the_three_supported_ones():
    assert versioning.MANIFESTS == (PLUGIN, PYPROJECT, PACKAGE)
    assert versioning.CHANGELOG_PATH == CHANGELOG


# ---------------------------------------------------------------- characterization: messages and edges

LITERAL_MESSAGES = [
    (versioning.NO_VERSION_MESSAGE, "Ningún manifiesto (plugin.json, pyproject.toml o package.json) trae una versión."),
    (versioning.CONFLICT_MESSAGE, "Los manifiestos traen versiones distintas: {paths}."),
    (versioning.INVALID_VERSION_MESSAGE, "La versión '{version}' no es MAYOR.MENOR.PARCHE de enteros."),
    (versioning.UNKNOWN_KIND_MESSAGE, "El tipo de cambio '{kind}' no tiene una subida de versión."),
    (versioning.INVALID_JSON_MESSAGE, "no es un JSON válido"),
    (versioning.NOT_AN_OBJECT_MESSAGE, "no es un objeto JSON"),
    (versioning.VERSION_NOT_TEXT_MESSAGE, "la clave version no es texto"),
    (versioning.VERSION_NOT_FOUND_MESSAGE, "no se encontró la clave version"),
    (versioning.PYPROJECT_FORM_MESSAGE, "la clave version de [project] no es un texto entre comillas"),
    (versioning.NO_UNRELEASED_MESSAGE, "no tiene exactamente un encabezado '## [Sin publicar]'"),
    (versioning.ALREADY_RELEASED_MESSAGE, "ya tiene una sección '## [{version}]'"),
]


@pytest.mark.parametrize("constant, literal", LITERAL_MESSAGES)
def test_messages_are_the_spanish_texts_a_person_reads(constant, literal):
    assert constant == literal


def test_results_are_immutable():
    bump = versioning.VersionBump(version="1.0.1", files={})
    problem = versioning.VersionProblem(reason="x")

    with pytest.raises(AttributeError):
        bump.version = "2.0.0"
    with pytest.raises(AttributeError):
        problem.reason = "y"


def test_write_json_version_without_the_key_raises():
    with pytest.raises(versioning.VersionError, match=versioning.VERSION_NOT_FOUND_MESSAGE):
        versioning.write_json_version('{"name": "x"}', "1.0.1")


def test_write_pyproject_version_without_the_key_or_with_another_form_raises():
    with pytest.raises(versioning.VersionError, match=versioning.VERSION_NOT_FOUND_MESSAGE):
        versioning.write_pyproject_version('[project]\nname = "d"\n', "1.0.1")
    with pytest.raises(versioning.VersionError, match="entre comillas"):
        versioning.write_pyproject_version('[project]\nversion = {file = "V"}\n', "1.0.1")


def test_pyproject_ignores_a_version_before_any_table_and_after_the_project_one():
    text = 'version = "9.9.9"\n[tool.x]\nversion = "8.8.8"\n[project]\nname = "d"\n[[tool.y]]\nversion = "7.7.7"\n'

    assert versioning.read_pyproject_version(text) is None


def test_the_json_scanner_handles_whitespace_around_keys_and_nested_values():
    text = '{ "a" : [1, {"version": "5.5.5"}] ,\n  "version"  :   "1.0.0" ,\n "b": null }'

    assert versioning.read_json_version(text) == "1.0.0"
    assert json.loads(versioning.write_json_version(text, "1.0.1"))["version"] == "1.0.1"


def test_the_last_duplicated_version_key_is_the_one_that_counts():
    text = '{"version": "1.0.0", "version": "2.0.0"}'

    assert versioning.read_json_version(text) == "2.0.0"


# ---------------------------------------------------------------- lockfiles

UV_LOCK = "uv.lock"
PACKAGE_LOCK = "package-lock.json"
APP_PYPROJECT = '[project]\nname = "mi-app"\nversion = "1.2.3"\n'


def uv_lock_text(name="mi-app", version="1.2.3", source='{ editable = "." }'):
    return (
        'version = 1\nrequires-python = ">=3.9"\n\n'
        f'[[package]]\nname = "requests"\nversion = "2.0.0"\nsource = {{ registry = "https://pypi.org/simple" }}\n\n'
        f'[[package]]\nname = "{name}"\nversion = "{version}"\nsource = {source}\ndependencies = [\n'
        '    { name = "requests" },\n]\n\n'
        '[[package]]\nname = "zed"\nversion = "3.0.0"\nsource = { registry = "https://pypi.org/simple" }\n'
    )


def package_lock_text(root="2.0.0", inner="2.0.0"):
    return (
        '{\n  "name": "demo",\n  "version": "' + root + '",\n  "lockfileVersion": 3,\n  "packages": {\n'
        '    "": {\n      "name": "demo",\n      "version": "' + inner + '"\n    },\n'
        '    "node_modules/dep": {\n      "version": "2.0.0"\n    }\n  }\n}\n'
    )


def test_plan_bump_changes_only_the_version_line_of_the_editable_project_block_in_uv_lock():
    files = {PYPROJECT: APP_PYPROJECT, UV_LOCK: uv_lock_text()}

    result = versioning.plan_bump(files, "fix", DATE)

    assert result.files.get(UV_LOCK) == uv_lock_text(version="1.2.4")
    assert list(result.files) == [PYPROJECT, UV_LOCK]


def test_plan_bump_bumps_a_virtual_project_block_in_uv_lock():
    files = {PYPROJECT: APP_PYPROJECT, UV_LOCK: uv_lock_text(source='{ virtual = "." }')}

    result = versioning.plan_bump(files, "fix", DATE)

    assert result.files.get(UV_LOCK) == uv_lock_text(version="1.2.4", source='{ virtual = "." }')


def test_plan_bump_matches_the_uv_lock_block_by_the_pep_503_normalized_name():
    files = {PYPROJECT: '[project]\nname = "Mi_App.Core"\nversion = "1.2.3"\n', UV_LOCK: uv_lock_text("mi-app-core")}

    result = versioning.plan_bump(files, "fix", DATE)

    assert result.files.get(UV_LOCK) == uv_lock_text("mi-app-core", "1.2.4")


def test_plan_bump_ignores_a_registry_dependency_named_like_the_project():
    lock = (
        '[[package]]\nname = "mi-app"\nversion = "1.2.3"\nsource = { registry = "https://pypi.org/simple" }\n\n'
        '[[package]]\nname = "mi-app"\nversion = "1.2.3"\nsource = { editable = "." }\n'
    )
    files = {PYPROJECT: APP_PYPROJECT, UV_LOCK: lock}

    result = versioning.plan_bump(files, "fix", DATE)

    assert result.files.get(UV_LOCK) == lock.replace('version = "1.2.3"\nsource = { editable', 'version = "1.2.4"\nsource = { editable')


def test_plan_bump_rejects_a_uv_lock_without_the_project_block():
    files = {PYPROJECT: APP_PYPROJECT, UV_LOCK: uv_lock_text(name="other")}

    reason = problem_of(versioning.plan_bump(files, "fix", DATE))

    assert reason.startswith("uv.lock: ")


def test_plan_bump_rejects_a_uv_lock_with_another_version_than_the_manifest():
    files = {PYPROJECT: APP_PYPROJECT, UV_LOCK: uv_lock_text(version="1.2.2")}

    reason = problem_of(versioning.plan_bump(files, "fix", DATE))

    assert reason.startswith("uv.lock: ")
    assert "1.2.2" in reason


def test_plan_bump_rejects_a_uv_lock_when_the_pyproject_has_no_name():
    files = {PYPROJECT: '[project]\nversion = "1.2.3"\n', UV_LOCK: uv_lock_text()}

    reason = problem_of(versioning.plan_bump(files, "fix", DATE))

    assert reason.startswith("uv.lock: ")
    assert "[project].name" in reason


def test_plan_bump_changes_both_versions_of_package_lock_and_nothing_else():
    files = {PACKAGE: '{"name": "demo", "version": "2.0.0"}\n', PACKAGE_LOCK: package_lock_text()}

    result = versioning.plan_bump(files, "feature", DATE)

    assert result.version == "2.1.0"
    assert result.files.get(PACKAGE_LOCK) == package_lock_text("2.1.0", "2.1.0")
    assert list(result.files) == [PACKAGE, PACKAGE_LOCK]


def test_plan_bump_bumps_a_package_lock_v1_that_has_only_the_root_version():
    lock = '{\n  "name": "demo",\n  "version": "2.0.0",\n  "lockfileVersion": 1\n}\n'
    files = {PACKAGE: '{"version": "2.0.0"}', PACKAGE_LOCK: lock}

    result = versioning.plan_bump(files, "fix", DATE)

    assert result.files.get(PACKAGE_LOCK) == lock.replace('"2.0.0"', '"2.0.1"')


@pytest.mark.parametrize("root, inner", [("2.0.1", "2.0.0"), ("2.0.0", "2.0.1")])
def test_plan_bump_rejects_a_package_lock_with_another_version_than_the_manifest(root, inner):
    files = {PACKAGE: '{"version": "2.0.0"}', PACKAGE_LOCK: package_lock_text(root, inner)}

    reason = problem_of(versioning.plan_bump(files, "fix", DATE))

    assert reason.startswith("package-lock.json: ")


def test_plan_bump_rejects_a_package_lock_without_the_project_version():
    files = {PACKAGE: '{"version": "2.0.0"}', PACKAGE_LOCK: '{"lockfileVersion": 3, "packages": {"": {}}}'}

    reason = problem_of(versioning.plan_bump(files, "fix", DATE))

    assert reason.startswith("package-lock.json: ")


def test_plan_bump_rejects_a_package_lock_that_is_not_json():
    files = {PACKAGE: '{"version": "2.0.0"}', PACKAGE_LOCK: "{nope"}

    reason = problem_of(versioning.plan_bump(files, "fix", DATE))

    assert reason == "package-lock.json: no es un JSON válido"


def test_plan_bump_without_lockfiles_gives_the_same_result():
    files = {PYPROJECT: APP_PYPROJECT, UV_LOCK: None, PACKAGE_LOCK: None, CHANGELOG: CHANGELOG_TEXT}

    result = versioning.plan_bump(files, "fix", DATE)

    assert list(result.files) == [PYPROJECT, CHANGELOG]


def test_plan_bump_ignores_a_uv_lock_when_only_the_plugin_manifest_has_a_version():
    files = {PLUGIN: PLUGIN_TEXT, UV_LOCK: "not even toml"}

    result = versioning.plan_bump(files, "fix", DATE)

    assert list(result.files) == [PLUGIN]


def test_lockfiles_lists_both_supported_lockfiles():
    assert versioning.LOCKFILES == (UV_LOCK, PACKAGE_LOCK)
