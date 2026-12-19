"use strict";

const {test} = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {resolve} = require("node:path");
const {Script} = require("node:vm");
const {randomUUID} = require("node:crypto");
const {JSDOM, VirtualConsole} = require("jsdom");

const filename = resolve(__dirname, "../../app/static/log_details.js");
const script = readFileSync(filename, "utf8");
const flush = async () => {
  await new Promise(done => setImmediate(done));
  await new Promise(done => setImmediate(done));
};

function analysis(overrides = {}) {
  return {
    decision: "unknown_candidate",
    suggested_category: "notification_failure",
    reasons: ["low_category_similarity"],
    model_id: "nlp-balanced-v1",
    policy_id: "test-policy",
    similarity: 0.5,
    result_margin: 0.3,
    analyzed_at: "2026-12-19T03:00:00Z",
    entities: {
      ips: ["192.0.2.10"], emails: ["demo@example.org"],
      usernames: ["alice"], urls: ["https://example.org"]
    },
    evidence: {decision_topic: "unknown", decision_outcome: "unknown", items: []},
    ...overrides
  };
}

async function mount(t, options = {}) {
  const errors = [];
  const console = new VirtualConsole();
  console.on("jsdomError", error => errors.push(error.message));
  const dom = new JSDOM(`
    <table><tbody id="search-body"><tr><td>
      <button data-log-id="log-1" data-log-index="logs">Détails</button>
    </td></tr></tbody></table>
    <dialog id="log-detail-dialog">
      <button id="log-detail-close">Fermer</button>
      <p id="log-detail-message"></p>
      <dl id="log-detail-summary"></dl>
      <section id="log-nlp-panel">
        <p id="log-nlp-status"></p><dl id="log-nlp-fields"></dl>
      </section>
      <pre id="log-detail-content"></pre>
      <button id="log-detail-copy">Copier</button>
      <p id="log-copy-message"></p>
    </dialog>
  `, {
    url: "http://localhost/logs",
    runScripts: "outside-only", virtualConsole: console
  });
  const window = dom.window;
  t.after(() => {
    window.close();
    assert.deepEqual(errors, []);
  });
  Object.assign(window.HTMLDialogElement.prototype, {
    showModal() { this.open = true; },
    close() {
      this.open = false;
      this.dispatchEvent(new window.Event("close"));
    }
  });
  if (!window.crypto.randomUUID) window.crypto.randomUUID = randomUUID;

  const index = options.index || "loganalyzer-logs-2026.12.19";
  const document = {
    "@timestamp": "2026-12-19T03:00:00Z",
    message: "<b>Notification impossible</b>",
    service: {name: "nlp-demo-service"},
    log: {level: "INFO"},
    event: {id: "event-1"},
    loganalyzer: {nlp: analysis(options.nlp)}
  };
  if (
    options.noAnalysis ||
    (
      (index === "loganalyzer-logs-2099.01.02" || options.analysisAvailable === true)
      && !options.keepAnalysis
    )
  ) delete document.loganalyzer.nlp;

  const requests = [];
  window.fetch = async (url, request = {}) => {
    requests.push({url: String(url), ...request});
    if (options.fetch) {
      const response = await options.fetch(String(url), request, window);
      if (response !== undefined) return response;
    }
    let data;
    if (String(url).includes("message-review")) {
      data = {
        source_sha256: "a".repeat(64),
        review: options.review || null
      };
    } else if (String(url).includes("/log-groups/")) {
      data = {
        total: 2,
        items: [{document: {
          message: "<script>texte brut</script>",
          "@timestamp": "2026-12-19T03:00:00Z"
        }}]
      };
    } else if (String(url).includes("/analysis?")) {
      data = {status: options.jobStatus || "not_requested"};
    } else {
      data = {
        id: "log-1", index, document,
        analysis_available: options.analysisAvailable
          ?? (index === "loganalyzer-logs-2099.01.02")
      };
    }
    return {ok: true, json: async () => data};
  };

  new Script(script, {filename}).runInContext(dom.getInternalVMContext());
  const $ = selector => window.document.querySelector(selector);
  $("#search-body button").click();
  await flush();
  return {window, $, requests, document};
}

test("NLP — explication du rejet, entités et texte sans interprétation HTML", async t => {
  const page = await mount(t);
  assert.match(page.$("#log-nlp-status").textContent, /Formulation à examiner/);
  const text = page.$("#log-nlp-fields").textContent;
  assert.match(text, /Non déterminé automatiquement/);
  assert.match(text, /minimum demandé/);
  for (const value of ["alice", "192.0.2.10", "demo@example.org", "https://example.org"]) {
    assert.ok(text.includes(value));
  }
  assert.equal(page.$("#log-detail-summary b"), null);
  assert.match(page.$("#log-detail-summary").textContent, /<b>Notification impossible<\/b>/);
});

for (const decision of [
  "known_topic_only", "confirmed_by_explicit_evidence",
  "suggestion_only", "review_required", "undetermined", "unexpected"
]) {
  test("NLP — décision " + decision + " et preuves explicites", async t => {
    const page = await mount(t, {nlp: {
      decision, confirmed_category: "auth_success",
      reasons: [
        "small_topic_margin;small_result_margin", "outcome_conflict",
        "model_topic_conflict", "topic_conflict", "ambiguous_auth_text",
        "insufficient_explicit_evidence", "insufficient_evidence", "other"
      ],
      evidence: {
        decision_topic: "authentication", decision_outcome: "success",
        items: [
          {source: "http.response.status_code", value: 200},
          {source: "event.action", value: "user_login"}
        ]
      }
    }});
    const text = page.$("#log-nlp-fields").textContent;
    assert.match(text, /Connexion utilisateur réussie/);
    assert.match(text, /sans confirmer le résultat métier/);
    assert.match(text, /user_login/);
    assert.match(text, /se contredisent/);
    assert.match(text, /Détails techniques/);
    assert.ok(page.$("#log-nlp-status").textContent);
  });
}

test("NLP — absence d’analyse clairement affichée", async t => {
  const page = await mount(t, {noAnalysis: true});
  assert.match(page.$("#log-nlp-status").textContent, /pas encore été analysé/);
  assert.equal(page.$(".nlp-review-card"), null);
});

test("NLP — enregistrer une vérification puis modifier le choix", async t => {
  const page = await mount(t);
  const select = page.$(".nlp-review-card select");
  const save = page.$(".nlp-review-save");
  assert.equal(save.disabled, true);
  select.value = "notification_failure";
  select.dispatchEvent(new page.window.Event("change"));
  assert.equal(save.disabled, false);
  save.click();
  await flush();
  assert.equal(page.$(".nlp-review-badge").textContent, "Enregistré");
  assert.equal(save.disabled, true);
  const posted = page.requests.find(request => request.method === "POST");
  const payload = JSON.parse(posted.body);
  assert.equal(payload.category, "notification_failure");
  assert.equal(payload.source_sha256, "a".repeat(64));
  assert.match(payload.request_id, /^[0-9a-f-]{36}$/);

  select.value = "undetermined";
  select.dispatchEvent(new page.window.Event("change"));
  assert.match(page.$(".nlp-review-badge").textContent, /Modification/);
  save.click();
  await flush();
  assert.equal(page.$(".nlp-review-badge").textContent, "Enregistré");
  assert.equal(select.disabled, false);
});

test("NLP — dernier choix retrouvé sans nouvelle écriture", async t => {
  const page = await mount(t, {review: {category: "notification_failure"}});
  assert.equal(page.$(".nlp-review-card select").value, "notification_failure");
  assert.equal(page.$(".nlp-review-save").disabled, true);
  assert.match(page.$(".nlp-review-state").textContent, /enregistrée/);
  assert.equal(page.requests.filter(request => request.method === "POST").length, 0);
});

test("NLP — échec d’enregistrement et nouvelle tentative avec le même identifiant", async t => {
  let attempts = 0;
  const page = await mount(t, {
    fetch: async (url, request) => {
      if (url.includes("message-review") && request.method === "POST") {
        attempts++;
        return {
          ok: attempts > 1,
          json: async () => ({error: {message: "Enregistrement indisponible"}})
        };
      }
    }
  });
  const select = page.$(".nlp-review-card select");
  select.value = "notification_failure";
  select.dispatchEvent(new page.window.Event("change"));
  page.$(".nlp-review-save").click();
  await flush();
  assert.match(page.$(".nlp-review-state").textContent, /indisponible/);
  assert.equal(select.disabled, false);
  assert.equal(page.$(".nlp-review-save").disabled, false);
  page.$(".nlp-review-save").click();
  await flush();
  const posts = page.requests.filter(request => request.method === "POST");
  assert.equal(JSON.parse(posts[0].body).request_id, JSON.parse(posts[1].body).request_id);
  assert.equal(page.$(".nlp-review-badge").textContent, "Enregistré");
});

test("NLP — erreur de lecture empêche une écriture sans empreinte", async t => {
  const page = await mount(t, {
    fetch: async url => {
      if (url.includes("message-review")) {
        return {ok: false, json: async () => ({error: {message: "Lecture indisponible"}})};
      }
    }
  });
  const select = page.$(".nlp-review-card select");
  select.value = "undetermined";
  select.dispatchEvent(new page.window.Event("change"));
  assert.equal(page.$(".nlp-review-save").disabled, true);
  assert.match(page.$(".nlp-review-state").textContent, /Lecture indisponible/);
});

test("NLP — consultation et fermeture du groupe", async t => {
  const page = await mount(t, {nlp: {
    group: {
      id: "group-1",
      template: "entity_user entity_ip entity_email entity_url"
    }
  }});
  const button = [...page.window.document.querySelectorAll("button")]
    .find(item => item.textContent === "Consulter le groupe");
  button.click();
  await flush();
  const popup = page.$("#nlp-group-popup");
  assert.equal(popup.open, true);
  assert.match(popup.textContent, /\[utilisateur\]/);
  assert.match(popup.textContent, /2 message/);
  assert.match(popup.textContent, /premiers messages/);
  assert.equal(popup.querySelector("script"), null);
  popup.querySelector("button").click();
  assert.equal(page.$("#nlp-group-popup"), null);
});

test("NLP — erreur de consultation du groupe visible", async t => {
  const page = await mount(t, {
    nlp: {group: {id: "group-1"}},
    fetch: async url => {
      if (url.includes("/log-groups/")) {
        return {ok: false, json: async () => ({error: {message: "Groupe indisponible"}})};
      }
    }
  });
  [...page.window.document.querySelectorAll("button")]
    .find(item => item.textContent === "Consulter le groupe").click();
  await flush();
  assert.match(page.$("#nlp-group-popup").textContent, /Groupe indisponible/);
  page.$("#log-detail-close").click();
  assert.equal(page.$("#nlp-group-popup"), null);
});

for (const jobStatus of ["not_requested", "error", "completed", "unexpected"]) {
  test("NLP — commande d’analyse : " + jobStatus, async t => {
    const page = await mount(t, {
      index: "loganalyzer-logs-2099.01.02", jobStatus
    });
    assert.ok(page.$("#nlp-request-controls"));
    assert.ok(page.$("#nlp-request-controls p").textContent);
    const button = page.$("#nlp-request-controls button");
    assert.equal(button.disabled, false);
    button.click();
    await flush();
    assert.ok(page.requests.some(request =>
      request.method === "POST" && request.url.includes("/analysis?")
    ));
    page.$("#log-detail-close").click();
    assert.equal(page.$("#log-detail-dialog").open, false);
  });
}

test("NLP — erreur du serveur pendant l’analyse à la demande", async t => {
  const page = await mount(t, {
    index: "loganalyzer-logs-2099.01.02",
    fetch: async url => {
      if (url.includes("/analysis?")) {
        return {ok: false, json: async () => ({error: {message: "Analyse indisponible"}})};
      }
    }
  });
  assert.match(page.$("#nlp-request-controls").textContent, /Analyse indisponible/);
  assert.equal(page.$("#nlp-request-controls button").disabled, false);
});


test("NLP — analyse disponible pour un index daté du staging", async t => {
  const page = await mount(t, {
    index: "loganalyzer-logs-2026.12.14",
    analysisAvailable: true
  });
  const button = page.$("#nlp-request-controls button");
  assert.ok(button);
  button.click();
  await flush();
  assert.ok(page.requests.some(request =>
    request.method === "POST"
    && request.url.includes("/analysis?")
    && request.url.includes("2026.12.14")
  ));
});

test("NLP — aucun bouton lorsque le serveur désactive l’analyse", async t => {
  const page = await mount(t, {analysisAvailable: false});
  assert.equal(page.$("#nlp-request-controls"), null);
});


test("NLP — une analyse existante est affichée sans bouton de relance", async t => {
  const page = await mount(t, {
    analysisAvailable: true, keepAnalysis: true
  });
  assert.equal(page.$("#nlp-request-controls"), null);
  assert.match(page.$("#log-nlp-fields").textContent, /Échec de notification/);
});

test("NLP — catégorie confirmée, correction ouverte uniquement sur demande", async t => {
  const page = await mount(t, {
    keepAnalysis: true,
    nlp: {
      decision: "confirmed_by_explicit_evidence",
      confirmed_category: "auth_success"
    }
  });
  const editor = page.$(".nlp-review-editor");
  const toggle = page.$(".nlp-review-toggle");
  assert.equal(editor.hidden, true);
  assert.equal(toggle.hidden, false);
  assert.match(page.$(".nlp-review-summary").textContent, /Connexion utilisateur réussie/);
  assert.equal(page.$(".nlp-review-badge").textContent, "Correction facultative");
  toggle.click();
  assert.equal(editor.hidden, false);
  assert.equal(toggle.getAttribute("aria-expanded"), "true");
  toggle.click();
  assert.equal(editor.hidden, true);
});

test("NLP — résultat à vérifier, formulaire directement ouvert", async t => {
  const page = await mount(t);
  assert.equal(page.$(".nlp-review-editor").hidden, false);
  assert.equal(page.$(".nlp-review-toggle").hidden, true);
  assert.equal(page.$(".nlp-review-badge").textContent, "À vérifier");
});

test("NLP — vérification désactivée, aucun formulaire inutilisable affiché", async t => {
  const page = await mount(t, {
    fetch: async url => {
      if (url.includes("message-review")) {
        return {
          ok: false,
          json: async () => ({
            error: {code: "REVIEW_DISABLED", message: "Désactivé"}
          })
        };
      }
    }
  });
  assert.equal(page.$(".nlp-review-controls").hidden, true);
  assert.equal(page.$(".nlp-review-toggle").hidden, true);
  assert.equal(page.$(".nlp-review-badge").textContent, "Indisponible");
  assert.match(page.$(".nlp-review-state").textContent, /pas activée/);
});
