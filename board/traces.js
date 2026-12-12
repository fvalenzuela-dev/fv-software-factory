/**
 * Single-screen board: run cards with a mini timeline, the cascade of the chosen run (agents, phase
 * blocks, tool marks and model logos drawn as SVG) and the detail of the chosen block (gates, verdicts,
 * costs and tools). It polls the local API every half second, asks only for what is running or new
 * and keeps the selection in the URL hash as <run>/<phase>. It never parses HTML and loads nothing external.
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
const FETCH_OPTIONS = { cache: "no-store" };
const API_JOBS = "/api/jobs";
const API_JOB_PREFIX = "/api/jobs/";
const API_AGENT_PREFIX = "/api/agents/";
const SUFFIX_TIMELINE = "/timeline";
const SUFFIX_EVENTS = "/events?after=";
const SUFFIX_TOOLS = "/tools?after=";
const SUFFIX_STATS = "/stats";

const HASH_PREFIX = "#";
const HASH_SEPARATOR = "/";
const PHASE_ID_SEPARATOR = "-";
const KEY_ENTER = "Enter";
const KEY_SPACE = " ";
const LANE_ORCHESTRATOR = "orchestrator";
const LANE_CODE = "code";
const STATUS_RUNNING = "running";
const STATUS_ERROR = "error";
const PHASE_RUNNING = "running";
const PHASE_FAILED = "failed";
const PHASE_DONE = "done";
const KNOWN_BAR_CLASSES = ["orchestrator", "explorer", "code", "implementer", "reviewer", "test-reviewer", "planner"];
const BAR_PREFIX = "bar-";
const BAR_OTHER = "bar-other";
const ACTOR_REVIEWER_PREFIX = "reviewer:";
const REVIEWER_TYPE = "reviewer";
const KIND_PROMPT = "prompt";
const KIND_PHASE = "phase";
const KIND_GATE = "gate";
const KIND_VERDICT = "verdict";
const KIND_AGENT_RUN = "agent_run";
const MAIN_AGENT_PREFIX = "main:";
const MODEL_FAMILIES = ["opus", "sonnet", "haiku"];
const MODEL_FAMILY_GENERIC = "generic";

const CHART_WIDTH = 1000;
const LABEL_WIDTH = 230;
const CHART_PADDING = 16;
const AXIS_HEIGHT = 26;
const GROUP_HEIGHT = 26;
const ROW_HEIGHT = 26;
const BAR_HEIGHT = 16;
const BAR_MIN_WIDTH = 3;
const BAR_TEXT_GAP = 5;
const TEXT_EDGE_SPACE = 90;
const AXIS_TICKS = 4;
const RECENT_EVENTS = 20;
const SECOND_MS = 1000;
const SHORT_DURATION_SECONDS = 10;
const MINUTE_SECONDS = 60;
const HOUR_SECONDS = 3600;
const LOGO_SIZE = 16;
const LOGO_GAP = 6;
const TOOL_MARK_WIDTH = 2;
const PHASE_CAPTION_MIN_WIDTH = 90;
const MINI_WIDTH = 100;
const SINGLE_JOB_COUNT = 1;
const MINI_HEIGHT = 10;
const ROW_BOX_HEIGHT = 88;
const ROUND_PADDING = 4;
const ROUND_HEIGHT = 80;
const ROUND_MIN_WIDTH = 60;
const ROUND_TEXT_X = 8;
const ROUND_LINE_TITLE = 18;
const ROUND_LINE_PHRASE = 34;
const ROUND_LINE_DURATION = 50;
const ROUND_MARKS_Y = 62;
const ACCENT_HEIGHT = 4;
const ROUND_RADIUS = 4;
const CODE_ROW_HEIGHT = 44;
const STEP_PADDING = 6;
const STEP_BOX_HEIGHT = 32;
const STEP_MIN_WIDTH = 24;
const STEP_MARK_WIDTH = 3;
const STEP_TEXT_X = 6;
const STEP_TEXT_Y = 20;
const STEP_TOLERANCE_MS = 1000;
const GAP_MIN_MS = 500;
const PERCENT_SCALE = 100;
const PERCENT_DECIMALS = 1;
const STEP_ID_PREFIX = "step-";
const GATE_ID_PREFIX = "gate-";
const COORDINATOR_ACTOR = "orchestrator";
const STEP_RESULT_OK = "ok";
const STEP_RESULT_FAILED = "failed";
const HEADER_NAME_Y = 22;
const HEADER_MODEL_Y = 40;
const HEADER_CONTEXT_Y = 58;
const HEADER_BAR_Y = 64;
const CONTEXT_BAR_WIDTH = 150;
const CONTEXT_BAR_HEIGHT = 6;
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
const END_RESULT_LABELS = {
  "approved": "aceptada",
  "escalated": "no aceptada",
  "stopped": "cortada"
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
const PHASE_STATUS_LABELS = {
  "running": "en curso",
  "failed": "con compuerta fallida",
  "done": "terminada"
};
const AGENT_ROW_ICONS = {
  "explorer": "🔍",
  "planner": "📝",
  "implementer": "🛠",
  "reviewer": "👀",
  "test-reviewer": "🧪"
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
const TEXT_STATUS_ONLINE = "Actualizado a las {time}";
const TEXT_STATUS_RETRYING = "Sin conexión con el servidor del tablero; se reintenta de inmediato.";
const TABLERO_COMMAND = "/fabrica:tablero";
const URL_PROTOCOL_HTTPS = "https:";
const TEXT_STATUS_ENDED = "La corrida terminó y el visor se apagó. Para ver la copia rescatada use {command}.";
const TEXT_END_SUMMARY = "La corrida terminó: {result}. Rama: {branch}.";
const TEXT_NOTIFICATION_TITLE = "Corrida terminada";
const TEXT_NOTIFICATION_DENIED = "Los avisos del navegador están bloqueados; habilítelos en la configuración del sitio.";
const NOTIFICATION_GRANTED = "granted";
const NOTIFICATION_DENIED = "denied";
const TEXT_END_PULL_REQUEST = "Pull request";
const TEXT_END_COMMAND = "Copia rescatada: {command}";
const TEXT_RUN_ID_PLACEHOLDER = "<run_id>";
const TEXT_NO_TRACES = "Todavía no hay trazas guardadas. Se registran cuando el proyecto tiene la carpeta .harness y los hooks del harness están activos.";
const TEXT_RENDER_FAILED = "No se pudo dibujar la cascada con los datos recibidos; se sigue consultando.";
const TEXT_PREPARING = "Preparando la corrida…";
const TEXT_NO_JOBS = "Todavía no hay trabajos con trazas.";
const TEXT_PICK_JOB = "Elija una corrida de las tarjetas para ver su cascada.";
const TEXT_PICK_BLOCK = "Pulse una fase o un agente de la cascada para ver su detalle.";
const TEXT_CODE_TITLE = "Código (Python)";
const TEXT_CODE_OTHER = "Python (otro)";
const TEXT_CODE_SUBTITLE = "pasos del coordinador";
const TEXT_STEP_CAPTION = "{status} {name} {duration}";
const TEXT_STEP_TOOLTIP = "{name} ({step}): {status}, {duration}";
const TEXT_GAP_TOOLTIP = "Python (otro): {duration}";
const TEXT_GAP_RUNNING = "en curso";
const TEXT_ARIA_STEP = "{name}, {status}, {duration}. Pulse para ver su detalle.";
const TEXT_STEP_DETAIL_TITLE = "Paso {name}";
const TEXT_STEP_DETAIL_LINE = "Resultado: {status}. Duración: {duration}.";
const TEXT_STEP_DETAIL_NOTE = "Detalle: {detail}";
const TEXT_TIME_SPLIT = "Python: {python} ({pythonPercent} %) · Agentes: {agents} ({agentsPercent} %)";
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
const TEXT_JOB_TITLE = "Cascada de {title}";
const TEXT_GROUP_PHASES = "Fases";
const TEXT_TOOLTIP_TOKENS = "Tokens: entrada {input}, salida {output}, caché leída {cacheRead}, caché creada {cacheCreation}";
const TEXT_TOOLTIP_TOOLS = "Herramientas usadas: {count}";
const TEXT_TOOLTIP_DURATION = "Duración: {duration}";
const TEXT_TOOLTIP_RUNNING = "Duración: {duration} (en curso)";
const TEXT_TOOLTIP_MODEL = "Modelo: {model}";
const TEXT_TOOLTIP_CONTEXT = "Contexto: {tokens} tokens";
const TEXT_TOOLTIP_CONTEXT_PERCENT = "Contexto: {tokens} tokens ({percent} %)";
const TEXT_ARIA_LANE = "{label}, {duration}. Pulse para ver sus herramientas.";
const TEXT_ARIA_PHASE = "{name}, {status}, {duration}. Pulse para ver su detalle.";
const TEXT_PHASE_CAPTION = "{name} · {status} · {duration}";
const TEXT_PHASE_TOOLTIP = "{name}\n{status}\nDuración: {duration}";
const TEXT_PHASE_TITLE = "Fase: {name} ({status})";
const TEXT_TOOLS_TITLE = "Herramientas de {label}";
const TEXT_TOOLS_EMPTY = "Sin herramientas registradas.";
const TEXT_TOOL_SUMMARY = "{name} · {status} · {duration}";
const TEXT_TOOL_INPUT = "Entrada";
const TEXT_TOOL_RESULT = "Resultado";
const TEXT_NO_VALUE = "—";
const TEXT_LOADING_RUN = "Cargando la corrida…";
const TEXT_HEADER_PATH = "{project} › {run} › {phase}";
const TEXT_LIVE = "en vivo";
const TEXT_CONTEXT_NAME = "CONTEXTO";
const TEXT_CONTEXT_PERCENT = "CONTEXTO {percent} %";
const TEXT_ROUND_OK = "✓";
const TEXT_ROUND_FAILED = "✗";
const TEXT_ROUND_RUNNING = "en curso";
const TEXT_ROUND_TITLE = "{status} {phase}{revision}";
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
const TEXT_VERDICTS_TITLE = "Veredictos";
const TEXT_VERDICTS_EMPTY = "Sin veredictos en este bloque.";
const TEXT_VERDICT_LINE = "{time} · {reviewer}: {result} (confianza {confidence})";
const TEXT_COSTS_TITLE = "Costo por agente";
const TEXT_COSTS_EMPTY = "Sin costos registrados para este bloque.";
const TEXT_COSTS_AGENT = "Agente";
const TEXT_TOOLS_BLOCK_TITLE = "Herramientas";
const TEXT_UNIT_SECONDS = "{n} s";
const TEXT_UNIT_MINUTES = "{m} min {s} s";
const TEXT_UNIT_HOURS = "{h} h {m} min";
const TEXT_AXIS_TICK = "+{time}";
const TEXT_MODEL_UNKNOWN = "Modelo sin registrar";

const tracesElements = {
  notice: document.getElementById("traces-notice"),
  end: document.getElementById("traces-end"),
  status: document.getElementById("traces-status"),
  cards: document.getElementById("runs-cards"),
  summary: document.getElementById("run-summary"),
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
  phaseId: null,
  agentId: null,
  stepId: null,
  endSeen: false,
  runningSeen: false,
  hashApplied: false,
  notifiedJobs: new Set(),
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

/** Returns the plain-text end summary (result and branch) of a finished job. */
function endSummaryText(summary) {
  return fill(TEXT_END_SUMMARY, {
    result: label(END_RESULT_LABELS, summary.status),
    branch: summary.branch || TEXT_NO_VALUE
  });
}

/** Shows the end notice of a job that is not running (result, branch, pull request and rescued copy); hides it otherwise. */
function paintRunEnd(summary) {
  const box = tracesElements.end;
  const ended = Boolean(summary) && summary.status !== STATUS_RUNNING;
  box.hidden = !ended;
  box.replaceChildren();
  if (!ended) {
    return;
  }
  state.endSeen = true;
  box.appendChild(el("p", "", endSummaryText(summary)));
  const pullRequest = typeof summary.pr_url === "string" ? safePullRequestUrl(summary.pr_url) : null;
  if (pullRequest !== null) {
    const link = el("a", "", TEXT_END_PULL_REQUEST);
    link.href = pullRequest.href;
    link.rel = "noopener noreferrer";
    box.appendChild(el("p", "")).appendChild(link);
  }
  box.appendChild(el("p", "", fill(TEXT_END_COMMAND, { command: rescuedCopyCommand(summary) })));
}

/** Raises a system notification when a job ended; one per job, only with support and granted permission. */
function notifyRunEnd(summary) {
  try {
    if (!window.Notification || Notification.permission !== NOTIFICATION_GRANTED || state.notifiedJobs.has(summary.job_id)) {
      return;
    }
    state.notifiedJobs.add(summary.job_id);
    const notice = new Notification(TEXT_NOTIFICATION_TITLE, {
      body: endSummaryText(summary),
      tag: summary.job_id
    });
    notice.onclick = () => window.focus();
  } catch (unsupported) {
    return;
  }
}

/** Wires the "enable notices" button: hidden without support or with permission, asks permission only on click. */
function setupNotifyButton() {
  const button = document.getElementById("traces-notify");
  const denied = document.getElementById("traces-notify-denied");
  const repaint = () => {
    const supported = Boolean(window.Notification);
    const permission = supported ? Notification.permission : NOTIFICATION_GRANTED;
    button.hidden = permission === NOTIFICATION_GRANTED || permission === NOTIFICATION_DENIED;
    denied.hidden = permission !== NOTIFICATION_DENIED;
  };
  denied.textContent = TEXT_NOTIFICATION_DENIED;
  button.addEventListener("click", () => {
    Notification.requestPermission().then(repaint, repaint);
  });
  repaint();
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
    "class": "model-logo model-logo-" + family, transform: "translate(" + x + " " + y + ")"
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
  const nearEdge = x + width > CHART_WIDTH - CHART_PADDING - TEXT_EDGE_SPACE;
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

/** Computes the time scale from the spans of lanes and phase blocks: earliest start and pixels per millisecond. */
function buildScale(spans) {
  const now = Date.now();
  const bounds = spans.length > 0 ? spans : [{ start: now, end: now }];
  const start = Math.min(...bounds.map((span) => span.start));
  const end = Math.max(...bounds.map((span) => span.end));
  const chart = CHART_WIDTH - LABEL_WIDTH - CHART_PADDING - TEXT_EDGE_SPACE;
  return { start, end, perMs: chart / Math.max(end - start, SECOND_MS) };
}

/** Draws the time axis with a few elapsed-time ticks and a vertical time line through the whole grid. */
function buildAxis(scale, gridHeight) {
  const axis = svg("g", { "class": "axis" });
  for (let index = 0; index <= AXIS_TICKS; index += 1) {
    const elapsed = ((scale.end - scale.start) / AXIS_TICKS) * index;
    const x = LABEL_WIDTH + elapsed * scale.perMs;
    axis.appendChild(svg("line", { x1: x, x2: x, y1: AXIS_HEIGHT - 6, y2: AXIS_HEIGHT }));
    axis.appendChild(svg("line", { "class": "axis-grid", x1: x, x2: x, y1: AXIS_HEIGHT, y2: AXIS_HEIGHT + gridHeight }));
    const tick = svg("text", { x, y: AXIS_HEIGHT - 10, "text-anchor": "middle" });
    tick.textContent = fill(TEXT_AXIS_TICK, { time: formatDuration(elapsed / SECOND_MS) });
    axis.appendChild(tick);
  }
  return axis;
}

/** Returns the events of one kind that happened inside a phase block (the last block includes its end). */
function eventsInBlock(events, block, kind) {
  return events.filter((event) => {
    const at = Date.parse(event.at);
    return event.kind === kind && at >= block.start && (at < block.end || (block.last && at <= block.end));
  });
}

/** Builds the phase blocks of a run from its phase events: each lasts until the next phase or the end of the run. */
function phaseBlocks(events, running) {
  const marks = events.filter((event) => event.kind === KIND_PHASE && event.detail && event.detail.phase);
  const lastAt = events.length > 0 ? Date.parse(events[events.length - 1].at) : NaN;
  const seen = new Map();
  const blocks = marks.map((event, index) => {
    const name = String(event.detail.phase);
    const ordinal = (seen.get(name) || 0) + 1;
    seen.set(name, ordinal);
    const next = marks[index + 1];
    const start = Date.parse(event.at);
    const end = next ? Date.parse(next.at) : (running ? Date.now() : lastAt);
    return {
      id: name + PHASE_ID_SEPARATOR + ordinal, name, start, end: Math.max(start, end),
      stage: event.stage === undefined ? null : event.stage,
      iteration: event.iteration === undefined ? null : event.iteration,
      last: !next, running: !next && running
    };
  });
  return blocks.filter((block) => !Number.isNaN(block.start) && !Number.isNaN(block.end));
}

/** Returns the state of a phase block: still running, with a gate that did not pass, or done. */
function phaseStatus(block, events) {
  if (block.running) {
    return PHASE_RUNNING;
  }
  const failed = eventsInBlock(events, block, KIND_GATE).some((gate) => gate.detail && gate.detail.passed === false);
  return failed ? PHASE_FAILED : PHASE_DONE;
}

/** Draws one phase block with its state and duration; pressing it opens its detail. */
function buildPhaseBlock(block, y, scale, events) {
  const status = phaseStatus(block, events);
  const x = LABEL_WIDTH + (block.start - scale.start) * scale.perMs;
  const width = Math.max((block.end - block.start) * scale.perMs, BAR_MIN_WIDTH);
  const values = {
    name: label(PHASE_LABELS, block.name), status: label(PHASE_STATUS_LABELS, status),
    duration: formatDuration((block.end - block.start) / SECOND_MS)
  };
  const selected = block.id === state.phaseId ? " phase-selected" : "";
  const group = svg("g", { "class": "phase-block phase-" + status + (status === PHASE_FAILED ? " phase-failed" : "") + selected });
  group.appendChild(svg("rect", { x, y, width, height: BAR_HEIGHT, rx: 3 }));
  if (width >= PHASE_CAPTION_MIN_WIDTH) {
    const caption = svg("text", { x: x + BAR_TEXT_GAP, y: y + BAR_HEIGHT - 4 });
    caption.textContent = fill(TEXT_PHASE_CAPTION, values);
    group.appendChild(caption);
  }
  group.appendChild(svg("title", {})).textContent = fill(TEXT_PHASE_TOOLTIP, values);
  group.dataset.phaseId = block.id;
  makeClickable(group, fill(TEXT_ARIA_PHASE, values), () => selectPhase(block.id));
  return group;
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
      boxes.push(Object.assign(base, { mark: false, start, end }));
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

/** Returns the seconds and percentages of Python and of the agents: agents are their rounds clipped to the run, Python is the rest. */
function timeSplitOf(summary, entry) {
  const span = runSpan(summary);
  if (span === null || typeof summary.duration_seconds !== "number") {
    return null;
  }
  const total = summary.duration_seconds;
  const clipped = agentIntervals(entry)
    .map((round) => ({ start: Math.max(round.start, span.start), end: Math.min(round.end, span.end) }))
    .filter((round) => round.end > round.start);
  const covered = mergeIntervals(clipped).reduce((sum, item) => sum + (item.end - item.start) / SECOND_MS, 0);
  const agents = Math.min(covered, total);
  const python = Math.max(total - agents, 0);
  const percent = (seconds) => (total > 0 ? (seconds / total * PERCENT_SCALE).toFixed(PERCENT_DECIMALS) : (0).toFixed(PERCENT_DECIMALS));
  return { python, agents, pythonPercent: percent(python), agentsPercent: percent(agents) };
}

/** Returns the horizontal position and width of an interval of the code row. */
function codeRowRect(start, end, scale) {
  const x0 = LABEL_WIDTH + (start - scale.start) * scale.perMs;
  const width = Math.max((end - start) * scale.perMs, STEP_MIN_WIDTH);
  return { x: Math.min(x0, CHART_WIDTH - CHART_PADDING - width), width };
}

/** Draws the box of a step (or a stretch of other Python): a frame, a caption and a tooltip, all text with textContent. */
function buildStepBox(item, y, scale) {
  const failed = item.result === STEP_RESULT_FAILED;
  const status = failed ? TEXT_ROUND_FAILED : TEXT_ROUND_OK;
  const name = stepLabel(item.name);
  const duration = formatDuration((item.end - item.start) / SECOND_MS);
  const top = y + STEP_PADDING;
  const group = svg("g", { "class": "step-box " + (failed ? "step-error" : "step-ok") });
  if (item.mark) {
    const mark = svg("rect", { "class": "step-mark", x: LABEL_WIDTH + (item.start - scale.start) * scale.perMs, y: top, width: STEP_MARK_WIDTH, height: STEP_BOX_HEIGHT });
    group.appendChild(mark);
    group.appendChild(svg("title", {})).textContent = fill(TEXT_STEP_TOOLTIP, { name, step: item.name, status, duration: TEXT_NO_VALUE });
  } else {
    const { x, width } = codeRowRect(item.start, item.end, scale);
    group.appendChild(svg("rect", { "class": "step-frame", x, y: top, width, height: STEP_BOX_HEIGHT, rx: ROUND_RADIUS }));
    const text = svg("svg", { x, y: top, width, height: STEP_BOX_HEIGHT });
    const caption = svg("text", { "class": "step-caption", x: STEP_TEXT_X, y: STEP_TEXT_Y });
    caption.textContent = fill(TEXT_STEP_CAPTION, { status, name, duration });
    text.appendChild(caption);
    group.appendChild(text);
    group.appendChild(svg("title", {})).textContent = fill(TEXT_STEP_TOOLTIP, { name, step: item.name, status, duration });
  }
  group.dataset.stepId = item.id;
  makeClickable(group, fill(TEXT_ARIA_STEP, { name, status, duration }), () => selectStep(item.id));
  return group;
}

/** Draws a stretch of the run that has neither an agent nor a step: "Python (otro)", dashed while it is the live end of the run. */
function buildGapBox(gap, y, scale, running) {
  const { x, width } = codeRowRect(gap.start, gap.end, scale);
  const duration = formatDuration((gap.end - gap.start) / SECOND_MS);
  const group = svg("g", { "class": "step-other" + (running ? " step-running" : "") });
  group.appendChild(svg("rect", { "class": "step-frame", x, y: y + STEP_PADDING, width, height: STEP_BOX_HEIGHT, rx: ROUND_RADIUS }));
  const text = svg("svg", { x, y: y + STEP_PADDING, width, height: STEP_BOX_HEIGHT });
  const caption = svg("text", { "class": "step-caption", x: STEP_TEXT_X, y: STEP_TEXT_Y });
  caption.textContent = TEXT_CODE_OTHER + " " + duration + (running ? " · " + TEXT_GAP_RUNNING : "");
  text.appendChild(caption);
  group.appendChild(text);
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
  const boxes = stepBoxes(entry);
  const running = Boolean(state.jobSummary) && state.jobSummary.status === STATUS_RUNNING;
  if (span !== null) {
    const covered = agentIntervals(entry).concat(boxes.filter((item) => !item.mark));
    uncoveredGaps(span.start, span.end, covered).forEach((gap) => {
      row.appendChild(buildGapBox(gap, y, scale, running && gap.end === span.end));
    });
  }
  boxes.forEach((item) => row.appendChild(buildStepBox(item, y, scale)));
  row.appendChild(svg("line", { "class": "row-separator", x1: 0, x2: CHART_WIDTH, y1: y + CODE_ROW_HEIGHT, y2: y + CODE_ROW_HEIGHT }));
  return row;
}

/** Returns the lanes that are not one of the five fixed agent rows nor the code lane (it has its own row). */
function extraLanes(placed) {
  return placed.filter((item) => !AGENT_ROW_ORDER.includes(item.lane.agent_type) && item.lane.lane_kind !== LANE_CODE);
}

/** Draws the left column of an agent row: model logo, icon and name, model and the context bar. */
function buildRowHeader(type, lane, y) {
  const group = svg("g", { "class": "row-header" });
  const model = lane === null ? null : lane.model;
  group.appendChild(buildModelLogo(model, CHART_PADDING, y + HEADER_NAME_Y - LOGO_SIZE + 3));
  const name = svg("text", { "class": "agent-name agent-name-" + type, x: CHART_PADDING + LOGO_SIZE + LOGO_GAP, y: y + HEADER_NAME_Y });
  name.textContent = AGENT_ROW_ICONS[type] + " " + label(AGENT_TYPE_LABELS, type);
  group.appendChild(name);
  const modelText = svg("text", { "class": "row-model", x: CHART_PADDING, y: y + HEADER_MODEL_Y });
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
    group.appendChild(svg("rect", { "class": "context-fill", x: CHART_PADDING, y: y + HEADER_BAR_Y, width, height: CONTEXT_BAR_HEIGHT, rx: 3 }));
  }
  return group;
}

/** Draws the box of one round of an agent: state, phase, what it does, duration and a mark per tool call of the stretch. */
function buildRoundBox(round, lane, y, scale, entry) {
  const x0 = LABEL_WIDTH + (round.start - scale.start) * scale.perMs;
  const width = Math.max((round.end - round.start) * scale.perMs, ROUND_MIN_WIDTH);
  const x = Math.min(x0, CHART_WIDTH - CHART_PADDING - width);
  const top = y + ROUND_PADDING;
  const stateClass = round.running ? "round-running" : (round.failed ? "round-error" : "round-ok");
  const status = round.running ? TEXT_ROUND_RUNNING : (round.failed ? TEXT_ROUND_FAILED : TEXT_ROUND_OK);
  const phase = label(AGENT_ROW_PHASES, lane.agent_type);
  const revision = round.number > 1 ? fill(TEXT_ROUND_REVISION_PART, { revision: fill(TEXT_ROUND_REVISION, { k: round.number - 1 }) }) : "";
  const duration = formatDuration((round.end - round.start) / SECOND_MS);
  const group = svg("g", { "class": "round-box " + stateClass });
  group.appendChild(svg("rect", { "class": "round-frame", x, y: top, width, height: ROUND_HEIGHT, rx: ROUND_RADIUS }));
  group.appendChild(svg("rect", { "class": "round-accent " + barClass(lane), x, y: top, width, height: ACCENT_HEIGHT, rx: ROUND_RADIUS }));
  const text = svg("svg", { x, y: top, width, height: ROUND_HEIGHT });
  [
    [ROUND_LINE_TITLE, "round-title", fill(TEXT_ROUND_TITLE, { status, phase, revision })],
    [ROUND_LINE_PHRASE, "round-phrase", label(AGENT_ROW_PHRASES, lane.agent_type)],
    [ROUND_LINE_DURATION, "round-duration", fill(TEXT_ROUND_DURATION, { clock: TEXT_CLOCK, duration })]
  ].forEach(([line, className, content]) => {
    const row = svg("text", { "class": className, x: ROUND_TEXT_X, y: line });
    row.textContent = content;
    text.appendChild(row);
  });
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
  row.appendChild(svg("line", { "class": "row-separator", x1: 0, x2: CHART_WIDTH, y1: y + ROW_BOX_HEIGHT, y2: y + ROW_BOX_HEIGHT }));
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

/** Draws the cascade of a run: the heading, the phase blocks and a calendar grid with one fixed row per agent, then the other lanes. */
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
  const scale = buildScale(placed.filter((item) => item.lane.lane_kind !== LANE_CODE).map((item) => item.span).concat(blocks, stepSpans, run === null ? [] : [run]));
  const codeSpan = run === null ? null : { start: Math.min(run.start, scale.start), end: run.end };
  const phaseHeight = blocks.length > 0 ? GROUP_HEIGHT + ROW_HEIGHT : 0;
  const gridHeight = phaseHeight + CODE_ROW_HEIGHT + AGENT_ROW_ORDER.length * ROW_BOX_HEIGHT + extras.length * ROW_HEIGHT;
  const chart = svg("svg", { "class": "cascade", viewBox: "0 0 " + CHART_WIDTH + " " + (AXIS_HEIGHT + gridHeight), role: "group" });
  chart.appendChild(buildAxis(scale, gridHeight));
  let y = AXIS_HEIGHT;
  if (blocks.length > 0) {
    const heading = svg("text", { "class": "group-title", x: 0, y: y + GROUP_HEIGHT - 8 });
    heading.textContent = TEXT_GROUP_PHASES;
    chart.appendChild(heading);
    y += GROUP_HEIGHT;
    blocks.forEach((block) => chart.appendChild(buildPhaseBlock(block, y, scale, events)));
    y += ROW_HEIGHT;
  }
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

/** Draws the job heading with its status, duration, tokens and the note about shared numbers. */
function renderSummary(summary, entry) {
  tracesElements.summary.replaceChildren();
  if (!summary) {
    return;
  }
  tracesElements.summary.appendChild(el("h2", "", fill(TEXT_JOB_TITLE, { title: summary.title || summary.job_id })));
  tracesElements.summary.appendChild(el("p", "meta", fill(TEXT_JOB_META, {
    status: label(JOB_STATUS_LABELS, summary.status),
    duration: formatDuration(summary.duration_seconds),
    tokens: formatCount(summary.tokens),
    agents: summary.agent_count,
    cost: formatUsd(summary.cost_usd)
  })));
  const split = entry === undefined ? null : timeSplitOf(summary, entry);
  if (split !== null) {
    tracesElements.summary.appendChild(el("p", "meta", fill(TEXT_TIME_SPLIT, {
      python: formatDuration(split.python), pythonPercent: split.pythonPercent,
      agents: formatDuration(split.agents), agentsPercent: split.agentsPercent
    })));
  }
  tracesElements.summary.appendChild(el("p", "meta", fill(TEXT_SHARED_NOTE, { shared: TEXT_SHARED })));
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

/** Lists the verdicts of the reviewers with their result and confidence. */
function buildVerdictList(verdicts) {
  const section = el("div", "");
  section.appendChild(el("h4", "", TEXT_VERDICTS_TITLE));
  if (verdicts.length === 0) {
    section.appendChild(el("p", "empty", TEXT_VERDICTS_EMPTY));
    return section;
  }
  const list = el("ul", "event-list");
  verdicts.forEach((event) => {
    const detail = event.detail || {};
    const actor = event.actor || "";
    list.appendChild(el("li", "", fill(TEXT_VERDICT_LINE, {
      time: eventTime(event),
      reviewer: actor.startsWith(ACTOR_REVIEWER_PREFIX) ? actor.slice(ACTOR_REVIEWER_PREFIX.length) : actor,
      result: String(detail.result),
      confidence: String(detail.confidence)
    })));
  });
  section.appendChild(list);
  return section;
}

/** Returns the cost rows of the agents of a block: those of its stage and iteration (all when it has none). */
function costsOfBlock(agents, block) {
  return agents.filter((item) => (block.stage === null || item.stage === block.stage)
    && (block.iteration === null || item.iteration === block.iteration));
}

/** Builds the cost-by-agent table with the helpers that stats.js shares. */
function buildCostBlock(agents) {
  const shared = window.harnessShared;
  const section = el("div", "");
  section.appendChild(el("h4", "", TEXT_COSTS_TITLE));
  if (agents.length === 0 || !shared.costRows) {
    section.appendChild(el("p", "empty", TEXT_COSTS_EMPTY));
    return section;
  }
  section.appendChild(shared.buildTable(TEXT_COSTS_AGENT, shared.COST_COLUMNS, shared.costRows(agents)));
  return section;
}

/** Returns the lane of the selected agent, or null. */
function selectedLane(entry) {
  return entry.timeline.find((lane) => lane.agent_id === state.agentId) || null;
}

/** Returns the selected phase block, or null when the hash names one that does not exist. */
function selectedBlock(entry) {
  const running = Boolean(state.jobSummary) && state.jobSummary.status === STATUS_RUNNING;
  return phaseBlocks(entry.events, running).find((block) => block.id === state.phaseId) || null;
}

/** Returns the step the user chose in the code row, or null. */
function selectedStep(entry) {
  return state.stepId === null ? null : stepBoxes(entry).find((item) => item.id === state.stepId) || null;
}

/** Draws the detail of a step: its result, duration, own detail and the gates of the same name inside its stretch. */
function buildStepDetail(entry, step) {
  const section = el("div", "");
  const failed = step.result === STEP_RESULT_FAILED;
  section.appendChild(el("h3", "", fill(TEXT_STEP_DETAIL_TITLE, { name: stepLabel(step.name) })));
  section.appendChild(el("p", "", fill(TEXT_STEP_DETAIL_LINE, {
    status: failed ? TEXT_ROUND_FAILED : TEXT_ROUND_OK,
    duration: step.mark ? TEXT_NO_VALUE : formatDuration((step.end - step.start) / SECOND_MS)
  })));
  if (step.note) {
    section.appendChild(el("p", "meta", fill(TEXT_STEP_DETAIL_NOTE, { detail: String(step.note) })));
  }
  const gates = entry.events.filter((event) => {
    const at = Date.parse(event.at);
    const inside = step.mark || (at >= step.start - STEP_TOLERANCE_MS && at <= step.end + STEP_TOLERANCE_MS);
    return event.kind === KIND_GATE && event.detail && event.detail.gate === step.name && inside;
  });
  section.appendChild(buildGateList(gates));
  return section;
}

/** Draws the detail of the chosen block: its gates, verdicts, costs and tools; or of the chosen agent: its tools. */
function paintDetail(entry) {
  const box = tracesElements.detail;
  box.replaceChildren();
  const block = selectedBlock(entry);
  const lane = selectedLane(entry);
  const step = selectedStep(entry);
  const costs = entry.costs || [];
  if (block !== null) {
    const values = { name: label(PHASE_LABELS, block.name), status: label(PHASE_STATUS_LABELS, phaseStatus(block, entry.events)) };
    box.appendChild(el("h3", "", fill(TEXT_PHASE_TITLE, values)));
    box.appendChild(buildGateList(eventsInBlock(entry.events, block, KIND_GATE)));
    box.appendChild(buildVerdictList(eventsInBlock(entry.events, block, KIND_VERDICT)));
    box.appendChild(buildCostBlock(costsOfBlock(costs, block)));
    const inside = entry.timeline.filter((item) => {
      const start = Date.parse(item.started_at);
      return item.lane_kind !== LANE_CODE && start >= block.start && start <= block.end;
    });
    const section = el("div", "");
    section.appendChild(el("h4", "", TEXT_TOOLS_BLOCK_TITLE));
    inside.forEach((item) => section.appendChild(buildToolList(laneLabel(item), callsOf(entry, item))));
    box.appendChild(section);
  } else if (step !== null) {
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

/** Returns the id of the cascade element that has the focus (an agent or a phase), or null. */
function focusedKey() {
  const focused = document.activeElement;
  if (!focused || !focused.dataset) {
    return null;
  }
  return focused.dataset.agentId || focused.dataset.phaseId || focused.dataset.stepId || null;
}

/** Gives the focus back to the cascade element with the given id after a redraw. */
function restoreFocus(focusId) {
  if (focusId === null) {
    return;
  }
  const items = Array.from(tracesElements.chart.querySelectorAll(".lane-clickable"));
  const restored = items.find((item) => item.dataset.agentId === focusId || item.dataset.phaseId === focusId || item.dataset.stepId === focusId);
  if (restored) {
    restored.focus();
  }
}

/** Draws summary, cascade and detail of the selected run; on failure shows a notice and returns false so the same data is retried. */
function paintRun(jobId, entry) {
  if (jobId !== state.jobId) {
    return true;
  }
  const focusId = focusedKey();
  try {
    renderSummary(state.jobSummary, entry);
    renderCascade(entry);
    paintDetail(entry);
    setNotice("");
  } catch (malformed) {
    setNotice(TEXT_RENDER_FAILED);
    return false;
  }
  restoreFocus(focusId);
  return true;
}

/** Redraws the selected run from its cache, or the empty prompt when nothing is loaded yet. */
function paintSelection() {
  const entry = state.cache.get(state.jobId);
  if (entry === undefined) {
    tracesElements.summary.replaceChildren();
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
  const scale = buildScale(placed.map((item) => item.span));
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

/** Reads the selection from the URL hash as {job, phase}, or null when it is empty or malformed. */
function readHash() {
  const raw = location.hash.startsWith(HASH_PREFIX) ? location.hash.slice(HASH_PREFIX.length) : "";
  if (raw === "") {
    return null;
  }
  try {
    const cut = raw.indexOf(HASH_SEPARATOR);
    const job = decodeURIComponent(cut < 0 ? raw : raw.slice(0, cut));
    const phase = cut < 0 ? "" : decodeURIComponent(raw.slice(cut + HASH_SEPARATOR.length));
    return { job, phase: phase === "" ? null : phase };
  } catch (malformed) {
    return null;
  }
}

/** Writes the selection into the URL hash as <run>/<phase>. */
function writeHash() {
  if (state.jobId === null) {
    return;
  }
  const phase = state.phaseId === null ? "" : HASH_SEPARATOR + encodeURIComponent(state.phaseId);
  const hash = HASH_PREFIX + encodeURIComponent(state.jobId) + phase;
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
    selectJob(job, wanted.phase);
  } else if (state.phaseId !== wanted.phase) {
    state.phaseId = wanted.phase;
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
  if (state.jobSummary && state.jobSummary.status === STATUS_RUNNING) {
    state.runningSeen = true;
  } else if (state.jobSummary && state.runningSeen) {
    state.runningSeen = false;
    notifyRunEnd(state.jobSummary);
  }
  paintRunEnd(state.jobSummary);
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
    const entry = state.cache.get(jobId) || { status: null, events: [], eventsCursor: 0, timeline: [], tools: new Map(), costs: null, signature: null };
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
      timeline: timelinePayload.timeline, tools, costs: entry.costs, signature: entry.signature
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

/** Fetches the cost by agent of the selected run (once when it is closed) and redraws its detail. */
async function refreshCosts() {
  const job = state.jobSummary;
  const entry = state.cache.get(state.jobId);
  if (!job || entry === undefined || (entry.costs !== null && job.status !== STATUS_RUNNING && entry.status !== STATUS_RUNNING)) {
    return;
  }
  const payload = await getJson(API_JOB_PREFIX + encodeURIComponent(job.job_id) + SUFFIX_STATS);
  if (payload === null || job.job_id !== state.jobId || !payload.stats || !payload.stats.costs) {
    return;
  }
  entry.costs = payload.stats.costs.agents;
  paintRun(job.job_id, entry);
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
      await refreshCosts();
    }
    tracesElements.status.textContent = reachable
      ? fill(TEXT_STATUS_ONLINE, { time: new Date().toLocaleTimeString("es") })
      : offlineText();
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
}

/** Selects a run (and optionally one of its phases): writes the hash and asks for its data right away. */
function selectJob(job, phaseId) {
  state.jobId = job.job_id;
  state.jobSummary = job;
  state.endSeen = false;
  state.runningSeen = job.status === STATUS_RUNNING;
  paintRunEnd(job);
  state.phaseId = phaseId || null;
  state.agentId = null;
  state.stepId = null;
  state.openTools = new Set();
  writeHash();
  paintCards(state.jobs);
  paintSelection();
  const loading = state.cache.has(job.job_id) ? refreshCosts() : refreshRun(job).then(refreshCosts);
  loading.catch(() => {
    tracesElements.status.textContent = TEXT_STATUS_RETRYING;
  });
}

/** Selects a phase block of the chosen run and shows its detail. */
function selectPhase(phaseId) {
  state.phaseId = phaseId;
  state.agentId = null;
  state.stepId = null;
  writeHash();
  paintSelection();
}

/** Selects an agent lane and shows its tools. */
function selectAgent(lane) {
  state.agentId = lane.agent_id;
  state.phaseId = null;
  state.stepId = null;
  state.openTools = new Set();
  writeHash();
  paintSelection();
}

/** Selects a step of the code row and shows its detail. */
function selectStep(stepId) {
  state.stepId = stepId;
  state.agentId = null;
  state.phaseId = null;
  writeHash();
  paintSelection();
}

/** Wires the page: notice button, visibility and hash listeners, and the poll loop. */
function init() {
  tracesElements.chart.appendChild(el("p", "empty", TEXT_PICK_JOB));
  setupNotifyButton();
  document.addEventListener("visibilitychange", onVisibilityChange);
  window.addEventListener("hashchange", () => applyHash());
  startPolling();
}

window.harnessShared = {
  svg, getJson, formatDuration, formatCount, formatUsd, AGENT_TYPE_LABELS, JOB_STATUS_LABELS, TEXT_SHARED,
  API_JOBS, API_JOB_PREFIX, TEXT_NO_TRACES, TEXT_NO_JOBS, TEXT_SHARED_NOTE
};
init();
})();
