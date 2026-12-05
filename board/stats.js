/**
 * "Estadísticas" tab of the board: numbers of one job (time, tokens, rejections, tools) and
 * accumulated numbers across jobs, as horizontal SVG bars and simple tables fed by the local API.
 * It never parses HTML and loads nothing external.
 *
 * It runs after dashboard.html's inline script and traces.js in the same page, so everything lives
 * inside one function scope (no global name can collide) and it reuses fill(), el() and label() of
 * the page plus the helpers that traces.js shares through window.harnessShared.
 */
(() => {
"use strict";

const {
  svg, getJson, formatDuration, formatCount, AGENT_TYPE_LABELS, JOB_STATUS_LABELS, TEXT_SHARED,
  EVENT_TAB_SHOWN, API_JOBS, API_JOB_PREFIX, TEXT_NO_TRACES, TEXT_NO_JOBS, TEXT_SHARED_NOTE
} = window.harnessShared;

const API_STATS = "/api/stats";
const SUFFIX_STATS = "/stats";
const TAB_STATS = "tab-stats";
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

const STAT_LABELS = {
  "job_count": "Trabajos",
  "avg_tokens_per_job": "Tokens promedio por trabajo",
  "avg_rejections_per_stage": "Rechazos promedio por etapa",
  "human_wait_percent": "Espera de una persona (% del tiempo)",
  "reviewers": "Aprobaciones de los revisores",
  "human": "Aprobaciones de una persona",
  "count": "Agentes medidos",
  "median_seconds": "Mediana de duración",
  "p95_seconds": "Percentil 95 de duración",
  "total_seconds": "Tiempo total",
  "harness_seconds": "Tiempo del harness (sin esperas)",
  "human_wait_seconds": "Espera de una persona",
  "tokens": "Tokens consumidos",
  "agents": "Agentes",
  "seconds": "Tiempo",
  "rounds": "Rondas de revisión",
  "stage": "Etapa",
  "rejections": "Rechazos",
  "calls": "Llamadas",
  "errors": "Con error",
  "error_rate": "Tasa de error",
  "tool_error_rate": "Tasa de error de las herramientas"
};
const STAT_FORMATS = {
  "job_count": FORMAT_COUNT,
  "avg_tokens_per_job": FORMAT_COUNT,
  "avg_rejections_per_stage": FORMAT_DECIMAL,
  "human_wait_percent": FORMAT_PERCENT,
  "reviewers": FORMAT_COUNT,
  "human": FORMAT_COUNT,
  "count": FORMAT_COUNT,
  "median_seconds": FORMAT_SECONDS,
  "p95_seconds": FORMAT_SECONDS,
  "total_seconds": FORMAT_SECONDS,
  "harness_seconds": FORMAT_SECONDS,
  "human_wait_seconds": FORMAT_SECONDS,
  "tokens": FORMAT_COUNT,
  "agents": FORMAT_COUNT,
  "seconds": FORMAT_SECONDS,
  "rounds": FORMAT_COUNT,
  "stage": FORMAT_DECIMAL,
  "rejections": FORMAT_COUNT,
  "calls": FORMAT_COUNT,
  "errors": FORMAT_COUNT,
  "error_rate": FORMAT_FRACTION,
  "tool_error_rate": FORMAT_FRACTION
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

const statsElements = {
  notice: document.getElementById("stats-notice"),
  status: document.getElementById("stats-status"),
  refresh: document.getElementById("stats-refresh"),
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
  [FORMAT_DECIMAL]: decimalText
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

/** Builds a two-column table of statistics (label and value) from [key, value] pairs. */
function buildPairs(pairs) {
  const table = el("table", "stats-table");
  pairs.forEach(([key, value]) => {
    const line = el("tr");
    line.appendChild(el("th", "", label(STAT_LABELS, key)));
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
    ["avg_rejections_per_stage", stats.avg_rejections_per_stage], ["human_wait_percent", stats.human_wait_percent],
    ["reviewers", stats.approvals.reviewers], ["human", stats.approvals.human]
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

/** Draws the statistics of the selected job. */
function paintJob(stats) {
  const agentRows = stats.by_agent_type.map((item) => ({ name: agentLabel(item.agent_type), values: item }));
  const stageRows = stats.rejections_by_stage.map((item) => ({
    name: numberedLabel(TEXT_STAGE_ROW, "stage", item.stage, TEXT_NO_STAGE), value: item.rejections
  }));
  const roundRows = (stats.rounds_by_stage || []).map((item) => ({
    name: numberedLabel(TEXT_STAGE_ROW, "stage", item.stage, TEXT_NO_STAGE_HISTORIC), values: item
  }));
  const toolRows = stats.tools.map((item) => ({ name: item.tool_name, values: item }));
  const summary = [
    ["total_seconds", stats.total_seconds], ["harness_seconds", stats.harness_seconds],
    ["human_wait_seconds", stats.human_wait_seconds], ["tokens", stats.tokens],
    ["tool_error_rate", stats.tool_error_rate], ["reviewers", stats.approvals.reviewers], ["human", stats.approvals.human]
  ];
  statsElements.job.replaceChildren(
    buildBlock(TEXT_SUMMARY_TITLE, [el("p", "stats-note", fill(TEXT_SHARED_NOTE, { shared: TEXT_SHARED })), buildPairs(summary)]),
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

/** Loads everything the tab shows; on a missing database it shows the notice instead. */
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
document.addEventListener(EVENT_TAB_SHOWN, (event) => {
  if (event.detail === TAB_STATS) {
    refreshStats().catch(showFailure);
  }
});
})();
