/**
 * Collapsible statistics section of the board: numbers of one job (time, tokens, rejections, tools) and
 * accumulated numbers across jobs, as horizontal SVG bars and simple tables fed by the local API.
 * It refreshes when the section is opened and with its button. It never parses HTML and loads nothing external.
 *
 * It runs after dashboard.html's inline script and traces.js in the same page, so everything lives
 * inside one function scope (no global name can collide) and it reuses fill(), el() and label() of
 * the page plus the helpers that traces.js shares through window.harnessShared.
 */
(() => {
"use strict";

const {
  svg, getJson, formatDuration, formatCount, formatUsd, AGENT_TYPE_LABELS, JOB_STATUS_LABELS, TEXT_SHARED,
  API_JOBS, API_JOB_PREFIX, TEXT_NO_TRACES, TEXT_NO_JOBS, TEXT_SHARED_NOTE
} = window.harnessShared;

const API_STATS = "/api/stats";
const SUFFIX_STATS = "/stats";
const ORCHESTRATOR_TYPE = "orchestrator";

const CHART_WIDTH = 1000;
const LABEL_WIDTH = 230;
const ROW_HEIGHT = 26;
const BAR_HEIGHT = 16;
const BAR_MIN_WIDTH = 3;
const BAR_TEXT_GAP = 5;
const TEXT_EDGE_SPACE = 150;
const TEXT_BASELINE_OFFSET = 17;
const TOP_TOOLS = 10;
const MAX_DECIMALS = 2;
const LOCALE = "es";

const FORMAT_SECONDS = "seconds";
const FORMAT_COUNT = "count";
const FORMAT_PERCENT = "percent";
const FORMAT_FRACTION = "fraction";
const FORMAT_DECIMAL = "decimal";
const FORMAT_USD = "usd";
const FORMAT_TEXT = "text";

const STAT_LABELS = {
  "job_count": "Trabajos",
  "avg_tokens_per_job": "Tokens promedio por trabajo",
  "avg_rejections_per_stage": "Rechazos promedio por etapa",
  "reviewers": "Aprobaciones de los revisores",
  "count": "Agentes medidos",
  "median_seconds": "Mediana de duración",
  "p95_seconds": "Percentil 95 de duración",
  "total_seconds": "Tiempo total",
  "tokens": "Tokens consumidos",
  "agents": "Agentes",
  "seconds": "Tiempo",
  "rounds": "Rondas de revisión",
  "stage": "Etapa",
  "rejections": "Rechazos",
  "calls": "Llamadas",
  "errors": "Con error",
  "error_rate": "Tasa de error",
  "tool_error_rate": "Tasa de error de las herramientas",
  "cost_usd": "Costo",
  "remaining_usd": "Presupuesto restante",
  "elapsed_seconds": "Tiempo de la corrida",
  "duration_seconds": "Duración",
  "python_seconds": "Tiempo de Python",
  "agents_seconds": "Tiempo de agentes",
  "iteration": "Ronda",
  "input_tokens": "Tokens de entrada",
  "output_tokens": "Tokens de salida",
  "cache_read_tokens": "Caché leída",
  "cache_write_tokens": "Caché escrita",
  "avg_job_cost_usd": "Costo promedio por trabajo",
  "model": "Modelo",
  "cost_source": "Origen de la cifra",
  "error": "Motivo del error"
};
const STAT_FORMATS = {
  "job_count": FORMAT_COUNT,
  "avg_tokens_per_job": FORMAT_COUNT,
  "avg_rejections_per_stage": FORMAT_DECIMAL,
  "reviewers": FORMAT_COUNT,
  "count": FORMAT_COUNT,
  "median_seconds": FORMAT_SECONDS,
  "p95_seconds": FORMAT_SECONDS,
  "total_seconds": FORMAT_SECONDS,
  "tokens": FORMAT_COUNT,
  "agents": FORMAT_COUNT,
  "seconds": FORMAT_SECONDS,
  "rounds": FORMAT_COUNT,
  "stage": FORMAT_DECIMAL,
  "rejections": FORMAT_COUNT,
  "calls": FORMAT_COUNT,
  "errors": FORMAT_COUNT,
  "error_rate": FORMAT_FRACTION,
  "tool_error_rate": FORMAT_FRACTION,
  "cost_usd": FORMAT_USD,
  "remaining_usd": FORMAT_USD,
  "elapsed_seconds": FORMAT_SECONDS,
  "duration_seconds": FORMAT_SECONDS,
  "python_seconds": FORMAT_SECONDS,
  "agents_seconds": FORMAT_SECONDS,
  "iteration": FORMAT_DECIMAL,
  "input_tokens": FORMAT_COUNT,
  "output_tokens": FORMAT_COUNT,
  "cache_read_tokens": FORMAT_COUNT,
  "cache_write_tokens": FORMAT_COUNT,
  "avg_job_cost_usd": FORMAT_USD,
  "model": FORMAT_TEXT,
  "cost_source": FORMAT_TEXT,
  "error": FORMAT_TEXT
};
const COST_SOURCE_LABELS = {
  "reported": "informado por Claude Code",
  "estimated": "estimado con la tabla de precios",
  "assumed": "supuesto: el tope entregado",
  "not_started": "no arrancó"
};

const TEXT_NO_DATA = "Sin datos";
const TEXT_STATUS_FAILED = "No se pudo consultar el servidor del tablero; pulse «Actualizar» para reintentar.";
const TEXT_RENDER_FAILED = "No se pudieron dibujar las estadísticas con los datos recibidos.";
const TEXT_REFRESH = "Actualizar";
const TEXT_OVERALL_TITLE = "Acumuladas entre trabajos";
const TEXT_OVERALL_NOTE = "Cada agente se cuenta una sola vez entre trabajos; el orquestador es {shared} y no se repite en cada trabajo.";
const TEXT_JOB_TITLE = "Por trabajo";
const TEXT_JOB_PICK = "Trabajo";
const TEXT_JOB_OPTION = "{title} ({status})";
const TEXT_DURATION_CHART = "Duración mediana por agente";
const TEXT_TOKENS_CHART = "Tokens por tipo de agente";
const TEXT_TIME_CHART = "Tiempo por tipo de agente";
const TEXT_REJECTIONS_CHART = "Rechazos por etapa";
const TEXT_ROUNDS_TITLE = "Rondas de revisión por etapa";
const TEXT_TOOLS_CHART = "Herramientas más usadas";
const TEXT_STAGE_COLUMN = "Etapa";
const TEXT_TOOL_NAME = "Herramienta";
const TEXT_AGENT_TYPE = "Tipo de agente";
const TEXT_SUMMARY_TITLE = "Resumen";
const TEXT_STAGE_ROW = "Etapa {stage}";
const TEXT_NO_STAGE = "Sin etapa";
const TEXT_NO_STAGE_HISTORIC = "Sin etapa (histórica)";
const TEXT_SHARED_LABEL = "{agent}, {shared}";
const TEXT_PERCENT = "{value} %";
const TEXT_COST_CHART = "Costo por agente";
const TEXT_COST_TOTAL = "Costo total";
const TEXT_COST_PARTIAL = "Cifra parcial: la corrida sigue en curso o no llegó a registrar su total.";
const TEXT_COST_NOTE = "El costo sale de lo que el coordinador cobró a cada agente; con una suscripción es el equivalente a precio de API.";
const TEXT_COST_ROW = "{n}. {agent}";
const COST_COLUMNS = [
  "stage", "iteration", "model", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens",
  "cost_usd", "cost_source", "duration_seconds", "error"
];

const statsElements = {
  notice: document.getElementById("stats-notice"),
  status: document.getElementById("stats-status"),
  refresh: document.getElementById("stats-refresh"),
  section: document.getElementById("stats-section"),
  overall: document.getElementById("stats-overall"),
  jobs: document.getElementById("stats-jobs"),
  job: document.getElementById("stats-job")
};

const state = { jobId: null, jobs: [], requestId: 0 };

/** Formats a number with up to two decimals in Spanish. */
function decimalText(value) {
  return Number(value).toLocaleString(LOCALE, { maximumFractionDigits: MAX_DECIMALS });
}

/** Formats a percentage already expressed in 0-100. */
function percentText(value) {
  return fill(TEXT_PERCENT, { value: decimalText(value) });
}

const FORMATTERS = {
  [FORMAT_SECONDS]: formatDuration,
  [FORMAT_COUNT]: formatCount,
  [FORMAT_PERCENT]: percentText,
  [FORMAT_FRACTION]: (value) => percentText(value * PERCENT),
  [FORMAT_DECIMAL]: decimalText,
  [FORMAT_USD]: formatUsd,
  [FORMAT_TEXT]: String
};

/** Formats the value of a statistic by its key; an unmeasured value (null) is "Sin datos", never 0. */
function valueText(key, value) {
  if (value === null || value === undefined) {
    return TEXT_NO_DATA;
  }
  return FORMATTERS[STAT_FORMATS[key]](value);
}

/** Returns the Spanish label of an agent type; the orchestrator is marked as shared by the session. */
function agentLabel(agentType) {
  const text = label(AGENT_TYPE_LABELS, agentType);
  return agentType === ORCHESTRATOR_TYPE ? fill(TEXT_SHARED_LABEL, { agent: text, shared: TEXT_SHARED }) : text;
}

/** Builds a table from columns ({key, text?}) and rows of plain objects with a `name` text. */
function buildTable(nameHeader, columns, rows) {
  if (!rows.length) {
    return el("p", "empty", TEXT_NO_DATA);
  }
  const table = el("table", "stats-table");
  const head = el("tr");
  head.appendChild(el("th", "", nameHeader));
  columns.forEach((key) => head.appendChild(el("th", "", label(STAT_LABELS, key))));
  table.appendChild(head);
  rows.forEach((row) => {
    const line = el("tr");
    line.appendChild(el("th", "", row.name));
    columns.forEach((key) => line.appendChild(el("td", "", valueText(key, row.values[key]))));
    table.appendChild(line);
  });
  return table;
}

/** Builds a two-column table of statistics from [key, value, text?] pairs; `text` overrides the label of the key. */
function buildPairs(pairs) {
  const table = el("table", "stats-table");
  pairs.forEach(([key, value, text]) => {
    const line = el("tr");
    line.appendChild(el("th", "", text || label(STAT_LABELS, key)));
    line.appendChild(el("td", "", valueText(key, value)));
    table.appendChild(line);
  });
  return table;
}

/** Draws horizontal bars for rows of {name, value}; a null value draws "Sin datos" and no bar. */
function buildBarChart(title, rows, key) {
  if (!rows.length) {
    return el("p", "empty", TEXT_NO_DATA);
  }
  const space = CHART_WIDTH - LABEL_WIDTH - TEXT_EDGE_SPACE;
  const largest = Math.max(0, ...rows.map((row) => row.value || 0));
  const chart = svg("svg", {
    "class": "cascade stats-chart", "viewBox": `0 0 ${CHART_WIDTH} ${rows.length * ROW_HEIGHT}`,
    "role": "img", "aria-label": title
  });
  const heading = svg("title", {});
  heading.textContent = title;
  chart.appendChild(heading);
  rows.forEach((row, index) => {
    const top = index * ROW_HEIGHT;
    const name = svg("text", { "x": 0, "y": top + TEXT_BASELINE_OFFSET });
    name.textContent = row.name;
    chart.appendChild(name);
    const width = row.value ? Math.max(BAR_MIN_WIDTH, (row.value / largest) * space) : 0;
    if (width > 0) {
      chart.appendChild(svg("rect", {
        "class": "stats-bar", "x": LABEL_WIDTH, "y": top + (ROW_HEIGHT - BAR_HEIGHT) / 2, "width": width, "height": BAR_HEIGHT
      }));
    }
    const amount = svg("text", { "x": LABEL_WIDTH + width + BAR_TEXT_GAP, "y": top + TEXT_BASELINE_OFFSET });
    amount.textContent = valueText(key, row.value);
    chart.appendChild(amount);
  });
  return chart;
}

/** Builds a titled block with a heading and the given content nodes. */
function buildBlock(title, nodes) {
  const block = el("section", "stats-block");
  block.appendChild(el("h3", "", title));
  nodes.forEach((node) => block.appendChild(node));
  return block;
}

/** Draws the accumulated statistics across jobs. */
function paintOverall(stats) {
  const durations = stats.agent_durations;
  const pairs = [
    ["job_count", stats.job_count], ["avg_tokens_per_job", stats.avg_tokens_per_job],
    ["avg_rejections_per_stage", stats.avg_rejections_per_stage],
    ["reviewers", stats.approvals.reviewers],
    ["cost_usd", stats.cost_usd, TEXT_COST_TOTAL], ["avg_job_cost_usd", stats.avg_job_cost_usd]
  ];
  const rows = durations.map((item) => ({ name: agentLabel(item.agent_type), values: item }));
  statsElements.overall.replaceChildren(
    el("h2", "", TEXT_OVERALL_TITLE),
    el("p", "stats-note", fill(TEXT_OVERALL_NOTE, { shared: TEXT_SHARED })),
    buildPairs(pairs),
    buildBlock(TEXT_DURATION_CHART, [
      buildBarChart(TEXT_DURATION_CHART, rows.map((row) => ({ name: row.name, value: row.values.median_seconds })), "median_seconds"),
      buildTable(TEXT_AGENT_TYPE, ["count", "median_seconds", "p95_seconds"], rows)
    ])
  );
}

/** Returns the label of a stage number; null means "not assigned" and uses the given fallback. */
function numberedLabel(template, key, value, fallback) {
  return value === null ? fallback : fill(template, { [key]: value });
}

/** Builds the rows of the cost table: one per agent launch, with its source label in Spanish. */
function costRows(agents) {
  return agents.map((item, index) => ({
    name: fill(TEXT_COST_ROW, { n: index + 1, agent: item.agent === null ? TEXT_NO_DATA : agentLabel(item.agent) }),
    values: { ...item, cost_source: item.cost_source === null ? null : label(COST_SOURCE_LABELS, item.cost_source) }
  }));
}

/** Draws the statistics of the selected job. */
function paintJob(stats) {
  const costs = costRows(stats.costs.agents);
  const partial = stats.costs.total.final ? [] : [el("p", "stats-note", TEXT_COST_PARTIAL)];
  const agentRows = stats.by_agent_type.map((item) => ({ name: agentLabel(item.agent_type), values: item }));
  const stageRows = stats.rejections_by_stage.map((item) => ({
    name: numberedLabel(TEXT_STAGE_ROW, "stage", item.stage, TEXT_NO_STAGE), value: item.rejections
  }));
  const roundRows = (stats.rounds_by_stage || []).map((item) => ({
    name: numberedLabel(TEXT_STAGE_ROW, "stage", item.stage, TEXT_NO_STAGE_HISTORIC), values: item
  }));
  const toolRows = stats.tools.map((item) => ({ name: item.tool_name, values: item }));
  const summary = [
    ["total_seconds", stats.total_seconds], ["tokens", stats.tokens],
    ["tool_error_rate", stats.tool_error_rate], ["reviewers", stats.approvals.reviewers],
    ["cost_usd", stats.costs.total.cost_usd, TEXT_COST_TOTAL]
  ];
  statsElements.job.replaceChildren(
    buildBlock(TEXT_SUMMARY_TITLE, [el("p", "stats-note", fill(TEXT_SHARED_NOTE, { shared: TEXT_SHARED })), buildPairs(summary), ...partial]),
    buildBlock(TEXT_COST_CHART, [
      el("p", "stats-note", TEXT_COST_NOTE),
      buildBarChart(TEXT_COST_CHART, costs.map((row) => ({ name: row.name, value: row.values.cost_usd })), "cost_usd"),
      buildTable(TEXT_AGENT_TYPE, COST_COLUMNS, costs)
    ]),
    buildBlock(TEXT_TOKENS_CHART, [
      buildBarChart(TEXT_TOKENS_CHART, agentRows.map((row) => ({ name: row.name, value: row.values.tokens })), "tokens"),
      buildTable(TEXT_AGENT_TYPE, ["agents", "seconds", "tokens"], agentRows)
    ]),
    buildBlock(TEXT_TIME_CHART, [
      buildBarChart(TEXT_TIME_CHART, agentRows.map((row) => ({ name: row.name, value: row.values.seconds })), "seconds")
    ]),
    buildBlock(TEXT_REJECTIONS_CHART, [buildBarChart(TEXT_REJECTIONS_CHART, stageRows, "rejections")]),
    buildBlock(TEXT_ROUNDS_TITLE, [buildTable(TEXT_STAGE_COLUMN, ["rounds"], roundRows)]),
    buildBlock(TEXT_TOOLS_CHART, [
      buildBarChart(
        TEXT_TOOLS_CHART, toolRows.slice(0, TOP_TOOLS).map((row) => ({ name: row.name, value: row.values.calls })), "calls"
      ),
      buildTable(TEXT_TOOL_NAME, ["calls", "errors", "error_rate"], toolRows.slice(0, TOP_TOOLS))
    ])
  );
}

/** Replaces the options of the job selector, keeping the chosen job when it still exists. */
function paintJobSelector(jobs) {
  state.jobs = jobs;
  if (!jobs.some((job) => job.job_id === state.jobId)) {
    state.jobId = jobs.length ? jobs[0].job_id : null;
  }
  if (!jobs.length) {
    statsElements.jobs.replaceChildren(el("h2", "", TEXT_JOB_TITLE), el("p", "empty", TEXT_NO_JOBS));
    return;
  }
  const select = el("select");
  select.id = "stats-job-select";
  jobs.forEach((job) => {
    const option = el("option", "", fill(TEXT_JOB_OPTION, {
      title: job.title || job.job_id, status: label(JOB_STATUS_LABELS, job.status)
    }));
    option.value = job.job_id;
    option.selected = job.job_id === state.jobId;
    select.appendChild(option);
  });
  select.addEventListener("change", () => {
    state.jobId = select.value;
    refreshJobStats().catch(showFailure);
  });
  const caption = el("label", "", TEXT_JOB_PICK);
  caption.htmlFor = select.id;
  statsElements.jobs.replaceChildren(el("h2", "", TEXT_JOB_TITLE), caption, select);
}

/** Shows the failure text in the status line. */
function showFailure() {
  statsElements.status.textContent = TEXT_STATUS_FAILED;
}

/** Shows that the render of the received data failed. */
function showRenderFailure() {
  statsElements.status.textContent = TEXT_RENDER_FAILED;
}

/** Shows the time of the last successful refresh, which also clears any earlier failure text. */
function showOnline() {
  statsElements.status.textContent = fill(TEXT_STATUS_ONLINE, { time: new Date().toLocaleTimeString(LOCALE) });
}

/** Loads and draws the statistics of the selected job, ignoring answers that arrive late. */
async function refreshJobStats() {
  const request = ++state.requestId;
  if (state.jobId === null) {
    statsElements.job.replaceChildren();
    return;
  }
  const payload = await getJson(API_JOB_PREFIX + encodeURIComponent(state.jobId) + SUFFIX_STATS);
  if (request !== state.requestId) {
    return;
  }
  if (payload === null) {
    showFailure();
    return;
  }
  try {
    paintJob(payload.stats);
  } catch (failure) {
    showRenderFailure();
    return;
  }
  showOnline();
}

/** Loads everything the section shows; on a missing database it shows the notice instead. */
async function refreshStats() {
  const [overall, jobs] = await Promise.all([getJson(API_STATS), getJson(API_JOBS)]);
  if (overall === null || jobs === null) {
    showFailure();
    return;
  }
  const missing = overall.traces === false;
  statsElements.notice.hidden = !missing;
  statsElements.notice.textContent = missing ? TEXT_NO_TRACES : "";
  if (missing) {
    statsElements.overall.replaceChildren();
    statsElements.jobs.replaceChildren();
    statsElements.job.replaceChildren();
    return;
  }
  try {
    paintOverall(overall.stats);
    paintJobSelector(jobs.jobs);
  } catch (failure) {
    showRenderFailure();
    return;
  }
  await refreshJobStats();
}

statsElements.refresh.textContent = TEXT_REFRESH;
statsElements.refresh.addEventListener("click", () => refreshStats().catch(showFailure));
statsElements.section.addEventListener("toggle", () => {
  if (statsElements.section.open) {
    refreshStats().catch(showFailure);
  }
});
Object.assign(window.harnessShared, { costRows, buildTable, COST_COLUMNS });
})();
