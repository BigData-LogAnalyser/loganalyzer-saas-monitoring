const { test } = require("node:test");
const assert = require("node:assert/strict");

function mount(t, payload) {
  const handlers = new Map();
  const nodes = new Map();
  const charts = new Map();
  const requests = [];
  const message = {};
  const grid = {};
  const panel = {
    open: true,
    dataset: { api: "/statistics" },
    querySelector: selector => selector === ".stats-grid" ? grid : message,
    addEventListener: (name, callback) => handlers.set(name, callback),
  };
  const document = {
    querySelector: () => panel,
    addEventListener: panel.addEventListener,
    getElementById(id) {
      if (!nodes.has(id)) nodes.set(id, { id, parentElement: {}, setAttribute: t.mock.fn() });
      return nodes.get(id);
    },
  };
  class Chart {
    constructor(canvas, config) {
      this.config = config;
      this.destroy = t.mock.fn();
      charts.set(canvas.id, this);
    }
  }
  const originalFetch = globalThis.fetch;
  Object.assign(globalThis, { document, Chart, fetch: async (url, options) => {
    requests.push({ url, options });
    return { ok: true, json: async () => payload };
  } });
  const modulePath = require.resolve("../../app/static/activity_statistics.js");
  t.after(() => {
    delete require.cache[modulePath];
    globalThis.fetch = originalFetch;
    delete globalThis.document;
    delete globalThis.Chart;
  });
  require(modulePath);
  return { handlers, requests, panel, grid, message, nodes, charts };
}

test("les formats, les statuts et les volumes tiennent compte du filtre actif", async t => {
  const ui = mount(t, {
    formats: [{ _id: "CSV", count: 1, indexed: 7, rejected: 2 }, { _id: "TXT", count: 3, indexed: 9, rejected: 0 }],
    statuses: [{ _id: "PARTIEL", count: 1 }, { _id: "TERMINE", count: 3 }],
  });
  await ui.handlers.get("statistics:refresh")({ detail: new URLSearchParams({ filename: "demo" }) });
  assert.equal(ui.requests[0].url, "/statistics?filename=demo");
  assert.equal(ui.grid.hidden, false);
  assert.equal(ui.charts.size, 3);
  const formats = ui.charts.get("stat-formats").config.data;
  assert.match(formats.labels[0], /CSV.*25\s*%/u);
  assert.match(ui.charts.get("stat-statuses").config.data.labels[1], /Terminé.*75\s*%/u);
  assert.deepEqual(ui.charts.get("stat-logs").config.data.datasets.map(d => d.data), [[7, 9], [2, 0]]);
  ui.panel.open = false;
  await ui.handlers.get("toggle")();
  assert.equal(ui.requests.length, 1);
  assert.equal(ui.requests[0].options.signal.aborted, true);
  for (const chart of ui.charts.values()) assert.equal(chart.destroy.mock.callCount(), 1);
});

test("l’historique compte les recherches avec et sans résultat sur tous les jours", async t => {
  const ui = mount(t, { days: [
    { _id: "2026-12-08", count: 4, with_results: 3, empty: 1 },
    { _id: "2026-12-09", count: 2, with_results: 0, empty: 2 },
  ] });
  await ui.handlers.get("toggle")();
  assert.deepEqual(ui.charts.get("stat-daily").config.data.datasets[0].data, [4, 2]);
  assert.deepEqual(ui.charts.get("stat-outcomes").config.data.datasets[0].data, [3, 3]);
  assert.equal(ui.nodes.get("caption-outcomes").textContent, "6 recherche(s)");
});

test("une recherche vide affiche un message et masque les graphiques", async t => {
  const ui = mount(t, { days: [] });
  await ui.handlers.get("toggle")();
  assert.equal(ui.charts.size, 0);
  assert.equal(ui.nodes.get("stat-daily").parentElement.hidden, true);
  assert.equal(ui.nodes.get("caption-outcomes").textContent, "Aucune donnée.");
});

test("une erreur serveur est visible et une requête périmée ne remplace pas le résultat", async t => {
  const ui = mount(t, {});
  const pending = Promise.withResolvers();
  globalThis.fetch = () => pending.promise;
  const slow = ui.handlers.get("toggle")();
  globalThis.fetch = async () => ({ ok: false });
  await ui.handlers.get("statistics:refresh")({});
  assert.equal(ui.grid.hidden, true);
  assert.match(ui.message.textContent, /indisponibles/);
  pending.resolve({ ok: true, json: async () => ({ days: [] }) });
  await slow;
  assert.equal(ui.grid.hidden, true);
  assert.match(ui.message.textContent, /indisponibles/);
});
