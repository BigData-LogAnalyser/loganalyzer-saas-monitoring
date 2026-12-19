"use strict";

const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {JSDOM} = require("jsdom");
const {Script} = require("node:vm");

const root = path.resolve(__dirname, "../..");
const script = fs.readFileSync(
  path.join(root, "app/static/ml/forecast-badge.js"), "utf8"
);
const css = fs.readFileSync(
  path.join(root, "app/static/ml/forecast-badge.css"), "utf8"
);

async function openPage(t, options = {}) {
  const now = Date.now();
  const state = {
    status: "warning",
    id: "test-alert-1",
    forecast_start_ms: now - 60000,
    valid_until_ms: now + 3600000,
    ...options.state
  };
  const dom = new JSDOM(`
    <style>${css}</style>
    <aside><a href="/static/ml/forecast-next.html">Prévision</a></aside>
    <nav><a href="/static/ml/forecast-next.html">Prévisions sur 24 heures</a></nav>
    <section id="forecast-alert"><h2>Alerte préventive</h2></section>
  `, {
    url: "http://localhost:48000/static/ml/forecast-next.html",
    runScripts: "outside-only"
  });
  t.after(() => dom.window.close());
  dom.window.fetch = async () => ({
    ok: !options.unavailable,
    json: async () => state
  });
  if (options.seenId) {
    dom.window.localStorage.setItem(
      "loganalyzer:forecast-seen:" + options.seenId, "1"
    );
  }
  if (options.setup) options.setup(dom.window);
  await new Script(script, {
    filename: path.join(root, "app/static/ml/forecast-badge.js")
  }).runInContext(dom.getInternalVMContext());
  return dom.window;
}

test("une alerte récente affiche les badges dans le menu et l’onglet", async t => {
  const window = await openPage(t);
  const badges = [...window.document.querySelectorAll(".forecast-warning-badge")];
  assert.equal(badges.length, 2);
  assert.ok(badges.every(badge => !badge.hidden));
});

test("marquer comme vue masque les badges sans supprimer l’alerte", async t => {
  const window = await openPage(t);
  window.document.querySelector(".forecast-alert-read").click();
  for (const badge of window.document.querySelectorAll(".forecast-warning-badge")) {
    assert.equal(window.getComputedStyle(badge).display, "none");
  }
  assert.equal(
    window.localStorage.getItem("loganalyzer:forecast-seen:test-alert-1"), "1"
  );
  assert.ok(window.document.querySelector("#forecast-alert h2"));
});

test("une alerte déjà vue reste sans badge visible après réouverture", async t => {
  const window = await openPage(t, {seenId: "test-alert-1"});
  for (const badge of window.document.querySelectorAll(".forecast-warning-badge")) {
    assert.equal(window.getComputedStyle(badge).display, "none");
  }
});

test("une nouvelle alerte réaffiche les badges", async t => {
  const window = await openPage(t, {
    seenId: "test-alert-1",
    state: {id: "test-alert-2"}
  });
  assert.equal(
    window.document.querySelector(".forecast-warning-badge").hidden, false
  );
});

for (const status of ["blocked", "normal"]) {
  test("aucun badge pour un état " + status, async t => {
    const window = await openPage(t, {state: {status}});
    assert.equal(
      window.document.querySelectorAll(".forecast-warning-badge").length, 0
    );
  });
}

test("une alerte expirée ne produit aucun badge", async t => {
  const window = await openPage(t, {
    state: {valid_until_ms: Date.now() - 1000}
  });
  assert.equal(
    window.document.querySelectorAll(".forecast-warning-badge").length, 0
  );
});

test("une lecture impossible ne produit aucune fausse alerte", async t => {
  const window = await openPage(t, {unavailable: true});
  assert.equal(
    window.document.querySelectorAll(".forecast-warning-badge").length, 0
  );
});

test("une prévision future ne produit aucun badge", async t => {
  const window = await openPage(t, {
    state: {forecast_start_ms: Date.now() + 3600000}
  });
  assert.equal(window.document.querySelectorAll(".forecast-warning-badge").length, 0);
});

test("une lecture locale impossible permet quand même de marquer comme vue", async t => {
  const window = await openPage(t, {
    setup(window) {
      window.Storage.prototype.getItem = () => {
        throw new window.Error("Stockage indisponible");
      };
      window.Storage.prototype.setItem = () => {
        throw new window.Error("Stockage indisponible");
      };
    }
  });
  const button = window.document.querySelector(".forecast-alert-read");
  assert.equal(button.disabled, false);
  button.click();
  assert.equal(button.disabled, true);
  for (const badge of window.document.querySelectorAll(".forecast-warning-badge")) {
    assert.equal(badge.hidden, true);
  }
});

test("une lecture depuis un autre onglet masque les badges", async t => {
  const window = await openPage(t);
  const key = "loganalyzer:forecast-seen:test-alert-1";
  window.localStorage.setItem(key, "1");
  window.dispatchEvent(new window.StorageEvent("storage", {key: "autre-cle"}));
  assert.equal(window.document.querySelector(".forecast-warning-badge").hidden, false);
  window.dispatchEvent(new window.StorageEvent("storage", {key}));
  for (const badge of window.document.querySelectorAll(".forecast-warning-badge")) {
    assert.equal(badge.hidden, true);
  }
});

test("le contrôle périodique masque une alerte devenue ancienne", async t => {
  let tick;
  const window = await openPage(t, {
    setup(window) {
      window.setInterval = callback => {
        tick = callback;
        return 1;
      };
    }
  });
  assert.equal(window.document.querySelector(".forecast-warning-badge").hidden, false);
  const original = window.Date.now;
  window.Date.now = () => original() + 7200000;
  tick();
  for (const badge of window.document.querySelectorAll(".forecast-warning-badge")) {
    assert.equal(badge.hidden, true);
  }
});
