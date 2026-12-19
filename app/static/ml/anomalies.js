"use strict";

(async function () {
  const el = id => document.getElementById(id);
  const ns = "http://www.w3.org/2000/svg";
  const number = value => Number(value).toLocaleString("fr-FR", {
    maximumFractionDigits: 2
  });
  const date = timestamp => new Date(timestamp).toLocaleString("fr-FR", {
    timeZone: "UTC"
  }) + " UTC";

  try {
    const response = await fetch("/static/ml/anomalies.json", {cache: "no-store"});
    if (!response.ok) throw new Error("Lecture des résultats impossible.");
    const data = await response.json();
    el("snapshot").textContent =
      "Instantané historique exporté le " + date(data.exported_at);

    for (const job of data.jobs) {
      const option = document.createElement("option");
      option.value = job.job_id;
      const labels = {
        "loganalyzer-http-error-rate-5m-v1":
          "Erreurs du serveur — analyse requête par requête (5 minutes)",
        "loganalyzer-http-error-rate-5m-v2":
          "Erreurs du serveur — taux calculé sur 5 minutes",
        "loganalyzer-http-latency-5m-v1":
          "Lenteurs des requêtes HTTP (5 minutes)",
        "loganalyzer-sql-latency-5m-v1":
          "Lenteurs des requêtes SQL (5 minutes)",
        "loganalyzer-volume-5m-v1":
          "Nombre de logs sur 5 minutes",
        "loganalyzer-volume-15m-v1":
          "Nombre de logs sur 15 minutes",
        "loganalyzer-volume-1h-v1":
          "Nombre de logs sur 1 heure"
      };
      option.textContent = labels[job.job_id] || "Autre analyse";
      option.title = job.job_id;
      el("job").append(option);
    }


    // SCRUM39_SOURCE_VIEWER
    let sourceVersion = 0;

    async function loadSources(job, record, page) {
      const version = ++sourceVersion;
      let panel = el("source-results");
      if (!panel) {
        panel = document.createElement("div");
        panel.id = "source-results";
        el("investigation").append(panel);
      }
      panel.textContent = "Chargement des événements concernés…";
      const query = new URLSearchParams({
        job: job.job_id,
        record: String(job.records.indexOf(record)),
        page: String(page)
      });
      try {
        const response = await fetch("/api/v1/ml/anomaly-sources?" + query);
        if (!response.ok) throw new Error("Lecture des sources impossible.");
        const data = await response.json();
        if (version !== sourceVersion) return;
        panel.replaceChildren();

        const title = document.createElement("h3");
        title.textContent = data.source_kind + " — " + data.total + " résultat(s)";
        panel.append(title);

        for (const item of data.items) {
          const details = document.createElement("details");
          const summary = document.createElement("summary");
          summary.textContent = item.document.message || item.id;
          const pre = document.createElement("pre");
          pre.style.whiteSpace = "pre-wrap";
          pre.style.overflowWrap = "anywhere";
          pre.textContent = JSON.stringify(item.document, null, 2);
          details.append(summary, pre);
          panel.append(details);
        }
        if (!data.total) {
          const note = document.createElement("p");
          note.textContent =
            "Aucun événement trouvé. Pour une chute de volume, cette absence peut être le résultat à examiner.";
          panel.append(note);
        }
        for (const [label, nextPage, enabled] of [
          ["Précédent", page - 1, page > 1],
          ["Suivant", page + 1, page * data.page_size < data.total && page < 200]
        ]) {
          const button = document.createElement("button");
          button.type = "button";
          button.textContent = label;
          button.disabled = !enabled;
          button.addEventListener("click", () => {
            void loadSources(job, record, nextPage);
          });
          panel.append(button);
        }
      } catch (error) {
        if (version === sourceVersion) panel.textContent = error.message;
      }
    }

    function showContext(job, record) {
      const actual = record.actual?.[0];
      const typical = record.typical?.[0];
      let hypothesis = "Écart inhabituel par rapport au comportement appris.";
      if (record.function === "count") {
        hypothesis = actual > typical
          ? "Hausse du trafic ou répétition d’événements à examiner."
          : "Baisse d’activité ou interruption de collecte à examiner.";
      } else if (record.field_name === "event.duration") {
        hypothesis = "Ralentissement des traitements à examiner.";
      } else {
        hypothesis = "Hausse du taux de réponses HTTP 5xx à examiner.";
      }
      el("hypothesis").textContent = hypothesis +
        " Il s’agit d’une piste d’investigation, pas d’une cause confirmée.";
      el("context").textContent = JSON.stringify({
        job: job.job_id,
        debut_utc: new Date(record.timestamp).toISOString(),
        fin_exclue_utc: new Date(
          record.timestamp + record.bucket_span * 1000
        ).toISOString(),
        service: record.partition_field_value,
        score: record.record_score,
        champ: record.field_name || "nombre de logs",
        observe_brut: record.actual,
        habituel_brut: record.typical,
        sources: job.datafeeds.map(feed => ({
          indices: feed.indices,
          query: feed.query
        })),
        remarque: job.job_id.includes("http-error-rate-5m-v2")
          ? "Sources agrégées : le retour aux logs bruts reste à raccorder."
          : "La consultation des événements sources reste à raccorder."
      }, null, 2);
      el("investigation").hidden = false;
      void loadSources(job, record, 1);
      el("investigation").scrollIntoView({behavior: "auto", block: "nearest"});
    }

    function render() {
      const job = data.jobs.find(item => item.job_id === el("job").value);
      const threshold = Number(el("threshold").value);
      el("threshold-value").textContent = threshold;
      const rows = job.records
        .filter(record => record.record_score >= threshold)
        .sort((a, b) => a.timestamp - b.timestamp);
      el("summary").textContent =
        rows.length + " résultat(s) affiché(s) sur " + job.record_count +
        " — score minimal " + threshold +
        ". Un résultat ML ne constitue pas à lui seul un incident confirmé.";
      sourceVersion++;
      el("investigation").hidden = true;
      el("rows").replaceChildren();

      for (const record of rows) {
        const tr = document.createElement("tr");
        const duration = record.field_name === "event.duration";
        const formatValue = value => value == null ? "—"
          : number(duration ? value / 1000000 : value) + (duration ? " ms" : "");
        for (const value of [
          date(record.timestamp),
          record.partition_field_value || "—",
          number(record.record_score),
          formatValue(record.actual?.[0]),
          formatValue(record.typical?.[0])
        ]) {
          const td = document.createElement("td");
          td.textContent = value;
          tr.append(td);
        }
        const td = document.createElement("td");
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = "Examiner";
        button.addEventListener("click", () => showContext(job, record));
        td.append(button);
        tr.append(td);
        el("rows").append(tr);
      }

      const svg = el("timeline");
      svg.replaceChildren();
      const add = (tag, attributes, text) => {
        const node = document.createElementNS(ns, tag);
        for (const [key, value] of Object.entries(attributes)) {
          node.setAttribute(key, value);
        }
        if (text !== undefined) node.textContent = text;
        svg.append(node);
        return node;
      };
      for (const score of [0, 25, 50, 75, 100]) {
        const y = 220 - score * 1.8;
        add("line", {x1:50, x2:970, y1:y, y2:y, stroke:"#dce4ee"});
        add("text", {x:12, y:y + 4}, String(score));
      }
      if (!rows.length) {
        const highest = job.records.reduce(
          (maximum, record) => Math.max(maximum, record.record_score), 0
        );
        el("summary").textContent = job.record_count
          ? "Aucun résultat n’atteint le score choisi. " +
            "Le score le plus élevé de cette analyse est " + number(highest) +
            ". Baisse le score minimal ou choisis une autre analyse."
          : "Aucun résultat enregistré pour cette analyse.";
        return;
      }
      const first = rows[0].timestamp;
      const last = rows[rows.length - 1].timestamp;
      for (const record of rows) {
        const point = add("circle", {
          cx:50 + 920 * (record.timestamp - first) / Math.max(1, last - first),
          cy:220 - record.record_score * 1.8,
          r:4, fill:"#176bdf"
        });
        const title = document.createElementNS(ns, "title");
        title.textContent = date(record.timestamp) +
          " — score " + number(record.record_score);
        point.append(title);
      }
      add("text", {x:50, y:255}, date(first));
      add("text", {x:970, y:255, "text-anchor":"end"}, date(last));
    }

    el("job").addEventListener("change", render);
    el("threshold").addEventListener("input", render);
    if (data.jobs.some(
      job => job.job_id === "loganalyzer-http-latency-5m-v1"
    )) {
      el("job").value = "loganalyzer-http-latency-5m-v1";
    }
    render();
  } catch (error) {
    el("summary").textContent = "Résultats indisponibles : " + error.message;
    el("summary").setAttribute("role", "alert");
  }
})().catch(error => {
  console.error("Initialisation de la vue ML impossible.", error);
});
