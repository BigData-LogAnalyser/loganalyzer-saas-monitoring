"use strict";

(async function () {
  const stylesheet = document.createElement("link");
  stylesheet.rel = "stylesheet";
  stylesheet.href = "/static/ml/forecast-badge.css";
  document.head.append(stylesheet);

  try {
    const response = await fetch("/static/ml/forecast-alert-state.json", {
      cache: "no-store"
    });
    if (!response.ok) return;
    const alert = await response.json();

    if (alert.status !== "warning" ||
        Date.now() < alert.forecast_start_ms ||
        Date.now() > alert.valid_until_ms) return;

    const storageKey = "loganalyzer:forecast-seen:" + alert.id;
    let seen = false;
    try {
      seen = localStorage.getItem(storageKey) === "1";
    } catch (_) {
      // Sans stockage local, l’état reste valable uniquement sur cette page.
    }

    const badges = [];
    for (const link of document.querySelectorAll(
      'a[href="/static/ml/forecast-next.html"]'
    )) {
      const badge = document.createElement("span");
      badge.className = "forecast-warning-badge";
      badge.textContent = "!";
      badge.setAttribute("aria-label", "Nouvelle alerte préventive");
      badge.hidden = seen;
      link.append(badge);
      badges.push(badge);
    }

    const panel = document.getElementById("forecast-alert");
    if (panel) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "forecast-alert-read";
      button.textContent = seen ? "Alerte déjà vue" : "Marquer comme vue";
      button.disabled = seen;
      button.addEventListener("click", () => {
        try {
          localStorage.setItem(storageKey, "1");
        } catch (_) {
          // Retirer les badges même si le stockage est indisponible.
        }
        for (const badge of badges) badge.hidden = true;
        button.textContent = "Alerte déjà vue";
        button.disabled = true;
      });
      panel.append(button);
    }

    function refreshBadges(event) {
      if (event && event.key !== storageKey) return;
      let acknowledged = false;
      try {
        acknowledged = localStorage.getItem(storageKey) === "1";
      } catch (_) {
        acknowledged = seen;
      }
      const expired = Date.now() > alert.valid_until_ms;
      for (const badge of badges) {
        badge.hidden = acknowledged || expired;
      }
    }
    window.addEventListener("storage", refreshBadges);
    setInterval(() => refreshBadges(), 30000);
  } catch (_) {
    // Une lecture impossible ne doit pas afficher de fausse alerte.
  }
})().catch(error => {
  console.error("Initialisation de la vue ML impossible.", error);
});
