/**
 * Single-screen board: run cards with a mini timeline, the cascade of the chosen run (code steps, agents,
 * tool marks and model logos drawn as SVG) and the detail of the chosen step or agent (gates or
 * tools). It polls the local API every half second, asks only for what is running or new
 * and keeps the selected run in the URL hash as <run>. It never parses HTML and loads nothing external.
 *
 * It also shares its SVG, fetch and formatting helpers with stats.js through window.harnessShared.
 *
 * It runs after the inline script of dashboard.html in the same page, so everything lives inside one
 * function scope (no global name can collide) and it reuses that script's fill(), el() and label().
 */
(() => {
"use strict";

const SVG_NAMESPACE = "http://www.w3.org/2000/svg";
const POLL_INTERVAL_MS = 500;
/** Elements with their own scroll (see the `pre` rule of dashboard.html) whose position survives a redraw. */
const SCROLL_PANE_SELECTOR = "pre";
const FETCH_OPTIONS = { cache: "no-store" };
const API_JOBS = "/api/jobs";
const API_JOB_PREFIX = "/api/jobs/";
const API_AGENT_PREFIX = "/api/agents/";
const SUFFIX_TIMELINE = "/timeline";
const SUFFIX_EVENTS = "/events?after=";
const SUFFIX_TOOLS = "/tools?after=";

const HASH_PREFIX = "#";
const HASH_SEPARATOR = "/";
const KEY_ENTER = "Enter";
const KEY_SPACE = " ";
const LANE_ORCHESTRATOR = "orchestrator";
const LANE_CODE = "code";
const STATUS_RUNNING = "running";
const STATUS_ERROR = "error";
const KNOWN_BAR_CLASSES = ["orchestrator", "explorer", "code", "implementer", "reviewer", "test-reviewer", "planner"];
const BAR_PREFIX = "bar-";
const BAR_OTHER = "bar-other";
const ACTOR_REVIEWER_PREFIX = "reviewer:";
const REVIEWER_TYPE = "reviewer";
const KIND_PROMPT = "prompt";
const KIND_PHASE = "phase";
const KIND_GATE = "gate";
const KIND_AGENT_RUN = "agent_run";
const MAIN_AGENT_PREFIX = "main:";
const MODEL_FAMILIES = ["opus", "sonnet", "haiku"];
const MODEL_FAMILY_GENERIC = "generic";

const CHART_MIN_WIDTH = 480;
const LABEL_WIDTH = 208;
const CHART_PADDING = 16;
const AXIS_HEIGHT = 29;
const ROW_HEIGHT = 29;
const BAR_HEIGHT = 17;
const BAR_MIN_WIDTH = 3;
const BAR_TEXT_GAP = 5;
const TEXT_EDGE_SPACE = 68;
const AXIS_TICKS = 4;
const RECENT_EVENTS = 20;
const SECOND_MS = 1000;
const SHORT_DURATION_SECONDS = 10;
const MINUTE_SECONDS = 60;
const HOUR_SECONDS = 3600;
const LOGO_SIZE = 14;
const LOGO_GAP = 5;
const TOOL_MARK_WIDTH = 2;
const MINI_WIDTH = 100;
const SINGLE_JOB_COUNT = 1;
const MINI_HEIGHT = 10;
const ROW_BOX_HEIGHT = 67;
const ROUND_PADDING = 3;
const ROUND_HEIGHT = 61;
const ROUND_TEXT_X = 6;
const ROUND_LINE_TITLE = 13;
const ROUND_LINE_PHRASE = 24;
const ROUND_MARKS_Y = 34;
const ROUND_CHAR_WIDTH = 8;
const ELLIPSIS = "…";
const AGENT_CLASS_PREFIX = "agent-";
const AGENT_ICON_UNITS = 16;
const AXIS_TICK_LENGTH = 7;
const AXIS_TEXT_RISE = 10;
const AGENT_ICON_PATH = "M7 1h2v2h4a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4z M5 7a1.3 1.3 0 1 0 0 2.6A1.3 1.3 0 0 0 5 7z M11 7a1.3 1.3 0 1 0 0 2.6A1.3 1.3 0 0 0 11 7z M5 11h6v1H5z";
const ROUND_RADIUS = 4;
const CODE_ROW_HEIGHT = 48;
const STEP_PADDING = 7;
const STEP_BOX_HEIGHT = 35;
const STEP_GROUP_MIN_WIDTH = 40;
const CAPTION_SEPARATOR_WIDTH = 1;
const CAPTION_MIN_CUT = 2;
const STEP_MARK_WIDTH = 3;
const STEP_TEXT_X = 5;
const STEP_TEXT_Y = 19;
const STEP_TOLERANCE_MS = 1000;
const GAP_MIN_MS = 500;
const STEP_ID_PREFIX = "step-";
const GATE_ID_PREFIX = "gate-";
const GROUP_ID_PREFIX = "group-";
const GROUP_ID_SEPARATOR = "-";
const GROUP_MIN_STEPS = 2;
const COORDINATOR_ACTOR = "orchestrator";
const STEP_RESULT_OK = "ok";
const STEP_RESULT_FAILED = "failed";
const HEADER_NAME_Y = 14;
const HEADER_MODEL_Y = 28;
const HEADER_CONTEXT_Y = 40;
const HEADER_BAR_Y = 45;
const CONTEXT_BAR_WIDTH = 135;
const CONTEXT_BAR_HEIGHT = 7;
const PERCENT_MAX = 100;
const AGENT_ROW_ORDER = ["explorer", "planner", "implementer", "reviewer", "test-reviewer"];

const KIND_LABELS = {
  "session_start": "Inicio de sesión",
  "prompt": "Mensaje de una persona",
  "turn_end": "Fin de turno",
  "subagent_start": "Inicio de un agente",
  "subagent_stop": "Fin de un agente",
  "session_end": "Fin de sesión",
  "job_start": "Trabajo iniciado",
  "stage_set": "Cambio de estado de una etapa",
  "review_start": "Ronda de revisión iniciada",
  "verdict": "Veredicto",
  "close": "Trabajo cerrado",
  "plan_path": "Plan registrado",
  "phase": "Fase del coordinador",
  "gate": "Compuerta del coordinador",
  "step": "Paso del coordinador",
  "agent_start": "Agente del coordinador arrancó",
  "agent_run": "Agente del coordinador terminó",
  "run_totals": "Totales de la corrida",
  "run_end": "Fin de la corrida"
};
const AGENT_TYPE_LABELS = {
  "orchestrator": "Orquestador",
  "code": "Código",
  "explorer": "Explorador",
  "implementer": "Implementador",
  "reviewer": "Revisor",
  "test-reviewer": "Revisor de pruebas",
  "planner": "Planificador"
};
const JOB_STATUS_LABELS = {
  "running": "En curso",
  "approved": "Aprobado",
  "stopped": "Detenido",
  "escalated": "Escalado"
};
const TOOL_STATUS_LABELS = {
  "running": "Sin cierre",
  "ok": "Correcta",
  "error": "Con error"
};
const ACTOR_LABELS = {
  "orchestrator": "código"
};
const PHASE_LABELS = {
  "planning": "Planificación",
  "implementing": "Implementación",
  "reviewing": "Revisión",
  "returned": "Devuelta",
  "closing": "Cierre"
};
const AGENT_ROW_PHASES = {
  "explorer": "Explorar",
  "planner": "Plan",
  "implementer": "Implementar",
  "reviewer": "Revisar",
  "test-reviewer": "Revisar"
};
const AGENT_ROW_PHRASES = {
  "explorer": "Lee el código y reúne hallazgos.",
  "planner": "Diseña el plan de la etapa.",
  "implementer": "Escribe pruebas y código.",
  "reviewer": "Verifica el cambio contra el plan.",
  "test-reviewer": "Evalúa la calidad de las pruebas."
};
const MODEL_LOGO_PATHS = {
  "opus": "M8 1 L15 8 L8 15 L1 8 Z",
  "sonnet": "M8 1 A7 7 0 1 1 7.99 1 Z",
  "haiku": "M8 2 L15 14 L1 14 Z",
  "generic": "M2 2 H14 V14 H2 Z"
};

const TEXT_KIND_INTERNAL_PROMPT = "Resultado de un sub-agente";
const TEXT_SHARED = "de la sesión (compartido)";
const TEXT_SHARED_NOTE = "Los tokens y la duración del orquestador son {shared}: se cuentan en todos los trabajos que tocó esa sesión.";
const TEXT_STATUS_RETRYING = "Sin conexión con el servidor del tablero; se reintenta de inmediato.";
const TABLERO_COMMAND = "/fabrica:tablero";
const URL_PROTOCOL_HTTPS = "https:";
const TEXT_STATUS_ENDED = "La corrida terminó y el visor se apagó. Para ver la copia rescatada use {command}.";
const TEXT_RUN_ID_PLACEHOLDER = "<run_id>";
const TEXT_NO_TRACES = "Todavía no hay trazas guardadas. Se registran cuando el proyecto tiene la carpeta .harness y los hooks del harness están activos.";
const TEXT_RENDER_FAILED = "No se pudo dibujar la cascada con los datos recibidos; se sigue consultando.";
const TEXT_PREPARING = "Preparando la corrida…";
const TEXT_NO_JOBS = "Todavía no hay trabajos con trazas.";
const TEXT_PICK_JOB = "Elija una corrida de las tarjetas para ver su cascada.";
const TEXT_PICK_BLOCK = "Pulse un paso o un agente de la cascada para ver su detalle.";
const TEXT_CODE_TITLE = "Código";
const TEXT_CODE_OTHER = "Python (otro)";
const TEXT_CODE_SUBTITLE = "orquestador";
const TEXT_GROUP_NAME = "Compuertas ({count})";
const TEXT_GROUP_TOOLTIP = "{name}: {status}, {duration}";
const TEXT_GROUP_STEP_LINE = "{name}: {status}, {duration}";
const STATUS_ICON_RUNNING = "●";
const TEXT_STEP_TOOLTIP = "{name} ({step}): {status}, {duration}";
const TEXT_GAP_TOOLTIP = "Python (otro): {duration}";
const TEXT_GAP_RUNNING = "en curso";
const TEXT_ARIA_STEP = "{name}, {status}, {duration}. Pulse para ver su detalle.";
const TEXT_STEP_DETAIL_TITLE = "Paso {name}";
const TEXT_STEP_DETAIL_LINE = "Resultado: {status}. Duración: {duration}.";
const TEXT_STEP_DETAIL_NOTE = "Detalle: {detail}";
const STEP_LABELS = {
  snapshot: "preparar contenedor",
  docker_run: "preparar contenedor",
  firewall: "preparar contenedor",
  clone: "preparar contenedor",
  mkdir: "preparar contenedor",
  viewer: "preparar contenedor",
  create_branch: "rama",
  suite_base: "suite base",
  untouched: "compuertas",
  tdd: "compuertas",
  paths: "compuertas",
  size: "compuertas",
  repo_untouched: "compuertas",
  suite_head: "suite HEAD",
  red_green: "evidencia",
  combine: "combinar",
  version_commit: "versión",
  summary: "resumen",
  summary_commit: "resumen",
  push: "push",
  pull_request: "PR"
};
const TEXT_JOB_META = "{status} · {duration} · {tokens} tokens · {agents} agentes · {cost}";
const TEXT_TOOLTIP_TOKENS = "Tokens: entrada {input}, salida {output}, caché leída {cacheRead}, caché creada {cacheCreation}";
const TEXT_TOOLTIP_TOOLS = "Herramientas usadas: {count}";
const TEXT_TOOLTIP_DURATION = "Duración: {duration}";
const TEXT_TOOLTIP_RUNNING = "Duración: {duration} (en curso)";
const TEXT_TOOLTIP_MODEL = "Modelo: {model}";
const TEXT_TOOLTIP_CONTEXT = "Contexto: {tokens} tokens";
const TEXT_TOOLTIP_CONTEXT_PERCENT = "Contexto: {tokens} tokens ({percent} %)";
const TEXT_ARIA_LANE = "{label}, {duration}. Pulse para ver sus herramientas.";
const TEXT_TOOLS_TITLE = "Herramientas de {label}";
const TEXT_TOOLS_EMPTY = "Sin herramientas registradas.";
const TEXT_TOOL_SUMMARY = "{name} · {status} · {duration}";
const TEXT_TOOL_INPUT = "Entrada";
const TEXT_TOOL_RESULT = "Resultado";
const TEXT_NO_VALUE = "—";
const LOCALE = "es";
const CLOCK_INTERVAL_MS = 1000;
const COMPACT_UNITS = [{ size: 1000000, suffix: " M" }, { size: 1000, suffix: " k" }];
const COMPACT_DECIMALS = 1;
const TEXT_STARTED_AT = "inició";
const TEXT_PULL_REQUEST = "PR";
const TEXT_COST_PARTIAL = "{value} (parcial)";
const TEXT_INDICATOR_TITLE = "Corrida";
const TEXT_INDICATOR_STATUS = "Estado";
const TEXT_INDICATOR_STARTED = "Inicio de la corrida";
const TEXT_INDICATOR_COST = "Costo";
const TEXT_INDICATOR_COST_PARTIAL = "Costo parcial: la corrida sigue en curso";
const TEXT_INDICATOR_DURATION = "Duración";
const TEXT_INDICATOR_CACHE_READ = "Caché leída (tokens)";
const TEXT_INDICATOR_INPUT = "Entrada (tokens)";
const TEXT_INDICATOR_OUTPUT = "Salida (tokens)";
const TEXT_INDICATOR_FULL_VALUE = "{label}: {value}";
const TEXT_INDICATOR_CACHE_WRITE = "{label}: {value}. Escritura en caché: {cache}";
const STATUS_INDICATORS = {
  "running": { text: "en curso", variant: "info" },
  "approved": { text: "aceptada", variant: "ok" },
  "stopped": { text: "cortada", variant: "bad" }
};
const STATUS_INDICATOR_DEFAULT = { text: "rechazada", variant: "bad" };
const INDICATOR_CLASS = "indicator";
const INDICATOR_VALUE_CLASS = "indicator-value";
const INDICATOR_ICON_SIZE = 14;
const ICON_CIRCLE = "M8 2.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 1 0 0-11z";
const ICON_PATHS = {
  title: ["M3 3h10v10H3z", "M5 6h6", "M5 9h4"],
  status: [ICON_CIRCLE, "M5.5 8l1.8 1.8L10.8 6"],
  started: ["M3 4h10v9H3z", "M3 7h10", "M6 2v3", "M10 2v3"],
  cost: [ICON_CIRCLE, "M8 4.5v7", "M6 6.5h3a1 1 0 0 1 0 2H7a1 1 0 0 0 0 2h3"],
  duration: [ICON_CIRCLE, "M8 5v3l2 1.5"],
  cache_read: ["M12.5 8a4.5 4.5 0 0 1-8 2.8", "M3.5 8a4.5 4.5 0 0 1 8-2.8", "M11.5 2.5v3h-3", "M4.5 13.5v-3h3"],
  input: ["M2.5 3.5h4A1.5 1.5 0 0 1 8 5v8a1.5 1.5 0 0 0-1.5-1.5h-4z", "M13.5 3.5h-4A1.5 1.5 0 0 0 8 5v8a1.5 1.5 0 0 1 1.5-1.5h4z"],
  output: ["M3 13l.7-3L11 2.7 13.3 5 6 12.3z", "M9.5 4.2l2.3 2.3"]
};
const TEXT_LOADING_RUN = "Cargando la corrida…";
const TEXT_HEADER_PATH = "{project} › {run} › {phase}";
const TEXT_LIVE = "en vivo";
const TEXT_CONTEXT_NAME = "CONTEXTO";
const TEXT_CONTEXT_PERCENT = "CONTEXTO {percent} %";
const TEXT_ROUND_OK = "✓";
const TEXT_ROUND_FAILED = "✗";
const TEXT_ROUND_RUNNING = "en curso";
const TEXT_ROUND_TITLE = "{phase}{revision}";
const TEXT_ROUND_REVISION = "revisión {k}";
const TEXT_ROUND_REVISION_PART = " · {revision}";
const TEXT_ROUND_DURATION = "{clock} {duration}";
const TEXT_CLOCK = "🕒";
const TEXT_ARIA_ROUND = "{label}, {status}, {duration}. Pulse para ver sus herramientas.";
const TEXT_USD = "{value} USD";
const USD_MIN_DECIMALS = 2;
const USD_MAX_DECIMALS = 4;
const TEXT_EVENTS_TITLE = "Últimos eventos";
const TEXT_EVENT_LINE = "{time} · {kind}{actor}{stage}";
const TEXT_EVENT_ACTOR = " · {actor}";
const TEXT_EVENT_STAGE = " · etapa {stage}";
const TEXT_GATES_TITLE = "Compuertas";
const TEXT_GATES_EMPTY = "Sin compuertas en este bloque.";
const TEXT_GATE_LINE = "{time} · {name}: {result}. Verificó: {checked}{reason}";
const TEXT_GATE_PASSED = "pasó";
const TEXT_GATE_NOT_PASSED = "no pasó";
const TEXT_GATE_REASON = ". Motivo: {reason}";
const TEXT_UNIT_SECONDS = "{n} s";
const TEXT_UNIT_MINUTES = "{m} min {s} s";
const TEXT_UNIT_HOURS = "{h} h {m} min";
const TEXT_AXIS_TICK = "+{time}";
const TEXT_MODEL_UNKNOWN = "Modelo sin registrar";

const tracesElements = {
  notice: document.getElementById("traces-notice"),
  indicators: document.getElementById("run-indicators"),
  status: document.getElementById("traces-status"),
  cards: document.getElementById("runs-cards"),
  chart: document.getElementById("run-chart"),
  detail: document.getElementById("run-detail")
};

const state = {
  polling: false,
  jobsSignature: null,
  cardsSignature: null,
  jobs: [],
  jobId: null,
  jobSummary: null,
  chartWidth: 0,
  resizePending: false,
  agentId: null,
  stepId: null,
  endSeen: false,
  indicatorsKey: null,
  clockSource: null,
  clockBase: null,
  clockReceivedAt: 0,
  clockValue: null,
  clockTimer: null,
  hashApplied: false,
  cache: new Map(),
  loading: new Set(),
  openTools: new Set(),
  pollTimer: null
};

/** Creates an SVG element with the given attributes. */
function svg(tag, attributes) {
  const node = document.createElementNS(SVG_NAMESPACE, tag);
  Object.keys(attributes || {}).forEach((name) => node.setAttribute(name, String(attributes[name])));
  return node;
}

/** Formats a number of seconds in Spanish; the dash stands for an unmeasured value. */
function formatDuration(seconds) {
  if (seconds === null || seconds === undefined) {
    return TEXT_NO_VALUE;
  }
  const whole = Math.round(seconds);
  if (whole < MINUTE_SECONDS) {
    return fill(TEXT_UNIT_SECONDS, { n: seconds < SHORT_DURATION_SECONDS ? seconds.toFixed(1) : whole });
  }
  if (whole < HOUR_SECONDS) {
    return fill(TEXT_UNIT_MINUTES, { m: Math.floor(whole / MINUTE_SECONDS), s: whole % MINUTE_SECONDS });
  }
  return fill(TEXT_UNIT_HOURS, { h: Math.floor(whole / HOUR_SECONDS), m: Math.floor((whole % HOUR_SECONDS) / MINUTE_SECONDS) });
}

/** Formats a token count; the dash stands for a count that was never measured. */
function formatCount(value) {
  return value === null || value === undefined ? TEXT_NO_VALUE : Number(value).toLocaleString("es");
}

/** Formats a token count abbreviated with k or M (one decimal, Spanish); the dash stands for a missing count. */
function formatCompactCount(value) {
  if (value === null || value === undefined) {
    return TEXT_NO_VALUE;
  }
  const count = Number(value);
  const unit = COMPACT_UNITS.find((candidate) => Math.abs(count) >= candidate.size);
  if (unit === undefined) {
    return count.toLocaleString(LOCALE);
  }
  return (count / unit.size).toLocaleString(LOCALE, { maximumFractionDigits: COMPACT_DECIMALS }) + unit.suffix;
}

/** Formats the start of a run as "inició 12 dic 18:23:46" in local time; the dash stands for a missing or invalid time. */
function formatStartedAt(value) {
  const date = new Date(typeof value === "string" ? value : NaN);
  if (Number.isNaN(date.getTime())) {
    return TEXT_NO_VALUE;
  }
  const day = date.toLocaleDateString(LOCALE, { day: "numeric", month: "short" }).replace(".", "");
  return TEXT_STARTED_AT + " " + day + " " + date.toLocaleTimeString(LOCALE, { hour12: false });
}

/** Returns the duration a running job has now: the one of the last poll plus the time elapsed since it arrived. */
function liveDuration(base, receivedAt, now) {
  return base + Math.max(0, now - receivedAt) / SECOND_MS;
}

/** Returns the text and color variant of the status capsule; any closing other than accepted or cut is "rejected". */
function statusIndicator(status) {
  return Object.prototype.hasOwnProperty.call(STATUS_INDICATORS, status) ? STATUS_INDICATORS[status] : STATUS_INDICATOR_DEFAULT;
}

/** Formats an amount in dollars (2 to 4 decimals, Spanish); the dash stands for an unmeasured cost. */
function formatUsd(value) {
  if (value === null || value === undefined) {
    return TEXT_NO_VALUE;
  }
  const amount = Number(value).toLocaleString("es", {
    minimumFractionDigits: USD_MIN_DECIMALS, maximumFractionDigits: USD_MAX_DECIMALS
  });
  return fill(TEXT_USD, { value: amount });
}

/** Formats the local time of an event. */
function eventTime(event) {
  return new Date(event.at).toLocaleTimeString("es");
}

/** Fetches a local API route and returns its JSON, or null when the answer is not usable. */
async function getJson(url) {
  const response = await fetch(url, FETCH_OPTIONS);
  if (!response.ok) {
    return null;
  }
  return response.json();
}

/** Shows or hides the notice that explains why there is nothing to draw. */
function setNotice(text) {
  tracesElements.notice.hidden = !text;
  tracesElements.notice.textContent = text || "";
}

/** Builds the command that opens the rescued copy of the run of a job. */
function rescuedCopyCommand(summary) {
  const runId = summary && summary.run_id ? summary.run_id : TEXT_RUN_ID_PLACEHOLDER;
  return TABLERO_COMMAND + " " + runId;
}

/** Returns the parsed pull request URL when it is a plain https address, or null. */
function safePullRequestUrl(value) {
  try {
    const url = new URL(value);
    return url.protocol === URL_PROTOCOL_HTTPS ? url : null;
  } catch (invalid) {
    return null;
  }
}

/** Builds the inline SVG icon of a capsule from its path list. */
function indicatorIcon(name) {
  const icon = svg("svg", {
    viewBox: "0 0 16 16", width: INDICATOR_ICON_SIZE, height: INDICATOR_ICON_SIZE, fill: "none",
    stroke: "currentColor", "stroke-width": 1.5, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true"
  });
  ICON_PATHS[name].forEach((path) => icon.appendChild(svg("path", { d: path })));
  return icon;
}

/** Builds one capsule: icon and monospace value, with the tooltip text and an optional color variant. */
function indicatorCapsule(name, valueText, tooltip, variant) {
  const capsule = el("span", INDICATOR_CLASS + " " + INDICATOR_CLASS + "-" + (variant || name));
  capsule.title = tooltip;
  capsule.appendChild(indicatorIcon(name));
  capsule.appendChild(el("span", INDICATOR_VALUE_CLASS, valueText));
  return capsule;
}

/** Builds the tooltip of a token capsule: its label and the full, unabbreviated count. */
function tokenTooltip(template, labelText, value, extra) {
  return fill(template, { label: labelText, value: formatCount(value), cache: formatCount(extra) });
}

/** Stops the live clock of the duration capsule. */
function stopClock() {
  clearInterval(state.clockTimer);
  state.clockTimer = null;
}

/** Writes the live duration into the duration capsule; stops the clock when the page is hidden. */
function tickClock() {
  if (document.hidden || state.clockValue === null) {
    stopClock();
    return;
  }
  state.clockValue.textContent = formatDuration(liveDuration(state.clockBase, state.clockReceivedAt, Date.now()));
}

/** Runs the one-second clock only while the shown job is running, has a measured duration and the page is visible. */
function syncClock() {
  const summary = state.jobSummary;
  const live = Boolean(summary) && summary.status === STATUS_RUNNING && typeof state.clockBase === "number";
  if (!live || document.hidden) {
    stopClock();
    return;
  }
  if (state.clockTimer === null) {
    state.clockTimer = setInterval(tickClock, CLOCK_INTERVAL_MS);
  }
}

/** Takes the duration of a new running summary as the base of the live clock. */
function rebaseClock(summary) {
  if (state.clockSource === summary) {
    return;
  }
  state.clockSource = summary;
  state.clockBase = summary.duration_seconds;
  state.clockReceivedAt = Date.now();
}

/**
 * Paints the capsules of the selected run in the header (empty without a run): title, status
 * (with the pull request link if accepted), start, cost, duration and the token counts.
 * The capsules are only rebuilt when the summary changes (without its running duration), so their
 * tooltips survive the polling; a running job keeps its duration alive with the live clock.
 */
function paintIndicators(summary) {
  const box = tracesElements.indicators;
  if (!summary) {
    stopClock();
    state.indicatorsKey = null;
    state.clockValue = null;
    box.replaceChildren();
    return;
  }
  const running = summary.status === STATUS_RUNNING;
  if (!running) {
    state.endSeen = true;
  }
  const key = JSON.stringify(Object.assign({}, summary, { duration_seconds: running ? null : summary.duration_seconds }));
  if (key !== state.indicatorsKey) {
    stopClock();
    state.indicatorsKey = key;
    const tokens = summary.tokens_detail || {};
    const status = statusIndicator(summary.status);
    const costText = formatUsd(summary.cost_usd);
    const duration = indicatorCapsule("duration", formatDuration(summary.duration_seconds), TEXT_INDICATOR_DURATION);
    state.clockValue = duration.lastChild;
    const statusCapsule = indicatorCapsule("status", status.text, TEXT_INDICATOR_STATUS, status.variant);
    const pullRequest = typeof summary.pr_url === "string" ? safePullRequestUrl(summary.pr_url) : null;
    if (pullRequest !== null) {
      const link = el("a", "", TEXT_PULL_REQUEST);
      link.href = pullRequest.href;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      statusCapsule.appendChild(link);
    }
    const title = indicatorCapsule("title", summary.title || TEXT_NO_VALUE, summary.title || TEXT_INDICATOR_TITLE);
    title.classList.add("indicator-title");
    box.replaceChildren(
      title,
      statusCapsule,
      indicatorCapsule("started", formatStartedAt(summary.started_at), TEXT_INDICATOR_STARTED),
      indicatorCapsule(
        "cost",
        running && summary.cost_usd !== null && summary.cost_usd !== undefined ? fill(TEXT_COST_PARTIAL, { value: costText }) : costText,
        running ? TEXT_INDICATOR_COST_PARTIAL : TEXT_INDICATOR_COST
      ),
      duration,
      indicatorCapsule(
        "cache_read", formatCompactCount(tokens.cache_read),
        tokenTooltip(TEXT_INDICATOR_FULL_VALUE, TEXT_INDICATOR_CACHE_READ, tokens.cache_read)
      ),
      indicatorCapsule(
        "input", formatCompactCount(tokens.input),
        tokenTooltip(TEXT_INDICATOR_CACHE_WRITE, TEXT_INDICATOR_INPUT, tokens.input, tokens.cache_creation)
      ),
      indicatorCapsule(
        "output", formatCompactCount(tokens.output),
        tokenTooltip(TEXT_INDICATOR_FULL_VALUE, TEXT_INDICATOR_OUTPUT, tokens.output)
      )
    );
  }
  if (running) {
    rebaseClock(summary);
  }
  syncClock();
}

/**
 * Shows the notice for a list without usable jobs: "preparing" (with an activity indicator) in the
 * live viewer of a run, where the database or the job is about to appear, and the "no trace
 * database" warning elsewhere. Returns true when there is nothing to draw.
 */
function showTracesNotice(payload) {
  const missing = payload.traces === false;
  const preparing = payload.live === true && (missing || payload.jobs.length === 0);
  setNotice(preparing ? TEXT_PREPARING : (missing ? TEXT_NO_TRACES : ""));
  tracesElements.notice.classList.toggle("busy", preparing);
  return missing || preparing;
}

/** Builds the label of a lane: the Spanish name of its agent type. */
function laneLabel(lane) {
  return label(AGENT_TYPE_LABELS, lane.agent_type);
}

/** Returns the CSS class that colors a lane bar. */
function barClass(lane) {
  return KNOWN_BAR_CLASSES.includes(lane.agent_type) ? BAR_PREFIX + lane.agent_type : BAR_OTHER;
}

/** Returns the start and end (in ms) of a lane from its start and derived duration. */
function laneSpan(lane) {
  const start = Date.parse(lane.started_at);
  const seconds = lane.duration_seconds === null || lane.duration_seconds === undefined ? 0 : lane.duration_seconds;
  return { start, end: start + seconds * SECOND_MS };
}

/**
 * Narrows the orchestrator lane to the stretch of events of the job: the main agent lives as
 * long as its session, which may have worked on other jobs before and after this one.
 */
function clipOrchestratorLane(span, eventsStart, eventsEnd) {
  const start = eventsStart === null ? span.start : Math.max(span.start, eventsStart);
  const end = eventsEnd === null ? span.end : Math.min(span.end, eventsEnd);
  return { start, end: Math.max(start, end) };
}

/** Returns a lane with its drawn span, or null when it has no usable start. */
function placeLane(lane, eventsStart, eventsEnd) {
  const span = laneSpan(lane);
  if (Number.isNaN(span.start)) {
    return null;
  }
  const isOrchestrator = lane.lane_kind === LANE_ORCHESTRATOR;
  return { lane, span: isOrchestrator ? clipOrchestratorLane(span, eventsStart, eventsEnd) : span };
}

/** Returns the seconds of the stretch that is drawn (clipped for the orchestrator). */
function laneSeconds(item) {
  return (item.span.end - item.span.start) / SECOND_MS;
}

/** Builds the multi-line tooltip of a bar; the orchestrator's numbers are marked as shared. */
function laneTooltip(lane, seconds) {
  const lines = [laneLabel(lane)];
  const duration = formatDuration(seconds);
  lines.push(fill(lane.running ? TEXT_TOOLTIP_RUNNING : TEXT_TOOLTIP_DURATION, { duration }));
  if (typeof lane.model === "string") {
    lines.push(fill(TEXT_TOOLTIP_MODEL, { model: lane.model }));
  }
  if (lane.tokens) {
    lines.push(fill(TEXT_TOOLTIP_TOKENS, {
      input: formatCount(lane.tokens.input),
      output: formatCount(lane.tokens.output),
      cacheRead: formatCount(lane.tokens.cache_read),
      cacheCreation: formatCount(lane.tokens.cache_creation)
    }));
  }
  if (typeof lane.context_tokens === "number") {
    const template = typeof lane.context_percent === "number" ? TEXT_TOOLTIP_CONTEXT_PERCENT : TEXT_TOOLTIP_CONTEXT;
    lines.push(fill(template, { tokens: formatCount(lane.context_tokens), percent: lane.context_percent }));
  }
  if (lane.tool_uses !== null && lane.tool_uses !== undefined) {
    lines.push(fill(TEXT_TOOLTIP_TOOLS, { count: lane.tool_uses }));
  }
  if (lane.lane_kind === LANE_ORCHESTRATOR) {
    lines.push(TEXT_SHARED);
  }
  return lines.join("\n");
}

/** Makes an SVG group reachable by keyboard and mouse: it runs the handler on click, Enter and Space. */
function makeClickable(group, ariaLabel, handler) {
  group.setAttribute("class", (group.getAttribute("class") || "") + " lane-clickable");
  group.setAttribute("role", "button");
  group.setAttribute("tabindex", "0");
  group.setAttribute("aria-label", ariaLabel);
  group.addEventListener("click", handler);
  group.addEventListener("keydown", (event) => {
    if (event.key === KEY_ENTER || event.key === KEY_SPACE) {
      event.preventDefault();
      handler();
    }
  });
}

/** Returns the model family (opus, sonnet or haiku) of a model name, or the generic family. */
function modelFamily(model) {
  const name = typeof model === "string" ? model.toLowerCase() : "";
  return MODEL_FAMILIES.find((family) => name.includes(family)) || MODEL_FAMILY_GENERIC;
}

/** Draws the inline SVG logo of a model family at the given position (a generic logo without a model). */
function buildModelLogo(model, x, y) {
  const family = modelFamily(model);
  const logo = svg("g", {
    "class": "model-logo model-logo-" + family, transform: "translate(" + x + " " + y + ") scale(" + LOGO_SIZE / AGENT_ICON_UNITS + ")"
  });
  logo.appendChild(svg("path", { d: MODEL_LOGO_PATHS[family] }));
  logo.appendChild(svg("title", {})).textContent = typeof model === "string" ? model : TEXT_MODEL_UNKNOWN;
  return logo;
}

/** Builds the label of a lane row: the logo of its model and its Spanish agent name. */
function buildLaneLabel(lane, y) {
  const group = svg("g", { "class": "lane-label" });
  group.appendChild(buildModelLogo(lane.model, CHART_PADDING, y - 1));
  const text = svg("text", { x: CHART_PADDING + LOGO_SIZE + LOGO_GAP, y: y + BAR_HEIGHT - 3 });
  text.textContent = laneLabel(lane);
  group.appendChild(text);
  return group;
}

/** Draws one mark per tool call (red when it failed) at the instant the call started. */
function buildToolMark(call, y, scale) {
  const at = Date.parse(call.started_at);
  if (Number.isNaN(at)) {
    return null;
  }
  const x = LABEL_WIDTH + (at - scale.start) * scale.perMs;
  const failed = call.status === STATUS_ERROR;
  const mark = svg("rect", {
    "class": "tool-mark" + (failed ? " tool-mark-error" : ""), x, y: y - 2, width: TOOL_MARK_WIDTH, height: BAR_HEIGHT + 4
  });
  mark.appendChild(svg("title", {})).textContent = call.tool_name + " · " + label(TOOL_STATUS_LABELS, call.status);
  return mark;
}

/** Builds the clickable bar of one lane inside the cascade, with a mark per tool call. */
function buildBar(item, y, scale, calls) {
  const { lane, span } = item;
  const x = LABEL_WIDTH + (span.start - scale.start) * scale.perMs;
  const width = Math.max((span.end - span.start) * scale.perMs, BAR_MIN_WIDTH);
  const group = svg("g", { "class": "lane" });
  const duration = formatDuration(laneSeconds(item));
  group.appendChild(svg("rect", { "class": "bar " + barClass(lane), x, y, width, height: BAR_HEIGHT, rx: 3 }));
  calls.forEach((call) => {
    const mark = buildToolMark(call, y, scale);
    if (mark !== null) {
      group.appendChild(mark);
    }
  });
  const nearEdge = x + width > scale.width - CHART_PADDING - TEXT_EDGE_SPACE;
  const caption = svg("text", {
    "class": "bar-caption", x: nearEdge ? x - BAR_TEXT_GAP : x + width + BAR_TEXT_GAP, y: y + BAR_HEIGHT - 4,
    "text-anchor": nearEdge ? "end" : "start"
  });
  caption.textContent = duration;
  group.appendChild(caption);
  group.appendChild(svg("title", {})).textContent = laneTooltip(lane, laneSeconds(item));
  group.dataset.agentId = lane.agent_id;
  makeClickable(group, fill(TEXT_ARIA_LANE, { label: laneLabel(lane), duration }), () => selectAgent(lane));
  return group;
}

/** Computes the time scale from the spans of lanes, steps and the run: earliest start and pixels per millisecond. */
function buildScale(spans, width) {
  const now = Date.now();
  const bounds = spans.length > 0 ? spans : [{ start: now, end: now }];
  const start = Math.min(...bounds.map((span) => span.start));
  const end = Math.max(...bounds.map((span) => span.end));
  const chart = width - LABEL_WIDTH - CHART_PADDING - TEXT_EDGE_SPACE;
  return { start, end, width, perMs: chart / Math.max(end - start, SECOND_MS) };
}

/** Draws the time axis with a few elapsed-time ticks and a vertical time line through the whole grid. */
function buildAxis(scale, gridHeight) {
  const axis = svg("g", { "class": "axis" });
  for (let index = 0; index <= AXIS_TICKS; index += 1) {
    const elapsed = ((scale.end - scale.start) / AXIS_TICKS) * index;
    const x = LABEL_WIDTH + elapsed * scale.perMs;
    axis.appendChild(svg("line", { x1: x, x2: x, y1: AXIS_HEIGHT - AXIS_TICK_LENGTH, y2: AXIS_HEIGHT }));
    axis.appendChild(svg("line", { "class": "axis-grid", x1: x, x2: x, y1: AXIS_HEIGHT, y2: AXIS_HEIGHT + gridHeight }));
    const tick = svg("text", { x, y: AXIS_HEIGHT - AXIS_TICK_LENGTH - AXIS_TEXT_RISE, "text-anchor": "middle" });
    tick.textContent = fill(TEXT_AXIS_TICK, { time: formatDuration(elapsed / SECOND_MS) });
    axis.appendChild(tick);
  }
  return axis;
}

/** Builds the phase blocks of a run from its phase events: each lasts until the next phase or the end of the run. */
function phaseBlocks(events, running) {
  const marks = events.filter((event) => event.kind === KIND_PHASE && event.detail && event.detail.phase);
  const lastAt = events.length > 0 ? Date.parse(events[events.length - 1].at) : NaN;
  const blocks = marks.map((event, index) => {
    const name = String(event.detail.phase);
    const next = marks[index + 1];
    const start = Date.parse(event.at);
    const end = next ? Date.parse(next.at) : (running ? Date.now() : lastAt);
    return {
      name, start, end: Math.max(start, end),
      stage: event.stage === undefined ? null : event.stage,
      iteration: event.iteration === undefined ? null : event.iteration,
      last: !next, running: !next && running
    };
  });
  return blocks.filter((block) => !Number.isNaN(block.start) && !Number.isNaN(block.end));
}

/** Returns the tool calls already loaded for a lane. */
function callsOf(entry, lane) {
  const slot = entry.tools.get(lane.agent_id);
  return slot ? slot.calls : [];
}

/** Returns the rounds of a lane as {number, start, end, running, failed}: one per agent_run of its session, plus one in progress. */
function roundsOf(entry, lane) {
  const span = laneSpan(lane);
  const runs = entry.events
    .filter((event) => event.kind === KIND_AGENT_RUN && event.detail && MAIN_AGENT_PREFIX + event.detail.session_id === lane.agent_id)
    .map((event) => ({ detail: event.detail, end: Date.parse(event.at) }))
    .sort((a, b) => a.end - b.end);
  const measured = runs.every((run) => Number.isFinite(run.end) && typeof run.detail.duration_s === "number");
  if (runs.length === 0 || !measured) {
    return [{ number: 1, start: span.start, end: span.end, running: lane.running === true, failed: false }];
  }
  const rounds = runs.map((run, index) => ({
    number: index + 1,
    start: run.end - run.detail.duration_s * SECOND_MS,
    end: run.end,
    running: false,
    failed: Boolean(run.detail.error) || run.detail.is_error === true
  }));
  const last = rounds[rounds.length - 1];
  if (lane.running === true && span.end > last.end) {
    rounds.push({ number: rounds.length + 1, start: last.end, end: span.end, running: true, failed: false });
  }
  return rounds;
}

/** Returns the label of a coordinator step, or its own name when it is not in the table. */
function stepLabel(name) {
  return Object.prototype.hasOwnProperty.call(STEP_LABELS, name) ? STEP_LABELS[name] : String(name);
}

/** Returns the lane of the coordinator code of a run, or null. */
function codeLaneOf(entry) {
  return entry.timeline.find((lane) => lane.lane_kind === LANE_CODE) || null;
}

/**
 * Returns what the code row draws: a box per step with valid start and end, and a mark for a step without them
 * and, in old data without steps, for each gate of the coordinator.
 */
function stepBoxes(entry) {
  const lane = codeLaneOf(entry);
  const steps = lane !== null && Array.isArray(lane.steps) ? lane.steps : [];
  const boxes = [];
  steps.forEach((step, index) => {
    const start = Date.parse(step.started_at);
    const end = Date.parse(step.ended_at);
    const base = { id: STEP_ID_PREFIX + index, name: String(step.step), result: step.result, note: step.detail, duration: step.duration_seconds };
    if (Number.isFinite(start) && Number.isFinite(end) && end >= start) {
      boxes.push(Object.assign(base, { mark: false, running: false, start, end }));
    } else if (Number.isFinite(start) && !Number.isFinite(end)) {
      boxes.push(Object.assign(base, { mark: false, running: true, start, end: Math.max(Date.now(), start) }));
    } else if (Number.isFinite(end) || Number.isFinite(start)) {
      const at = Number.isFinite(end) ? end : start;
      boxes.push(Object.assign(base, { mark: true, start: at, end: at }));
    }
  });
  if (steps.length === 0) {
    entry.events.filter((event) => event.kind === KIND_GATE && event.actor === COORDINATOR_ACTOR).forEach((event, index) => {
      const at = Date.parse(event.at);
      const detail = event.detail || {};
      if (Number.isFinite(at)) {
        boxes.push({
          id: GATE_ID_PREFIX + index, name: String(detail.gate || TEXT_NO_VALUE), mark: true, start: at, end: at,
          result: detail.passed === false ? STEP_RESULT_FAILED : STEP_RESULT_OK, note: detail.checked, duration: null
        });
      }
    });
  }
  return boxes;
}

/** Merges overlapping intervals {start, end} into a sorted list of disjoint ones. */
function mergeIntervals(intervals) {
  const merged = [];
  intervals.slice().sort((a, b) => a.start - b.start).forEach((item) => {
    const last = merged[merged.length - 1];
    if (last !== undefined && item.start <= last.end) {
      last.end = Math.max(last.end, item.end);
    } else {
      merged.push({ start: item.start, end: item.end });
    }
  });
  return merged;
}

/** Returns the stretches of [spanStart, spanEnd] that no interval covers (gaps shorter than GAP_MIN_MS are noise). */
function uncoveredGaps(spanStart, spanEnd, intervals) {
  const gaps = [];
  let cursor = spanStart;
  mergeIntervals(intervals).forEach((item) => {
    if (item.start - cursor >= GAP_MIN_MS) {
      gaps.push({ start: cursor, end: Math.min(item.start, spanEnd) });
    }
    cursor = Math.max(cursor, item.end);
  });
  if (spanEnd - cursor >= GAP_MIN_MS) {
    gaps.push({ start: cursor, end: spanEnd });
  }
  return gaps.filter((gap) => gap.end > gap.start);
}

/** Returns the stretch of the run {start, end} in ms (until now while it runs), or null without a valid start. */
function runSpan(summary) {
  if (!summary) {
    return null;
  }
  const start = Date.parse(summary.started_at);
  const parsedEnd = Date.parse(summary.ended_at);
  const running = summary.status === STATUS_RUNNING;
  const end = !running && Number.isFinite(parsedEnd) ? parsedEnd : Date.now();
  return Number.isFinite(start) ? { start, end: Math.max(start, end) } : null;
}

/** Returns the rounds of every agent lane as {start, end} intervals with valid times. */
function agentIntervals(entry) {
  const lanes = entry.timeline.filter((lane) => AGENT_ROW_ORDER.includes(lane.agent_type) && Number.isFinite(laneSpan(lane).start));
  return lanes.flatMap((lane) => roundsOf(entry, lane)).filter((round) => Number.isFinite(round.start) && Number.isFinite(round.end));
}

/** Returns the horizontal position and width of an interval: it starts where it really started and is as wide as it really lasted, clipped to the right edge. */
function boxRect(start, end, scale) {
  const x = LABEL_WIDTH + (start - scale.start) * scale.perMs;
  const room = Math.max(scale.width - CHART_PADDING - x, 0);
  return { x, width: Math.min(Math.max((end - start) * scale.perMs, 0), room) };
}

/** Returns the numeric position of a step box in the steps list, from its id. */
function stepIndexOf(item) {
  return Number(item.id.slice(STEP_ID_PREFIX.length));
}

/** Returns one box that stands for consecutive short steps: ✗ if any failed, with their count and the steps themselves. */
function makeStepGroup(members) {
  const first = members[0];
  const last = members[members.length - 1];
  const failed = members.some((item) => item.result === STEP_RESULT_FAILED);
  return {
    id: GROUP_ID_PREFIX + stepIndexOf(first) + GROUP_ID_SEPARATOR + stepIndexOf(last), group: true, mark: false, running: false,
    count: members.length, steps: members, name: "", result: failed ? STEP_RESULT_FAILED : STEP_RESULT_OK, start: first.start, end: last.end
  };
}

/** Tells whether a finished step is too narrow, at this scale, to deserve a box of its own. */
function isShortStep(item, scale) {
  return !item.mark && !item.running && (item.end - item.start) * scale.perMs < STEP_GROUP_MIN_WIDTH;
}

/** Replaces each run of two or more consecutive short finished steps with one group box; marks and running steps are never grouped. */
function groupShortSteps(items, scale) {
  const grouped = [];
  let run = [];
  const flush = () => {
    grouped.push(...(run.length >= GROUP_MIN_STEPS ? [makeStepGroup(run)] : run));
    run = [];
  };
  items.forEach((item) => {
    const last = run[run.length - 1];
    if (last !== undefined && (!isShortStep(item, scale) || item.start - last.end >= GAP_MIN_MS)) {
      flush();
    }
    if (isShortStep(item, scale)) {
      run.push(item);
    } else {
      grouped.push(item);
    }
  });
  flush();
  return grouped;
}

/** Returns the step box with that id, or the group a "group-<first>-<last>" id names, or null if none exists any more. */
function findStepBox(items, id) {
  const direct = items.find((item) => item.id === id);
  if (direct !== undefined) {
    return direct;
  }
  if (!String(id).startsWith(GROUP_ID_PREFIX)) {
    return null;
  }
  const [from, to] = id.slice(GROUP_ID_PREFIX.length).split(GROUP_ID_SEPARATOR).map(Number);
  const members = items.filter((item) => !item.mark && item.id.startsWith(STEP_ID_PREFIX) && stepIndexOf(item) >= from && stepIndexOf(item) <= to);
  return members.length >= GROUP_MIN_STEPS ? makeStepGroup(members) : null;
}

/**
 * Returns what a box shows, in priority order: the state icon, the title, the duration with its clock and the description.
 * A part appears only if all the ones before it fit; the title is cut with an ellipsis and ends the caption.
 */
function captionParts(width, parts) {
  const result = { icon: "", title: "", clock: "", description: "" };
  let capacity = Math.floor((width - 2 * ROUND_TEXT_X) / ROUND_CHAR_WIDTH);
  const fitPart = (text) => {
    const cut = fitText(text, capacity * ROUND_CHAR_WIDTH);
    return text.length <= capacity || cut.length >= CAPTION_MIN_CUT ? cut : "";
  };
  if (parts.icon !== "") {
    if (parts.icon.length > capacity) {
      return result;
    }
    result.icon = parts.icon;
    capacity -= parts.icon.length + CAPTION_SEPARATOR_WIDTH;
  }
  result.title = fitPart(parts.title);
  if (result.title !== parts.title || parts.title === "") {
    return result;
  }
  capacity -= parts.title.length + CAPTION_SEPARATOR_WIDTH;
  if (parts.clock.length > capacity) {
    return result;
  }
  result.clock = parts.clock;
  capacity -= parts.clock.length + CAPTION_SEPARATOR_WIDTH;
  result.description = capacity > 0 ? fitPart(parts.description) : "";
  return result;
}

/** Joins the visible parts of a caption with spaces. */
function captionText(parts) {
  return [parts.icon, parts.title, parts.clock, parts.description].filter((part) => part !== "").join(" ");
}

/** Draws the clipped text frame of a code-row box: its caption inside the box, all text with textContent. */
function buildBoxCaption(x, top, width, parts) {
  const text = svg("svg", { x, y: top, width, height: STEP_BOX_HEIGHT });
  const caption = svg("text", { "class": "step-caption", x: STEP_TEXT_X, y: STEP_TEXT_Y });
  caption.textContent = captionText(captionParts(width, parts));
  text.appendChild(caption);
  return text;
}

/** Draws the box of a step or a group of short steps: a frame, a caption by priority and a tooltip, all text with textContent. */
function buildStepBox(item, y, scale) {
  const failed = item.result === STEP_RESULT_FAILED;
  const status = item.running ? TEXT_ROUND_RUNNING : (failed ? TEXT_ROUND_FAILED : TEXT_ROUND_OK);
  const name = item.group ? fill(TEXT_GROUP_NAME, { count: item.count }) : stepLabel(item.name);
  const duration = formatDuration((item.end - item.start) / SECOND_MS);
  const top = y + STEP_PADDING;
  const kind = (item.group ? " step-group" : "") + (item.running ? " step-running" : "");
  const group = svg("g", { "class": "step-box " + (failed ? "step-error" : "step-ok") + kind });
  if (item.mark) {
    const mark = svg("rect", { "class": "step-mark", x: LABEL_WIDTH + (item.start - scale.start) * scale.perMs, y: top, width: STEP_MARK_WIDTH, height: STEP_BOX_HEIGHT });
    group.appendChild(mark);
    group.appendChild(svg("title", {})).textContent = fill(TEXT_STEP_TOOLTIP, { name, step: item.name, status, duration: TEXT_NO_VALUE });
  } else {
    const { x, width } = boxRect(item.start, item.end, scale);
    group.appendChild(svg("rect", { "class": "step-frame", x, y: top, width, height: STEP_BOX_HEIGHT, rx: ROUND_RADIUS }));
    group.appendChild(buildBoxCaption(x, top, width, {
      icon: item.running ? STATUS_ICON_RUNNING : status, title: name, clock: fill(TEXT_ROUND_DURATION, { clock: TEXT_CLOCK, duration }), description: ""
    }));
    group.appendChild(svg("title", {})).textContent = item.group
      ? fill(TEXT_GROUP_TOOLTIP, { name, status, duration })
      : fill(TEXT_STEP_TOOLTIP, { name, step: item.name, status, duration });
  }
  group.dataset.stepId = item.id;
  makeClickable(group, fill(TEXT_ARIA_STEP, { name, status, duration }), () => selectStep(item.id));
  return group;
}

/** Draws a stretch of the run that has neither an agent nor a step: "Python (otro)", dashed while it is the live end of the run. */
function buildGapBox(gap, y, scale, running) {
  const { x, width } = boxRect(gap.start, gap.end, scale);
  const duration = formatDuration((gap.end - gap.start) / SECOND_MS);
  const group = svg("g", { "class": "step-other" + (running ? " step-running" : "") });
  group.appendChild(svg("rect", { "class": "step-frame", x, y: y + STEP_PADDING, width, height: STEP_BOX_HEIGHT, rx: ROUND_RADIUS }));
  group.appendChild(buildBoxCaption(x, y + STEP_PADDING, width, {
    icon: "", title: TEXT_CODE_OTHER, clock: fill(TEXT_ROUND_DURATION, { clock: TEXT_CLOCK, duration }), description: running ? TEXT_GAP_RUNNING : ""
  }));
  group.appendChild(svg("title", {})).textContent = fill(TEXT_GAP_TOOLTIP, { duration });
  return group;
}

/** Draws the fixed "Código (Python)" row: its header, a box per step and the gaps of the run no agent or step covers. */
function buildCodeRow(entry, y, scale, span) {
  const row = svg("g", { "class": "code-row" });
  const title = svg("text", { "class": "agent-name agent-name-code", x: CHART_PADDING, y: y + HEADER_NAME_Y });
  title.textContent = TEXT_CODE_TITLE;
  row.appendChild(title);
  const subtitle = svg("text", { "class": "row-model", x: CHART_PADDING, y: y + HEADER_MODEL_Y });
  subtitle.textContent = TEXT_CODE_SUBTITLE;
  row.appendChild(subtitle);
  const boxes = groupShortSteps(stepBoxes(entry), scale);
  const running = Boolean(state.jobSummary) && state.jobSummary.status === STATUS_RUNNING;
  if (span !== null) {
    const covered = agentIntervals(entry).concat(boxes.filter((item) => !item.mark));
    uncoveredGaps(span.start, span.end, covered).forEach((gap) => {
      row.appendChild(buildGapBox(gap, y, scale, running && gap.end === span.end));
    });
  }
  boxes.forEach((item) => row.appendChild(buildStepBox(item, y, scale)));
  row.appendChild(svg("line", { "class": "row-separator", x1: 0, x2: scale.width, y1: y + CODE_ROW_HEIGHT, y2: y + CODE_ROW_HEIGHT }));
  return row;
}

/** Returns the lanes that are not one of the five fixed agent rows nor the code lane (it has its own row). */
function extraLanes(placed) {
  return placed.filter((item) => !AGENT_ROW_ORDER.includes(item.lane.agent_type) && item.lane.lane_kind !== LANE_CODE);
}

/** Returns the CSS class that gives an agent type its theme color (the elements use currentColor). */
function agentColorClass(type) {
  return AGENT_CLASS_PREFIX + type;
}

/** Cuts a text with an ellipsis so its estimated width does not pass maxWidth; empty when not even the ellipsis fits. */
function fitText(text, maxWidth) {
  const capacity = Math.floor(maxWidth / ROUND_CHAR_WIDTH);
  if (text.length <= capacity) {
    return text;
  }
  if (capacity < ELLIPSIS.length) {
    return "";
  }
  return text.slice(0, capacity - ELLIPSIS.length) + ELLIPSIS;
}

/** Draws the robot icon of an agent type, in the color of that agent, at the given position. */
function buildAgentIcon(type, x, y) {
  const icon = svg("g", { "class": "agent-icon " + agentColorClass(type), transform: "translate(" + x + " " + y + ") scale(" + LOGO_SIZE / AGENT_ICON_UNITS + ")" });
  icon.appendChild(svg("path", { d: AGENT_ICON_PATH, "fill-rule": "evenodd" }));
  return icon;
}

/** Draws the left column of an agent row: robot icon and name, model logo and name, and the context bar. */
function buildRowHeader(type, lane, y) {
  const group = svg("g", { "class": "row-header" });
  const model = lane === null ? null : lane.model;
  group.appendChild(buildAgentIcon(type, CHART_PADDING, y + HEADER_NAME_Y - LOGO_SIZE + 3));
  const name = svg("text", { "class": "agent-name agent-name-" + type, x: CHART_PADDING + LOGO_SIZE + LOGO_GAP, y: y + HEADER_NAME_Y });
  name.textContent = label(AGENT_TYPE_LABELS, type);
  group.appendChild(name);
  group.appendChild(buildModelLogo(model, CHART_PADDING, y + HEADER_MODEL_Y - LOGO_SIZE + 3));
  const modelText = svg("text", { "class": "row-model", x: CHART_PADDING + LOGO_SIZE + LOGO_GAP, y: y + HEADER_MODEL_Y });
  modelText.textContent = typeof model === "string" ? model : TEXT_NO_VALUE;
  group.appendChild(modelText);
  const percent = lane === null ? null : lane.context_percent;
  const known = typeof percent === "number";
  const context = svg("text", { "class": "row-context", x: CHART_PADDING, y: y + HEADER_CONTEXT_Y });
  context.textContent = known ? fill(TEXT_CONTEXT_PERCENT, { percent }) : TEXT_CONTEXT_NAME + " " + TEXT_NO_VALUE;
  group.appendChild(context);
  group.appendChild(svg("rect", { "class": "context-bar", x: CHART_PADDING, y: y + HEADER_BAR_Y, width: CONTEXT_BAR_WIDTH, height: CONTEXT_BAR_HEIGHT, rx: 3 }));
  if (known) {
    const width = CONTEXT_BAR_WIDTH * Math.min(percent, PERCENT_MAX) / PERCENT_MAX;
    group.appendChild(svg("rect", { "class": "context-fill " + agentColorClass(type), x: CHART_PADDING, y: y + HEADER_BAR_Y, width, height: CONTEXT_BAR_HEIGHT, rx: 3 }));
  }
  return group;
}

/** Draws the box of one round of an agent, in the agent color: state and phase with the duration on the first line, what it does on the second, and a mark per tool call. */
function buildRoundBox(round, lane, y, scale, entry) {
  const { x, width } = boxRect(round.start, round.end, scale);
  const top = y + ROUND_PADDING;
  const stateClass = round.running ? "round-running" : (round.failed ? "round-error" : "round-ok");
  const status = round.running ? TEXT_ROUND_RUNNING : (round.failed ? TEXT_ROUND_FAILED : TEXT_ROUND_OK);
  const phase = label(AGENT_ROW_PHASES, lane.agent_type);
  const revision = round.number > 1 ? fill(TEXT_ROUND_REVISION_PART, { revision: fill(TEXT_ROUND_REVISION, { k: round.number - 1 }) }) : "";
  const duration = formatDuration((round.end - round.start) / SECOND_MS);
  const clock = fill(TEXT_ROUND_DURATION, { clock: TEXT_CLOCK, duration });
  const parts = captionParts(width, {
    icon: round.running ? STATUS_ICON_RUNNING : status, title: fill(TEXT_ROUND_TITLE, { phase, revision }), clock, description: ""
  });
  const group = svg("g", { "class": "round-box " + agentColorClass(lane.agent_type) + " " + stateClass });
  group.appendChild(svg("rect", { "class": "round-frame", x, y: top, width, height: ROUND_HEIGHT, rx: ROUND_RADIUS }));
  const text = svg("svg", { x, y: top, width, height: ROUND_HEIGHT });
  const title = svg("text", { "class": "round-title", x: ROUND_TEXT_X, y: ROUND_LINE_TITLE });
  title.textContent = captionText({ icon: parts.icon, title: parts.title, clock: "", description: "" });
  text.appendChild(title);
  const time = svg("text", { "class": "round-clock", x: width - ROUND_TEXT_X, y: ROUND_LINE_TITLE, "text-anchor": "end" });
  time.textContent = parts.clock;
  text.appendChild(time);
  const phrase = svg("text", { "class": "round-phrase", x: ROUND_TEXT_X, y: ROUND_LINE_PHRASE });
  phrase.textContent = parts.clock === "" ? "" : fitText(label(AGENT_ROW_PHRASES, lane.agent_type), width - 2 * ROUND_TEXT_X);
  text.appendChild(phrase);
  group.appendChild(text);
  callsOf(entry, lane).filter((call) => {
    const at = Date.parse(call.started_at);
    return at >= round.start && at <= round.end;
  }).forEach((call) => {
    const mark = buildToolMark(call, top + ROUND_MARKS_Y, scale);
    if (mark !== null) {
      group.appendChild(mark);
    }
  });
  group.dataset.agentId = lane.agent_id;
  makeClickable(group, fill(TEXT_ARIA_ROUND, { label: laneLabel(lane), status, duration }), () => selectAgent(lane));
  return group;
}

/** Draws the fixed row of one agent type: its header and one box per round of each of its lanes; an agent that did not run keeps the same empty row. */
function buildAgentRow(entry, type, items, y, scale) {
  const row = svg("g", { "class": "agent-row" });
  const last = items.length > 0 ? items[items.length - 1].lane : null;
  row.appendChild(buildRowHeader(type, last, y));
  items.forEach((item) => {
    roundsOf(entry, item.lane).forEach((round) => row.appendChild(buildRoundBox(round, item.lane, y, scale, entry)));
  });
  row.appendChild(svg("line", { "class": "row-separator", x1: 0, x2: scale.width, y1: y + ROW_BOX_HEIGHT, y2: y + ROW_BOX_HEIGHT }));
  return row;
}

/** Builds the heading of the cascade: "<project> › <run> › <current phase>" and the live badge while the run is running. */
function buildCascadeHeader(summary, blocks) {
  const info = summary || {};
  const current = blocks.length > 0 ? label(PHASE_LABELS, blocks[blocks.length - 1].name) : TEXT_NO_VALUE;
  const header = el("div", "cascade-header", fill(TEXT_HEADER_PATH, {
    project: info.title || info.job_id || state.jobId,
    run: info.run_id || info.branch || TEXT_NO_VALUE,
    phase: current
  }));
  if (info.status === STATUS_RUNNING) {
    header.appendChild(el("span", "live-badge", TEXT_LIVE));
  }
  return header;
}

/** Returns the usable chart width for a measured content width, never below the minimum (hidden or tiny containers measure 0). */
function chartWidthOf(contentWidth) {
  return Math.max(contentWidth, CHART_MIN_WIDTH);
}

/** Measures the width available to the cascade: the client width of its container minus its horizontal padding. */
function measureChartWidth() {
  const container = tracesElements.chart;
  const style = window.getComputedStyle(container);
  const padding = (parseFloat(style.paddingLeft) || 0) + (parseFloat(style.paddingRight) || 0);
  return chartWidthOf(container.clientWidth - padding);
}

/** Redraws the selected run on the next frame when a window resize changed the available cascade width. */
function onResize() {
  if (state.resizePending) {
    return;
  }
  state.resizePending = true;
  requestAnimationFrame(() => {
    state.resizePending = false;
    if (state.jobId === null || measureChartWidth() === state.chartWidth) {
      return;
    }
    paintSelection();
  });
}

/** Draws the cascade of a run: the heading and a calendar grid with one fixed row per agent, then the other lanes. */
function renderCascade(entry) {
  tracesElements.chart.replaceChildren();
  const events = entry.events;
  const eventsStart = events.length > 0 ? Date.parse(events[0].at) : null;
  const eventsEnd = events.length > 0 ? Date.parse(events[events.length - 1].at) : null;
  const placed = entry.timeline.map((lane) => placeLane(lane, eventsStart, eventsEnd)).filter(Boolean);
  const running = Boolean(state.jobSummary) && state.jobSummary.status === STATUS_RUNNING;
  const blocks = phaseBlocks(events, running);
  const extras = extraLanes(placed);
  const run = runSpan(state.jobSummary);
  const stepSpans = stepBoxes(entry).map((item) => ({ start: item.start, end: item.end }));
  state.chartWidth = measureChartWidth();
  const scale = buildScale(placed.filter((item) => item.lane.lane_kind !== LANE_CODE).map((item) => item.span).concat(stepSpans, run === null ? [] : [run]), state.chartWidth);
  const codeSpan = run === null ? null : { start: Math.min(run.start, scale.start), end: run.end };
  const gridHeight = CODE_ROW_HEIGHT + AGENT_ROW_ORDER.length * ROW_BOX_HEIGHT + extras.length * ROW_HEIGHT;
  const chartHeight = AXIS_HEIGHT + gridHeight;
  const chart = svg("svg", {
    "class": "cascade", width: state.chartWidth, height: chartHeight,
    viewBox: "0 0 " + state.chartWidth + " " + chartHeight, role: "group"
  });
  chart.appendChild(buildAxis(scale, gridHeight));
  let y = AXIS_HEIGHT;
  chart.appendChild(buildCodeRow(entry, y, scale, codeSpan));
  y += CODE_ROW_HEIGHT;
  AGENT_ROW_ORDER.forEach((type) => {
    const items = placed.filter((item) => item.lane.agent_type === type);
    chart.appendChild(buildAgentRow(entry, type, items, y, scale));
    y += ROW_BOX_HEIGHT;
  });
  extras.forEach((item) => {
    chart.appendChild(buildLaneLabel(item.lane, y));
    chart.appendChild(buildBar(item, y, scale, callsOf(entry, item.lane)));
    y += ROW_HEIGHT;
  });
  tracesElements.chart.appendChild(buildCascadeHeader(state.jobSummary, blocks));
  tracesElements.chart.appendChild(chart);
}

/** Builds the readable actor of an event ("revisor: reviewer", "orquestador"...). */
function actorText(actor) {
  if (!actor) {
    return "";
  }
  const text = actor.startsWith(ACTOR_REVIEWER_PREFIX)
    ? label(AGENT_TYPE_LABELS, REVIEWER_TYPE) + ": " + actor.slice(ACTOR_REVIEWER_PREFIX.length)
    : label(ACTOR_LABELS, actor);
  return fill(TEXT_EVENT_ACTOR, { actor: text });
}

/** Returns the label of an event; a sub-agent result that came back as a prompt is not a person's message. */
function eventKindText(event) {
  if (event.kind === KIND_PROMPT && event.internal) {
    return TEXT_KIND_INTERNAL_PROMPT;
  }
  return label(KIND_LABELS, event.kind);
}

/** Builds the list of the most recent events of the job, newest first. */
function renderEvents(events) {
  const block = el("div", "");
  block.appendChild(el("h4", "", TEXT_EVENTS_TITLE));
  const list = el("ul", "event-list");
  events.slice(-RECENT_EVENTS).reverse().forEach((event) => {
    const stage = event.stage === null || event.stage === undefined ? "" : fill(TEXT_EVENT_STAGE, { stage: event.stage });
    list.appendChild(el("li", "", fill(TEXT_EVENT_LINE, {
      time: eventTime(event),
      kind: eventKindText(event),
      actor: actorText(event.actor),
      stage
    })));
  });
  block.appendChild(list);
  return block;
}

/** Draws one tool call as a collapsible block that keeps its open state between redraws. */
function buildToolCall(call) {
  const block = el("details", "tool-call" + (call.status === STATUS_ERROR ? " tool-error" : ""));
  block.open = state.openTools.has(call.tool_use_id);
  block.addEventListener("toggle", () => {
    if (block.open) {
      state.openTools.add(call.tool_use_id);
    } else {
      state.openTools.delete(call.tool_use_id);
    }
  });
  block.appendChild(el("summary", "", fill(TEXT_TOOL_SUMMARY, {
    name: call.tool_name,
    status: label(TOOL_STATUS_LABELS, call.status),
    duration: formatDuration(call.duration_seconds)
  })));
  block.appendChild(el("h4", "", TEXT_TOOL_INPUT));
  block.appendChild(el("pre", "", call.input_json || TEXT_NO_VALUE));
  block.appendChild(el("h4", "", TEXT_TOOL_RESULT));
  block.appendChild(el("pre", "", call.result_snippet || TEXT_NO_VALUE));
  return block;
}

/** Builds the section of a title with the tool calls of one lane. */
function buildToolList(title, calls) {
  const section = el("div", "");
  section.appendChild(el("h4", "", title));
  if (calls.length === 0) {
    section.appendChild(el("p", "empty", TEXT_TOOLS_EMPTY));
  }
  calls.forEach((call) => section.appendChild(buildToolCall(call)));
  return section;
}

/** Lists the gates of the coordinator with what each one checked and whether it passed. */
function buildGateList(gates) {
  const section = el("div", "");
  section.appendChild(el("h4", "", TEXT_GATES_TITLE));
  if (gates.length === 0) {
    section.appendChild(el("p", "empty", TEXT_GATES_EMPTY));
    return section;
  }
  const list = el("ul", "event-list");
  gates.forEach((event) => {
    const detail = event.detail || {};
    const item = el("li", detail.passed === false ? "gate-failed" : "", fill(TEXT_GATE_LINE, {
      time: eventTime(event),
      name: String(detail.gate || TEXT_NO_VALUE),
      result: detail.passed === false ? TEXT_GATE_NOT_PASSED : TEXT_GATE_PASSED,
      checked: String(detail.checked || TEXT_NO_VALUE),
      reason: detail.reason ? fill(TEXT_GATE_REASON, { reason: String(detail.reason) }) : ""
    }));
    list.appendChild(item);
  });
  section.appendChild(list);
  return section;
}

/** Returns the lane of the selected agent, or null. */
function selectedLane(entry) {
  return entry.timeline.find((lane) => lane.agent_id === state.agentId) || null;
}

/** Returns the step the user chose in the code row, or null. */
function selectedStep(entry) {
  return state.stepId === null ? null : findStepBox(stepBoxes(entry), state.stepId);
}

/** Returns the gates of the same name as a step that fall inside its stretch. */
function gatesOfStep(entry, step) {
  return entry.events.filter((event) => {
    const at = Date.parse(event.at);
    const inside = step.mark || (at >= step.start - STEP_TOLERANCE_MS && at <= step.end + STEP_TOLERANCE_MS);
    return event.kind === KIND_GATE && event.detail && event.detail.gate === step.name && inside;
  });
}

/** Returns the result icon and the duration text of a step, a mark having no duration. */
function stepOutcome(step) {
  return {
    status: step.result === STEP_RESULT_FAILED ? TEXT_ROUND_FAILED : TEXT_ROUND_OK,
    duration: step.mark ? TEXT_NO_VALUE : formatDuration((step.end - step.start) / SECOND_MS)
  };
}

/** Draws the detail of a group: a line per step with its result and duration, then the gates of all of them. */
function buildGroupDetail(entry, group) {
  const section = el("div", "");
  section.appendChild(el("h3", "", fill(TEXT_STEP_DETAIL_TITLE, { name: fill(TEXT_GROUP_NAME, { count: group.count }) })));
  section.appendChild(el("p", "", fill(TEXT_STEP_DETAIL_LINE, stepOutcome(group))));
  const list = el("ul", "group-step-list");
  group.steps.forEach((step) => {
    list.appendChild(el("li", "", fill(TEXT_GROUP_STEP_LINE, Object.assign({ name: stepLabel(step.name) }, stepOutcome(step)))));
  });
  section.appendChild(list);
  section.appendChild(buildGateList(group.steps.flatMap((step) => gatesOfStep(entry, step))));
  return section;
}

/** Draws the detail of a step: its result, duration, own detail and the gates of the same name inside its stretch; a group lists its steps. */
function buildStepDetail(entry, step) {
  if (step.group) {
    return buildGroupDetail(entry, step);
  }
  const section = el("div", "");
  section.appendChild(el("h3", "", fill(TEXT_STEP_DETAIL_TITLE, { name: stepLabel(step.name) })));
  section.appendChild(el("p", "", fill(TEXT_STEP_DETAIL_LINE, stepOutcome(step))));
  if (step.note) {
    section.appendChild(el("p", "meta", fill(TEXT_STEP_DETAIL_NOTE, { detail: String(step.note) })));
  }
  section.appendChild(buildGateList(gatesOfStep(entry, step)));
  return section;
}

/** Draws the detail of the chosen step: its gates; of the code lane: its gates; or of the chosen agent: its tools. */
function paintDetail(entry) {
  const box = tracesElements.detail;
  box.replaceChildren();
  const lane = selectedLane(entry);
  const step = selectedStep(entry);
  if (step !== null) {
    box.appendChild(buildStepDetail(entry, step));
  } else if (lane !== null && lane.lane_kind === LANE_CODE) {
    box.appendChild(el("h3", "", laneLabel(lane)));
    box.appendChild(buildGateList(entry.events.filter((event) => event.kind === KIND_GATE)));
  } else if (lane !== null) {
    box.appendChild(el("h3", "", fill(TEXT_TOOLS_TITLE, { label: laneLabel(lane) })));
    box.appendChild(buildToolList(laneLabel(lane), callsOf(entry, lane)));
  } else {
    box.appendChild(el("p", "empty", TEXT_PICK_BLOCK));
  }
  box.appendChild(renderEvents(entry.events));
}

/** Returns the id of the cascade element that has the focus (an agent or a step), or null. */
function focusedKey() {
  const focused = document.activeElement;
  if (!focused || !focused.dataset) {
    return null;
  }
  return focused.dataset.agentId || focused.dataset.stepId || null;
}

/** Gives the focus back to the cascade element with the given id after a redraw. */
function restoreFocus(focusId) {
  if (focusId === null) {
    return;
  }
  const items = Array.from(tracesElements.chart.querySelectorAll(".lane-clickable"));
  const restored = items.find((item) => item.dataset.agentId === focusId || item.dataset.stepId === focusId);
  if (restored) {
    restored.focus();
  }
}

/** Returns the page scroll and the scrollTop of every scrollable pane of the detail, in document order. */
function captureScroll() {
  const panes = Array.from(tracesElements.detail.querySelectorAll(SCROLL_PANE_SELECTOR));
  return { x: window.scrollX, y: window.scrollY, tops: panes.map((pane) => pane.scrollTop) };
}

/** Puts back what captureScroll returned: a redraw empties the page and the browser clamps the scroll to the top. */
function restoreScroll(saved) {
  const panes = Array.from(tracesElements.detail.querySelectorAll(SCROLL_PANE_SELECTOR));
  panes.forEach((pane, index) => {
    if (index < saved.tops.length) {
      pane.scrollTop = saved.tops[index];
    }
  });
  window.scrollTo(saved.x, saved.y);
}

/** Draws cascade and detail of the selected run; on failure shows a notice and returns false so the same data is retried. */
function paintRun(jobId, entry) {
  if (jobId !== state.jobId) {
    return true;
  }
  const focusId = focusedKey();
  const scroll = captureScroll();
  try {
    renderCascade(entry);
    paintDetail(entry);
    setNotice("");
  } catch (malformed) {
    setNotice(TEXT_RENDER_FAILED);
    return false;
  }
  restoreFocus(focusId);
  restoreScroll(scroll);
  return true;
}

/** Redraws the selected run from its cache, or the empty prompt when nothing is loaded yet. */
function paintSelection() {
  const entry = state.cache.get(state.jobId);
  if (entry === undefined) {
    tracesElements.detail.replaceChildren();
    tracesElements.chart.replaceChildren(el("p", "empty", state.jobId === null ? TEXT_PICK_JOB : TEXT_LOADING_RUN));
    return;
  }
  paintRun(state.jobId, entry);
}

/** Draws the mini timeline of a card: one thin bar per agent over the time of the run. */
function buildMiniTimeline(timeline) {
  const chart = svg("svg", { "class": "mini-timeline", viewBox: "0 0 " + MINI_WIDTH + " " + MINI_HEIGHT, "aria-hidden": "true", preserveAspectRatio: "none" });
  const placed = timeline.map((lane) => placeLane(lane, null, null)).filter(Boolean);
  if (placed.length === 0) {
    return chart;
  }
  const scale = buildScale(placed.map((item) => item.span), CHART_MIN_WIDTH);
  const perMs = MINI_WIDTH / Math.max(scale.end - scale.start, SECOND_MS);
  placed.forEach((item) => {
    chart.appendChild(svg("rect", {
      "class": barClass(item.lane), x: (item.span.start - scale.start) * perMs,
      y: 0, width: Math.max((item.span.end - item.span.start) * perMs, 1), height: MINI_HEIGHT
    }));
  });
  return chart;
}

/** Draws the run cards (hidden when there is a single run, whose summary already says it all): request, mini timeline, state and chips; the selected card is marked pressed. */
function paintCards(jobs) {
  tracesElements.cards.hidden = jobs.length === SINGLE_JOB_COUNT;
  const signature = JSON.stringify(jobs) + String(state.jobId)
    + jobs.map((job) => (state.cache.has(job.job_id) ? state.cache.get(job.job_id).signature : "")).join("|");
  if (signature === state.cardsSignature) {
    return;
  }
  state.cardsSignature = signature;
  const focused = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.jobId : null;
  tracesElements.cards.replaceChildren();
  if (jobs.length === 0) {
    tracesElements.cards.appendChild(el("p", "empty", TEXT_NO_JOBS));
  }
  jobs.forEach((job) => {
    const card = el("button", "run-card");
    card.type = "button";
    card.dataset.jobId = job.job_id;
    card.setAttribute("aria-pressed", String(job.job_id === state.jobId));
    card.title = fill(TEXT_JOB_META, {
      status: label(JOB_STATUS_LABELS, job.status),
      duration: formatDuration(job.duration_seconds),
      tokens: formatCount(job.tokens),
      agents: job.agent_count,
      cost: formatUsd(job.cost_usd)
    });
    card.appendChild(el("span", "title", job.title || job.job_id));
    card.appendChild(el("span", "meta", job.branch || ""));
    const cached = state.cache.get(job.job_id);
    card.appendChild(buildMiniTimeline(cached ? cached.timeline : []));
    const chips = el("span", "chips");
    chips.appendChild(el("span", "chip chip-" + job.status, label(JOB_STATUS_LABELS, job.status)));
    chips.appendChild(el("span", "chip", formatDuration(job.duration_seconds)));
    chips.appendChild(el("span", "chip", formatUsd(job.cost_usd)));
    chips.appendChild(el("span", "chip", formatCount(job.tokens)));
    card.appendChild(chips);
    card.addEventListener("click", () => selectJob(job));
    tracesElements.cards.appendChild(card);
    if (job.job_id === focused) {
      card.focus();
    }
  });
}

/** Returns true when the run must be asked for: never loaded, still running, or just closed since the last load. */
function needsRefresh(job) {
  if (!state.cache.has(job.job_id)) {
    return true;
  }
  return job.status === STATUS_RUNNING || state.cache.get(job.job_id).status === STATUS_RUNNING;
}

/** Reads the selected run from the URL hash as {job}, or null when it is empty or malformed; an old "/<phase>" suffix is ignored. */
function readHash() {
  const raw = location.hash.startsWith(HASH_PREFIX) ? location.hash.slice(HASH_PREFIX.length) : "";
  if (raw === "") {
    return null;
  }
  try {
    const cut = raw.indexOf(HASH_SEPARATOR);
    const job = decodeURIComponent(cut < 0 ? raw : raw.slice(0, cut));
    return { job };
  } catch (malformed) {
    return null;
  }
}

/** Writes the selected run into the URL hash as <run>. */
function writeHash() {
  if (state.jobId === null) {
    return;
  }
  const hash = HASH_PREFIX + encodeURIComponent(state.jobId);
  if (location.hash !== hash) {
    location.hash = hash;
  }
}

/** Applies the hash to the selection; a run that does not exist or a malformed hash is ignored. */
function applyHash() {
  const wanted = readHash();
  if (wanted === null) {
    return;
  }
  const job = state.jobs.find((item) => item.job_id === wanted.job);
  if (!job) {
    return;
  }
  if (state.jobId !== job.job_id) {
    selectJob(job);
  } else if (state.agentId !== null || state.stepId !== null) {
    state.agentId = null;
    state.stepId = null;
    paintSelection();
  }
}

/** Fetches the job list and redraws it only when it changed; returns false when the API gave no usable answer. */
async function refreshJobs() {
  const payload = await getJson(API_JOBS);
  if (payload === null) {
    return false;
  }
  if (showTracesNotice(payload)) {
    state.jobsSignature = null;
    state.jobs = [];
    tracesElements.cards.replaceChildren();
    state.cardsSignature = null;
    return true;
  }
  const signature = JSON.stringify(payload.jobs);
  if (signature !== state.jobsSignature) {
    state.jobs = payload.jobs;
    state.jobsSignature = signature;
  }
  paintCards(state.jobs);
  if (!state.hashApplied) {
    state.hashApplied = true;
    applyHash();
  }
  if (state.jobId === null && state.jobs.length === SINGLE_JOB_COUNT) {
    selectJob(state.jobs[0]);
  }
  const current = payload.jobs.find((job) => job.job_id === state.jobId);
  state.jobSummary = current || state.jobSummary;
  paintIndicators(state.jobSummary);
  return true;
}

/** Merges a page of tool calls into the ones already known: same id replaces, new ids are appended in order. */
function mergeCalls(known, incoming) {
  const byId = new Map(known.map((call) => [call.id, call]));
  incoming.forEach((call) => byId.set(call.id, call));
  return Array.from(byId.values()).sort((a, b) => a.id - b.id);
}

/** Fetches the tool calls of one lane after its cursor (calls still without close are asked for again from the start); returns the next slot or null. */
async function refreshAgentTools(entry, lane) {
  if (lane.lane_kind === LANE_CODE) {
    return null;
  }
  const slot = entry.tools.get(lane.agent_id) || { calls: [], cursor: 0 };
  const pending = slot.calls.some((call) => call.status === STATUS_RUNNING);
  const cursor = pending ? 0 : slot.cursor;
  const payload = await getJson(API_AGENT_PREFIX + encodeURIComponent(lane.agent_id) + SUFFIX_TOOLS + cursor);
  if (payload === null) {
    return null;
  }
  const calls = mergeCalls(slot.calls, payload.tools);
  return { calls, cursor: calls.length > 0 ? calls[calls.length - 1].id : 0 };
}

/** Fetches the new events, the timeline and the tools of a run; the cursors advance only after painting. */
async function refreshRun(job) {
  const jobId = job.job_id;
  if (state.loading.has(jobId)) {
    return;
  }
  state.loading.add(jobId);
  try {
    const entry = state.cache.get(jobId) || { status: null, events: [], eventsCursor: 0, timeline: [], tools: new Map(), signature: null };
    const encoded = encodeURIComponent(jobId);
    const eventsPayload = await getJson(API_JOB_PREFIX + encoded + SUFFIX_EVENTS + entry.eventsCursor);
    const timelinePayload = await getJson(API_JOB_PREFIX + encoded + SUFFIX_TIMELINE);
    if (eventsPayload === null || timelinePayload === null) {
      return;
    }
    const fresh = eventsPayload.events;
    const tools = new Map(entry.tools);
    for (const lane of timelinePayload.timeline) {
      const slot = await refreshAgentTools(entry, lane);
      if (slot !== null) {
        tools.set(lane.agent_id, slot);
      }
    }
    const nextCursor = fresh.length > 0 ? fresh[fresh.length - 1].id : entry.eventsCursor;
    const signature = JSON.stringify(timelinePayload.timeline) + JSON.stringify(job)
      + Array.from(tools.values()).map((slot) => slot.calls.length + ":" + slot.cursor).join(",");
    const next = {
      status: job.status, events: entry.events.concat(fresh), eventsCursor: entry.eventsCursor,
      timeline: timelinePayload.timeline, tools, signature: entry.signature
    };
    const changed = fresh.length > 0 || signature !== entry.signature;
    if (changed && !paintRun(jobId, next)) {
      return;
    }
    next.eventsCursor = nextCursor;
    next.signature = signature;
    state.cache.set(jobId, next);
    paintCards(state.jobs);
  } finally {
    state.loading.delete(jobId);
  }
}

/** Asks for the runs that are running or never loaded, one after the other; closed runs already cached are not asked for again. */
async function refreshRuns() {
  const pending = state.jobs.filter((job) => needsRefresh(job));
  for (const job of pending) {
    await refreshRun(job);
  }
}

/** Runs one poll round and schedules the next one unless the page is hidden. */
async function pollTraces() {
  const offlineText = () => state.endSeen
    ? fill(TEXT_STATUS_ENDED, { command: rescuedCopyCommand(state.jobSummary) })
    : TEXT_STATUS_RETRYING;
  state.polling = true;
  try {
    const reachable = await refreshJobs();
    if (reachable) {
      await refreshRuns();
    }
    tracesElements.status.textContent = reachable ? "" : offlineText();
  } catch (failure) {
    tracesElements.status.textContent = offlineText();
  } finally {
    state.polling = false;
    state.pollTimer = document.hidden ? null : setTimeout(pollTraces, POLL_INTERVAL_MS);
  }
}

/** Starts the poll loop unless it is already running or the page is hidden. */
function startPolling() {
  if (state.polling || document.hidden) {
    return;
  }
  clearTimeout(state.pollTimer);
  pollTraces();
}

/** Stops the loop while the page is hidden and restarts it as soon as it is visible again. */
function onVisibilityChange() {
  if (document.hidden) {
    clearTimeout(state.pollTimer);
    state.pollTimer = null;
    return;
  }
  startPolling();
  syncClock();
}

/** Selects a run: writes the hash and asks for its data right away. */
function selectJob(job) {
  state.jobId = job.job_id;
  state.jobSummary = job;
  state.endSeen = false;
  paintIndicators(job);
  state.agentId = null;
  state.stepId = null;
  state.openTools = new Set();
  writeHash();
  paintCards(state.jobs);
  paintSelection();
  const loading = state.cache.has(job.job_id) ? Promise.resolve() : refreshRun(job);
  loading.catch(() => {
    tracesElements.status.textContent = TEXT_STATUS_RETRYING;
  });
}

/** Selects an agent lane and shows its tools. */
function selectAgent(lane) {
  state.agentId = lane.agent_id;
  state.stepId = null;
  state.openTools = new Set();
  writeHash();
  paintSelection();
}

/** Selects a step of the code row and shows its detail. */
function selectStep(stepId) {
  state.stepId = stepId;
  state.agentId = null;
  writeHash();
  paintSelection();
}

/** Wires the page: visibility and hash listeners, and the poll loop. */
function init() {
  tracesElements.chart.appendChild(el("p", "empty", TEXT_PICK_JOB));
  document.addEventListener("visibilitychange", onVisibilityChange);
  window.addEventListener("hashchange", () => applyHash());
  window.addEventListener("resize", onResize);
  startPolling();
}

window.harnessShared = {
  svg, getJson, formatDuration, formatCount, formatUsd, AGENT_TYPE_LABELS, JOB_STATUS_LABELS, TEXT_SHARED,
  API_JOBS, API_JOB_PREFIX, TEXT_NO_TRACES, TEXT_NO_JOBS, TEXT_SHARED_NOTE
};
init();
})();
