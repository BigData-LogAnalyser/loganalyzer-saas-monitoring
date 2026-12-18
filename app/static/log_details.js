"use strict";

(() => {
  const byId = (id) => document.getElementById(id);
  const dialog = byId("log-detail-dialog");
  const message = byId("log-detail-message");
  const content = byId("log-detail-content");
  const close = byId("log-detail-close");
  const body = byId("search-body");
  const summary = byId("log-detail-summary");
  const copy = byId("log-detail-copy");
  const copyMessage = byId("log-copy-message");

  let controller = null;
  let opener = null;



  function renderNlp(documentData) {
    const status = byId("log-nlp-status");
    const fields = byId("log-nlp-fields");
    if (!status || !fields) return;
    fields.replaceChildren();

    const nlp = documentData.loganalyzer?.nlp;
    if (!nlp || typeof nlp !== "object") {
      status.textContent = "Ce message n’a pas encore été analysé.";
      return;
    }

    const categories = {
      auth_success: "Connexion utilisateur réussie",
      auth_failure: "Connexion utilisateur échouée",
      notification_success: "Notification livrée",
      notification_failure: "Échec de notification",
      notification_pending: "Notification en attente",
      sql_normal: "Durée de requête SQL normale",
      sql_slow: "Requête SQL lente",
      sql_cancelled: "Requête SQL annulée",
      sql_failure: "Échec de requête SQL",
      report_ready: "Rapport prêt",
      report_pending: "Rapport en préparation",
      report_failure: "Échec de génération du rapport",
      connector_success: "Connexion au service externe établie",
      connector_retry: "Nouvelle tentative vers le service externe",
      connector_disabled: "Connecteur désactivé"
    };

    const decisionLabels = {
      confirmed_by_explicit_evidence:
        "Résultat confirmé par les informations du log et/ou les règles.",
      suggestion_only:
        "À vérifier : le modèle propose une catégorie sans confirmation explicite.",
      unknown_candidate:
        "À vérifier : la proposition automatique n’a pas été retenue.",
      review_required:
        "À vérifier : des informations sont ambiguës ou contradictoires.",
      undetermined:
        "À vérifier : les informations ne suffisent pas pour décider."
    };
    status.textContent = decisionLabels[nlp.decision]
      || "À vérifier : décision non reconnue.";

    function add(parent, label, value) {
      if (value === undefined || value === null || value === "") return;
      if (Array.isArray(value)) {
        if (!value.length) return;
        value = value.join(", ");
      }
      const term = document.createElement("dt");
      const description = document.createElement("dd");
      term.textContent = label;
      description.textContent = String(value);
      parent.append(term, description);
    }

    const label = (category) => categories[category] || category;

    add(fields, "Proposition du modèle", label(nlp.suggested_category));
    add(fields, "Résultat confirmé", label(nlp.confirmed_category));

    const explanations = [];
    const reasons = Array.isArray(nlp.reasons) ? nlp.reasons : [];

    for (const item of reasons) {
      for (const reason of String(item).split(";")) {
        if (reason === "low_category_similarity") {
          explanations.push(
            "Le message ressemble moins aux exemples appris que le minimum demandé."
          );
        } else if (
          reason === "small_topic_margin" ||
          reason === "small_result_margin"
        ) {
          explanations.push(
            "Le modèle hésite entre plusieurs interprétations."
          );
        } else if (reason === "outcome_conflict") {
          explanations.push(
            "Le message et le résultat enregistré dans le log se contredisent."
          );
        } else if (reason === "topic_conflict") {
          explanations.push(
            "Le sujet indiqué dans le log et celui reconnu dans le texte ne correspondent pas."
          );
        } else if (reason === "ambiguous_auth_text") {
          explanations.push(
            "Le texte de connexion contient une formulation ambiguë."
          );
        } else if (
          reason === "insufficient_explicit_evidence" ||
          reason === "insufficient_evidence"
        ) {
          explanations.push(
            "Aucune information explicite suffisante ne confirme la proposition."
          );
        } else {
          explanations.push(
            "Un contrôle automatique demande une vérification."
          );
        }
      }
    }

    if (explanations.length) {
      add(fields, "Pourquoi ?", [...new Set(explanations)].join(" "));
    }

    add(fields, "Adresses IP repérées", nlp.entities?.ips);
    add(fields, "Courriels repérés", nlp.entities?.emails);
    add(fields, "Utilisateurs repérés", nlp.entities?.usernames);
    add(fields, "Adresses web repérées", nlp.entities?.urls);
    add(fields, "Date de l’analyse", nlp.analyzed_at);

    const technicalTerm = document.createElement("dt");
    technicalTerm.textContent = "Traçabilité";
    const technicalDescription = document.createElement("dd");
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = "Détails techniques";
    const technicalFields = document.createElement("dl");
    technicalFields.className = "log-detail-summary";

    add(technicalFields, "Identifiant du modèle", nlp.model_id);
    add(technicalFields, "Identifiant de la politique", nlp.policy_id);
    add(technicalFields, "Catégorie interne", nlp.suggested_category);
    add(technicalFields, "Codes de décision", nlp.reasons);
    add(technicalFields, "Similarité avec un exemple de la catégorie",
      Number.isFinite(nlp.similarity) ? nlp.similarity.toFixed(3) : null);
    add(technicalFields, "Écart entre les résultats proposés",
      Number.isFinite(nlp.result_margin) ? nlp.result_margin.toFixed(3) : null);
    add(technicalFields, "Preuves enregistrées",
      nlp.evidence ? JSON.stringify(nlp.evidence) : null);

    details.append(summary, technicalFields);
    technicalDescription.append(details);
    fields.append(technicalTerm, technicalDescription);
  }

  function renderSummary(documentData) {
    if (!summary) return;
    summary.replaceChildren();

    const fields = [
      ["Date — UTC", documentData["@timestamp"]],
      ["Niveau", documentData.log?.level],
      ["Service", documentData.service?.name],
      ["Message", documentData.message],
      ["Fichier", documentData.loganalyzer?.original_filename],
      ["Identifiant de l’import", documentData.loganalyzer?.upload_id],
      ["Ligne source", documentData.loganalyzer?.source_line],
    ];

    for (const [label, value] of fields) {
      if (value === undefined || value === null || value === "") continue;
      const term = document.createElement("dt");
      const description = document.createElement("dd");
      term.textContent = label;
      description.textContent = String(value);
      summary.append(term, description);
    }
  }

  close.addEventListener("click", () => dialog.close());

  dialog.addEventListener("close", () => {
    if (controller) controller.abort();
    if (opener?.isConnected) {
      const target = opener.closest("tr.row-opens-detail") || opener;
      target.focus();
    }
  });

  if (copy) {
    copy.addEventListener("click", async () => {
      if (!content.textContent) return;
      const original = content.textContent;
      copy.disabled = true;

      try {
        await navigator.clipboard.writeText(original);
        if (dialog.open && content.textContent === original) {
          copyMessage.textContent = "JSON copié.";
        }
      } catch {
        if (dialog.open && content.textContent === original) {
          copyMessage.textContent =
            "Copie automatique indisponible. Sélectionnez le JSON pour le copier.";
        }
      } finally {
        copy.disabled = !content.textContent;
      }
    });
  }

  body.addEventListener("click", async (event) => {
    const button = event.target.closest("button[data-log-id]");
    if (!button) return;

    if (controller) controller.abort();
    const activeController = new AbortController();
    controller = activeController;
    opener = button;

    message.textContent = "Chargement du document…";
    const nlpStatus = byId("log-nlp-status");
    const nlpFields = byId("log-nlp-fields");
    if (nlpStatus) nlpStatus.textContent = "Chargement de l’analyse…";
    if (nlpFields) nlpFields.replaceChildren();
    content.textContent = "";
    if (summary) summary.replaceChildren();
    if (copy) copy.disabled = true;
    if (copyMessage) copyMessage.textContent = "";
    if (!dialog.open) dialog.showModal();

    const parameters = new URLSearchParams({
      index: button.dataset.logIndex,
    });

    try {
      const response = await fetch(
        `/api/v1/logs/${encodeURIComponent(button.dataset.logId)}?${parameters}`,
        {
          signal: activeController.signal,
          headers: { Accept: "application/json" },
          cache: "no-store",
        }
      );

      const data = await response.json();
      if (controller !== activeController || !dialog.open) return;

      if (!response.ok) {
        throw new Error(data.error?.message || `Erreur HTTP ${response.status}.`);
      }

      message.textContent = `Identifiant : ${data.id} — Index : ${data.index}`;
      content.textContent = JSON.stringify(data.document, null, 2);
      renderSummary(data.document);
      renderNlp(data.document);
      if (copy) copy.disabled = false;
    } catch (error) {
      if (error.name === "AbortError") return;
      if (controller !== activeController || !dialog.open) return;
      if (nlpStatus) nlpStatus.textContent = "Analyse indisponible.";
      message.textContent = error instanceof TypeError
        ? "Impossible de joindre le serveur."
        : error.message;
    }
  });
})();
