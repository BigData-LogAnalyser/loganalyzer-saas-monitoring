"use strict";

const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {Script} = require("node:vm");
const {JSDOM} = require("jsdom");

const filename = path.resolve(__dirname, "../../app/static/ml/anomalies.js");
const script = fs.readFileSync(filename, "utf8");
const latency = "loganalyzer-http-latency-5m-v1";

function record(overrides = {}) {
  return {
    timestamp: Date.UTC(2026, 10, 19, 10),
    bucket_span: 300,
    partition_field_value: "task-service",
    function: "high_mean",
    field_name: "event.duration",
    actual: [2000000000],
    typical: [150000000],
    record_score: 80,
    ...overrides
  };
}

function catalog() {
  return {
    exported_at: Date.UTC(2026, 11, 19),
    jobs: [
      {
        job_id: latency,
        record_count: 2,
        records: [record(), record({record_score: 10, timestamp: Date.UTC(2026, 10, 19, 11)})],
        datafeeds: [{indices: ["logs"], query: {match_all: {}}}]
      },
      {
        job_id: "loganalyzer-volume-5m-v1",
        record_count: 1,
        records: [record({function: "count", field_name: null, actual: [2], typical: [20]})],
        datafeeds: []
      },
      {
        job_id: "loganalyzer-http-error-rate-5m-v2",
        record_count: 1,
        records: [record({field_name: "http_error_rate", actual: [0.5], typical: [0.02]})],
        datafeeds: []
      }
    ]
  };
}

const flush = () => new Promise(resolve => setImmediate(resolve));

async function mount(t, options = {}) {
  const dom = new JSDOM(`
    <p id="snapshot"></p><select id="job"></select>
    <input id="threshold" value="25"><span id="threshold-value"></span>
    <p id="summary"></p><table><tbody id="rows"></tbody></table>
    <svg id="timeline"></svg>
    <section id="investigation" hidden>
      <p id="hypothesis"></p><pre id="context"></pre>
    </section>
  `, {url: "http://localhost/", runScripts: "outside-only"});
  t.after(() => dom.window.close());
  dom.window.HTMLElement.prototype.scrollIntoView = function () {};
  const calls = [];
  dom.window.fetch = async url => {
    calls.push(String(url));
    if (String(url).includes("anomalies.json")) {
      if (options.initialError) throw new Error("Serveur indisponible");
      return {ok: true, json: async () => options.data || catalog()};
    }
    if (options.sources) return options.sources(String(url));
    return {
      ok: true,
      json: async () => ({
        source_kind: "Logs sources", total: 1, page_size: 50,
        items: [{id: "log-1", document: {message: "<script>texte brut</script>"}}]
      })
    };
  };
  await new Script(script, {filename}).runInContext(dom.getInternalVMContext());
  return {
    window: dom.window, calls,
    $: id => dom.window.document.getElementById(id)
  };
}

test("Anomalies — filtre, durée en millisecondes et chronologie", async t => {
  const page = await mount(t);
  assert.equal(page.$("job").value, latency);
  assert.equal(page.$("rows").children.length, 1);
  assert.match(page.$("rows").textContent, /2[\s\u202f\u00a0]?000 ms/);
  assert.equal(page.$("timeline").querySelectorAll("circle").length, 1);
  page.$("threshold").value = "0";
  page.$("threshold").dispatchEvent(new page.window.Event("input"));
  assert.equal(page.$("rows").children.length, 2);
  assert.match(page.$("summary").textContent, /2 résultat/);
});

test("Anomalies — aucun résultat au-dessus du seuil", async t => {
  const page = await mount(t);
  page.$("threshold").value = "99";
  page.$("threshold").dispatchEvent(new page.window.Event("input"));
  assert.equal(page.$("rows").children.length, 0);
  assert.match(page.$("summary").textContent, /Aucun résultat n’atteint/);
});

test("Anomalies — contexte, période et sources affichées comme texte", async t => {
  const page = await mount(t);
  page.$("rows").querySelector("button").click();
  await flush();
  assert.equal(page.$("investigation").hidden, false);
  assert.match(page.$("hypothesis").textContent, /Ralentissement/);
  const context = JSON.parse(page.$("context").textContent);
  assert.equal(context.service, "task-service");
  assert.equal(context.fin_exclue_utc, "2026-11-19T10:05:00.000Z");
  const sources = page.$("source-results");
  assert.match(sources.textContent, /<script>texte brut<\/script>/);
  assert.equal(sources.querySelectorAll("script").length, 0);
  assert.ok(page.calls.some(url => url.includes("record=0")));
});

test("Anomalies — chute de volume et absence de sources", async t => {
  const page = await mount(t, {
    sources: async () => ({
      ok: true,
      json: async () => ({source_kind: "Logs", total: 0, page_size: 50, items: []})
    })
  });
  page.$("job").value = "loganalyzer-volume-5m-v1";
  page.$("job").dispatchEvent(new page.window.Event("change"));
  page.$("rows").querySelector("button").click();
  await flush();
  assert.match(page.$("hypothesis").textContent, /Baisse d’activité/);
  assert.match(page.$("source-results").textContent, /Aucun événement trouvé/);
});

test("Anomalies — hausse de volume et taux HTTP", async t => {
  const data = catalog();
  data.jobs[1].records[0].actual = [100];
  const page = await mount(t, {data});
  page.$("job").value = "loganalyzer-volume-5m-v1";
  page.$("job").dispatchEvent(new page.window.Event("change"));
  page.$("rows").querySelector("button").click();
  await flush();
  assert.match(page.$("hypothesis").textContent, /Hausse du trafic/);
  page.$("job").value = "loganalyzer-http-error-rate-5m-v2";
  page.$("job").dispatchEvent(new page.window.Event("change"));
  page.$("rows").querySelector("button").click();
  await flush();
  assert.match(page.$("hypothesis").textContent, /HTTP 5xx/);
});

test("Anomalies — pagination des sources", async t => {
  const page = await mount(t, {
    sources: async () => ({
      ok: true,
      json: async () => ({source_kind: "Logs", total: 101, page_size: 50, items: []})
    })
  });
  page.$("rows").querySelector("button").click();
  await flush();
  let buttons = page.$("source-results").querySelectorAll("button");
  assert.equal(buttons[0].disabled, true);
  assert.equal(buttons[1].disabled, false);
  buttons[1].click();
  await flush();
  assert.ok(page.calls.some(url => url.includes("page=2")));
  buttons = page.$("source-results").querySelectorAll("button");
  buttons[0].click();
  await flush();
  assert.match(page.calls.at(-1), /page=1/);
});

test("Anomalies — erreur de sources visible", async t => {
  const page = await mount(t, {
    sources: async () => ({ok: false})
  });
  page.$("rows").querySelector("button").click();
  await flush();
  assert.match(page.$("source-results").textContent, /Lecture des sources impossible/);
});

test("Anomalies — erreur initiale accessible", async t => {
  const page = await mount(t, {initialError: true});
  assert.equal(page.$("summary").getAttribute("role"), "alert");
  assert.match(page.$("summary").textContent, /Serveur indisponible/);
});

test("Anomalies — analyse sans résultat enregistré", async t => {
  const data = catalog();
  data.jobs[0].records = [];
  data.jobs[0].record_count = 0;
  const page = await mount(t, {data});
  assert.match(page.$("summary").textContent, /Aucun résultat enregistré/);
});
