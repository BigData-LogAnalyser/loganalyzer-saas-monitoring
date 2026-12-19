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



  function renderNlp(documentData, index) {
    const status = byId("log-nlp-status");
    const fields = byId("log-nlp-fields");
    if (!status || !fields) return;
    fields.replaceChildren();

    const nlp = documentData.loganalyzer?.nlp;
    const heading = byId("log-nlp-panel")?.querySelector("h2, h3");
    if (heading) {
      heading.textContent = nlp?.confirmed_category
        ? "Analyse du message — catégorie confirmée"
        : nlp
          ? "Analyse du message — à vérifier"
          : "Analyse du message";
    }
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
      known_topic_only:
        "Sujet identifié, mais aucun type de message retenu automatiquement. À vérifier.",
      confirmed_by_explicit_evidence:
        "Résultat confirmé par les informations du log et/ou les règles.",
      suggestion_only:
        "À vérifier : le modèle propose une catégorie sans confirmation explicite.",
      unknown_candidate:
        "Formulation à examiner : le modèle n’a pas retenu de type de message.",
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

    const topics = {authentication: "Authentification", database: "Base de données",
      http: "Échange HTTP", business: "Action métier", application: "Application",
      unknown: "Indéterminé"};
    const outcomes = {success: "Réussite", failure: "Échec", unknown: "Indéterminé"};
    add(fields, "Sujet identifié", topics[nlp.evidence?.decision_topic] || nlp.evidence?.decision_topic);
    add(fields, "Résultat de l’événement", outcomes[nlp.evidence?.decision_outcome] || nlp.evidence?.decision_outcome);
    const httpStatus = nlp.evidence?.items?.find(
      (item) => item.source === "http.response.status_code");
    if (httpStatus) add(fields, "Statut de la réponse HTTP",
      `${httpStatus.value} — concerne la réponse HTTP, sans confirmer le résultat métier`);
    const businessAction = nlp.evidence?.items?.find((item) => item.source === "event.action");
    if (businessAction) add(fields, "Action enregistrée", businessAction.value);
    add(fields, "Proposition du modèle", label(nlp.suggested_category));
    add(fields, "Résultat confirmé", label(nlp.confirmed_category));

    // SCRUM39_UNKNOWN_MESSAGE_EXPLANATION
    if (
      !nlp.confirmed_category &&
      ["unknown_candidate", "known_topic_only"].includes(nlp.decision)
    ) {
      add(
        fields,
        "Comment comprendre ce résultat ?",
        "Ce message peut être une autre façon de décrire un événement connu, " +
        "ou appartenir à un type absent des exemples. Une vérification est nécessaire."
      );
      add(
        fields,
        "Nouveau type de message ?",
        "Non déterminé automatiquement."
      );
    }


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
        } else if (reason === "model_topic_conflict") {
          explanations.push("Le sujet proposé par le modèle ne correspond pas à la famille indiquée dans le log.");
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


    if (nlp.group?.id && index) {
    const term = document.createElement("dt");
    term.textContent = "Messages de même forme";
    const description = document.createElement("dd");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "button button-outline";
    button.textContent = "Consulter le groupe";
    description.append(button);
    fields.append(term, description);

    button.addEventListener("click", async () => {
      const previous = byId("nlp-group-popup");
      if (previous) {
        previous.close();
        previous.remove();
      }

      const popup = document.createElement("dialog");
      popup.id = "nlp-group-popup";
      popup.setAttribute("aria-labelledby", "nlp-group-popup-title");
      popup.style.cssText =
        "position:fixed;inset:0;margin:auto;" +
        "width:min(640px,calc(100vw - 32px));" +
        "max-height:75vh;box-sizing:border-box;overflow:auto;" +
        "padding:24px;border:1px solid #dbe2ea;border-radius:16px;" +
        "background:#fff;color:#243447;" +
        "box-shadow:0 24px 70px rgba(0,0,0,.25);";

      const heading = document.createElement("h2");
      heading.id = "nlp-group-popup-title";
      heading.textContent = "Messages de même forme";
      heading.style.cssText = "margin:0;font-size:1.1rem;";

      const dismiss = document.createElement("button");
      dismiss.type = "button";
      dismiss.className = "button button-outline";
      dismiss.textContent = "Fermer";

      const header = document.createElement("div");
      header.style.cssText =
        "display:flex;align-items:center;justify-content:space-between;" +
        "gap:16px;margin-bottom:16px;";
      header.append(heading, dismiss);

      const explanation = document.createElement("p");
      explanation.textContent =
        "Ces messages ont la même forme et le même contexte. " +
        "Les utilisateurs et les adresses peuvent changer.";

      const pattern = document.createElement("p");
      pattern.textContent = "Forme commune : " +
        String(nlp.group.template || "")
          .replaceAll("entity_user", "[utilisateur]")
          .replaceAll("entity_ip", "[adresse IP]")
          .replaceAll("entity_email", "[courriel]")
          .replaceAll("entity_url", "[adresse web]");

      const output = document.createElement("div");
      output.setAttribute("aria-live", "polite");
      output.textContent = "Chargement des messages…";

      const requestController = new AbortController();
      const parentController = controller;
      const stop = () => {
        if (popup.open) popup.close();
      };

      dismiss.addEventListener("click", stop);
      parentController?.signal.addEventListener("abort", stop, { once: true });
      dialog.addEventListener("close", stop, { once: true });
      popup.addEventListener("close", () => {
        requestController.abort();
        parentController?.signal.removeEventListener("abort", stop);
        dialog.removeEventListener("close", stop);
        popup.remove();
        if (dialog.open && button.isConnected) button.focus();
      }, { once: true });

      popup.append(header, explanation, pattern, output);
      document.body.append(popup);
      popup.showModal();

      try {
        const parameters = new URLSearchParams({ index });
        const response = await fetch(
          `/api/v1/log-groups/${encodeURIComponent(nlp.group.id)}?${parameters}`,
          {
            signal: requestController.signal,
            headers: { Accept: "application/json" },
            cache: "no-store"
          }
        );
        const data = await response.json();
        if (!popup.isConnected || !popup.open) return;
        if (!response.ok) {
          throw new Error(data.error?.message || "Consultation impossible.");
        }

        output.replaceChildren();
        const count = document.createElement("p");
        count.textContent = `${data.total} message(s) dans cet index.`;
        count.style.fontWeight = "600";
        output.append(count);

        const list = document.createElement("ul");
        list.style.cssText = "padding-left:20px;overflow-wrap:anywhere;";
        for (const item of data.items) {
          const row = document.createElement("li");
          row.style.marginBottom = "16px";
          const date = document.createElement("div");
          date.textContent = item.document["@timestamp"] || "Date indisponible";
          date.style.cssText = "font-size:.8rem;color:#657080;";
          const messageText = document.createElement("div");
          messageText.textContent = item.document.message || "";
          row.append(date, messageText);
          list.append(row);
        }
        output.append(list);

        if (data.total > data.items.length) {
          const note = document.createElement("p");
          note.textContent =
            `Les ${data.items.length} premiers messages sont affichés.`;
          output.append(note);
        }
      } catch (error) {
        if (error.name === "AbortError" || !popup.isConnected) return;
        output.textContent = error instanceof TypeError
          ? "Impossible de joindre le serveur."
          : error.message;
      }
    });
  }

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

    // SCRUM39_HUMAN_REVIEW
    if (index && documentData.event?.id) {
      const term = document.createElement("dt");
      // SCRUM39_REVIEW_CARD
      term.textContent = "Votre vérification";
      const reviewBadge = document.createElement("span");
      reviewBadge.className = "nlp-review-badge";
      reviewBadge.textContent = nlp.confirmed_category
        ? "Correction facultative" : "À vérifier";
      term.append(reviewBadge);
      const form = document.createElement("dd");
      const select = document.createElement("select");
      select.setAttribute("aria-label", "Catégorie choisie après vérification");
      for (const [value, title] of [
        ["", "Choisir après vérification…"],
        ...Object.entries(categories),
        ["undetermined", "Indéterminé — je ne peux pas confirmer"]
      ]) {
        const option = document.createElement("option");
        option.value = value;
        option.textContent = title;
        select.append(option);
      }
      const save = document.createElement("button");
      save.type = "button";
      save.className = "nlp-review-save";
      save.textContent = "Enregistrer ma vérification";
      save.disabled = true;
      const state = document.createElement("p");
      state.setAttribute("aria-live", "polite");
      state.className = "nlp-review-state";
      state.textContent = "Chargement de votre dernière vérification…";
      const help = document.createElement("p");
      help.className = "nlp-review-help";
      help.textContent = "Après lecture du message, choisissez la catégorie qui vous semble correcte.";
      const choiceLabel = document.createElement("label");
      choiceLabel.className = "nlp-review-label";
      choiceLabel.textContent = "Catégorie retenue";
      choiceLabel.append(select);
      const controls = document.createElement("div");
      controls.className = "nlp-review-controls";
      controls.append(choiceLabel, save);
      const confirmed = Boolean(nlp.confirmed_category);
      const reviewSummary = document.createElement("p");
      reviewSummary.className = "nlp-review-summary";
      reviewSummary.hidden = !confirmed;
      reviewSummary.textContent = confirmed
        ? "Catégorie retenue automatiquement : " + label(nlp.confirmed_category)
        : "";

      const editor = document.createElement("div");
      editor.className = "nlp-review-editor";
      editor.hidden = confirmed;
      editor.append(help, controls, state);

      const toggle = document.createElement("button");
      toggle.type = "button";
      toggle.className = "button button-outline nlp-review-toggle";
      toggle.textContent = "Corriger la catégorie";
      toggle.hidden = !confirmed;
      toggle.setAttribute("aria-expanded", "false");
      toggle.addEventListener("click", () => {
        editor.hidden = !editor.hidden;
        toggle.setAttribute("aria-expanded", String(!editor.hidden));
        toggle.textContent = editor.hidden
          ? "Corriger la catégorie" : "Masquer le formulaire";
        if (!editor.hidden) select.focus();
      });
      form.append(reviewSummary, toggle, editor);
      const card = document.createElement("div");
      card.className = "nlp-review-card";
      card.append(term, form);
      fields.append(card);

      const parameters = new URLSearchParams({
        index, event_id: documentData.event.id
      });
      const endpoint = "/api/v1/ml/message-review?" + parameters;
      const signal = controller?.signal;
      let fingerprint = null;
      let requestId = null;
      let savedCategory = null;

      function syncReview() {
        const changed = Boolean(select.value) && select.value !== savedCategory;
        save.disabled = !fingerprint || !changed;
        save.textContent = savedCategory ? "Enregistrer la modification" : "Enregistrer";
        reviewBadge.textContent = savedCategory
          ? (changed ? "Modification en cours" : "Enregistré")
          : (confirmed ? "Correction facultative" : "À vérifier");
        reviewBadge.classList.toggle("is-saved", Boolean(savedCategory) && !changed);
      }
      select.addEventListener("change", () => {
        requestId = null;
        syncReview();
      });

      async function readReview(options = {}) {
        const response = await fetch(endpoint, {
          ...options, signal, cache: "no-store"
        });
        const result = await response.json();
        if (!response.ok) {
          const error = new Error(
            result.error?.message || "Enregistrement impossible."
          );
          error.code = result.error?.code;
          throw error;
        }
        return result;
      }

      readReview().then(result => {
        if (!form.isConnected) return;
        fingerprint = result.source_sha256;
        if (result.review) {
          select.value = result.review.category;
          savedCategory = result.review.category;
          reviewSummary.hidden = false;
          reviewSummary.textContent = "Votre catégorie : " +
            (categories[savedCategory] || "Indéterminé");
          state.textContent = "Vérification enregistrée : " +
            (categories[result.review.category] || "Indéterminé") +
            ".";
        } else {
          state.textContent =
            "Vous pouvez aussi choisir « Indéterminé » si vous hésitez.";
        }
        syncReview();
      }).catch(error => {
        if (error.name !== "AbortError" && form.isConnected) {
          if (error.code === "REVIEW_DISABLED") {
            controls.hidden = true;
            help.hidden = true;
            toggle.hidden = true;
            editor.hidden = false;
            reviewBadge.textContent = "Indisponible";
            state.textContent =
              "La vérification humaine n’est pas activée dans cet environnement.";
          } else {
            state.textContent = error.message;
          }
        }
      });

      save.addEventListener("click", async () => {
        save.disabled = true;
        select.disabled = true;
        save.textContent = "Enregistrement…";
        requestId ||= crypto.randomUUID();
        try {
          await readReview({
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({
              category: select.value,
              source_sha256: fingerprint,
              request_id: requestId
            })
          });
          if (!form.isConnected) return;
          state.textContent =
            "Votre vérification a été enregistrée.";
          savedCategory = select.value;
          reviewSummary.hidden = false;
          reviewSummary.textContent = "Votre catégorie : " +
            (categories[savedCategory] || "Indéterminé");
          requestId = null;
        } catch (error) {
          if (error.name !== "AbortError" && form.isConnected) {
            state.textContent = error.message;
          }
        } finally {
          if (form.isConnected) {
            select.disabled = false;
            syncReview();
          }
        }
      });
    }

  }


  // SCRUM39_NLP_REQUESTS_V1
  function renderNlpAction(data, activeController) {
    const panel = byId("log-nlp-panel");
    byId("nlp-request-controls")?.remove();
    if (
      !panel || data.analysis_available !== true
      || data.document.loganalyzer?.nlp
    ) return;
    const controls = document.createElement("div");
    controls.id = "nlp-request-controls";
    const state = document.createElement("p");
    state.setAttribute("aria-live", "polite");
    const analyze = document.createElement("button");
    analyze.type = "button";
    analyze.className = "button button-outline";
    analyze.textContent = "Analyser ce message";
    analyze.disabled = true;
    controls.append(state, analyze);
    panel.append(controls);
    const parameters = new URLSearchParams({index: data.index});
    const endpoint = `/api/v1/logs/${encodeURIComponent(data.id)}/analysis?${parameters}`;
    const live = () => controller === activeController && dialog.open && controls.isConnected;
    let timer;
    const stop = () => clearTimeout(timer);
    activeController.signal.addEventListener("abort", stop, {once: true});

    async function readJson(url, options = {}) {
      const response = await fetch(url, {
        ...options, signal: activeController.signal, cache: "no-store",
        headers: {Accept: "application/json", ...(options.headers || {})}
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error?.message || `Erreur HTTP ${response.status}`);
      return result;
    }
    async function refreshDocument() {
      const result = await readJson(`/api/v1/logs/${encodeURIComponent(data.id)}?${parameters}`);
      if (!live()) return;
      content.textContent = JSON.stringify(result.document, null, 2);
      renderSummary(result.document);
      renderNlp(result.document, result.index);
    }
    async function poll() {
      if (!live()) return;
      try {
        const job = await readJson(endpoint);
        if (!live()) return;
        const busy = job.status === "queued" || job.status === "running";
        analyze.disabled = busy;
        const labels = {
          queued: "À analyser — demande enregistrée.",
          running: "En cours — analyse du message.",
          completed: "Analysé — résultat disponible.",
          error: "Erreur — vous pouvez relancer l’analyse.",
          not_requested: data.document.loganalyzer?.nlp
            ? "Analysé — analyse déjà présente." : "À analyser — aucune demande envoyée."
        };
        state.textContent = labels[job.status] || "État du traitement inconnu.";
        if (job.status === "completed") await refreshDocument();
        if (live() && busy) timer = setTimeout(poll, 2000);
      } catch (error) {
        if (error.name === "AbortError" || !live()) return;
        state.textContent = error.message;
        analyze.disabled = false;
      }
    }
    analyze.addEventListener("click", async () => {
      stop();
      analyze.disabled = true;
      state.textContent = "Envoi de la demande…";
      try {
        await readJson(endpoint, {method: "POST",
          headers: {"Content-Type": "application/json"}, body: "{}"});
        await poll();
      } catch (error) {
        if (error.name === "AbortError" || !live()) return;
        state.textContent = error.message;
        analyze.disabled = false;
      }
    });
    void poll();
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

    byId("nlp-request-controls")?.remove();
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
      renderNlp(data.document, data.index);
      renderNlpAction(data, activeController);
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
