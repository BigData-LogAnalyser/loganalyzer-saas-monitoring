(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const originalTitle = document.title;
  let ws, retryTimer, retries = 0, generation = 0, cursor = "", paused = false;
  let buffer = [], latestSnapshot = null, overwritten = 0, alertCount = 0, lastAlert = 0;
  let offset = null, clockRtt = null, lastPing = 0, lastFrame = Date.now(), audio = null;
  let chartRun = null, chartTick = 0, dirty = false;
  const seen = new Set();
  const chart = new Chart($("live-chart"), {
    type: "line", data: { labels: [], datasets: [
      {label: "Logs / seconde", data: [], borderColor: "#1268ed", tension: .25, pointRadius: 0, yAxisID: "y"},
      {label: "Erreurs / minute", data: [], borderColor: "#c52e42", tension: .25, pointRadius: 0, yAxisID: "y1"}
    ]}, options: { responsive:true, maintainAspectRatio:false,
      animation: matchMedia("(prefers-reduced-motion: reduce)").matches ? false : { duration:250 },
      scales: {y:{beginAtZero:true,title:{display:true,text:"Logs/s"}},
        y1:{beginAtZero:true,position:"right",grid:{drawOnChartArea:false},title:{display:true,text:"Erreurs/min"}}}
    }
  });
  function tabBadge(count) {
    const canvas=document.createElement("canvas");canvas.width=64;canvas.height=64;
    const context=canvas.getContext("2d");if(!context)return;
    context.fillStyle="#203b5e";context.fillRect(0,0,64,64);
    context.fillStyle="white";context.font="bold 24px sans-serif";context.fillText("LA",10,42);
    if(count){context.fillStyle="#c52e42";context.beginPath();context.arc(47,16,17,0,Math.PI*2);context.fill();context.fillStyle="white";context.font="bold 17px sans-serif";context.textAlign="center";context.fillText(String(Math.min(count,99)),47,22);}
    let link=document.querySelector('link[rel="icon"]');
    if(!link){link=document.createElement("link");link.rel="icon";document.head.append(link);}
    link.href=canvas.toDataURL("image/png");
  }
  function notice(message) { $("notice").textContent = message; }
  function connection(label, state) { $("connection").textContent = label; $("connection").dataset.state = state; }
  function limit() { return Number($("limit").value); }
  function trim() {
    while (buffer.length > limit()) { const old = buffer.shift(); seen.delete(old.document.event.id); overwritten++; }
  }
  function renderRows() {
    const level = $("level").value, service = $("service").value;
    const rows = buffer.filter(({document:d}) => (!level || d.log.level === level) && (!service || d.service.name === service));
    const fragment = document.createDocumentFragment();
    for (const {document:doc, latency_index_observed_ms:latency} of rows) {
      const tr = document.createElement("tr");
      for (const value of [new Date(doc["@timestamp"]).toLocaleString("fr-FR",{timeZone:"Africa/Tunis"}), doc.log.level, doc.service.name, doc.message]) {
        const td = document.createElement("td"); td.textContent = value; tr.append(td);
      }
      tr.children[1].className = "live-level"; tr.children[1].dataset.level = doc.log.level;
      const td = document.createElement("td"), button = document.createElement("button");
      button.type = "button"; button.className = "button button-secondary"; button.textContent = "Voir";
      button.addEventListener("click", () => { $("detail-json").textContent = JSON.stringify({document:doc,latency_index_observed_ms:latency},null,2); $("detail").showModal(); });
      td.append(button); tr.append(td); fragment.append(tr);
    }
    $("rows").replaceChildren(fragment);
    $("buffer-status").textContent = `${rows.length} ligne(s) visible(s), ${buffer.length}/${limit()} conservée(s), ${overwritten} remplacée(s). ${paused ? "Affichage en pause." : "Réception en direct."}`;
    if ($("autoscroll").checked) $("tail").scrollTop = $("tail").scrollHeight;
  }
  const num = (v) => v == null ? "—" : String(v);
  function snapshot(value) {
    latestSnapshot = value;
    const sim = value.simulation, metrics = value.metrics;
    const active = ["starting","running","draining"].includes(sim.status);
    $("start").disabled = active || !value.worker_available || ws?.readyState !== WebSocket.OPEN;
    $("stop").disabled = !active || sim.status === "draining";
    for (const id of ["scenario","rate","duration"]) $(id).disabled = active;
    $("simulation-status").textContent = `${sim.message || "Aucune simulation active"} · ${value.viewers} onglet(s) live. ${value.worker_available ? "" : "Worker indisponible."}`;
    if (paused) return;
    for (const [id,key] of [["logs-rate","logs_per_second"],["errors-rate","errors_per_minute"],["requests","active_requests"],["users","connected_users"]]) $(id).textContent = num(metrics[key]);
    $("totals").textContent = `${num(metrics.indexed)} événements confirmés · ${num(sim.sent)} envoyés · ${num(metrics.unconfirmed)} non confirmés. ${metrics.complete === false ? "Métriques potentiellement incomplètes." : ""}`;
    $("latency").textContent = `Génération → indexation observée : P50 ${num(metrics.latency_p50_ms)} ms · P95 ${num(metrics.latency_p95_ms)} ms · maximum ${num(metrics.latency_max_ms)} ms. ${num(metrics.below_target)}/${num(metrics.latency_samples)} mesures < 1 000 ms (fenêtre de 1 000 mesures maximum).`;
    if (sim.stream_id !== chartRun) { chartRun=sim.stream_id; chart.data.labels=[]; chart.data.datasets.forEach(d=>d.data=[]); }
    const tick = Math.floor(value.server_time_ms/1000);
    if (tick !== chartTick && metrics.indexed != null) {
      chartTick=tick; chart.data.labels.push(new Date(value.server_time_ms).toLocaleTimeString("fr-FR",{timeZone:"Africa/Tunis"}));
      chart.data.datasets[0].data.push(metrics.logs_per_second); chart.data.datasets[1].data.push(metrics.errors_per_minute);
      if (chart.data.labels.length>60) { chart.data.labels.shift(); chart.data.datasets.forEach(d=>d.data.shift()); }
      chart.update();
    }
  }
  function alertFor(value) {
    const d=value.document;
    const error=["ERROR","CRITICAL"].includes(d.log.level);
    const slow=d.event.dataset==="saas.http" && d.event.duration>3000000000;
    if (value.replayed || paused || (!error && !slow)) return;
    alertCount++; $("alerts").textContent=`${alertCount} alerte(s) reçue(s)`;
    if(document.hidden) {document.title=`(${Math.min(alertCount,999)}) ${originalTitle}`;tabBadge(alertCount);}
    if(Date.now()-lastAlert<5000) return;
    lastAlert=Date.now();
    $("live-topbar").classList.remove("live-flash"); requestAnimationFrame(()=>$("live-topbar").classList.add("live-flash"));
    if("Notification" in window && Notification.permission==="granted") {
      try { new Notification(slow?"Requête HTTP lente":"Erreur SaaS",{body:`${d.service.name} : ${d.message.slice(0,180)}`,tag:"loganalyzer-live"}); } catch (_) { /* Le navigateur peut bloquer la notification. */ }
    }
    if ($("sound").checked && audio?.state === "running") {
      const tone=audio.createOscillator(),gain=audio.createGain(); tone.connect(gain);gain.connect(audio.destination); gain.gain.value=.04;tone.frequency.value=660;tone.start();tone.stop(audio.currentTime+.12);
    }
  }
  function connect() {
    clearTimeout(retryTimer); const id=++generation;
    if(ws) { ws.onclose=null; ws.close(); }
    connection("Connexion…", "connecting");
    ws=new WebSocket(`${location.protocol==="https:"?"wss":"ws"}://${location.host}/ws/live${cursor?`?after=${encodeURIComponent(cursor)}`:""}`);
    ws.onopen=()=>{if(id!==generation)return;retries=0;lastFrame=Date.now();connection("Connecté", "open");lastPing=Date.now();ws.send(JSON.stringify({type:"ping",client_ms:lastPing}));};
    ws.onmessage=({data})=>{
      if(id!==generation)return; lastFrame=Date.now();
      let value;try{value=JSON.parse(data);}catch(_){notice("Message live illisible.");return;}
      if(value.type==="snapshot") snapshot(value);
      else if(value.type==="pong") {
        const end=Date.now(),rtt=end-value.client_ms;
        if(clockRtt===null || rtt<clockRtt){clockRtt=rtt;offset=value.server_ms-(value.client_ms+end)/2;}
      } else if(value.type==="log") {
        cursor=value.cursor;
        if(seen.has(value.document.event.id))return;
        seen.add(value.document.event.id); buffer.push(value);trim();dirty=true;
        alertFor(value);
        if(!paused && !value.replayed && offset!==null) {
          const estimate=Math.max(0,Date.now()+offset-Date.parse(value.generated_at));
          $("display-latency").textContent=`Dernier événement reçu : génération → réception navigateur ≈ ${estimate.toFixed(0)} ms (synchronisation estimée, demi-aller-retour ${Math.ceil(clockRtt/2)} ms). Le rendu visuel n’est pas chronométré ici.`;
        }
      } else if(value.type==="gap") notice(value.message);
      else if(value.type==="error") notice(value.message);
    };
    ws.onclose=()=>{if(id!==generation)return;connection("Déconnecté · reconnexion…","closed");$("start").disabled=true;$("stop").disabled=true;
      retryTimer=setTimeout(connect,Math.min(15000,1000*2**Math.min(retries++,4))+Math.random()*300);};
    ws.onerror=()=>ws.close();
  }
  async function command(path,body) {
    const response=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    const value=await response.json(); if(!response.ok) throw new Error(value.error?.message || "Commande refusée");return value;
  }
  $("simulation").addEventListener("submit",async(event)=>{event.preventDefault();$("start").disabled=true;
    try {await command("/api/v1/live/start",{rate:Number($("rate").value),duration:Number($("duration").value),scenario:$("scenario").value});notice("Démarrage demandé.");}
    catch(e){notice(e.message);if(latestSnapshot)snapshot(latestSnapshot);}
  });
  $("stop").addEventListener("click",async()=>{try{await command("/api/v1/live/stop",{});notice("Arrêt demandé : fin des cycles et confirmation des événements en cours.");}catch(e){notice(e.message);}});
  $("pause").addEventListener("click",()=>{paused=!paused;$("pause").textContent=paused?"Reprendre l’affichage":"Mettre en pause";$("pause").setAttribute("aria-pressed",String(paused));if(!paused){if(latestSnapshot)snapshot(latestSnapshot);renderRows();}else{$("buffer-status").textContent="Affichage figé ; réception et indexation continuent dans le buffer limité.";}});
  $("clear").addEventListener("click",()=>{buffer=[];seen.clear();overwritten=0;renderRows();});
  for(const id of ["level","service","limit"])$(id).addEventListener("change",()=>{trim();if(!paused)renderRows();});
  $("close-detail").addEventListener("click",()=>$("detail").close());
  $("reconnect").addEventListener("click",connect);
  $("desktop").addEventListener("click",async()=>{
    if(!("Notification" in window)){notice("Notifications non prises en charge.");return;}
    try{const permission=await Notification.requestPermission();notice(permission==="granted"?"Notifications desktop activées.":"Notifications desktop non autorisées ; alertes visuelles conservées.");}catch(_){notice("Notifications non disponibles dans ce navigateur.");}
  });
  $("sound").addEventListener("change",async()=>{if($("sound").checked){try{audio ||= new(window.AudioContext||window.webkitAudioContext)();await audio.resume();}catch(_){$("sound").checked=false;notice("Son indisponible.");}}});
  document.addEventListener("visibilitychange",()=>{if(!document.hidden){document.title=originalTitle;alertCount=0;tabBadge(0);$("alerts").textContent="0 alerte non lue";}});
  setInterval(()=>{if(!paused && dirty){renderRows();dirty=false;}},200);
  // Surveillance locale de la socket ; aucune recherche HTTP périodique.
  setInterval(()=>{if(ws?.readyState===WebSocket.OPEN){if(Date.now()-lastFrame>12000){ws.close();return;}if(Date.now()-lastPing>5000){lastPing=Date.now();ws.send(JSON.stringify({type:"ping",client_ms:lastPing}));}}},1000);
  window.addEventListener("pagehide",()=>{generation++;clearTimeout(retryTimer);ws?.close();});
  window.addEventListener("pageshow",(event)=>{if(event.persisted)connect();});
  tabBadge(0);renderRows();connect();
})();
