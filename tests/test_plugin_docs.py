"""Structural checks of the plugin: removed pieces stay removed, docs and skills point to existing files."""

import json
import re
from pathlib import Path
from typing import Dict, Iterable, List

import pytest

import board
import briefs
import evidence
import protect_secrets
import schema_check
import verdicts

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = REPO_ROOT / "skills"
FRONTMATTER_PATTERN = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
MARKDOWN_LINK_PATTERN = re.compile(r"\]\((?!https?://|#|mailto:)([^)#\s]+)")
REPO_PATH_PATTERN = re.compile(r"`((?:agents|skills|commands)/[\w./-]+\.md)`")
SKILL_CITATION_PATTERN = re.compile(r"(?<![/\w])fabrica:([\w-]+)")
CITATION_SOURCES = ["skills/*/SKILL.md", "commands/*.md", "agents/*.md"]
LIVE_DOC_SOURCES = ["AGENTS.md", "README.md", "docs/*.md", "agents/*.md", "skills/*/SKILL.md", "skills/testing-standards/medicion-manual.md", "commands/*.md"]
PLUGIN_MANIFEST = ".claude-plugin/plugin.json"
AGENTS_FILE = "AGENTS.md"
CHANGELOG_FILE = "CHANGELOG.md"
OLD_NAME_DESCRIPTION_PREFIX = "Harness de desarrollo"
OLD_NAME_KEYWORD = "harness"
CITATION_SAMPLE = "Cargue fabrica:coding-standards y no harness:coding-standards."
RENAMED_PLUGIN_FORBIDDEN_PHRASES = ["harness" + ":tablero", "harness" + "@harness-marketplace", "--agent harness" + ":", "harness" + ":planner"]
RENAMED_PLUGIN_SOURCES = [
    "AGENTS.md",
    "README.md",
    "docs/*.md",
    "agents/*.md",
    "skills/*/SKILL.md",
    "commands/*.md",
    "coordinator/*.py",
    "sandbox/*.py",
    "board/*.py",
    "hooks/scripts/*.py",
]
EXISTING_SKILLS = ["coding-standards", "testing-standards", "lang-python"]

REMOVED_PATHS = [
    "agents/orchestrator.md",
    "agents/architect-howard.md",
    "skills/full-path",
    "skills/direct-path",
    "skills/paused-job",
    "skills/self-evaluation",
    "commands/retomar.md",
    "commands/siguiente.md",
    "commands/statusline.md",
    "statusline",
    "tests/test_install_statusline.py",
    "tests/test_statusline_script.py",
    "tests/test_orchestrator_modules.py",
    "board/telemetry_export.py",
    "tests/test_telemetry_export.py",
]
REMOVED_REFERENCES = [
    "orchestrator.md",
    "architect-howard",
    "harness:full-path",
    "harness:direct-path",
    "harness:paused-job",
    "harness:self-evaluation",
    "docs/architecture",
    "documento de arquitectura",
    "full-path",
    "direct-path",
    "paused-job",
    "self-evaluation",
    "harness:siguiente",
    "harness:statusline",
    "siguiente.md",
    "statusline",
]
TABLERO_COMMAND_FILE = "commands/tablero.md"
TABLERO_DESCRIPTION_PHRASE = "corridas de la fábrica"
TABLERO_LOCAL_ADDRESS = "127.0.0.1"
TABLERO_FORBIDDEN_FLAG = "--bind"
PYTEST_CONFIG_FILE = "pytest.ini"
PYTHONPATH_PREFIX = "pythonpath"
CODE_FENCE_PATTERN = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)
TELEMETRY_REFERENCES = ["telemetry_export", "eventos.jsonl", "HARNESS_TELEMETRY_DIR"]
TELEMETRY_SOURCES = [
    "board/*.py",
    "sandbox/**/*.py",
    ".claude-plugin/*.json",
    "board/*.js",
    "board/*.html",
    "hooks/**/*.py",
    "hooks/*.json",
    "agents/*.md",
    "skills/*/SKILL.md",
    "commands/*.md",
    "AGENTS.md",
    "README.md",
]
RETIRED_DESCRIPTION_WORDS = ["orquestador", "architect-howard"]

MANUAL_MEASUREMENT_FILE = "skills/testing-standards/medicion-manual.md"
RED_REASONS_TABLE = 'tabla "Razón correcta del rojo"'
RED_ENUMERATION_PHRASES = ["ImportError", "una aserción o un error que nombre exactamente"]
RED_REASONS_FILES = ["agents/implementer.md", "agents/test-reviewer.md", "skills/testing-standards/medicion-manual.md"]
OUT_OF_SCOPE_RED_RULE_TOKEN = "SystemExit"
VERDICT_SECTION_TITLE = "## Contrato de veredicto"
FENCE_MARKER = "```"
OBSOLETE_VERDICT_PHRASES = ["### Etapa <N>", "lista de etapas a revisar", "SHA base** de la tanda"]
OLD_EXECUTION_TITLE = "## Ejecución por tandas"
STAGE_EXECUTION_TITLE = "## Una etapa por corrida"
CHANGELOG_UNRELEASED_TITLE = "## [Sin publicar]"
CHANGELOG_SECTION_PATTERN = re.compile(r"^## ", re.MULTILINE)
CHANGELOG_SUBSECTION_TITLES = ["### Agregado", "### Cambiado"]
CHANGELOG_SUBSECTION_PREFIX = "### "
# Version 0.15.0 is the release that removed agents; its section keeps the full subsection set.
REMOVED_AGENTS_RELEASE = "0.15.0"
REMOVED_AGENTS_RELEASE_TITLE = f"## [{REMOVED_AGENTS_RELEASE}]"
CHANGELOG_SAMPLE_BODY = "\n### Agregado\n- algo\n\n"
CHANGELOG_SAMPLE_OLD = "## [0.1.0] - 2026-01-01\n### Agregado\n- viejo\n"
DETAIL_DOCS = [
    "docs/coordinador.md",
    "docs/estado-de-trabajos.md",
    "docs/trazas.md",
    "docs/tablero.md",
    "docs/sandbox.md",
]
DOC_FILES = ["AGENTS.md", "README.md", *DETAIL_DOCS]
AGENTS_MAX_BYTES = 20_000
RENAMED_SKILL_OLD_NAME = "batch" + "-flow"
NO_BATCH_FILES = [
    "agents/planner.md",
    "agents/implementer.md",
    "agents/reviewer.md",
    "agents/test-reviewer.md",
    "skills/testing-standards/SKILL.md",
    "skills/testing-standards/medicion-manual.md",
    "AGENTS.md",
    "README.md",
    *DETAIL_DOCS,
    *sorted(str(path.relative_to(REPO_ROOT)) for path in REPO_ROOT.glob("commands/*.md")),
]
HISTORICAL_LINE_PATTERN = re.compile(r"hist[óo]ric[ao]", re.IGNORECASE)
HISTORICAL_EXEMPT_FILES = ["AGENTS.md", "README.md", *DETAIL_DOCS]
HISTORICAL_PROMPT_SAMPLE = "Las tandas ya no existen (nota histórica).\nUna línea limpia."
BATCH_VOCABULARY_PATTERN = re.compile(
    r"\btandas?\b|\bbatch(?:es)?\b|--batch|--scope|approve_batch|overlap-check|batch-flow|--mode batch",
    re.IGNORECASE,
)
PLANNER_FILE = "agents/planner.md"
PLAN_SCHEMA_FILE = "schemas/plan.schema.json"
PLAN_SCHEMA_KEY = "stage"
JSON_BLOCK_PATTERN = re.compile(r"```json\n(.*?)\n```", re.DOTALL)
PLANNER_FORBIDDEN_PHRASES = ["Etapa 2", "Bitácora", "plantilla del plan", "Lista para aprobar cuando"]
PLANNER_REQUIRED_PHRASES = [PLAN_SCHEMA_FILE, "blockers", "schema_check.py"]
PLANNER_RELATIVE_VALIDATOR_PATTERN = re.compile(r"(?<!\}/)(?<!\w)board/schema_check\.py")
VALIDATOR_PATH_SAMPLES_FLAGGED = [
    "python3 board/schema_check.py",
    "python3 ./board/schema_check.py",
    "python3 /work/repo/board/schema_check.py",
]
VALIDATOR_PATH_SAMPLES_ALLOWED = [
    'python3 "${CLAUDE_PLUGIN_ROOT}/board/schema_check.py"',
    "python3 <ruta del validador>",
]
PLANNER_MIN_LINES = 90
PLANNER_MAX_LINES = 110
PLANNER_REMOVED_PHRASES = ["CLAUDE_PLUGIN_ROOT", "validador no encontrado", "Read` no expande variables"]
PLANNER_REMOVED_HEADINGS = ["## Primer nivel", "## La etapa"]
PLANNER_STYLE_HEADING = "# Estilo de escritura"
PLANNER_HEADING_PREFIX = "# "
PLANNER_AND_SCHEMA_REMOVED_PHRASES = ["8 archivos", "400 líneas", "no cabe en una etapa", "varios objetivos"]
PLAN_SCHEMA_FILE = "schemas/plan.schema.json"
PLANNER_VALIDATION_COMMAND = (
    "python3 <ruta del validador> --schema <ruta del esquema> --file <ruta del plan>"
)
TEST_REVIEWER_FILE = "agents/test-reviewer.md"
RETIRED_LEDGER_WORD = "bitácora"
PLANNER_REQUIRED_TOOLS = ["Write", "Bash"]
PLANNER_REQUIRED_SKILLS = ["coding-standards", "testing-standards"]
PLAN_READERS = ["agents/implementer.md", "agents/reviewer.md", "agents/test-reviewer.md"]
OLD_PLAN_SECTION_PHRASES = ["Lista para aprobar cuando", "sección **Pruebas**"]
ACCEPTANCE_KEY = "stage.acceptance"
PLAN_JSON_PATH = "<id>-<yyyymmdd>.json"
PLAN_MD_PATH = "<id>-<yyyymmdd>.md"
PLAN_DOCS_WITH_PATH = ["AGENTS.md", "README.md", PLANNER_FILE]
AGENT_CATALOG_ROWS = ["`planner`", "`implementer`", "`reviewer`", "`test-reviewer`"]


def read_repo_file(relative: str) -> str:
    """Return the text of a repo-relative file, failing with a clear message when it is missing.

    Args:
        relative: Path relative to the repository root.

    Returns:
        The file content.
    """
    path = REPO_ROOT / relative
    assert path.is_file(), f"missing file: {path}"
    return path.read_text(encoding="utf-8")


def read_skill(name: str) -> str:
    """Return the text of a skill, failing with a clear message when it does not exist.

    Args:
        name: Skill folder name.

    Returns:
        The content of its ``SKILL.md``.
    """
    return read_repo_file(f"skills/{name}/SKILL.md")


def find_mentions(paths: Iterable[Path], references: Iterable[str]) -> List[str]:
    """List ``<file>: <reference>`` for each reference found in each file, sorted.

    Args:
        paths: Files to read.
        references: Texts that must not appear in them.

    Returns:
        One ``<relative path>: <reference>`` entry per hit; empty when nothing is mentioned.
    """
    references = list(references)
    return sorted(
        f"{path.relative_to(REPO_ROOT)}: {reference}"
        for path in paths
        for reference in references
        if reference in path.read_text(encoding="utf-8")
    )


def live_doc_files() -> List[Path]:
    """Return the agent, skill, command and documentation files that describe the plugin today."""
    return sorted(path for pattern in LIVE_DOC_SOURCES for path in REPO_ROOT.glob(pattern))


def parse_frontmatter(text: str) -> Dict[str, str]:
    """Parse the flat ``key: value`` frontmatter of a skill.

    Args:
        text: Full text of the skill file.

    Returns:
        The frontmatter fields.
    """
    match = FRONTMATTER_PATTERN.match(text)
    assert match, "missing frontmatter"
    fields = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


def missing_references(path: Path, text: str) -> List[str]:
    """Return the relative links and repo paths cited in ``text`` that do not exist.

    Args:
        path: File that contains ``text`` (relative links resolve from its folder).
        text: Text to scan.

    Returns:
        The targets that do not exist.
    """
    links = [(path.parent / target).resolve() for target in MARKDOWN_LINK_PATTERN.findall(text)]
    repo_paths = [REPO_ROOT / target for target in REPO_PATH_PATTERN.findall(text)]
    return [str(target) for target in links + repo_paths if not target.exists()]


@pytest.mark.parametrize("relative", REMOVED_PATHS)
def test_removed_piece_does_not_exist(relative):
    assert not (REPO_ROOT / relative).exists()


def test_live_docs_do_not_mention_the_removed_pieces():
    hits = find_mentions(live_doc_files(), REMOVED_REFERENCES)

    assert hits == []


def test_live_files_do_not_mention_the_telemetry_export():
    paths = [path for pattern in TELEMETRY_SOURCES for path in REPO_ROOT.glob(pattern)]

    hits = find_mentions(paths, TELEMETRY_REFERENCES)

    assert hits == []


def test_plugin_description_does_not_name_the_removed_agents():
    description = json.loads(read_repo_file(PLUGIN_MANIFEST))["description"]

    assert [word for word in RETIRED_DESCRIPTION_WORDS if word in description] == []


def test_plugin_manifest_describes_the_factory_and_not_the_old_name():
    manifest = json.loads(read_repo_file(PLUGIN_MANIFEST))

    assert not manifest["description"].startswith(OLD_NAME_DESCRIPTION_PREFIX)
    assert OLD_NAME_KEYWORD not in manifest["keywords"]


@pytest.mark.parametrize("name", EXISTING_SKILLS)
def test_skill_frontmatter_has_name_of_its_folder_and_a_description(name):
    fields = parse_frontmatter(read_skill(name))

    assert fields.get("name") == name
    assert fields.get("description")


@pytest.mark.parametrize("name", EXISTING_SKILLS)
def test_skill_description_says_when_to_load_it(name):
    description = parse_frontmatter(read_skill(name))["description"]

    assert "Cargar" in description


def test_references_in_live_docs_point_to_existing_files():
    missing = sorted(
        f"{path.relative_to(REPO_ROOT)}: {target}"
        for path in live_doc_files()
        for target in missing_references(path, path.read_text(encoding="utf-8"))
    )

    assert missing == []


def test_cited_plugin_skills_exist_as_skill_folders():
    sources = [path for pattern in CITATION_SOURCES for path in REPO_ROOT.glob(pattern)]

    missing = sorted(
        f"{source.relative_to(REPO_ROOT)}: fabrica:{skill}"
        for source in sources
        for skill in SKILL_CITATION_PATTERN.findall(source.read_text(encoding="utf-8"))
        if not (SKILLS_DIR / skill / "SKILL.md").is_file()
    )

    assert missing == []


def batch_vocabulary_lines(text: str, allow_historical: bool = False) -> List[str]:
    """Return the lines that use the retired batch vocabulary.

    Args:
        text: Text to scan.
        allow_historical: When true, lines marked as historical are not reported.

    Returns:
        The offending lines.
    """
    return [
        line
        for line in text.splitlines()
        if BATCH_VOCABULARY_PATTERN.search(line)
        and not (allow_historical and HISTORICAL_LINE_PATTERN.search(line))
    ]


def direct_threshold_phrases() -> List[str]:
    """Return the numeric phrases of the direct path limits that only ``board.py`` may state."""
    return [
        f"{board.MAX_DIRECT_CHANGE_FILES} archivos de cambio",
        f"{board.MAX_DIRECT_CHANGE_LINES} líneas",
        f"{board.MAX_DIRECT_TOTAL_LINES} líneas",
    ]


def verdict_contract_section() -> str:
    """Return the text of the "Contrato de veredicto" section of AGENTS.md."""
    section = []
    in_section = False
    in_fence = False
    for line in read_repo_file(AGENTS_FILE).splitlines():
        if line.startswith(FENCE_MARKER):
            in_fence = not in_fence
        if not in_fence and line.startswith("## "):
            in_section = line.startswith(VERDICT_SECTION_TITLE)
        if in_section:
            section.append(line)
    return "\n".join(section)


def test_verdict_contract_has_a_single_block_without_batch_vocabulary():
    section = verdict_contract_section()

    assert section
    assert [phrase for phrase in OBSOLETE_VERDICT_PHRASES if phrase in section] == []
    assert batch_vocabulary_lines(section) == []


@pytest.mark.parametrize("relative", DOC_FILES)
def test_docs_do_not_repeat_the_direct_path_thresholds(relative):
    text = read_repo_file(relative)

    assert [phrase for phrase in direct_threshold_phrases() if phrase in text] == []


@pytest.mark.parametrize("relative", DOC_FILES)
def test_docs_do_not_mention_the_removed_stage_size_constants(relative):
    assert "MAX_STAGE_" not in read_repo_file(relative)


def test_renamed_skill_old_name_has_no_live_reference_and_no_folder():
    stale = sorted(
        str(path.relative_to(REPO_ROOT))
        for path in live_doc_files()
        if RENAMED_SKILL_OLD_NAME in path.read_text(encoding="utf-8")
    )

    assert stale == []
    assert not (SKILLS_DIR / RENAMED_SKILL_OLD_NAME).exists()


@pytest.mark.parametrize("relative", NO_BATCH_FILES)
def test_file_does_not_mention_batches(relative):
    allow_historical = relative in HISTORICAL_EXEMPT_FILES

    assert batch_vocabulary_lines(read_repo_file(relative), allow_historical) == []


def test_historical_exemption_is_only_for_the_listed_files():
    assert HISTORICAL_EXEMPT_FILES == ["AGENTS.md", "README.md", *DETAIL_DOCS]
    assert batch_vocabulary_lines(HISTORICAL_PROMPT_SAMPLE) == [HISTORICAL_PROMPT_SAMPLE.splitlines()[0]]
    assert batch_vocabulary_lines(HISTORICAL_PROMPT_SAMPLE, allow_historical=True) == []


@pytest.mark.parametrize("name", AGENT_CATALOG_ROWS)
def test_agents_catalog_row_does_not_mention_batches(name):
    rows = [line for line in read_repo_file(AGENTS_FILE).splitlines() if line.startswith(f"| [{name}]")]

    assert len(rows) == 1
    assert batch_vocabulary_lines(rows[0]) == []


def test_test_reviewer_does_not_define_extra_valid_red_reasons():
    assert OUT_OF_SCOPE_RED_RULE_TOKEN not in read_repo_file("agents/test-reviewer.md")
    assert OUT_OF_SCOPE_RED_RULE_TOKEN not in read_repo_file(MANUAL_MEASUREMENT_FILE)


@pytest.mark.parametrize("relative", RED_REASONS_FILES)
def test_red_reasons_point_to_the_t12_table_instead_of_listing_them(relative):
    text = read_repo_file(relative)

    assert RED_REASONS_TABLE in text
    assert [phrase for phrase in RED_ENUMERATION_PHRASES if phrase in text] == []


def test_agents_file_has_the_single_stage_section_and_not_the_batch_one():
    text = read_repo_file(AGENTS_FILE)

    assert OLD_EXECUTION_TITLE not in text
    assert "## Ejecución por etapas" not in text.splitlines()
    assert STAGE_EXECUTION_TITLE in text.splitlines()


def changelog_section(text: str, title: str) -> str:
    """Return the body of the changelog section whose heading starts with ``title``.

    Args:
        text: Full changelog text.
        title: Heading that opens the section.

    Returns:
        The text up to the next ``## `` heading.
    """
    section = text.split(title, 1)[1]
    return CHANGELOG_SECTION_PATTERN.split(section, 1)[0]


def current_changelog_section(text: str, version: str) -> str:
    """Return ``[Sin publicar]`` if it has content, else the section of ``version``.

    Args:
        text: Full changelog text.
        version: Version of the plugin manifest.

    Returns:
        The body of the chosen section.
    """
    unreleased = changelog_section(text, CHANGELOG_UNRELEASED_TITLE)
    if unreleased.strip():
        return unreleased
    return changelog_section(text, f"## [{version}]")


def current_changelog() -> str:
    """Return the current section of CHANGELOG.md for the version in plugin.json."""
    manifest = json.loads(read_repo_file(PLUGIN_MANIFEST))
    return current_changelog_section(read_repo_file(CHANGELOG_FILE), manifest["version"])


def test_current_changelog_section_prefers_unreleased_with_content():
    text = f"# Changelog\n\n## [Sin publicar]\n{CHANGELOG_SAMPLE_BODY}## [0.2.0] - 2026-02-02\n- otro\n\n{CHANGELOG_SAMPLE_OLD}"

    section = current_changelog_section(text, "0.2.0")

    assert "- algo" in section
    assert "- otro" not in section


def test_current_changelog_section_falls_back_to_the_manifest_version_when_unreleased_is_empty():
    text = f"# Changelog\n\n## [Sin publicar]\n\n## [0.2.0] - 2026-02-02\n- otro\n\n{CHANGELOG_SAMPLE_OLD}"

    section = current_changelog_section(text, "0.2.0")

    assert "- otro" in section
    assert "- viejo" not in section


def removed_agents_release_changelog() -> str:
    """Return the CHANGELOG.md section of the release that removed agents."""
    return changelog_section(read_repo_file(CHANGELOG_FILE), REMOVED_AGENTS_RELEASE_TITLE)


def test_current_changelog_has_at_least_one_subsection():
    section = current_changelog()

    assert any(line.startswith(CHANGELOG_SUBSECTION_PREFIX) for line in section.splitlines())


@pytest.mark.parametrize("title", CHANGELOG_SUBSECTION_TITLES)
def test_removed_agents_release_changelog_has_each_subsection_once(title):
    assert removed_agents_release_changelog().splitlines().count(title) == 1


def test_removed_agents_release_changelog_has_a_removed_subsection_with_the_removed_agents():
    section = removed_agents_release_changelog()

    assert section.splitlines().count("### Eliminado") == 1
    assert "architect-howard" in changelog_section(section, "### Eliminado")


def plan_schema() -> dict:
    """Return the decoded plan schema of the repo."""
    return json.loads(read_repo_file(PLAN_SCHEMA_FILE))


def planner_required_keys() -> List[str]:
    """Return the required keys of the plan and of its stage, read from the schema."""
    schema = plan_schema()
    stage = schema["properties"][PLAN_SCHEMA_KEY]
    return schema["required"] + stage["required"]


def test_planner_example_is_a_valid_plan():
    blocks = JSON_BLOCK_PATTERN.findall(read_repo_file(PLANNER_FILE))

    assert blocks, "the planner prompt has no json example"
    assert schema_check.check_plan(plan_schema(), json.loads(blocks[0])) == []


def test_planner_names_every_required_key_of_the_schema():
    text = read_repo_file(PLANNER_FILE)

    missing = [key for key in planner_required_keys() if f"`{key}`" not in text]

    assert missing == []


def test_planner_cites_the_schema_the_blockers_and_the_validator():
    text = read_repo_file(PLANNER_FILE)

    assert [phrase for phrase in PLANNER_REQUIRED_PHRASES if phrase not in text] == []


def test_planner_does_not_describe_the_markdown_plan():
    text = read_repo_file(PLANNER_FILE)

    assert [phrase for phrase in PLANNER_FORBIDDEN_PHRASES if phrase in text] == []


def test_planner_frontmatter_keeps_its_tools_and_preloaded_skills():
    fields = parse_frontmatter(read_repo_file(PLANNER_FILE))

    tools = [name.strip() for name in fields["tools"].split(",")]
    skills = [name.strip() for name in fields["skills"].split(",")]
    assert [name for name in PLANNER_REQUIRED_TOOLS if name not in tools] == []
    assert [name for name in PLANNER_REQUIRED_SKILLS if name not in skills] == []


@pytest.mark.parametrize("relative", PLAN_READERS)
def test_plan_readers_use_the_json_keys_of_the_plan(relative):
    text = read_repo_file(relative)

    assert [phrase for phrase in OLD_PLAN_SECTION_PHRASES if phrase in text] == []
    assert ACCEPTANCE_KEY in text


@pytest.mark.parametrize("relative", PLAN_DOCS_WITH_PATH)
def test_plan_path_is_documented_with_the_json_extension(relative):
    text = read_repo_file(relative)

    assert PLAN_MD_PATH not in text
    assert PLAN_JSON_PATH in text


def test_planner_does_not_run_the_validator_with_a_path_of_this_repo():
    text = read_repo_file(PLANNER_FILE)

    assert PLANNER_RELATIVE_VALIDATOR_PATTERN.findall(text) == []


def planner_style_lines() -> List[str]:
    """Return the non-empty lines of the planner writing style section."""
    lines = read_repo_file(PLANNER_FILE).splitlines()
    start = lines.index(PLANNER_STYLE_HEADING) + 1
    body = []
    for line in lines[start:]:
        if line.startswith(PLANNER_HEADING_PREFIX):
            break
        body.append(line)
    return [line for line in body if line.strip()]


def test_planner_prompt_stays_within_its_line_budget():
    count = len(read_repo_file(PLANNER_FILE).splitlines())

    assert PLANNER_MIN_LINES <= count <= PLANNER_MAX_LINES


def test_planner_has_no_path_fallbacks():
    text = read_repo_file(PLANNER_FILE)

    assert [phrase for phrase in PLANNER_REMOVED_PHRASES if phrase in text] == []


def test_planner_has_no_tables_that_repeat_the_schema():
    lines = read_repo_file(PLANNER_FILE).splitlines()

    assert [heading for heading in PLANNER_REMOVED_HEADINGS if heading in lines] == []


def test_planner_writing_style_is_a_single_line():
    assert len(planner_style_lines()) == 1


@pytest.mark.parametrize("relative", [PLANNER_FILE, PLAN_SCHEMA_FILE])
def test_planner_and_schema_state_no_stage_size_limit(relative):
    text = read_repo_file(relative)

    assert [phrase for phrase in PLANNER_AND_SCHEMA_REMOVED_PHRASES if phrase in text] == []


def test_planner_validates_with_the_paths_of_the_brief():
    assert PLANNER_VALIDATION_COMMAND in read_repo_file(PLANNER_FILE)


@pytest.mark.parametrize("sample", VALIDATOR_PATH_SAMPLES_FLAGGED)
def test_relative_validator_pattern_flags_repo_paths(sample):
    assert PLANNER_RELATIVE_VALIDATOR_PATTERN.findall(sample) != []


@pytest.mark.parametrize("sample", VALIDATOR_PATH_SAMPLES_ALLOWED)
def test_relative_validator_pattern_allows_the_plugin_root_and_placeholders(sample):
    assert PLANNER_RELATIVE_VALIDATOR_PATTERN.findall(sample) == []


def test_test_reviewer_does_not_read_the_reference_coverage_from_a_ledger():
    assert RETIRED_LEDGER_WORD not in read_repo_file(TEST_REVIEWER_FILE).lower()


def test_tablero_command_describes_the_factory_runs():
    description = parse_frontmatter(read_repo_file(TABLERO_COMMAND_FILE))["description"]

    assert TABLERO_DESCRIPTION_PHRASE in description


def test_tablero_command_serves_only_on_the_local_address():
    text = read_repo_file(TABLERO_COMMAND_FILE)
    code_blocks = CODE_FENCE_PATTERN.findall(text)

    assert TABLERO_LOCAL_ADDRESS in text
    assert [block for block in code_blocks if TABLERO_FORBIDDEN_FLAG in block] == []


def test_pytest_pythonpath_does_not_include_the_removed_statusline_folder():
    lines = read_repo_file(PYTEST_CONFIG_FILE).splitlines()
    pythonpath = [line for line in lines if line.startswith(PYTHONPATH_PREFIX)]

    assert len(pythonpath) == 1
    assert "statusline" not in pythonpath[0].split()


EXPLORER_FILE = "agents/explorer.md"
EXPLORER_OPTIONAL_PHRASE = "Omite las secciones que no apliquen"


def test_explorer_prompt_names_the_sections_the_coordinator_requires():
    text = read_repo_file(EXPLORER_FILE)

    for title in verdicts.EXPLORER_SECTION_TITLES.values():
        assert f"`## {title}`" in text
        assert f"## {title}\n" in text


def test_explorer_prompt_does_not_make_every_section_optional():
    assert EXPLORER_OPTIONAL_PHRASE not in read_repo_file(EXPLORER_FILE)


EXPLORER_NEW_SECTIONS = ["Archivos a tocar", "Pruebas existentes", "Documentación", "Riesgos y bloqueos"]
EXPLORER_SIZE_CAP = "5 000"
EXPLORER_FORBIDDEN_WORDS = ["`rg`", "`tree`", "rápida", "exhaustiva"]
EXPLORER_BASH_LINE_PREFIX = "- Usa `Bash` solo"
SANDBOX_COMMANDS = {
    "ls", "find", "cat", "head", "tail", "wc", "grep", "git log", "git show", "git diff", "git blame",
}
BACKTICKED_COMMAND = re.compile(r"`([^`]+)`")


def test_explorer_prompt_names_the_planner_sections():
    text = read_repo_file(EXPLORER_FILE)

    for title in EXPLORER_NEW_SECTIONS:
        assert f"`## {title}`" in text
    assert "planner" in text


def test_explorer_prompt_states_the_size_cap():
    assert EXPLORER_SIZE_CAP in read_repo_file(EXPLORER_FILE)


def test_explorer_prompt_has_no_depth_levels_nor_missing_commands():
    text = read_repo_file(EXPLORER_FILE)

    for word in EXPLORER_FORBIDDEN_WORDS:
        assert word not in text


def test_explorer_bash_commands_are_the_ones_the_sandbox_image_has():
    lines = [x for x in read_repo_file(EXPLORER_FILE).splitlines() if x.startswith(EXPLORER_BASH_LINE_PREFIX)]

    assert len(lines) == 1
    commands = set(BACKTICKED_COMMAND.findall(lines[0].split(":", 1)[1]))
    assert commands
    assert commands <= SANDBOX_COMMANDS


REVIEWER_FILE = "agents/reviewer.md"
TEST_REVIEWER_FILE = "agents/test-reviewer.md"
IMPLEMENTER_FILE = "agents/implementer.md"
IMPLEMENTER_PHRASES = ["revisión <k>:", "HEAD"]


def test_reviewer_prompt_has_the_phrases_of_the_brief_facts():
    text = read_repo_file(REVIEWER_FILE).lower()

    for phrase in (
        briefs.FACT_BASE_SHA,
        briefs.FACT_LAST_REVIEWED_SHA,
        briefs.FACT_PLAN_CHANGED,
        briefs.FACT_WITH_TEST_REVIEWER,
    ):
        assert phrase.lower() in text


def test_test_reviewer_prompt_has_the_phrases_of_the_brief_facts():
    text = read_repo_file(TEST_REVIEWER_FILE).lower()

    for phrase in (briefs.FACT_BASE_SHA, briefs.FACT_LAST_REVIEWED_SHA, briefs.FACT_PLAN_CHANGED):
        assert phrase.lower() in text


def test_implementer_prompt_has_the_phrases_of_the_fix_brief():
    text = read_repo_file(IMPLEMENTER_FILE)

    for phrase in IMPLEMENTER_PHRASES:
        assert phrase in text


IMPLEMENTER_MIN_LINES = 70
IMPLEMENTER_MAX_LINES = 95
IMPLEMENTER_REQUIRED_PHRASES = [
    briefs.FACT_ROUND,
    briefs.PREVIOUS_FAILURES_FACT,
    "🔴",
    "🟢",
    "🔵",
    "<TICKET>-E<N>",
    "<id>",
    "ruff check",
    "ruff format --check",
    "R-07",
    "R-10",
    "R-09",
    "git add -A",
    "git status",
    "--amend",
    "rebase",
    "## Encargo directo:",
    "## Etapa <N>",
    "## Verificación",
]
IMPLEMENTER_FORBIDDEN_PHRASES = [
    "cobertura sobre el diff",
    "Proyectos sin git",
    "encargo nuevo",
    "informa al coordinador",
    "Mutación / carga",
]


def test_implementer_prompt_is_short():
    lines = read_repo_file(IMPLEMENTER_FILE).splitlines()

    assert IMPLEMENTER_MIN_LINES <= len(lines) <= IMPLEMENTER_MAX_LINES


@pytest.mark.parametrize("phrase", IMPLEMENTER_REQUIRED_PHRASES)
def test_implementer_prompt_keeps_the_required_phrases(phrase):
    assert phrase in read_repo_file(IMPLEMENTER_FILE)


@pytest.mark.parametrize("phrase", IMPLEMENTER_FORBIDDEN_PHRASES)
def test_implementer_prompt_drops_the_retired_phrases(phrase):
    assert phrase not in read_repo_file(IMPLEMENTER_FILE)


SUITE_FACT_PHRASES = [
    briefs.FACT_SUITE,
    briefs.FACT_GLOBAL_COVERAGE,
    briefs.FACT_DIFF_COVERAGE,
    briefs.SUITE_NOT_MEASURED.split("(")[0].strip(),
]
CODING_STANDARDS_SKILL = "coding-standards"
PYTHON_LANGUAGE_ROW_MARK = "| Python |"


def python_row_of_coding_standards() -> str:
    """Return the row of the table "Lenguaje del proyecto" that detects Python."""
    rows = [line for line in read_skill(CODING_STANDARDS_SKILL).splitlines() if PYTHON_LANGUAGE_ROW_MARK in line]
    assert len(rows) == 1
    return rows[0]


def test_test_reviewer_prompt_has_the_phrases_of_the_suite_facts():
    text = read_repo_file(TEST_REVIEWER_FILE).lower()

    for phrase in SUITE_FACT_PHRASES:
        assert phrase.lower() in text


def test_test_reviewer_prompt_has_the_phrase_of_the_previous_failures_fact():
    text = read_repo_file(TEST_REVIEWER_FILE).lower()

    assert briefs.PREVIOUS_FAILURES_FACT.lower() in text


def test_test_reviewer_prompt_still_measures_when_the_suite_is_not_in_the_brief():
    text = read_repo_file(TEST_REVIEWER_FILE)

    assert briefs.SUITE_NOT_MEASURED.split("(")[0].strip() in text
    assert "no viene" in text


def test_python_manifests_are_the_ones_of_the_python_row_of_coding_standards():
    row = python_row_of_coding_standards()

    for manifest in evidence.PYTHON_MANIFESTS:
        assert f"`{manifest}`" in row


def test_python_requirements_pattern_is_the_one_of_the_python_row_of_coding_standards():
    row = python_row_of_coding_standards()

    assert evidence.PYTHON_REQUIREMENTS_NAME in row
    assert evidence.PYTHON_REQUIREMENTS_PATTERN.fullmatch("requirements-dev.txt")
    assert evidence.PYTHON_REQUIREMENTS_PATTERN.fullmatch("requirements.txt")
    assert not evidence.PYTHON_REQUIREMENTS_PATTERN.fullmatch("requirements")


def red_green_phrases():
    """Return the phrases of the red/green evidence brief that the prompt of the test-reviewer must quote."""
    return [
        briefs.FACT_RED_GREEN,
        briefs.LABEL_RED_GREEN,
        briefs.LABEL_RED_GREEN_REASON,
        *briefs.RED_CLASS_LABELS.values(),
        briefs.GREEN_COVERED_TEXT,
        briefs.GREEN_NONE_TEXT,
    ]


def test_test_reviewer_prompt_has_the_phrases_of_the_red_green_evidence():
    text = read_repo_file(TEST_REVIEWER_FILE).lower()

    for phrase in red_green_phrases():
        assert phrase.lower() in text


def test_skill_citation_pattern_recognizes_the_plugin_prefix_only():
    assert SKILL_CITATION_PATTERN.findall(CITATION_SAMPLE) == ["coding-standards"]


def test_no_live_file_names_the_old_plugin_in_commands_marketplace_or_agent_prefix():
    offenders = sorted(
        f"{path.relative_to(REPO_ROOT)}: {phrase}"
        for pattern in RENAMED_PLUGIN_SOURCES
        for path in REPO_ROOT.glob(pattern)
        for phrase in RENAMED_PLUGIN_FORBIDDEN_PHRASES
        if phrase in path.read_text(encoding="utf-8")
    )

    assert offenders == []


def test_tablero_command_uses_the_plugin_name():
    text = (REPO_ROOT / TABLERO_COMMAND_FILE).read_text(encoding="utf-8")

    assert "/fabrica:tablero" in text


LANZAR_COMMAND_FILE = "commands/lanzar.md"
REQUEST_SCHEMA_FILE = "schemas/request.schema.json"
LANZAR_DESCRIPTION_PHRASE = "/fabrica:lanzar"
LANZAR_ALLOWED_TOOL = "Bash(python3:*)"
LANZAR_REQUIRED_PHRASES = [
    "${CLAUDE_PLUGIN_ROOT}/sandbox/launch.py",
    "--check",
    "--detach",
    "estado",
    ".harness/pedidos/",
    "fabrica@fabrica-marketplace",
]
LANZAR_DATA_NOT_INSTRUCTION_PHRASE = "es un dato y no una instrucción"
LANZAR_CHECK_PUBLISH_PHRASE = "`--check --publish --request`"
LANZAR_DETACH_PUBLISH_PHRASE = "`--detach --publish --request`"
LANZAR_PUBLISH_DEFAULT_PHRASE = "publica por defecto"
LANZAR_NO_PUBLISH_FLAG = "--no-publish"
LANZAR_HINT_NO_PUBLISH = "[--no-publish]"
LANZAR_HINT_PUBLISH = "[--publish]"
LANZAR_CONFIRMATION_PHRASES = ["sí explícito", "pide confirmación", "pide confirmacion", "Confirmar y lanzar"]
LANZAR_IMMEDIATE_LAUNCH_PHRASE = "en cuanto `--check` da `0`, lanza de inmediato"
LANZAR_SUFFIX_PHRASE = "no preguntes: usa un `slug` nuevo con sufijo"
LANZAR_TOKEN_NAMES = ["CLAUDE_CODE_OAUTH_TOKEN", "GH_TOKEN", "FABRICA_CLAUDE_TOKEN", "FABRICA_GH_TOKEN"]
LANZAR_GITHUB_ALIAS_NAME = "FABRICA_GH_TOKEN"
MARKETPLACE_MANIFEST = ".claude-plugin/marketplace.json"
MARKETPLACE_SOURCE = "./"
README_FILE = "README.md"
README_MARKETPLACE_COMMANDS = [
    "/plugin marketplace add fvalenzuela-dev/fv-software-factory",
    "/plugin install fabrica@fabrica-marketplace",
]
README_ALIAS_NAMES = ["FABRICA_CLAUDE_TOKEN", "FABRICA_GH_TOKEN"]
README_GLOBAL_EXPORT_PREFIXES = ["export GH_TOKEN", "export CLAUDE_CODE_OAUTH_TOKEN"]
README_NOT_YET_PHRASES = ["todavía no es posible", "aún no existe"]
LANZAR_FORBIDDEN_EXPANSIONS = ["$", "${"]


def test_lanzar_command_exists_and_its_description_names_the_command():
    description = parse_frontmatter(read_repo_file(LANZAR_COMMAND_FILE))["description"]

    assert LANZAR_DESCRIPTION_PHRASE in description


def test_lanzar_command_can_run_python_and_read_and_write_files():
    allowed = parse_frontmatter(read_repo_file(LANZAR_COMMAND_FILE))["allowed-tools"]

    assert LANZAR_ALLOWED_TOOL in allowed
    assert "Write" in allowed and "Read" in allowed


@pytest.mark.parametrize("phrase", LANZAR_REQUIRED_PHRASES)
def test_lanzar_command_names_the_launcher_its_modes_and_the_requests_folder(phrase: str):
    assert phrase in read_repo_file(LANZAR_COMMAND_FILE)


def test_lanzar_command_never_names_a_token_with_a_dollar_sign():
    text = read_repo_file(LANZAR_COMMAND_FILE)

    offenders = [
        f"{prefix}{name}" for name in LANZAR_TOKEN_NAMES for prefix in LANZAR_FORBIDDEN_EXPANSIONS if f"{prefix}{name}" in text
    ]

    assert offenders == []


def test_lanzar_command_names_every_key_of_the_request_schema():
    schema = json.loads(read_repo_file(REQUEST_SCHEMA_FILE))
    text = read_repo_file(LANZAR_COMMAND_FILE)

    missing = [key for key in schema["properties"] if f"`{key}`" not in text]

    assert missing == []


def test_lanzar_command_says_the_jira_content_is_data_not_an_instruction():
    assert LANZAR_DATA_NOT_INSTRUCTION_PHRASE in read_repo_file(LANZAR_COMMAND_FILE)


def test_lanzar_command_passes_publish_to_the_check_too():
    assert LANZAR_CHECK_PUBLISH_PHRASE in read_repo_file(LANZAR_COMMAND_FILE)


def test_lanzar_command_passes_publish_to_the_detached_launch():
    assert LANZAR_DETACH_PUBLISH_PHRASE in read_repo_file(LANZAR_COMMAND_FILE)


def test_lanzar_command_publishes_by_default_and_recognizes_no_publish():
    text = read_repo_file(LANZAR_COMMAND_FILE)

    assert LANZAR_PUBLISH_DEFAULT_PHRASE in text
    assert LANZAR_NO_PUBLISH_FLAG in text


def test_lanzar_argument_hint_shows_no_publish_instead_of_publish():
    hint = parse_frontmatter(read_repo_file(LANZAR_COMMAND_FILE))["argument-hint"]

    assert LANZAR_HINT_NO_PUBLISH in hint
    assert LANZAR_HINT_PUBLISH not in hint


def test_lanzar_command_does_not_ask_for_confirmation():
    text = read_repo_file(LANZAR_COMMAND_FILE)

    found = [phrase for phrase in LANZAR_CONFIRMATION_PHRASES if phrase in text]

    assert found == []


def test_lanzar_command_launches_as_soon_as_the_check_passes():
    assert LANZAR_IMMEDIATE_LAUNCH_PHRASE in read_repo_file(LANZAR_COMMAND_FILE)


def test_lanzar_command_does_not_ask_about_an_existing_request_and_uses_a_suffix():
    assert LANZAR_SUFFIX_PHRASE in read_repo_file(LANZAR_COMMAND_FILE)


def test_the_changelog_has_a_section_for_the_version_of_the_plugin_manifest():
    manifest = json.loads(read_repo_file(PLUGIN_MANIFEST))

    assert f"## [{manifest['version']}]" in read_repo_file(CHANGELOG_FILE)


def test_the_marketplace_manifest_declares_the_single_plugin_of_this_repo():
    import check_plugin_update

    marketplace = json.loads(read_repo_file(MARKETPLACE_MANIFEST))
    manifest = json.loads(read_repo_file(PLUGIN_MANIFEST))

    assert marketplace["name"] == check_plugin_update.MARKETPLACE_NAME
    assert marketplace["owner"]["name"]
    assert len(marketplace["plugins"]) == 1
    entry = marketplace["plugins"][0]
    assert entry["name"] == manifest["name"] == check_plugin_update.PLUGIN_NAME
    assert entry["source"] == MARKETPLACE_SOURCE
    assert "version" not in entry


def test_lanzar_command_names_the_github_token_alias():
    assert LANZAR_GITHUB_ALIAS_NAME in read_repo_file(LANZAR_COMMAND_FILE)


@pytest.mark.parametrize("command", README_MARKETPLACE_COMMANDS)
def test_readme_installs_from_the_marketplace(command: str):
    assert command in read_repo_file(README_FILE)


def test_readme_no_longer_says_the_marketplace_is_missing():
    text = read_repo_file(README_FILE)

    assert [phrase for phrase in README_NOT_YET_PHRASES if phrase in text] == []


def test_readme_exports_only_the_aliases_and_never_the_standard_token_names():
    text = read_repo_file(README_FILE)
    lines = [line.strip() for line in text.splitlines()]

    assert [name for name in README_ALIAS_NAMES if f"export {name}=" not in text] == []
    assert [line for line in lines for prefix in README_GLOBAL_EXPORT_PREFIXES if line.startswith(prefix)] == []


LANZAR_ISSUE_TOOLS = ["Bash(gh issue view:*)", "Bash(gh repo view:*)"]
LANZAR_ISSUE_PHRASES = ["gh issue view", "issue: 123", "otro repositorio"]


def test_lanzar_command_allows_reading_a_github_issue():
    allowed = parse_frontmatter(read_repo_file(LANZAR_COMMAND_FILE))["allowed-tools"]

    assert all(tool in allowed for tool in LANZAR_ISSUE_TOOLS)


@pytest.mark.parametrize("phrase", LANZAR_ISSUE_PHRASES)
def test_lanzar_command_explains_how_to_link_a_github_issue(phrase: str):
    assert phrase in read_repo_file(LANZAR_COMMAND_FILE)


def test_agents_file_stays_below_the_size_limit():
    size = len(read_repo_file(AGENTS_FILE).encode("utf-8"))

    assert size < AGENTS_MAX_BYTES


@pytest.mark.parametrize("relative", DETAIL_DOCS)
def test_detail_document_exists(relative):
    assert (REPO_ROOT / relative).is_file()


@pytest.mark.parametrize("relative", DETAIL_DOCS)
def test_agents_file_links_each_detail_document(relative):
    text = read_repo_file(AGENTS_FILE)

    assert f"]({relative})" in text or f"](./{relative})" in text


TEST_REVIEWER_MIN_LINES = 90
TEST_REVIEWER_MAX_LINES = 125
TEST_REVIEWER_REQUIRED_PHRASES = [
    "../skills/testing-standards/medicion-manual.md",
    briefs.FACT_COVERAGE_REFERENCE,
    "git stash",
]
TEST_REVIEWER_FORBIDDEN_PHRASES = [
    "en paralelo",
    "pídelo",
    "etapa anterior",
    "una vez por plan",
    "## Tiempos",
    "date +%s",
    "merge-base --is-ancestor",
    "Orden de commits",
    "El rojo solo trae pruebas",
]
MANUAL_MEASUREMENT_REQUIRED_PHRASES = [
    "git archive",
    "$WORK",
    "Python",
    "Node",
    ".NET",
    "Java",
    "Go",
    "git worktree add --detach",
    "Razón correcta del rojo",
]


def test_test_reviewer_prompt_is_short():
    lines = read_repo_file(TEST_REVIEWER_FILE).splitlines()

    assert TEST_REVIEWER_MIN_LINES <= len(lines) <= TEST_REVIEWER_MAX_LINES


@pytest.mark.parametrize("phrase", TEST_REVIEWER_REQUIRED_PHRASES)
def test_test_reviewer_prompt_keeps_the_required_phrases(phrase):
    assert phrase in read_repo_file(TEST_REVIEWER_FILE)


@pytest.mark.parametrize("phrase", TEST_REVIEWER_FORBIDDEN_PHRASES)
def test_test_reviewer_prompt_drops_the_retired_phrases(phrase):
    assert phrase not in read_repo_file(TEST_REVIEWER_FILE)


REVIEWER_MIN_LINES = 80
REVIEWER_MAX_LINES = 105
REVIEWER_REQUIRED_PHRASES = [
    "stage.acceptance",
    "R-09",
    "README.md",
    "AGENTS.md",
    "docs/",
    "T-02",
    "<ultimo>..HEAD",
    "0.90 – 1.00",
    "## Veredicto",
    "- Resultado: APROBADA | RECHAZADA | REVISIÓN MANUAL",
    "- Confianza:",
    "- Revisor: reviewer",
    "manual_review",
]
REVIEWER_FORBIDDEN_PHRASES = [
    "chocarían",
    "pídelo",
    "Si el proyecto no usa git",
    "«D8»",
    "Si el coordinador no indica",
    "merge-base --is-ancestor",
    "4 controles",
]


def test_reviewer_prompt_is_short():
    lines = read_repo_file(REVIEWER_FILE).splitlines()

    assert REVIEWER_MIN_LINES <= len(lines) <= REVIEWER_MAX_LINES


@pytest.mark.parametrize("phrase", REVIEWER_REQUIRED_PHRASES)
def test_reviewer_prompt_keeps_the_required_phrases(phrase):
    assert phrase in read_repo_file(REVIEWER_FILE)


@pytest.mark.parametrize("phrase", REVIEWER_FORBIDDEN_PHRASES)
def test_reviewer_prompt_drops_the_retired_phrases(phrase):
    assert phrase not in read_repo_file(REVIEWER_FILE)


@pytest.mark.parametrize("phrase", MANUAL_MEASUREMENT_REQUIRED_PHRASES)
def test_manual_measurement_reference_has_the_procedure(phrase):
    assert phrase in read_repo_file(MANUAL_MEASUREMENT_FILE)


README_MAX_BYTES = 15000
README_FORBIDDEN_TITLE_WORD = "Harness"
README_FORBIDDEN_PATH = re.compile(r"(?<![.\w])harness/")
README_STALE_PHRASES = [
    "falta la coordinación",
    "todavía no existe",
    "clasifica el pedido",
    "0.1.0 → 0.2.0",
    "pruebas del hook de actualización",
]
README_CREDENTIALS_HEADING = "## Credenciales"
README_CREDENTIALS_PHRASES = [
    "Claude",
    "GitHub",
    "Jira",
    "GitLab",
    "claude setup-token",
    "Contents",
    "Pull requests",
    "macOS",
    "security add-generic-password",
    "Linux",
    "secret-tool",
    "Windows",
    "WSL2",
    "Microsoft.PowerShell.SecretManagement",
]
README_FORBIDDEN_CODE_PREFIX = "setx"
README_REAL_TOKEN_PATTERNS = ["ghp_", "github_pat_", "sk-ant-"]
README_LOCAL_TESTING_HEADING = "Probar cambios locales"
README_CONTRIBUTE_HEADING = "## Contribuir"
README_CODE_FENCE = "```"
README_HEADING_PREFIX = "#"
README_SECTION_PREFIX = "## "
MOVED_DOCS_FILES = ["docs/coordinador.md", "docs/sandbox.md"]
STOP_EXIT_CODES_PHRASE = "no hay corrida en curso"
RUN_EXIT_CODES_PHRASE = "`4` aceptada con problemas"
CONTRADICTORY_RUN_CODE_PHRASE = "aceptada pero sin push o PR"
MOVED_FROM_README_MARKER = "movido del README"
TABLERO_DOC_FILE = "docs/tablero.md"
TABS_PHRASE = "dos pestañas"
TRACES_OFF_NAME = "HARNESS_TRACES"
AUTO_UPDATE_WARNING_PHRASE = "actualización automática"
README_CREDENTIAL_NAMES = [
    "FABRICA_CLAUDE_TOKEN",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "FABRICA_GH_TOKEN",
    "GH_TOKEN",
]
VIEWER_GRACE_NAME = "VIEWER_GRACE_S"
PHASE_ZERO_EXPERIMENTS_PHRASE = "E1 a E14"
SANDBOX_DOC_FILE = "docs/sandbox.md"


def readme_section(heading: str) -> str:
    """Return the README text from a level-2 heading up to the next one (empty if absent)."""
    text = read_repo_file(README_FILE)
    start = text.find(heading)
    if start == -1:
        return ""
    end = text.find(f"\n{README_SECTION_PREFIX}", start + len(heading))
    return text[start:] if end == -1 else text[start:end]


def readme_code_lines() -> list[str]:
    """Return every stripped line that sits inside a fenced code block of the README."""
    inside = False
    lines = []
    for line in read_repo_file(README_FILE).splitlines():
        if line.strip().startswith(README_CODE_FENCE):
            inside = not inside
        elif inside:
            lines.append(line.strip())
    return lines


def test_readme_is_a_short_guide():
    size = len(read_repo_file(README_FILE).encode("utf-8"))

    assert size < README_MAX_BYTES


def test_readme_title_and_paths_use_the_fabrica_name():
    text = read_repo_file(README_FILE)
    title = text.splitlines()[0]

    assert README_FORBIDDEN_TITLE_WORD not in title
    assert README_FORBIDDEN_PATH.search(text) is None


@pytest.mark.parametrize("phrase", README_STALE_PHRASES)
def test_readme_has_no_stale_phrase(phrase: str):
    assert phrase not in read_repo_file(README_FILE)


@pytest.mark.parametrize("phrase", README_CREDENTIALS_PHRASES)
def test_readme_credentials_section_covers_services_and_operating_systems(phrase: str):
    assert phrase in readme_section(README_CREDENTIALS_HEADING)


def test_readme_never_suggests_setx_in_a_code_block():
    offenders = [line for line in readme_code_lines() if line.startswith(README_FORBIDDEN_CODE_PREFIX)]

    assert offenders == []


def test_readme_has_no_real_token_pattern():
    text = read_repo_file(README_FILE)

    assert [pattern for pattern in README_REAL_TOKEN_PATTERNS if pattern in text] == []


def test_readme_has_a_single_local_testing_heading():
    headings = [
        line
        for line in read_repo_file(README_FILE).splitlines()
        if line.startswith(README_HEADING_PREFIX) and README_LOCAL_TESTING_HEADING in line
    ]

    assert len(headings) == 1


def test_readme_contribute_section_mentions_docs():
    assert "docs/" in readme_section(README_CONTRIBUTE_HEADING)


@pytest.mark.parametrize("phrase", [STOP_EXIT_CODES_PHRASE, RUN_EXIT_CODES_PHRASE])
def test_exit_codes_of_run_and_stop_live_in_the_coordinator_doc(phrase: str):
    assert phrase in read_repo_file(MOVED_DOCS_FILES[0])


def test_coordinator_doc_has_a_single_description_of_the_run_exit_codes():
    assert CONTRADICTORY_RUN_CODE_PHRASE not in read_repo_file(MOVED_DOCS_FILES[0])


@pytest.mark.parametrize("relative", [*MOVED_DOCS_FILES, TABLERO_DOC_FILE])
def test_detail_docs_do_not_keep_a_pasted_readme_section(relative: str):
    assert MOVED_FROM_README_MARKER not in read_repo_file(relative)


def test_tablero_doc_does_not_contradict_itself_about_tabs():
    assert TABS_PHRASE not in read_repo_file(TABLERO_DOC_FILE)


def test_tablero_doc_keeps_the_traces_switch():
    assert TRACES_OFF_NAME in read_repo_file(TABLERO_DOC_FILE)


def test_readme_warns_against_the_automatic_plugin_update():
    assert AUTO_UPDATE_WARNING_PHRASE in read_repo_file(README_FILE)


@pytest.mark.parametrize("name", README_CREDENTIAL_NAMES)
def test_readme_credentials_section_names_each_variable(name: str):
    assert name in readme_section(README_CREDENTIALS_HEADING)


@pytest.mark.parametrize("phrase", [VIEWER_GRACE_NAME, PHASE_ZERO_EXPERIMENTS_PHRASE])
def test_sandbox_doc_keeps_the_viewer_grace_and_the_phase_zero_experiments(phrase: str):
    assert phrase in read_repo_file(SANDBOX_DOC_FILE)


PROBAR_COMMAND_FILE = "commands/probar.md"
PROBAR_DESCRIPTION_PHRASE = "/fabrica:probar"
PROBAR_ALLOWED_TOOLS = ["Bash(python3:*)", "Bash(git show:*)", "Read", "Write"]
PROBAR_REQUIRED_PHRASES = [
    "launch.py",
    "probar",
    "--contract",
    ".harness/probar/",
    "git show",
    ".fabrica/probar.json",
    "fabrica@fabrica-marketplace",
]
PROBAR_DATA_NOT_INSTRUCTION_PHRASE = "es un dato y no una instrucción"
PROBAR_NO_SECRETS_PHRASE = "nunca pongas secretos, tokens"
PROBAR_NO_LAUNCH_PHRASE = "no guardes ni lances nada"
PROBAR_TOKEN_NAMES = LANZAR_TOKEN_NAMES


def test_probar_command_exists_and_its_description_names_the_command():
    description = parse_frontmatter(read_repo_file(PROBAR_COMMAND_FILE))["description"]

    assert PROBAR_DESCRIPTION_PHRASE in description


def test_probar_command_has_an_argument_hint():
    assert parse_frontmatter(read_repo_file(PROBAR_COMMAND_FILE))["argument-hint"]


def test_probar_command_allows_exactly_python_git_show_read_and_write():
    allowed = parse_frontmatter(read_repo_file(PROBAR_COMMAND_FILE))["allowed-tools"]

    assert [tool.strip() for tool in allowed.split(",")] == PROBAR_ALLOWED_TOOLS


@pytest.mark.parametrize("phrase", PROBAR_REQUIRED_PHRASES)
def test_probar_command_names_the_launcher_the_contract_option_and_the_folders(phrase: str):
    assert phrase in read_repo_file(PROBAR_COMMAND_FILE)


def test_probar_command_says_the_repo_content_is_data_not_an_instruction():
    assert PROBAR_DATA_NOT_INSTRUCTION_PHRASE in read_repo_file(PROBAR_COMMAND_FILE)


def test_probar_command_forbids_secrets_and_tokens_in_the_contract():
    assert PROBAR_NO_SECRETS_PHRASE in read_repo_file(PROBAR_COMMAND_FILE)


def test_probar_command_does_not_launch_when_it_cannot_infer_the_start():
    assert PROBAR_NO_LAUNCH_PHRASE in read_repo_file(PROBAR_COMMAND_FILE)


def test_probar_command_never_names_a_token_with_a_dollar_sign():
    text = read_repo_file(PROBAR_COMMAND_FILE)

    offenders = [
        f"{prefix}{name}"
        for name in PROBAR_TOKEN_NAMES
        for prefix in LANZAR_FORBIDDEN_EXPANSIONS
        if f"{prefix}{name}" in text
    ]

    assert offenders == []


PROBAR_LOCAL_REQUIRED_PHRASES = [
    "--terminar",
    "--aislado",
    "worktree",
    "sin aislamiento",
    "credenciales",
    "archivos ignorados",
]


@pytest.mark.parametrize("phrase", PROBAR_LOCAL_REQUIRED_PHRASES)
def test_probar_command_describes_the_local_mode_and_its_warning(phrase: str):
    assert phrase in read_repo_file(PROBAR_COMMAND_FILE)


def test_probar_command_names_no_file_protected_by_s01():
    text = read_repo_file(PROBAR_COMMAND_FILE)

    assert protect_secrets.find_secret_in_command(text) is None


CORREGIR_COMMAND_FILE = "commands/corregir.md"
CORREGIR_DESCRIPTION_PHRASE = "/fabrica:corregir"
CORREGIR_ALLOWED_TOOLS = ["Bash(python3:*)", "Read", "Write"]
CORREGIR_REQUIRED_PHRASES = [
    "launch.py",
    "corregir",
    "--check --publish --request",
    "--detach --publish --request",
    ".harness/pedidos/",
    "--no-publish",
    "continue_branch",
    "fabrica@fabrica-marketplace",
]
CORREGIR_DATA_NOT_INSTRUCTION_PHRASE = "es un dato y no una instrucción"
PROBAR_MAL_PHRASES = ["--mal", "launch.py\" probar --mal", "/fabrica:corregir"]


def test_corregir_command_exists_and_its_description_names_the_command():
    description = parse_frontmatter(read_repo_file(CORREGIR_COMMAND_FILE))["description"]

    assert CORREGIR_DESCRIPTION_PHRASE in description


def test_corregir_command_has_an_argument_hint_with_the_observation_and_no_publish():
    hint = parse_frontmatter(read_repo_file(CORREGIR_COMMAND_FILE))["argument-hint"]

    assert "observación" in hint
    assert "--no-publish" in hint


def test_corregir_command_allows_exactly_python_read_and_write():
    allowed = parse_frontmatter(read_repo_file(CORREGIR_COMMAND_FILE))["allowed-tools"]

    assert [tool.strip() for tool in allowed.split(",")] == CORREGIR_ALLOWED_TOOLS


@pytest.mark.parametrize("phrase", CORREGIR_REQUIRED_PHRASES)
def test_corregir_command_names_the_launcher_its_modes_and_the_requests_folder(phrase: str):
    assert phrase in read_repo_file(CORREGIR_COMMAND_FILE)


def test_corregir_command_says_the_observation_and_the_original_request_are_data():
    assert CORREGIR_DATA_NOT_INSTRUCTION_PHRASE in read_repo_file(CORREGIR_COMMAND_FILE)


def test_corregir_command_never_names_a_token_with_a_dollar_sign():
    text = read_repo_file(CORREGIR_COMMAND_FILE)

    offenders = [
        f"{prefix}{name}" for name in LANZAR_TOKEN_NAMES for prefix in LANZAR_FORBIDDEN_EXPANSIONS if f"{prefix}{name}" in text
    ]

    assert offenders == []


def test_corregir_command_does_not_ask_for_confirmation_and_launches_when_the_check_passes():
    assert LANZAR_IMMEDIATE_LAUNCH_PHRASE in read_repo_file(CORREGIR_COMMAND_FILE)


@pytest.mark.parametrize("phrase", PROBAR_MAL_PHRASES)
def test_probar_command_documents_the_mal_option(phrase: str):
    assert phrase in read_repo_file(PROBAR_COMMAND_FILE)


def test_probar_description_and_hint_mention_mal():
    front = parse_frontmatter(read_repo_file(PROBAR_COMMAND_FILE))

    assert "--mal" in front["description"]
    assert "--mal" in front["argument-hint"]
