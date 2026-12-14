const { test } = require("node:test");
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const { Script } = require("node:vm");
const { JSDOM, VirtualConsole } = require("jsdom");

const templates = JSON.parse(execFileSync("python", [resolve(__dirname, "render.py")]));
const flush = () => new Promise(resolve => setImmediate(resolve));
const timestamp = "2026-12-14T10:00:00Z";
const upload_id = "11111111-2222-4333-8444-555555555555";
const failed = { error: { message: "Service indisponible" } };

// Run the requested scripts in template order. Network and native dialogs
// are simulated, while forms, events and DOM mutations are handled by jsdom.
async function mount(t, page, scripts, replies, query = "", setup = () => {}) {
  const errors = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on("jsdomError", error => errors.push(error.message));
  const dom = new JSDOM(templates[page], {
    url: "http://localhost/" + page + query, virtualConsole,
    pretendToBeVisual: true, runScripts: "outside-only",
  });
  const { window } = dom;
  const requests = [];
  t.after(() => {
    window.close();
    assert.deepEqual(errors, []);
  });
  window.matchMedia = () => Object.assign(new window.EventTarget(), { matches: true });
  Object.assign(window.HTMLDialogElement.prototype, {
    showModal() { this.open = true; },
    close() { this.open = false; this.dispatchEvent(new window.Event("close")); },
  });
  window.fetch = async (path, options) => {
    requests.push({ url: new URL(path, window.location.href), options });
    const data = replies.shift();
    if (!data) errors.push("Unexpected request " + path);
    return { ok: data !== failed, status: data === failed ? 503 : 200, json: async () => data };
  };
  setup(window);
  const wanted = new Set(scripts.split(" "));
  for (const tag of window.document.scripts) {
    const name = tag.src.split("/").pop().replace(/\.js$/, "");
    if (!wanted.delete(name)) continue;
    const filename = resolve(__dirname, "../../app/static", name + ".js");
    new Script(readFileSync(filename, "utf8"), { filename }).runInContext(dom.getInternalVMContext());
  }
  assert.equal(wanted.size, 0, [...wanted].join(", "));
  await flush();
  return { window, requests, $: selector => window.document.querySelector(selector) };
}

const stats = {
  cards: { total_logs: 3, today_logs: 3, error_logs: 2, critical_logs: 0, imported_files: 1 },
  filters: { start: timestamp }, generated_at: timestamp, today: { date: "2026-12-14" },
  saas: {
    http_latency_by_endpoint: [{ endpoint: "/tasks", request_count: 3, average_ms: 25 }],
    http_5xx_by_service: [{ service: "tasks", response_count: 3, error_count: 2, error_rate_percent: 66.67 }],
    slow_sql: { execution_count: 1, threshold_ms: 500, slowest: [
      { timestamp, service: "tasks", query_name: "list", duration_ms: 600 },
    ] },
    active_users: 2, feature_usage: [{ feature: "export", usage_count: 3 }],
  },
  overview: {
    period_total: 3, interval_seconds: 60, logs_over_time: [{ timestamp, count: 3 }],
    levels: [{ level: "ERROR", count: 2 }, { level: "INFO", count: 1 }],
    errors_by_service: [{ service: "tasks", error_count: 2 }],
    recent_events: [{ timestamp, level: "ERROR", service: "tasks", message: "<b>oops</b>", id: "123" }],
  },
};

test("Dashboard — KPI, graphiques, date de Tunis et texte brut", async t => {
  const { $ } = await mount(t, "dashboard", "dashboard_ui dashboard", [stats]);
  assert.equal($("#card-total").textContent, "3");
  assert.match($("#dashboard-period").textContent, /11:00:00/);
  assert.match($("#dashboard-latency").textContent, /tasks/);
  assert.match($("#dashboard-http").textContent, /66,67/);
  assert.match($("#dashboard-sql").textContent, /list/);
  assert.equal($("#dashboard-users").textContent, "2");
  assert.match($("#dashboard-features").textContent, /export/);
  assert.ok($("#dashboard-timeline svg"));
  assert.ok($("#dashboard-levels svg"));
  assert.match($("#dashboard-services").textContent, /tasks/);
  assert.match($("#search-body").textContent, /<b>oops<\/b>/);
  assert.equal($("#search-body b"), null);
});

test("Dashboard — erreur, filtre puis réinitialisation", async t => {
  const empty = { ...stats, overview: { period_total: 0, errors_by_service: [], recent_events: [] } };
  const { $, requests } = await mount(t, "dashboard", "dashboard_ui dashboard", [failed, stats, empty]);
  assert.equal($("#dashboard-results").hidden, true);
  assert.match($("#dashboard-message").textContent, /indisponible/);
  $("#dashboard-service").value = " tasks ";
  $("#dashboard-form").requestSubmit();
  await flush();
  assert.equal(requests[1].url.searchParams.get("service"), "tasks");
  assert.equal($("#dashboard-results").hidden, false);
  $("#dashboard-reset").click();
  await flush();
  assert.equal(requests[2].url.searchParams.has("service"), false);
  assert.equal($("#dashboard-timeline svg"), null);
});

test("Santé — panne puis retour de Redis", async t => {
  const { $ } = await mount(t, "dashboard", "services_health", [
    failed, { checked_at: timestamp, services: [{ name: "Redis", status: "available" }] },
  ]);
  assert.equal($("#services-list [data-health=available]"), null);
  $("#services-refresh").click();
  await flush();
  assert.match($("#services-list [data-health=available]").textContent, /Redis/);
  assert.equal($("#services-health").getAttribute("aria-busy"), "false");
});

test("Kibana — accès de secours et nouvelle tentative", async t => {
  const available = { state: "available", can_embed: true };
  const { $, window } = await mount(t, "kibana", "kibana", [failed, available, available]);
  assert.equal($("#kibana-fallback").hidden, false);
  $("#kibana-retry").click();
  await flush();
  assert.equal($("#kibana-frame").getAttribute("src"), "/embed");
  $("#kibana-display-error").click();
  assert.equal($("#kibana-frame").hasAttribute("src"), false);
  $("#kibana-retry").click();
  await flush();
  $("#kibana-frame").dispatchEvent(new window.Event("error"));
  assert.equal($("#kibana-embedded").hidden, true);
});

const log = { id: "abc", index: "logs", document: {
  "@timestamp": timestamp, log: { level: "ERROR" }, service: { name: "tasks" }, message: "A & B",
} };
const results = { page: 1, total: 1, accessible_pages: 1, items: [log],
  filters: { q: "A & B", sort: "date", order: "desc" } };
const empty = { page: 1, total: 0, items: [], filters: {} };

test("Recherche — filtres URL, détail clavier et copie JSON", async t => {
  const { $, requests, window } = await mount(t, "search", "popup_motion search search_ui log_details",
    [results, log], "?q=A%20%26%20B&start=2026-12-14T11:00:00%2B01:00");
  assert.equal(requests[0].url.searchParams.get("start"), timestamp);
  assert.equal(requests[0].url.searchParams.get("q"), "A & B");
  assert.equal($("#search-body .level-badge").textContent, "ERROR");
  const row = $("#search-body tr");
  row.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
  await flush();
  assert.equal(requests[1].url.pathname, "/api/v1/logs/abc");
  assert.equal(requests[1].url.searchParams.get("index"), "logs");
  assert.equal($("#log-detail-dialog").open, true);
  let copied;
  window.navigator.clipboard = { writeText: async value => { copied = value; } };
  $("#log-detail-copy").click();
  await flush();
  assert.deepEqual(JSON.parse(copied), log.document);
  $("#log-detail-close").click();
  assert.equal(window.document.activeElement, row);
});

test("Recherche — export refusé puis tri sans résultat", async t => {
  const { $, window, requests } = await mount(t, "search", "search search_ui", [results, failed, empty]);
  window.confirm = () => true;
  $("#export-csv").click();
  await flush();
  assert.equal(requests[1].url.searchParams.get("q"), "A & B");
  assert.match($("#export-message").textContent, /indisponible/);
  $('[data-search-sort="service"]').click();
  await flush();
  assert.equal(requests[2].url.searchParams.get("sort"), "service");
  assert.equal($("#export-csv").disabled, true);
  assert.equal($("#search-body").children.length, 0);
});

for (const query of ["?q=a&q=b", "?start=invalid", "?level=INVALID"]) {
  test("Recherche — rejet avant appel réseau " + query, async t => {
    const { $, requests } = await mount(t, "search", "search", [], query);
    assert.equal(requests.length, 0);
    assert.equal($("#search-message").dataset.error, "true");
  });
}

test("Historique — relance encodée, tri et reprise après erreur", async t => {
  const history = { page: 1, total_pages: 1, order: "desc", total: 2, items: [
    { executed_at: timestamp, criteria: { ...results.filters, start: timestamp, extra: "ignored" }, result_count: 1 },
    { executed_at: timestamp, criteria: {}, result_count: 0 },
  ] };
  const { $, requests } = await mount(t, "search_history", "search_history", [history, failed, empty]);
  const replay = new URL($(".replay-link").href);
  assert.equal(replay.searchParams.get("q"), "A & B");
  assert.equal(replay.searchParams.has("extra"), false);
  assert.match($("#history-body").textContent, /Aucun texte/);
  $("#history-sort").click();
  await flush();
  assert.equal(requests[1].url.searchParams.get("order"), "asc");
  assert.match($("#history-message").textContent, /indisponible/);
  $("#history-refresh").click();
  await flush();
  assert.equal($("#history-body").children.length, 0);
});

const file = { upload_id, original_filename: "test.jsonl", status: "PARTIEL",
  size_bytes: 512, confirmed_at: timestamp, expected_count: 3,
  indexed_count: 1, rejected_count: 2, progress_percent: 100 };
const files = { filters: { sort: "date", order: "desc" }, page: 1, total_pages: 1, total: 1, items: [file] };

test("Fichiers — sélection, diagnostics paginés et remise à zéro", async t => {
  const rejection = { source_line: 2, raw: "<abc>", errors: [
    { field: "level", code: "invalid", message: "Niveau inconnu" },
  ] };
  const { $, requests } = await mount(t, "files", "files tracking files_detail", [
    files, { import_record: file }, { items: [rejection], has_more: true, next_after_line: 2 },
    { items: [{ ...rejection, source_line: 3, failure_kind: "technical" }] }, empty,
  ]);
  assert.equal($("#selected-file-detail").disabled, true);
  $("#files-body .filename").click();
  $("#selected-file-detail").click();
  await flush();
  assert.equal($("#tracking-id").value, upload_id);
  assert.equal($("#tracking-rejected").textContent, "2");
  assert.equal($("#tracking-rejections pre").textContent, "<abc>");
  $("#tracking-more").click();
  await flush();
  assert.equal(requests[3].url.searchParams.get("after_line"), "2");
  assert.match($("#tracking-rejections").textContent, /Ligne 3 — erreur technique/);
  $("#file-detail-close").click();
  $("#files-form").requestSubmit();
  await flush();
  assert.equal($("#selected-file-logs").disabled, true);
  assert.equal($("#files-body").children.length, 0);
});

function selectFile(window, name) {
  const input = window.document.getElementById("file-input");
  Object.defineProperty(input, "files", { value: [new window.File(["{}"], name)], configurable: true });
  input.dispatchEvent(new window.Event("change"));
}

function preview(window, valid) {
  const errors = valid ? [] : [{ source_line: 1, field: "level", code: "invalid", message: "Niveau inconnu" }];
  window.XMLHttpRequest = class {
    upload = {};
    open(method, path) { this.method = method; this.path = path; }
    send() {
      this.upload.onprogress({ lengthComputable: true, loaded: 2, total: 2 });
      this.status = valid ? 201 : 422;
      this.responseText = JSON.stringify({ ...file, preview: {
        can_confirm: valid, errors, preview_count: 1, events: [
          { source_line: 1, errors, event: valid ? { level: "INFO", message: "ok" } : null },
        ],
      } });
      this.onload();
      this.onloadend();
    }
  };
  selectFile(window, file.original_filename);
}

test("Import — extension et aperçu invalides bloquent la confirmation", async t => {
  const { $, window } = await mount(t, "import", "import", []);
  selectFile(window, "test.exe");
  assert.equal($("#confirm-button").disabled, true);
  preview(window, false);
  assert.match($("#errors").textContent, /Ligne 1.*Niveau inconnu/);
  assert.ok($("#preview-body .invalid-row"));
  assert.equal($("#confirm-button").disabled, true);
});

test("Import — confirmation incertaine, nouvelle tentative du même dépôt et actualisation", async t => {
  const { $, window, requests } = await mount(t, "import", "import import_ui", [
    failed, empty, failed, { upload_id }, files,
  ]);
  $("#recent-imports-retry").click();
  await flush();
  preview(window, true);
  assert.equal($("#selected-file-name").textContent, file.original_filename);
  $("#confirm-button").click();
  await flush();
  assert.equal($("#cancel-button").disabled, true);
  assert.match($("#status").textContent, /indisponible/);
  $("#confirm-button").click();
  await flush();
  assert.equal(requests[2].url.pathname, "/api/imports/" + upload_id + "/confirm");
  assert.equal(requests[3].url.href, requests[2].url.href);
  assert.equal(requests[3].options.method, "POST");
  assert.equal($("#recent-imports-list a").textContent, file.original_filename);
  assert.equal($("#file-input").disabled, false);
});

test("Dashboard — période personnalisée et infobulle au clavier", async t => {
  const { $, window } = await mount(t, "dashboard",
    "dashboard_ui dashboard_tooltips dashboard compact_filters", [stats]);
  const preset = $("#dashboard-preset");
  preset.value = "custom";
  preset.dispatchEvent(new window.Event("change", { bubbles: true }));
  assert.equal($(".advanced-filters").open, true);
  assert.equal(window.document.activeElement, $("#dashboard-start"));
  $(".advanced-filters summary").click();
  await flush();
  assert.equal($(".advanced-filters").open, false);
  const bar = $("#dashboard-services [data-chart-tip]");
  bar.focus();
  assert.equal(bar.getAttribute("aria-describedby"), "dashboard-chart-tooltip");
  assert.match($("#dashboard-chart-tooltip").textContent, /tasks/);
  window.document.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape" }));
  assert.equal($("#dashboard-chart-tooltip").hidden, true);
  assert.equal(bar.hasAttribute("aria-describedby"), false);
});

test("Historique — statistiques accessibles en mode mouvement réduit", async t => {
  const { $ } = await mount(t, "search_history", "details_motion", []);
  const panel = $("details.activity-statistics");
  const initial = panel.open;
  panel.querySelector("summary").click();
  await flush();
  assert.equal(panel.open, !initial);
  panel.querySelector("summary").click();
  await flush();
  assert.equal(panel.open, initial);
  assert.ok(panel.querySelector(".stats-grid"));
});

test("Direct — déduplication, pause, reprise et reconnexion avec curseur", async t => {
  let socket;
  const { $ } = await mount(t, "live", "live", [], "", window => {
    window.HTMLCanvasElement.prototype.getContext = () => null;
    window.Chart = class {
      constructor(canvas, config) { this.data = config.data; }
      update() {}
    };
    window.WebSocket = class {
      static OPEN = 1;
      readyState = 1;
      constructor(url) { this.url = url; socket = this; }
      send(data) { this.sent = JSON.parse(data); }
      close() { this.readyState = 3; }
    };
  });
  socket.onopen();
  assert.equal(socket.sent.type, "ping");
  const emit = value => socket.onmessage({ data: JSON.stringify(value) });
  emit({ type: "snapshot", server_time_ms: Date.parse(timestamp), worker_available: true,
    simulation: { stream_id: "demo", status: "running" }, metrics: { indexed: 1, logs_per_second: 5 } });
  assert.equal($("#logs-rate").textContent, "5");
  assert.equal($("#start").disabled, true);
  const event = { type: "log", cursor: "12-1", document: { ...log.document, event: { id: "a" } } };
  emit(event);
  emit(event);
  assert.match($("#alerts").textContent, /^1 alerte/);
  $("#pause").click();
  emit({ ...event, cursor: "12-2", document: { ...event.document, event: { id: "b" } } });
  assert.match($("#alerts").textContent, /^1 alerte/);
  $("#pause").click();
  assert.equal($("#rows").children.length, 2);
  $("#rows button").click();
  assert.equal(JSON.parse($("#detail-json").textContent).document.event.id, "a");
  $("#close-detail").click();
  $("#reconnect").click();
  assert.equal(new URL(socket.url).searchParams.get("after"), "12-2");
  $("#clear").click();
  assert.equal($("#rows").children.length, 0);
});
