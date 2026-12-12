/**
 * "Trazas" tab of the board: list of jobs, cascade of agents drawn as SVG, tool details of the
 * selected agent and a live view that polls the local API asking only for what is new.
 * Also owns the tab bar of dashboard.html. It never parses HTML and loads nothing external.
 *
 * It also shares its SVG, fetch and formatting helpers with stats.js through window.harnessShared and
 * announces every tab change with the "harness:tab-shown" event (detail: id of the shown tab).
 *
 * It runs after the inline script of dashboard.html in the same page, so everything lives inside one
 * function scope (no global name can collide) and it reuses that script's fill(), el() and label().
 */
(() => {
"use strict";

const SVG_NAMESPACE = "http://www.w3.org/2000/svg";
const POLL_INTERVAL_MS = 3000;
const FETCH_OPTIONS = { cache: "no-store" };
const API_JOBS = "/api/jobs";
const API_JOB_PREFIX = "/api/jobs/";
const API_AGENT_PREFIX = "/api/agents/";
const SUFFIX_TIMELINE = "/timeline";
const SUFFIX_EVENTS = "/events?after=";
const SUFFIX_TOOLS = "/tools?after=";

const TAB_TRACES = "tab-traces";
const EVENT_TAB_SHOWN = "harness:tab-shown";
const TAB_SELECTED_ATTRIBUTE = "aria-selected";
const ATTRIBUTE_TRUE = "true";
const KEY_NEXT = "ArrowRight";
const KEY_PREVIOUS = "ArrowLeft";
const KEY_ENTER = "Enter";
const KEY_SPACE = " ";
const LANE_AGENT = "agent";
const LANE_ORCHESTRATOR = "orchestrator";
const LANE_CODE = "code";
const STATUS_RUNNING = "running";
const STATUS_ERROR = "error";
const GROUP_CODE = "code";
const GROUP_SESSION = "session";
const GROUP_UNASSIGNED = "unassigned";
const GROUP_SEPARATOR = ":";
const KNOWN_BAR_CLASSES = ["orchestrator", "explorer", "code", "implementer", "reviewer", "test-reviewer", "planner"];
const BAR_PREFIX = "bar-";
const BAR_OTHER = "bar-other";
const ACTOR_REVIEWER_PREFIX = "reviewer:";
const REVIEWER_TYPE = "reviewer";
const KIND_PROMPT = "prompt";
const KIND_PHASE = "phase";
const KIND_GATE = "gate";
const TAB_INDEX_OFF = -1;
const ORDER_CODE = -2;
const ORDER_FIRST = -1;
const ORDER_STAGE = 0;
const ORDER_BATCH = 1;
const ORDER_LAST = 2;
const PLANNING_NUMBER = 0;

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

const TEXT_KIND_INTERNAL_PROMPT = "Resultado de un sub-agente";
const TEXT_SHARED = "de la sesión (compartido)";
const TEXT_SHARED_NOTE = "Los tokens y la duración del orquestador son {shared}: se cuentan en todos los trabajos que tocó esa sesión.";
const TEXT_STATUS_ONLINE = "Actualizado a las {time}";
const TEXT_STATUS_RETRYING = "Sin conexión con el servidor del tablero; se reintenta cada 3 segundos.";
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
const TEXT_NO_JOBS = "Todavía no hay trabajos con trazas.";
const TEXT_PICK_JOB = "Elija un trabajo de la lista para ver su cascada.";
const TEXT_NO_LANES = "Este trabajo todavía no tiene agentes registrados.";
const TEXT_JOB_META = "{status} · {duration} · {tokens} tokens · {agents} agentes · {cost}";
const TEXT_JOB_TITLE = "Cascada de {title}";
const TEXT_GROUP_CODE = "Código";
const TEXT_GROUP_SESSION = "Sesión principal";
const TEXT_CODE_EVENTS_TITLE = "Fases y compuertas del coordinador";
const TEXT_CODE_EVENTS_EMPTY = "Todavía no hay fases ni compuertas registradas.";
const TEXT_CODE_EVENT_LINE = "{time} · {kind}: {name}{stage}";
const TEXT_GATE_FAILED = " (no pasó)";
const TEXT_GROUP_UNASSIGNED = "Sin etapa asignada";
const TEXT_GROUP_STAGE = "Etapa {stage}";
const TEXT_GROUP_BATCH = "Tanda {batch} (histórica)";
const TEXT_GROUP_PLANNING = "Planificación";
const TEXT_GROUP_ITERATION = "{group} · iteración {iteration}";
const TEXT_TOOLTIP_TOKENS = "Tokens: entrada {input}, salida {output}, caché leída {cacheRead}, caché creada {cacheCreation}";
const TEXT_TOOLTIP_TOOLS = "Herramientas usadas: {count}";
const TEXT_TOOLTIP_DURATION = "Duración: {duration}";
const TEXT_TOOLTIP_RUNNING = "Duración: {duration} (en curso)";
const TEXT_ARIA_LANE = "{label}, {duration}. Pulse para ver sus herramientas.";
const TEXT_TOOLS_TITLE = "Herramientas de {label}";
const TEXT_TOOLS_EMPTY = "Este agente no registró herramientas.";
const TEXT_TOOL_SUMMARY = "{name} · {status} · {duration}";
const TEXT_TOOL_INPUT = "Entrada";
const TEXT_TOOL_RESULT = "Resultado";
const TEXT_NO_VALUE = "—";
const TEXT_USD = "{value} USD";
const USD_MIN_DECIMALS = 2;
const USD_MAX_DECIMALS = 4;
const TEXT_EVENTS_TITLE = "Últimos eventos";
const TEXT_EVENT_LINE = "{time} · {kind}{actor}{stage}";
const TEXT_EVENT_ACTOR = " · {actor}";
const TEXT_EVENT_STAGE = " · etapa {stage}";
const TEXT_UNIT_SECONDS = "{n} s";
const TEXT_UNIT_MINUTES = "{m} min {s} s";
const TEXT_UNIT_HOURS = "{h} h {m} min";
const TEXT_AXIS_TICK = "+{time}";

const tracesElements = {
  notice: document.getElementById("traces-notice"),
  end: document.getElementById("traces-end"),
  status: document.getElementById("traces-status"),
  jobs: document.getElementById("traces-jobs"),
  summary: document.getElementById("traces-summary"),
  cascade: document.getElementById("traces-cascade"),
  tools: document.getElementById("traces-tools"),
  events: document.getElementById("traces-events")
};

const state = {
  active: false,
  polling: false,
  jobsSignature: null,
  jobs: [],
  jobId: null,
  jobSummary: null,
  endSeen: false,
  runningSeen: false,
  notifiedJobs: new Set(),
  events: [],
  eventsCursor: 0,
  timelineSignature: null,
  timeline: [],
  agent: null,
  tools: [],
  toolsCursor: 0,
  toolsSignature: null,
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

/** Shows the "no trace database" notice when the API says there are no traces. */
function showTracesNotice(payload) {
  const missing = payload.traces === false;
  setNotice(missing ? TEXT_NO_TRACES : "");
  return missing;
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

/** Returns the group key, order and title of a lane: session, planning, a stage iteration, a historic batch or unassigned. */
function laneGroup(lane) {
  if (lane.lane_kind === LANE_CODE) {
    return { key: GROUP_CODE, order: [ORDER_CODE, 0, 0], title: TEXT_GROUP_CODE };
  }
  if (lane.lane_kind !== LANE_AGENT) {
    return { key: GROUP_SESSION, order: [ORDER_FIRST, 0, 0], title: TEXT_GROUP_SESSION };
  }
  const hasStage = lane.stage !== null && lane.stage !== undefined;
  const hasBatch = lane.batch !== null && lane.batch !== undefined;
  if (!hasStage && !hasBatch) {
    return { key: GROUP_UNASSIGNED, order: [ORDER_LAST, 0, 0], title: TEXT_GROUP_UNASSIGNED };
  }
  const kind = hasStage ? ORDER_STAGE : ORDER_BATCH;
  const number = hasStage ? lane.stage : lane.batch;
  const template = hasStage ? TEXT_GROUP_STAGE : TEXT_GROUP_BATCH;
  const base = number === PLANNING_NUMBER ? TEXT_GROUP_PLANNING : fill(template, hasStage ? { stage: number } : { batch: number });
  const iteration = lane.iteration === null || lane.iteration === undefined ? 0 : lane.iteration;
  const title = iteration > 0 ? fill(TEXT_GROUP_ITERATION, { group: base, iteration }) : base;
  return { key: [kind, number, iteration].join(GROUP_SEPARATOR), order: [kind, number, iteration], title };
}

/** Groups placed lanes by stage (or historic batch) and iteration, in order, keeping the start order inside each group. */
function groupLanes(placed) {
  const groups = new Map();
  placed.forEach((item) => {
    const group = laneGroup(item.lane);
    if (!groups.has(group.key)) {
      groups.set(group.key, { title: group.title, order: group.order, items: [] });
    }
    groups.get(group.key).items.push(item);
  });
  return Array.from(groups.values()).sort((a, b) => a.order[0] - b.order[0] || a.order[1] - b.order[1] || a.order[2] - b.order[2]);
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
  if (lane.tokens) {
    lines.push(fill(TEXT_TOOLTIP_TOKENS, {
      input: formatCount(lane.tokens.input),
      output: formatCount(lane.tokens.output),
      cacheRead: formatCount(lane.tokens.cache_read),
      cacheCreation: formatCount(lane.tokens.cache_creation)
    }));
  }
  if (lane.tool_uses !== null && lane.tool_uses !== undefined) {
    lines.push(fill(TEXT_TOOLTIP_TOOLS, { count: lane.tool_uses }));
  }
  if (lane.lane_kind === LANE_ORCHESTRATOR) {
    lines.push(TEXT_SHARED);
  }
  return lines.join("\n");
}

/** Builds the clickable bar of one lane inside the cascade. */
function buildBar(item, y, scale) {
  const { lane, span } = item;
  const x = LABEL_WIDTH + (span.start - scale.start) * scale.perMs;
  const width = Math.max((span.end - span.start) * scale.perMs, BAR_MIN_WIDTH);
  const group = svg("g", { "class": "lane lane-clickable" });
  const duration = formatDuration(laneSeconds(item));
  group.appendChild(svg("rect", { "class": "bar " + barClass(lane), x, y, width, height: BAR_HEIGHT, rx: 3 }));
  const nearEdge = x + width > CHART_WIDTH - CHART_PADDING - TEXT_EDGE_SPACE;
  const caption = svg("text", {
    "class": "bar-caption", x: nearEdge ? x - BAR_TEXT_GAP : x + width + BAR_TEXT_GAP, y: y + BAR_HEIGHT - 4,
    "text-anchor": nearEdge ? "end" : "start"
  });
  caption.textContent = duration;
  group.appendChild(caption);
  group.appendChild(svg("title", {})).textContent = laneTooltip(lane, laneSeconds(item));
  group.setAttribute("role", "button");
  group.setAttribute("tabindex", "0");
  group.setAttribute("aria-label", fill(TEXT_ARIA_LANE, { label: laneLabel(lane), duration }));
  group.dataset.agentId = lane.agent_id;
  group.addEventListener("click", () => selectAgent(lane));
  group.addEventListener("keydown", (event) => {
    if (event.key === KEY_ENTER || event.key === KEY_SPACE) {
      event.preventDefault();
      selectAgent(lane);
    }
  });
  return group;
}

/** Computes the time scale: start of the earliest lane and pixels per millisecond. */
function buildScale(placed) {
  const start = Math.min(...placed.map((item) => item.span.start));
  const end = Math.max(...placed.map((item) => item.span.end));
  const chart = CHART_WIDTH - LABEL_WIDTH - CHART_PADDING - TEXT_EDGE_SPACE;
  return { start, end, perMs: chart / Math.max(end - start, SECOND_MS) };
}

/** Draws the time axis with a few elapsed-time ticks. */
function buildAxis(scale) {
  const axis = svg("g", { "class": "axis" });
  for (let index = 0; index <= AXIS_TICKS; index += 1) {
    const elapsed = ((scale.end - scale.start) / AXIS_TICKS) * index;
    const x = LABEL_WIDTH + elapsed * scale.perMs;
    axis.appendChild(svg("line", { x1: x, x2: x, y1: AXIS_HEIGHT - 6, y2: AXIS_HEIGHT }));
    const tick = svg("text", { x, y: AXIS_HEIGHT - 10, "text-anchor": "middle" });
    tick.textContent = fill(TEXT_AXIS_TICK, { time: formatDuration(elapsed / SECOND_MS) });
    axis.appendChild(tick);
  }
  return axis;
}

/** Draws the cascade of a job as one SVG with a row per lane, grouped by stage and iteration. */
function renderCascade(timeline, events) {
  tracesElements.cascade.replaceChildren();
  const eventsStart = events.length > 0 ? Date.parse(events[0].at) : null;
  const eventsEnd = events.length > 0 ? Date.parse(events[events.length - 1].at) : null;
  const placed = timeline.map((lane) => placeLane(lane, eventsStart, eventsEnd)).filter(Boolean);
  if (placed.length === 0) {
    tracesElements.cascade.appendChild(el("p", "empty", TEXT_NO_LANES));
    return;
  }
  const scale = buildScale(placed);
  const groups = groupLanes(placed);
  const rows = groups.reduce((total, group) => total + group.items.length, 0);
  const height = AXIS_HEIGHT + groups.length * GROUP_HEIGHT + rows * ROW_HEIGHT;
  const chart = svg("svg", { "class": "cascade", viewBox: "0 0 " + CHART_WIDTH + " " + height, role: "group" });
  chart.appendChild(buildAxis(scale));
  let y = AXIS_HEIGHT;
  groups.forEach((group) => {
    const heading = svg("text", { "class": "group-title", x: 0, y: y + GROUP_HEIGHT - 8 });
    heading.textContent = group.title;
    chart.appendChild(heading);
    y += GROUP_HEIGHT;
    group.items.forEach((item) => {
      const rowLabel = svg("text", { "class": "lane-label", x: CHART_PADDING, y: y + BAR_HEIGHT - 3 });
      rowLabel.textContent = laneLabel(item.lane);
      chart.appendChild(rowLabel);
      chart.appendChild(buildBar(item, y, scale));
      y += ROW_HEIGHT;
    });
  });
  tracesElements.cascade.appendChild(chart);
}

/** Draws the job heading with its status, duration, tokens and the note about shared numbers. */
function renderSummary(summary) {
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

/** Lists the most recent events of the job, newest first. */
function renderEvents(events) {
  tracesElements.events.replaceChildren();
  tracesElements.events.appendChild(el("h3", "", TEXT_EVENTS_TITLE));
  const list = el("ul", "event-list");
  events.slice(-RECENT_EVENTS).reverse().forEach((event) => {
    const stage = event.stage === null || event.stage === undefined ? "" : fill(TEXT_EVENT_STAGE, { stage: event.stage });
    list.appendChild(el("li", "", fill(TEXT_EVENT_LINE, {
      time: new Date(event.at).toLocaleTimeString("es"),
      kind: eventKindText(event),
      actor: actorText(event.actor),
      stage
    })));
  });
  tracesElements.events.appendChild(list);
}

/** Draws summary, cascade and events; on failure shows a notice and returns false so the same data is retried. */
function paintJob(timeline, events) {
  const focused = document.activeElement;
  const focusedAgent = focused && focused.dataset ? focused.dataset.agentId : null;
  try {
    renderSummary(state.jobSummary);
    renderCascade(timeline, events);
    renderEvents(events);
    setNotice("");
  } catch (malformed) {
    setNotice(TEXT_RENDER_FAILED);
    return false;
  }
  if (focusedAgent) {
    const bars = Array.from(tracesElements.cascade.querySelectorAll(".lane-clickable"));
    const restored = bars.find((bar) => bar.dataset.agentId === focusedAgent);
    if (restored) {
      restored.focus();
    }
  }
  return true;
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

/** Returns the line of a phase or gate event of the coordinator. */
function codeEventText(event) {
  const detail = event.detail || {};
  const failed = event.kind === KIND_GATE && detail.passed === false ? TEXT_GATE_FAILED : "";
  return fill(TEXT_CODE_EVENT_LINE, {
    time: new Date(event.at).toLocaleTimeString("es"),
    kind: label(KIND_LABELS, event.kind),
    name: String(detail.phase || detail.gate || "") + failed,
    stage: event.stage === null || event.stage === undefined ? "" : fill(TEXT_EVENT_STAGE, { stage: event.stage })
  });
}

/** Lists the phase and gate events of the coordinator already loaded for the job, newest first. */
function paintCodeEvents() {
  tracesElements.tools.replaceChildren();
  tracesElements.tools.appendChild(el("h3", "", TEXT_CODE_EVENTS_TITLE));
  const own = state.events.filter((event) => event.kind === KIND_PHASE || event.kind === KIND_GATE);
  if (own.length === 0) {
    tracesElements.tools.appendChild(el("p", "empty", TEXT_CODE_EVENTS_EMPTY));
    return;
  }
  const list = el("ul", "event-list");
  own.slice().reverse().forEach((event) => list.appendChild(el("li", "", codeEventText(event))));
  tracesElements.tools.appendChild(list);
}

/** Draws the tool details of the selected agent. */
function paintTools() {
  tracesElements.tools.replaceChildren();
  if (state.agent === null) {
    return true;
  }
  try {
    tracesElements.tools.appendChild(el("h3", "", fill(TEXT_TOOLS_TITLE, { label: laneLabel(state.agent) })));
    if (state.tools.length === 0) {
      tracesElements.tools.appendChild(el("p", "empty", TEXT_TOOLS_EMPTY));
    }
    state.tools.forEach((call) => tracesElements.tools.appendChild(buildToolCall(call)));
  } catch (malformed) {
    setNotice(TEXT_RENDER_FAILED);
    return false;
  }
  return true;
}

/** Draws the list of jobs as keyboard-reachable buttons. */
function paintJobs(jobs) {
  tracesElements.jobs.replaceChildren();
  if (jobs.length === 0) {
    tracesElements.jobs.appendChild(el("p", "empty", TEXT_NO_JOBS));
  }
  jobs.forEach((job) => {
    const card = el("button", "card");
    card.type = "button";
    card.setAttribute("aria-pressed", String(job.job_id === state.jobId));
    card.appendChild(el("span", "title", job.title || job.job_id));
    card.appendChild(el("span", "meta", job.branch || ""));
    card.appendChild(el("span", "meta", fill(TEXT_JOB_META, {
      status: label(JOB_STATUS_LABELS, job.status),
      duration: formatDuration(job.duration_seconds),
      tokens: formatCount(job.tokens),
      agents: job.agent_count,
      cost: formatUsd(job.cost_usd)
    })));
    card.addEventListener("click", () => selectJob(job));
    tracesElements.jobs.appendChild(card);
  });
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
    tracesElements.jobs.replaceChildren();
    return true;
  }
  const signature = JSON.stringify(payload.jobs);
  if (signature !== state.jobsSignature) {
    state.jobs = payload.jobs;
    paintJobs(payload.jobs);
    state.jobsSignature = signature;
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

/** Fetches the new events and the timeline of the selected job; the cursor advances only after painting. */
async function refreshJob() {
  const jobId = state.jobId;
  const encoded = encodeURIComponent(jobId);
  const eventsUrl = API_JOB_PREFIX + encoded + SUFFIX_EVENTS + state.eventsCursor;
  const timelineUrl = API_JOB_PREFIX + encoded + SUFFIX_TIMELINE;
  const eventsPayload = await getJson(eventsUrl);
  const timelinePayload = await getJson(timelineUrl);
  if (eventsPayload === null || timelinePayload === null || jobId !== state.jobId) {
    return;
  }
  const fresh = eventsPayload.events;
  const events = state.events.concat(fresh);
  const nextCursor = fresh.length > 0 ? fresh[fresh.length - 1].id : state.eventsCursor;
  const signature = JSON.stringify(timelinePayload.timeline) + JSON.stringify(state.jobSummary);
  let painted = true;
  if (fresh.length > 0 || signature !== state.timelineSignature) {
    painted = paintJob(timelinePayload.timeline, events);
  }
  if (painted) {
    state.timeline = timelinePayload.timeline;
    state.timelineSignature = signature;
    state.events = events;
    state.eventsCursor = nextCursor;
  }
}

/** Merges a page of tool calls into the ones already known: same id replaces, new ids are appended in order. */
function mergeCalls(known, incoming) {
  const byId = new Map(known.map((call) => [call.id, call]));
  incoming.forEach((call) => byId.set(call.id, call));
  return Array.from(byId.values()).sort((a, b) => a.id - b.id);
}

/** Fetches the tool calls of the selected agent; calls still without close are asked for again from the start. */
async function refreshTools() {
  const agent = state.agent;
  if (agent === null) {
    return;
  }
  if (agent.lane_kind === LANE_CODE) {
    paintCodeEvents();
    return;
  }
  const pending = state.tools.some((call) => call.status === STATUS_RUNNING);
  const cursor = pending ? 0 : state.toolsCursor;
  const url = API_AGENT_PREFIX + encodeURIComponent(agent.agent_id) + SUFFIX_TOOLS + cursor;
  const payload = await getJson(url);
  if (payload === null || agent !== state.agent) {
    return;
  }
  const calls = mergeCalls(state.tools, payload.tools);
  const signature = JSON.stringify(calls);
  if (signature === state.toolsSignature) {
    return;
  }
  const previous = state.tools;
  state.tools = calls;
  if (paintTools()) {
    state.toolsSignature = signature;
    state.toolsCursor = calls.length > 0 ? calls[calls.length - 1].id : 0;
  } else {
    state.tools = previous;
  }
}

/** Runs one poll round and schedules the next one while the tab is visible. */
async function pollTraces() {
  const offlineText = () => state.endSeen
    ? fill(TEXT_STATUS_ENDED, { command: rescuedCopyCommand(state.jobSummary) })
    : TEXT_STATUS_RETRYING;
  state.polling = true;
  try {
    const reachable = await refreshJobs();
    if (reachable && state.jobId !== null) {
      await refreshJob();
      await refreshTools();
    }
    tracesElements.status.textContent = reachable
      ? fill(TEXT_STATUS_ONLINE, { time: new Date().toLocaleTimeString("es") })
      : offlineText();
  } catch (failure) {
    tracesElements.status.textContent = offlineText();
  } finally {
    state.polling = false;
    state.pollTimer = state.active ? setTimeout(pollTraces, POLL_INTERVAL_MS) : null;
  }
}

/** Starts polling when the tab becomes visible and stops it when it is hidden. */
function setActive(active) {
  state.active = active;
  if (active && !state.polling) {
    clearTimeout(state.pollTimer);
    pollTraces();
  }
}

/** Selects a job: resets the cursors and the open agent and asks for its data right away. */
function selectJob(job) {
  state.jobId = job.job_id;
  state.jobSummary = job;
  state.endSeen = false;
  state.runningSeen = job.status === STATUS_RUNNING;
  paintRunEnd(job);
  state.events = [];
  state.eventsCursor = 0;
  state.timelineSignature = null;
  state.agent = null;
  state.tools = [];
  state.toolsCursor = 0;
  state.toolsSignature = null;
  state.openTools = new Set();
  tracesElements.tools.replaceChildren();
  paintJobs(state.jobs);
  refreshJob().catch(() => {
    tracesElements.status.textContent = TEXT_STATUS_RETRYING;
  });
}

/** Selects an agent lane: resets its tool cursor and asks for its tools right away. */
function selectAgent(lane) {
  state.agent = lane;
  state.tools = [];
  state.toolsCursor = 0;
  state.toolsSignature = null;
  state.openTools = new Set();
  if (lane.lane_kind === LANE_CODE) {
    paintCodeEvents();
    return;
  }
  paintTools();
  refreshTools().catch(() => {
    tracesElements.status.textContent = TEXT_STATUS_RETRYING;
  });
}

/** Shows the panel of the chosen tab, hides the others and updates the tab states. */
function showTab(tab, tabs) {
  tabs.forEach((other) => {
    const selected = other === tab;
    other.setAttribute(TAB_SELECTED_ATTRIBUTE, String(selected));
    other.tabIndex = selected ? 0 : TAB_INDEX_OFF;
    document.getElementById(other.getAttribute("aria-controls")).hidden = !selected;
  });
  setActive(tab.id === TAB_TRACES);
  document.dispatchEvent(new CustomEvent(EVENT_TAB_SHOWN, { detail: tab.id }));
}

/** Wires the tab bar: click, and arrow keys to move between tabs. */
function initTabs() {
  const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => showTab(tab, tabs));
    tab.addEventListener("keydown", (event) => {
      const step = event.key === KEY_NEXT ? 1 : event.key === KEY_PREVIOUS ? -1 : 0;
      if (step !== 0) {
        const target = tabs[(index + step + tabs.length) % tabs.length];
        target.focus();
        showTab(target, tabs);
      }
    });
  });
  tracesElements.cascade.appendChild(el("p", "empty", TEXT_PICK_JOB));
  const selected = tabs.find((tab) => tab.getAttribute(TAB_SELECTED_ATTRIBUTE) === ATTRIBUTE_TRUE);
  setActive(selected !== undefined && selected.id === TAB_TRACES);
}

window.harnessShared = {
  svg, getJson, formatDuration, formatCount, formatUsd, AGENT_TYPE_LABELS, JOB_STATUS_LABELS, TEXT_SHARED,
  EVENT_TAB_SHOWN, API_JOBS, API_JOB_PREFIX, TEXT_NO_TRACES, TEXT_NO_JOBS, TEXT_SHARED_NOTE
};
initTabs();
setupNotifyButton();
})();
