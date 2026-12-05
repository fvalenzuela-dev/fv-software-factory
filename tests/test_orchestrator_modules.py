"""Structural checks for the orchestrator skills: frontmatter, moved rules and valid references."""

import json
import re
from pathlib import Path
from typing import List

import board
import pytest
import telemetry_export

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = REPO_ROOT / "skills"
FRONTMATTER_PATTERN = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
MARKDOWN_LINK_PATTERN = re.compile(r"\]\((?!https?://|#|mailto:)([^)#\s]+)")
REPO_PATH_PATTERN = re.compile(r"`((?:agents|skills|commands)/[\w./-]+\.md)`")
COMBINATION_TABLE_HEADER_PATTERN = re.compile(r"\|\s*Situación\s*\|\s*Acción\s*\|")

SKILL_CITATION_PATTERN = re.compile(r"(?<![/\w])harness:([\w-]+)")
CITATION_SOURCES = ["skills/*/SKILL.md", "commands/*.md", "agents/*.md"]
SIGUIENTE_COMMAND = "commands/siguiente.md"
SELF_EVALUATION_SKILL = "skills/self-evaluation/SKILL.md"

ORCHESTRATOR = "agents/orchestrator.md"
MAX_CORE_WORDS = 2000
CORE_SKILL_NAMES = ["full-path", "direct-path", "paused-job", "self-evaluation"]
HEADING_PATTERN = re.compile(r"^#+\s+(.*?)\s*$", re.MULTILINE)
QUOTED_TITLE_PATTERN = re.compile(r'"([^"]+)"')
CORE_QUOTED_TITLE_PATTERN = re.compile(r'"([^"]+)" del núcleo')
RETIRED_MIGRATION_PHRASES = ["durante la migración", "El detalle vive en", "Detalle en la sección"]
MOVED_MECHANICS = [r"git log --grep", r"git diff --shortstat", r"--numstat", r"(?<![\d.])0\.7(?!\d)"]
SCRIPT_LOCATION_MARKER = "installed_plugins.json"
SCRIPT_LOCATION_FILES = [
    "skills/full-path/SKILL.md",
    "skills/direct-path/SKILL.md",
    "skills/paused-job/SKILL.md",
]
REFERENCE_SOURCES = ["AGENTS.md", "README.md", "agents/*.md", "skills/*/SKILL.md", "commands/*.md"]

NEW_SKILLS = ["full-path", "direct-path", "paused-job"]
REFERENCE_FILES = [SIGUIENTE_COMMAND, SELF_EVALUATION_SKILL]

OMISSION_RULE = "un revisor que no responde o no entrega el bloque de veredicto cuenta como confianza < 0.7"

MOVED_RULES = {
    "full-path": [
        "plan-path",
        "gh pr list",
        "SendMessage",
        "revisión <k>:",
        "Plan cambió:",
        "board.py combine",
        "next-k",
        "diff-check --base <base> --mode stage",
        "review-start",
        "--stage <N>",
        "`approve`: ",
        "Declara en `review-start` solo a los revisores que participan",
        "Si `pause.reason` es `three_rejections`",
        "Antes de pedirla corre el exportador",
        "base siguiente",
        "Cierre de etapa",
        "una línea por etapa",
        "telemetry_export.py\" --root \"$(git rev-parse --show-toplevel)\" --id <id> --stage <N>",
        "architect-howard",
        "antes de cualquier `stage-set … returned`",
        "(y `🔁 Devuelta` en el plan) y luego `pause --stage <N>`",
        "--reason <pause.reason> --stage <N> --detail <pause.detail>",
        "`reasons` de `combine`",
        "ruta **absoluta**",
        "`rejection_base`",
        "nunca entra en la pausa",
        "Nunca se trabaja sobre una protegida",
        "Cierra el trabajo con `close`",
        "un `implementer` nuevo",
        "o sus respuestas cambian la propuesta",
        "`✅ Aprobada` en el plan",
        "`🔁 Devuelta` en el plan",
        "`🔍 En revisión` en el plan",
    ],
    "direct-path": [
        "Lo hago directo",
        "avise con `Escalar: <motivo>`",
        "diff-check --base <base> --mode direct",
        "--direct --result",
        "harness:full-path",
        "harness:self-evaluation",
        "harness:paused-job",
        "ámbito `<id>` sin `-E<N>`",
        "revisión <k>:",
        "Ante la duda, rama nueva",
        "`job-start --path directo`",
        "que el `test-reviewer` no participa",
        "evidencia TDD básica",
        "`combine` no cuenta rechazos en el camino directo",
        "registras la pausa con `pause --reason three_rejections --detail <texto>` sin `--stage`",
        "(el exportador calcula `reanudado`)",
        "una ruta relativa a la raíz del proyecto hace fallar",
        "los 3 rechazos los cuentas tú",
        "se devuelve aunque otro revisor dude",
        "`next-k --id <id>` sin `--stage`",
        "`verdict --file` con la ruta **absoluta**",
        "`reanudado: true`",
        "Esto creció: paso al flujo completo porque",
        "registra el plan con `job-start --plan <ruta>`",
        "haz push de la rama",
        "sin pedir `--stage`",
        "`approve`: sigue con el cierre",
        "SHA base de la etapa 1",
    ],
    "paused-job": [
        "disable-model-invocation",
        "desde `rejection_base` (`rejections - rejection_base`",
        "approved_by",
        "notas/",
        "close --result stopped",
        "SendMessage",
        "nunca por iniciativa tuya",
        "`/loop`",
        "ignóralo y dilo en una línea",
        "una línea JSON con la pausa que quitó",
        "Si el plan no está en esa ruta",
        "`next-k --id <id> --stage <N>`",
        "no relaja `T-12`",
        "`✅ Aprobada` en el plan",
        "`🔁 Devuelta` en el plan",
        "aprobada por una persona",
        "un `implementer` nuevo",
        "ahora - since",
        "no salta ningún control posterior",
        "Cierra la etapa como siempre",
        "en la misma etapa",
    ],
    ORCHESTRATOR: [
        "Invariantes",
        "si dudas, cárgala",
        "${CLAUDE_PLUGIN_ROOT}/board/board.py",
        "installed_plugins.json",
        "`combine`",
        "`next-k`",
        "`diff-check`",
        "`review-start`",
        "plan por etapas y revisores",
        "apruebas una etapa",
        "--stage \"N\\|nombre\"",
        "si el archivo se pierde se vuelve a crear desde el plan",
        "cierre del plan",
        "arquitecto sin `.harness/`",
        "(dinero, reglas de negocio centrales)",
        "Elegir el camino",
        "architect-howard",
        "S-01",
        "Lo hago directo",
    ],
    "agents/planner.md": [
        "sin contar pruebas",
        "8 archivos",
        "el `HEAD` al aprobar la etapa anterior",
        "antes de la etapa que los toca",
        "se implementa la etapa 1",
        "Una línea por etapa",
    ],
    "agents/implementer.md": [
        "una etapa de un plan",
        "en la misma etapa",
        "avísalo",
        "solo las pruebas",
    ],
    "agents/reviewer.md": [
        "SHA base de la etapa",
        "número de la etapa",
        "<ultimo>..HEAD",
        "Plan cambió: sí",
        OMISSION_RULE,
    ],
    "agents/test-reviewer.md": [
        "SHA base de la etapa",
        "primera etapa con código",
        "<ultimo>..HEAD",
        "una sola corrida por ronda de revisión de la etapa",
        "El rojo solo trae pruebas",
        "Las pruebas que ya existían deben pasar",
    ],
    "AGENTS.md": [
        "SHA base de la etapa",
        OMISSION_RULE,
        "## Ejecución por etapas",
        "cada etapa es su propia ronda",
        "sin contar las pruebas",
        "`board.py diff-check --mode stage`",
        "un exceso es solo una fricción",
    ],
    SIGUIENTE_COMMAND: [
        'backlog.py" mark --status done',
        "mientras tanto queda `[~]`",
        "nunca encadenes",
        "Si el ítem es ambiguo",
        "usa el `<id>` con que se marcó",
        "falla con código 2 y no cierra nada",
        "nunca retoma, aprueba ni devuelve un trabajo pausado",
        "anótalo como fricción y sigue",
    ],
    SELF_EVALUATION_SKILL: [
        "cambia `fuente` a `\"hooks+manual\"`",
        "`date +%s` (guardado primero en una variable y comprobado)",
        "arquitecto sin `.harness/`",
        "no frenes la etapa: reejecuta el exportador",
        "--stage <N>",
        "## Etapa <N>",
        "Total de la etapa",
        "- **Resultado:** ",
        "`etapa_total`",
        "una línea con `tanda` es de un plan anterior",
        "se usan las nuevas",
        "Por etapa: `--stage <N>`",
        "`revision_pared` lleva solo `segundos`",
    ],
    "testing-standards": [
        "el \"antes\" es la base de la etapa, ya aprobada",
        "una sola vez por ronda de revisión de la etapa",
        "la clave nueva del contrato de datos",
        "la opción de línea de comandos nueva",
    ],
}


def read_destination(key: str) -> str:
    """Return the text of a moved-rules destination: a skill name or a repo-relative file."""
    if key.endswith(".md"):
        path = REPO_ROOT / key
        assert path.is_file(), f"missing file: {path}"
        return path.read_text(encoding="utf-8")
    return read_skill(key)


def read_skill(name: str) -> str:
    """Return the text of a skill, failing with a clear message when it does not exist."""
    path = SKILLS_DIR / name / "SKILL.md"
    assert path.is_file(), f"missing skill file: {path}"
    return path.read_text(encoding="utf-8")


def parse_frontmatter(text: str) -> dict:
    """Parse the flat ``key: value`` frontmatter of a skill."""
    match = FRONTMATTER_PATTERN.match(text)
    assert match, "missing frontmatter"
    fields = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


@pytest.mark.parametrize("name", NEW_SKILLS)
def test_skill_frontmatter_has_name_of_its_folder_and_a_description(name):
    fields = parse_frontmatter(read_skill(name))

    assert fields.get("name") == name
    assert fields.get("description")


@pytest.mark.parametrize("name", NEW_SKILLS)
def test_skill_description_says_when_to_load_it(name):
    description = parse_frontmatter(read_skill(name))["description"]

    assert "Cargar" in description


@pytest.mark.parametrize(
    ("name", "marker"),
    [(name, marker) for name, markers in MOVED_RULES.items() for marker in markers],
)
def test_moved_rule_marker_exists_in_its_destination(name, marker):
    text = read_destination(name)

    assert marker in text


def missing_references(path: Path, text: str) -> List[str]:
    """Return the relative links and repo paths cited in ``text`` that do not exist."""
    links = [(path.parent / target).resolve() for target in MARKDOWN_LINK_PATTERN.findall(text)]
    repo_paths = [REPO_ROOT / target for target in REPO_PATH_PATTERN.findall(text)]
    return [str(target) for target in links + repo_paths if not target.exists()]


@pytest.mark.parametrize("name", NEW_SKILLS)
def test_skill_references_point_to_existing_files(name):
    path = SKILLS_DIR / name / "SKILL.md"

    assert missing_references(path, read_skill(name)) == []


@pytest.mark.parametrize("name", NEW_SKILLS)
def test_skill_does_not_copy_the_combination_table(name):
    text = read_skill(name)

    assert COMBINATION_TABLE_HEADER_PATTERN.search(text) is None


@pytest.mark.parametrize("relative", REFERENCE_FILES)
def test_changed_file_references_point_to_existing_files(relative):
    assert missing_references(REPO_ROOT / relative, read_destination(relative)) == []


def test_cited_harness_skills_exist_as_skill_folders():
    sources = [path for pattern in CITATION_SOURCES for path in REPO_ROOT.glob(pattern)]

    missing = sorted(
        f"{source.relative_to(REPO_ROOT)}: harness:{skill}"
        for source in sources
        for skill in SKILL_CITATION_PATTERN.findall(source.read_text(encoding="utf-8"))
        if not (SKILLS_DIR / skill / "SKILL.md").is_file()
    )

    assert missing == []


def test_siguiente_command_no_longer_points_to_the_orchestrator_section():
    text = read_destination(SIGUIENTE_COMMAND)

    assert "agents/orchestrator.md" not in text


def test_direct_path_does_not_close_the_job_on_the_third_rejection():
    text = read_skill("direct-path")

    assert "close --result stopped" not in text


def test_direct_path_states_the_returned_rejection_rule_once():
    text = read_skill("direct-path")

    assert text.count("se devuelve aunque otro revisor dude") == 1


def test_siguiente_command_states_one_item_per_invocation_once():
    text = read_destination(SIGUIENTE_COMMAND)

    assert text.count("por invocación") == 1


def core_body() -> str:
    """Return the orchestrator prompt without its frontmatter."""
    text = read_destination(ORCHESTRATOR)
    return FRONTMATTER_PATTERN.sub("", text, count=1)


def core_headings() -> List[str]:
    """Return the titles of every heading of the orchestrator prompt."""
    return HEADING_PATTERN.findall(core_body())


def trigger_table_rows() -> List[str]:
    """Return the Markdown table rows of the orchestrator prompt that mention a harness skill."""
    return [line for line in core_body().splitlines() if line.startswith("|") and "harness:" in line]


def test_core_body_has_at_most_the_word_limit():
    words = len(core_body().split())

    assert words <= MAX_CORE_WORDS


@pytest.mark.parametrize("skill", CORE_SKILL_NAMES)
def test_core_trigger_table_names_each_skill_with_its_exact_name(skill):
    rows = trigger_table_rows()

    assert any(f"`harness:{skill}`" in row for row in rows)


def test_core_has_an_invariants_section_with_the_critical_rules():
    body = core_body()
    section = body.split("# Invariantes", 1)[1].split("\n# ", 1)[0] if "# Invariantes" in body else ""

    missing = [marker for marker in ["`resume`", "`main`", "`board.py`", "T-12", "R-09", "S-01"] if marker not in section]

    assert section
    assert missing == []


@pytest.mark.parametrize("mechanic", MOVED_MECHANICS)
def test_core_no_longer_contains_the_moved_mechanics(mechanic):
    assert re.search(mechanic, core_body()) is None


def test_core_direct_thresholds_match_the_board_constants():
    body = core_body()
    expected = [
        f"**{board.MAX_DIRECT_CHANGE_FILES} archivos de cambio**",
        f"**{board.MAX_DIRECT_CHANGE_LINES} líneas cambiadas**",
        f"**{board.MAX_DIRECT_TOTAL_LINES} líneas**",
    ]

    assert [phrase for phrase in expected if phrase not in body] == []


@pytest.mark.parametrize("relative", SCRIPT_LOCATION_FILES)
def test_script_location_lives_only_in_the_core(relative):
    assert SCRIPT_LOCATION_MARKER not in read_destination(relative)


def orchestrator_section_references() -> List[str]:
    """Return the quoted titles cited next to ``agents/orchestrator.md`` that are not headings of it."""
    titles = core_headings()
    cited = []
    for pattern in REFERENCE_SOURCES:
        for path in REPO_ROOT.glob(pattern):
            if path.name == "orchestrator.md":
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                if "agents/orchestrator.md" in line:
                    cited += [(path, title) for title in QUOTED_TITLE_PATTERN.findall(line)]
                cited += [(path, title) for title in CORE_QUOTED_TITLE_PATTERN.findall(line)]
    return sorted({f"{path.relative_to(REPO_ROOT)}: {title}" for path, title in cited if title not in titles})


def test_orchestrator_section_references_point_to_existing_headings():
    assert orchestrator_section_references() == []


@pytest.mark.parametrize("phrase", RETIRED_MIGRATION_PHRASES)
def test_agents_file_no_longer_describes_the_migration_or_points_to_orchestrator_sections(phrase):
    text = read_destination("AGENTS.md")

    assert phrase not in text


def test_retomar_command_tells_to_load_the_paused_job_skill():
    text = read_destination("commands/retomar.md")

    assert "carga `harness:paused-job`" in text


DOC_FILES = ["AGENTS.md", "README.md"]
SMOKE_SECTION_TITLE = "### Probar cambios locales"
SMOKE_SCENARIO_MARKERS = {
    "1": ["SendMessage", "harness:full-path", "stage_set", "revisión 1:", "una etapa", "e<N>-i1-"],
    "2": ["low_confidence", "waiting_human", "harness:full-path", "pide un plan"],
    "3": ["harness:direct-path", "harness:full-path", "prefiero el flujo completo", "Esto creció"],
    "4": [
        "/harness:retomar",
        "harness:paused-job",
        "después de `board.py resume`",
        "aprobar",
        "devolver",
        "el orquestador sigue con la etapa siguiente",
    ],
    "5": ["/harness:siguiente", "backlog.md"],
}
SMOKE_GENERAL_MARKERS = ["/harness:tablero", "board.json", "excepto"]
SMOKE_BLOCK_PATTERN = re.compile(r"^\*\*(\d)\. ", re.MULTILINE)


def direct_threshold_phrases() -> List[str]:
    """Return the numeric phrases of the direct path limits that only the core and board.py may state."""
    return [
        f"{board.MAX_DIRECT_CHANGE_FILES} archivos de cambio",
        f"{board.MAX_DIRECT_CHANGE_LINES} líneas",
        f"{board.MAX_DIRECT_TOTAL_LINES} líneas",
    ]


def stage_threshold_phrases() -> List[str]:
    """Return the numeric phrases of the stage size limits that live in planner, full-path and board.py."""
    return ["400 líneas", f"{board.MAX_STAGE_LINES} líneas", f"{board.MAX_STAGE_FILES} archivos"]


def smoke_section() -> str:
    """Return the text of the README section that lists the orchestrator smoke scenarios."""
    text = read_destination("README.md")
    if SMOKE_SECTION_TITLE not in text:
        return ""
    return text.split(SMOKE_SECTION_TITLE, 1)[1].split("\n### ", 1)[0]


@pytest.mark.parametrize("relative", DOC_FILES)
def test_docs_do_not_repeat_the_direct_path_thresholds(relative):
    text = read_destination(relative)

    assert [phrase for phrase in direct_threshold_phrases() if phrase in text] == []


@pytest.mark.parametrize("relative", DOC_FILES)
def test_docs_do_not_repeat_the_stage_size_thresholds(relative):
    text = read_destination(relative)

    assert [phrase for phrase in stage_threshold_phrases() if phrase in text] == []


@pytest.mark.parametrize("relative", DOC_FILES)
def test_docs_point_to_the_core_or_the_direct_path_skill(relative):
    text = read_destination(relative)

    assert "agents/orchestrator.md" in text or "skills/direct-path/SKILL.md" in text


def smoke_blocks() -> dict:
    """Return the text of each numbered smoke scenario, keyed by its number."""
    section = smoke_section()
    starts = list(SMOKE_BLOCK_PATTERN.finditer(section))
    blocks = {}
    for index, match in enumerate(starts):
        end = starts[index + 1].start() if index + 1 < len(starts) else len(section)
        blocks[match.group(1)] = section[match.start() : end]
    return blocks


@pytest.mark.parametrize("scenario", sorted(SMOKE_SCENARIO_MARKERS))
def test_readme_smoke_section_covers_each_scenario_in_its_own_block(scenario):
    block = smoke_blocks().get(scenario, "")

    missing = [marker for marker in SMOKE_SCENARIO_MARKERS[scenario] if marker not in block]

    assert block
    assert missing == []


def test_readme_smoke_section_states_where_to_check_and_the_load_order_exception():
    section = smoke_section()

    assert [marker for marker in SMOKE_GENERAL_MARKERS if marker not in section] == []


RENAMED_SKILL_OLD_NAME = "batch" + "-flow"


def test_renamed_skill_old_name_has_no_live_reference_and_no_folder():
    files = [path for pattern in REFERENCE_SOURCES for path in REPO_ROOT.glob(pattern)]

    stale = sorted(
        str(path.relative_to(REPO_ROOT))
        for path in files
        if RENAMED_SKILL_OLD_NAME in path.read_text(encoding="utf-8")
    )

    assert stale == []
    assert not (REPO_ROOT / "skills" / RENAMED_SKILL_OLD_NAME).exists()


NO_BATCH_FILES = [
    "agents/planner.md",
    "agents/implementer.md",
    "agents/reviewer.md",
    "agents/test-reviewer.md",
    ORCHESTRATOR,
    "skills/full-path/SKILL.md",
    "skills/direct-path/SKILL.md",
    "skills/paused-job/SKILL.md",
    SELF_EVALUATION_SKILL,
    "skills/testing-standards/SKILL.md",
    "AGENTS.md",
    "README.md",
    *sorted(str(path.relative_to(REPO_ROOT)) for path in REPO_ROOT.glob("commands/*.md")),
]
HISTORICAL_LINE_PATTERN = re.compile(r"hist[óo]ric[ao]", re.IGNORECASE)
EXAMPLE_LINE_PREFIX = "{"
HISTORICAL_EXEMPT_FILES = [SELF_EVALUATION_SKILL, "AGENTS.md", "README.md"]
HISTORICAL_PROMPT_SAMPLE = "Las tandas ya no existen (nota histórica).\nUna línea limpia."
RESULT_PLACEHOLDER = "<APROBADA | RECHAZADA | REVISIÓN MANUAL | sin veredicto>"
IMPLEMENTER_AGENT = "implementer"
OPTIONAL_EXAMPLE_KEYS = {"reanudado"}
RETIRED_EXAMPLE_KEYS = {"tanda", "etapas"}
BATCH_VOCABULARY_PATTERN = re.compile(
    r"\btandas?\b|\bbatch(?:es)?\b|--batch|--scope|approve_batch|overlap-check|batch-flow|--mode batch",
    re.IGNORECASE,
)
OUT_OF_SCOPE_RED_RULE_TOKEN = "SystemExit"
AGENT_CATALOG_ROWS = ["`planner`", "`implementer`", "`reviewer`", "`test-reviewer`"]
VERDICT_SECTION_TITLE = "## Contrato de veredicto"
FENCE_MARKER = "```"
OBSOLETE_VERDICT_PHRASES = ["### Etapa <N>", "lista de etapas a revisar", "SHA base** de la tanda"]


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


def exporter_line_keys() -> set:
    """Return the keys of an ``eventos.jsonl`` line as the exporter writes them."""
    meta = telemetry_export.Meta("project", "plan", None, "completo", "2026-01-01T00:00:00Z")
    empty_tokens = {field: None for field, _ in telemetry_export.TOKEN_FIELDS}
    line = telemetry_export.make_line(
        meta, "reviewer", 1, stage=1, path_kind="completo", seconds=None, tokens=empty_tokens
    )
    return {key for key in line if not key.startswith(telemetry_export.EXTRA_PREFIX)}


def verdict_contract_section() -> str:
    """Return the text of the "Contrato de veredicto" section of AGENTS.md."""
    section = []
    in_section = False
    in_fence = False
    for line in read_destination("AGENTS.md").splitlines():
        if line.startswith(FENCE_MARKER):
            in_fence = not in_fence
        if not in_fence and line.startswith("## "):
            in_section = line.startswith(VERDICT_SECTION_TITLE)
        if in_section:
            section.append(line)
    return "\n".join(section)


@pytest.mark.parametrize("relative", NO_BATCH_FILES)
def test_file_does_not_mention_batches(relative):
    allow_historical = relative in HISTORICAL_EXEMPT_FILES

    assert batch_vocabulary_lines(read_destination(relative), allow_historical) == []


def test_historical_exemption_is_only_for_the_listed_files():
    assert HISTORICAL_EXEMPT_FILES == [SELF_EVALUATION_SKILL, "AGENTS.md", "README.md"]
    assert batch_vocabulary_lines(HISTORICAL_PROMPT_SAMPLE) == [HISTORICAL_PROMPT_SAMPLE.splitlines()[0]]
    assert batch_vocabulary_lines(HISTORICAL_PROMPT_SAMPLE, allow_historical=True) == []


@pytest.mark.parametrize("name", AGENT_CATALOG_ROWS)
def test_agents_catalog_row_does_not_mention_batches(name):
    rows = [line for line in read_destination("AGENTS.md").splitlines() if line.startswith(f"| [{name}]")]

    assert len(rows) == 1
    assert batch_vocabulary_lines(rows[0]) == []


def test_verdict_contract_has_a_single_block_without_batch_vocabulary():
    section = verdict_contract_section()

    assert section
    assert [phrase for phrase in OBSOLETE_VERDICT_PHRASES if phrase in section] == []
    assert batch_vocabulary_lines(section) == []


def test_full_path_pause_step_states_the_returned_stage_set_once():
    text = read_destination("skills/full-path/SKILL.md")
    lines = [line for line in text.splitlines() if "three_rejections" in line and "stage-set" in line]

    assert len(lines) == 1
    assert lines[0].count("stage-set … returned") == 1


def test_self_evaluation_examples_match_the_lines_the_exporter_writes():
    text = read_destination(SELF_EVALUATION_SKILL)
    example_lines = [line for line in text.splitlines() if line.startswith(EXAMPLE_LINE_PREFIX)]
    examples = [json.loads(line) for line in example_lines]
    expected = exporter_line_keys()

    assert examples
    for example in examples:
        assert not RETIRED_EXAMPLE_KEYS & set(example)
        assert set(example) - OPTIONAL_EXAMPLE_KEYS == expected - OPTIONAL_EXAMPLE_KEYS
        if example["agente"] == IMPLEMENTER_AGENT:
            assert example["reanudado"] is False


def test_self_evaluation_result_bullet_matches_the_exporter_bullet():
    lines = read_destination(SELF_EVALUATION_SKILL).splitlines()

    assert telemetry_export.RESULT_BULLET.format(RESULT_PLACEHOLDER) in lines


def test_test_reviewer_does_not_define_extra_valid_red_reasons():
    assert OUT_OF_SCOPE_RED_RULE_TOKEN not in read_destination("agents/test-reviewer.md")


RED_REASONS_TABLE = 'tabla "Razón correcta del rojo"'
RED_ENUMERATION_PHRASES = ["ImportError", "una aserción o un error que nombre exactamente"]
RED_REASONS_FILES = ["agents/implementer.md", "agents/test-reviewer.md"]
OLD_EXECUTION_TITLE = "## Ejecución por tandas"
CHANGELOG_UNRELEASED_TITLE = "## [Sin publicar]"
CHANGELOG_SECTION_PATTERN = re.compile(r"^## ", re.MULTILINE)
CHANGELOG_SUBSECTION_TITLES = ["### Agregado", "### Cambiado"]
UNPUBLISHED_VOCABULARY = ["batch-flow", "overlap-check", "approve_batch", "--scope", "--mode batch"]
CHANGELOG_NET_MARKERS = ["schema_version: 2", "eventos.jsonl", "(incompatible)", "--stage"]
SELF_EVALUATION_WALL_TOKENS_PHRASE = "`revision_pared`, `etapa_total`"


@pytest.mark.parametrize("relative", RED_REASONS_FILES)
def test_red_reasons_point_to_the_t12_table_instead_of_listing_them(relative):
    text = read_destination(relative)

    assert RED_REASONS_TABLE in text
    assert [phrase for phrase in RED_ENUMERATION_PHRASES if phrase in text] == []


def test_agents_file_has_the_stage_execution_section_and_not_the_batch_one():
    text = read_destination("AGENTS.md")

    assert OLD_EXECUTION_TITLE not in text
    assert "## Ejecución por etapas" in text.splitlines()


def changelog_section(text: str, title: str) -> str:
    """Return the body of the changelog section whose heading starts with ``title``."""
    section = text.split(title, 1)[1]
    return CHANGELOG_SECTION_PATTERN.split(section, 1)[0]


def current_changelog_section(text: str, version: str) -> str:
    """Return ``[Sin publicar]`` if it has content, else the section of ``version``."""
    unreleased = changelog_section(text, CHANGELOG_UNRELEASED_TITLE)
    if unreleased.strip():
        return unreleased
    return changelog_section(text, f"## [{version}]")


def current_changelog() -> str:
    """Return the current section of CHANGELOG.md for the version in plugin.json."""
    text = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    manifest = json.loads((REPO_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    return current_changelog_section(text, manifest["version"])


CHANGELOG_SAMPLE_BODY = "\n### Agregado\n- algo\n\n"
CHANGELOG_SAMPLE_OLD = "## [0.1.0] - 2026-01-01\n### Agregado\n- viejo\n"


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


@pytest.mark.parametrize("title", CHANGELOG_SUBSECTION_TITLES)
def test_current_changelog_has_each_subsection_once(title):
    assert current_changelog().splitlines().count(title) == 1


def test_current_changelog_describes_the_net_state_without_unpublished_features():
    section = current_changelog()

    assert [word for word in UNPUBLISHED_VOCABULARY if word in section] == []
    assert [marker for marker in CHANGELOG_NET_MARKERS if marker not in section] == []


def test_self_evaluation_does_not_give_tokens_to_the_wall_line():
    text = read_destination(SELF_EVALUATION_SKILL)

    assert SELF_EVALUATION_WALL_TOKENS_PHRASE not in text
