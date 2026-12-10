"use strict";

(() => {
  const panel = document.querySelector(".activity-statistics");
  const grid = panel.querySelector(".stats-grid");
  const message = panel.querySelector(".stats-message");
  const charts = [];
  const colors = ["#2469aa", "#168573", "#cb8025", "#7359a3", "#b54d63"];
  const statuses = {
    EN_ATTENTE: "En attente", EN_COURS: "En cours", TERMINE: "Terminé",
    PARTIEL: "Partiel", ECHEC: "Échec",
  };
  const percent = new Intl.NumberFormat("fr-FR", {
    style: "percent", maximumFractionDigits: 1,
  });
  let parameters = "";
  let controller;

  function draw(id, type, labels, datasets, caption, stacked = false) {
    const canvas = document.getElementById("stat-" + id);
    const values = datasets.flatMap(series => series.data);
    const hasValues = values.some(value => value > 0);
    canvas.parentElement.hidden = !hasValues;
    document.getElementById("caption-" + id).textContent = caption;
    if (!hasValues) return;
    canvas.setAttribute("aria-label", labels.map((label, i) =>
      label + " — " + datasets.map(s => s.label + " " + s.data[i]).join(", ")
    ).join(". "));
    const options = {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: type === "doughnut" || stacked, position: "bottom" } },
    };
    if (type === "bar") {
      options.scales = {
        x: { stacked },
        y: { stacked, beginAtZero: true, ticks: { precision: 0 } },
      };
    }
    charts.push(new Chart(canvas, { type, data: { labels, datasets }, options }));
  }

  function share(id, names, counts, unit) {
    const total = counts.reduce((sum, n) => sum + n, 0);
    const labels = names.map((name, i) =>
      name + " · " + percent.format(total ? counts[i] / total : 0)
    );
    draw(id, "doughnut", labels, [{
      label: unit, data: counts, backgroundColor: colors,
    }], total ? total.toLocaleString("fr-FR") + " " + unit : "Aucune donnée.");
  }

  function files(data) {
    const formats = data.formats.map(row => row._id);
    share("formats", formats, data.formats.map(row => row.count), "fichier(s)");
    share("statuses", data.statuses.map(row => statuses[row._id] || "Autre"),
      data.statuses.map(row => row.count), "fichier(s)");
    const indexed = data.formats.map(row => row.indexed);
    const rejected = data.formats.map(row => row.rejected);
    draw("logs", "bar", formats, [
      { label: "Indexés", data: indexed, backgroundColor: colors[1] },
      { label: "Rejetés", data: rejected, backgroundColor: colors[4] },
    ], [...indexed, ...rejected].some(Boolean) ? "" : "Aucun log comptabilisé.", true);
  }

  function history(data) {
    const days = data.days;
    draw("daily", "bar", days.map(row => row._id), [{
      label: "Recherches", data: days.map(row => row.count), backgroundColor: colors[0],
    }], days.length ? "Jour d’exécution (UTC)" : "Aucune recherche enregistrée.");
    const withResults = days.reduce((sum, row) => sum + row.with_results, 0);
    const empty = days.reduce((sum, row) => sum + row.empty, 0);
    share("outcomes", ["Avec résultat", "Sans résultat"], [withResults, empty], "recherche(s)");
  }

  async function refresh() {
    controller?.abort();
    while (charts.length) charts.pop().destroy();
    grid.hidden = true;
    message.textContent = "";
    if (!panel.open) return;
    const request = new AbortController();
    controller = request;
    message.textContent = "Chargement des statistiques…";
    try {
      const url = panel.dataset.api + (parameters ? "?" + parameters : "");
      const response = await fetch(url, { signal: request.signal, cache: "no-store" });
      if (!response.ok) throw new Error("statistics unavailable");
      const data = await response.json();
      if (request.signal.aborted) return;
      grid.hidden = false;
      if (data.formats) files(data);
      else history(data);
      message.textContent = "";
    } catch (error) {
      if (request.signal.aborted) return;
      grid.hidden = true;
      message.textContent = "Statistiques indisponibles. Rouvrez la section pour réessayer.";
    }
  }

  document.addEventListener("statistics:refresh", async event => {
    parameters = event.detail?.toString() || "";
    await refresh();
  });
  panel.addEventListener("toggle", refresh);
})();
