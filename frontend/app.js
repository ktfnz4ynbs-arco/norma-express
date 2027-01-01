"use strict";

const $ = (s) => document.querySelector(s);

// Mappa url -> {n, source} per numerare le fonti e collegare le citazioni.
let sourceIndex = new Map();

function buildIndex(hits) {
  const map = new Map();
  (hits || []).forEach((h, i) => {
    if (!map.has(h.url)) map.set(h.url, { n: map.size + 1, source: h.source });
  });
  return map;
}

/* Rende una sintesi segmentata con citazioni cliccabili [n] verso la fonte.
   Ogni passaggio è così verificabile aprendo la fonte da cui è estratto. */
function renderSegments(segments, index) {
  if (!segments || !segments.length) return "";
  return segments.map((seg) => {
    const info = index.get(seg.url);
    const label = info ? `[${info.n}]` : (seg.source || "fonte");
    return `${esc(seg.text)}<a class="cite" href="${esc(seg.url)}" target="_blank" rel="noopener" title="Verifica sulla fonte: ${esc(seg.source)}">${esc(label)}</a>`;
  }).join(" ");
}

// --- Mode toggle ---
const tabs = document.querySelectorAll(".mode-toggle button");
const formFree = $("#form-free");
const formStruct = $("#form-struct");

tabs.forEach((t) => {
  t.addEventListener("click", () => {
    tabs.forEach((x) => { x.classList.remove("active"); x.setAttribute("aria-pressed", "false"); });
    t.classList.add("active"); t.setAttribute("aria-pressed", "true");
    const free = t.dataset.mode === "free";
    formFree.classList.toggle("hidden", !free);
    formStruct.classList.toggle("hidden", free);
  });
});

// Example chips
document.querySelectorAll(".chip").forEach((c) => {
  c.addEventListener("click", () => {
    $("#q").value = c.dataset.ex;
    formFree.requestSubmit();
  });
});

// --- Context switch: Ricerca norma / Fonti istituzionali ---
const resultsIstEl = () => $("#results-ist");
document.querySelectorAll(".ctx-tab").forEach((t) => {
  t.addEventListener("click", () => {
    document.querySelectorAll(".ctx-tab").forEach((x) => {
      x.classList.remove("active"); x.setAttribute("aria-pressed", "false");
    });
    t.classList.add("active"); t.setAttribute("aria-pressed", "true");
    const ctx = t.dataset.ctx;
    $("#panel-norma").classList.toggle("hidden", ctx !== "norma");
    $("#panel-ist").classList.toggle("hidden", ctx !== "ist");
    $("#panel-atti").classList.toggle("hidden", ctx !== "atti");
    document.body.classList.toggle("ctx-atti", ctx === "atti");
    $("#results-atti").hidden = ctx !== "atti";     // la bozza aperta resta com'era
    // nascondi i risultati dell'altro contesto
    resultsEl.hidden = true;
    $("#results-ist").hidden = true;
    statusEl.classList.add("hidden");
  });
});

$("#form-ist").addEventListener("submit", (e) => {
  e.preventDefault();
  const q = $("#qi").value.trim();
  if (q) runIstituzionali(q);
});

// --- Submit handlers ---
formFree.addEventListener("submit", (e) => {
  e.preventDefault();
  const q = $("#q").value.trim();
  if (!q) return;
  runSearch({ query: q });
});

formStruct.addEventListener("submit", (e) => {
  e.preventDefault();
  const payload = {
    tipo: $("#tipo").value,
    numero: $("#numero").value.trim(),
    anno: $("#anno").value.trim(),
    articolo: $("#art").value.trim(),
  };
  if (!payload.numero || !payload.anno) {
    showStatus('<span class="error-box">Inserisci almeno numero e anno dell\'atto.</span>', true);
    return;
  }
  runSearch(payload);
});

// --- Core ---
const statusEl = $("#status");
const resultsEl = $("#results");

/* Chi ha chiesto meno movimento al sistema lo ottiene anche qui: lo
   scorrimento "smooth" restava morbido comunque, perche' era scritto nel
   codice e non nel foglio di stile. */
const menoMovimento = () => {
  try { return window.matchMedia("(prefers-reduced-motion: reduce)").matches; }
  catch (e) { return false; }
};
const portaInVista = (el) => {
  if (!el) return;
  if (window.AttiPonte && AttiPonte.scorri(el)) return;   // in Astrea scorre la pagina che ospita
  el.scrollIntoView({ behavior: menoMovimento() ? "auto" : "smooth", block: "start" });
};
/* La dissolvenza segnala che e' arrivato qualcosa di nuovo, quindi va rimessa
   a ogni ricerca: la classe si toglie a fine animazione. */
const segnalaArrivo = (el) => {
  if (!el || menoMovimento()) return;
  el.classList.remove("appena-arrivati");
  void el.offsetWidth;                       // forza il riavvio dell'animazione
  el.classList.add("appena-arrivati");
  el.addEventListener("animationend", () => el.classList.remove("appena-arrivati"), { once: true });
};
let currentLabel = "";

// Approfondimento: domande sull'argomento
$("#form-domanda").addEventListener("submit", (e) => {
  e.preventDefault();
  const d = $("#domanda").value.trim();
  if (d) askQuestion(d);
});

function showStatus(html, isError) {
  statusEl.innerHTML = html;
  statusEl.classList.remove("hidden");
  if (isError) resultsEl.hidden = true;
}

/* SEO/condivisione: l'URL riflette la ricerca (?q=...), cosi' e' copiabile e
   ricaricabile; il titolo della scheda riporta la norma trovata. */
const BASE_TITLE = document.title;
function urlRicerca(q) {
  const u = new URL(location.href);
  u.pathname = "/";   // da una pagina articolo, una nuova ricerca torna alla SPA
  u.hash = "";
  u.searchParams.set("q", q);
  return u.pathname + u.search;
}

/* Ogni ricerca e' un passo della cronologia, cosi' Indietro riporta alla precedente.
   Si sostituisce invece di aggiungere quando la ricerca viene dall'indirizzo stesso
   (?q=... all'apertura) e in embed, dove i passi finirebbero nella pagina ospite. */
const indirizzo = () => location.pathname + location.search;
let ultimoIndirizzo = indirizzo();
let daIndirizzo = false;
function syncUrl(url) {
  try {
    if (url !== indirizzo()) {
      const sostituisci = daIndirizzo || document.body.classList.contains("embed");
      history[sostituisci ? "replaceState" : "pushState"](null, "", url);
    }
  } catch (_) { /* history non disponibile: nessun problema */ }
  daIndirizzo = false;
  ultimoIndirizzo = indirizzo();
}
// Ogni indirizzo sa gia' ricostruire la sua vista (pagina articolo o ?q=): basta caricarlo.
window.addEventListener("popstate", () => {
  if (indirizzo() !== ultimoIndirizzo) location.reload();
});

/* `iniziale` = risposta di /api/articolo gia' resa dal server (pagina articolo
   /codice-civile/art-2043): niente seconda richiesta a Normattiva, si parte dalla fase 2. */
/* Numero della ricerca in corso: una risposta in ritardo di una ricerca vecchia non deve
   MAI sovrascrivere quella nuova (mostrerebbe un articolo e le fonti di un altro). */
let searchSeq = 0;

function postJson(url, payload) {
  return fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }).then((r) => r.json());
}

async function runSearch(payload, iniziale) {
  if (iniziale) return mostraRisultati(payload, iniziale);
  const seq = ++searchSeq;
  document.querySelectorAll(".solo-pagina").forEach((el) => el.remove());
  const url = urlRicerca(payload.query || [payload.articolo && `art ${payload.articolo}`,
    payload.tipo, payload.numero && payload.anno && `${payload.numero}/${payload.anno}`]
    .filter(Boolean).join(" "));
  resultsEl.hidden = true;
  $("#results-ist").hidden = true;
  showStatus('<span class="spinner" aria-hidden="true"></span>Ricerca su Normattiva…');
  setBusy(true);
  try {
    // Le fonti partono SUBITO, in parallelo all'articolo (non servono al loro avvio:
    // l'etichetta si ricava dalla query, senza rete). Cosi' il tempo totale e' quello
    // della piu' lenta, non la SOMMA delle due. L'ORDINE a schermo non cambia: prima
    // l'articolo (vincolo utente), le fonti si mostrano dopo che l'articolo e' reso.
    const fontiPromise = postJson("/api/fonti", payload);
    fontiPromise.catch(() => {});   // se la ricerca viene scartata, nessun errore "orfano"

    // FASE 1 — prima di tutto: l'articolo preciso della norma
    const art = await postJson("/api/articolo", payload);
    if (seq !== searchSeq) return;
    // Ricerca di puro riferimento ("art 2043 cc"): l'URL diventa quello della pagina
    // dell'articolo, condivisibile e con il testo gia' nell'HTML. Non in embed.
    syncUrl((!document.body.classList.contains("embed") && art.url_condivisibile) || url);
    if (!art.ok) {
      showStatus(`<span class="error-box">${esc(art.error || "Errore nella ricerca.")}</span>`, true);
      return;
    }
    if (art.mode === "index") {
      renderIndex(art.index);
    } else {
      renderArticle(art.article);
    }
    document.title = art.label ? `${art.label} — Norma Express` : BASE_TITLE;
    await mostraRisultati(payload, art, true, fontiPromise, seq);
  } catch (err) {
    if (seq === searchSeq) {
      showStatus('<span class="error-box">Impossibile contattare il server. Riprova.</span>', true);
    }
  } finally {
    if (seq === searchSeq) setBusy(false);
  }
}

async function mostraRisultati(payload, art, scroll, fontiPromise, seq) {
  try {
    if (!scroll && art.article) renderVigenza(art.article);   // pagina: il resto e' gia' nell'HTML
    currentLabel = art.label || "";
    if (window.AttiUI) AttiUI.collegati(payload.query || "", currentLabel);
    caricaGiuriDb(payload, seq);     // indipendente: non aspetta ne' blocca le fonti web
    $("#sintesi-body").innerHTML =
      '<div class="digest"><div class="digest-unified provisional"><span class="spinner" aria-hidden="true"></span>Sto sintetizzando interpretazione e giurisprudenza…</div>' +
      '<p class="verify-cap" hidden>Ogni passaggio riporta la fonte <strong>[n]</strong>: clicca per verificarlo.</p></div>';
    $("#massime-body").innerHTML = "";
    $("#fonti-body").innerHTML = '<p class="empty-note loading-note"><span class="spinner" aria-hidden="true"></span>Cerco le fonti gratuite…</p>';
    $("#banche-links").innerHTML = "";
    renderBancheBlocchi(null);      // mai i risultati della norma precedente sotto quella nuova
    renderStatoRicerca(null);
    $("#card-genesi").classList.add("hidden");
    $("#domanda-risposta").innerHTML = "";
    $("#disclaimer").textContent = "";
    statusEl.classList.add("hidden");
    resultsEl.hidden = false;
    document.body.classList.add("has-results");
    segnalaArrivo(resultsEl);
    if (scroll) portaInVista(resultsEl);

    // FASE 2 — le fonti (interpretazione + giurisprudenza), elenco combinato
    const fonti = await (fontiPromise || postJson("/api/fonti", payload));
    if (seq !== undefined && seq !== searchSeq) return;   // ricerca superata da una piu' recente
    if (!fonti.ok) throw new Error(fonti.error || "fonti non disponibili");
    const interp = fonti.interpretazioni || [];
    const giuri = fonti.giurisprudenza || [];
    const combined = dedupeByUrl([...interp, ...giuri]);
    renderFonti(combined, fonti.stato_fonti);
    renderBanche(fonti.banche_dati);
    renderStatoRicerca(fonti.ricerca);
    renderBancheBlocchi(fonti.banche_dati_risultati);
    preparaGenesi(fonti.genesi, payload);
    $("#disclaimer").textContent = fonti.disclaimer ||
      "Sintesi e fonti provengono da ricerche web su fonti gratuite e vanno verificate. Il testo dell'articolo è tratto da Normattiva. Non costituisce parere legale.";

    // FASE 3 — la sintesi unica (interpretazione + giurisprudenza)
    loadSintesi(interp.map((h) => h.url), giuri.map((h) => h.url), fonti.stato_fonti);
  } catch (err) {
    if (seq !== undefined && seq !== searchSeq) return;
    fillSintesi("", 0, {}, "errore");
    $("#fonti-body").innerHTML = '<p class="empty-note">Fonti non disponibili al momento. Riprova.</p>';
  }
}

function dedupeByUrl(hits) {
  const seen = new Set();
  return hits.filter((h) => !seen.has(h.url) && seen.add(h.url));
}

function setBusy(b) {
  document.querySelectorAll(".go").forEach((x) => (x.disabled = b));
}

/* ---- Fonti istituzionali: GU, Parlamento, Regionale (contesto separato) ---- */
async function runIstituzionali(query) {
  resultsEl.hidden = true;
  $("#results-ist").hidden = true;
  showStatus('<span class="spinner" aria-hidden="true"></span>Cerco su Gazzetta Ufficiale, Parlamento e portali regionali…');
  setBusy(true);
  try {
    const res = await fetch("/api/istituzionali", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query }),
    });
    const d = await res.json();
    if (!d.ok) {
      showStatus(`<span class="error-box">${esc(d.error || "Errore nella ricerca.")}</span>`, true);
      return;
    }
    renderStatoRicerca(d.ricerca, "#stato-ricerca-ist");
    fillIst("#gu-body", d.gazzetta);
    fillIst("#parl-body", d.parlamento);
    fillIst("#reg-body", d.regionale);
    $("#disclaimer-ist").textContent = d.disclaimer || "";
    statusEl.classList.add("hidden");
    $("#results-ist").hidden = false;
    document.body.classList.add("has-results");
    segnalaArrivo($("#results-ist"));
    portaInVista($("#results-ist"));
  } catch (err) {
    showStatus('<span class="error-box">Impossibile contattare il server. Riprova.</span>', true);
  } finally {
    setBusy(false);
  }
}

function fillIst(sel, ctx) {
  const box = $(sel);
  const results = (ctx && ctx.results) || [];
  const portali = (ctx && ctx.portali) || [];
  const list = results.length
    ? `<ul class="ist-list">${results.map((h) => {
        const snip = h.snippet ? `<p class="ist-snip">${esc(h.snippet)}</p>` : "";
        return `<li>
          <a href="${esc(h.url)}" target="_blank" rel="noopener">${esc(h.title)}</a>
          ${snip}
          <span class="fonte-dom">${esc(h.source)}</span>
        </li>`;
      }).join("")}</ul>`
    : notaVuoto(ctx && ctx.stato, "Nessun risultato trovato per questa fonte. Prova con altre parole chiave o apri il portale ufficiale.");
  const portalLinks = portali.map((p) =>
    `<a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.name)} →</a>`
  ).join("");
  box.innerHTML = list +
    `<div class="ist-portali"><span class="ist-portali-label">Portale ufficiale:</span>${portalLinks}</div>`;
}

/* Una sola sintesi estrattiva (interpretazione + giurisprudenza) + massime. */
async function loadSintesi(interp_urls, giuri_urls, stato) {
  if (!interp_urls.length && !giuri_urls.length) {
    fillSintesi("", 0, {}, stato);
    return;
  }
  try {
    const res = await fetch("/api/riassunti", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: currentLabel, interp_urls, giuri_urls }),
    });
    const enr = await res.json();
    fillSintesi(enr.sintesi, interp_urls.length + giuri_urls.length, enr.brocardi || {});
  } catch (err) {
    fillSintesi("", interp_urls.length + giuri_urls.length, {});
  }
}

function fillSintesi(sintesi, hasSources, brocardi, stato) {
  const box = document.querySelector("#sintesi-body .digest-unified");
  if (box) {
    box.classList.remove("provisional");
    const html = renderSegments(sintesi, sourceIndex);
    if (html) {
      box.innerHTML = html;
      const cap = document.querySelector("#sintesi-body .verify-cap");
      if (cap) cap.hidden = false;
    } else if (hasSources) {
      box.innerHTML = '<span class="digest-note">Sintesi automatica non disponibile per questa ricerca. Consulta le fonti qui sotto o fai una domanda.</span>';
    } else {
      box.innerHTML = `<span class="digest-note">${VUOTO[stato]
        ? "Sintesi non disponibile: non è stato possibile consultare le fonti."
        : "Nessuna fonte trovata per la sintesi."}</span>`;
    }
  }
  const bro = brocardi || {};
  if (bro.massime && bro.massime.length && !giuriDbOk) {
    const blocks = bro.massime.map((m) => `
      <div class="massima">
        <span class="massima-ref">${esc(m.ref || "Massima")}</span>
        <p>${esc(m.text)}</p>
        <a class="sum-link" href="${esc(bro.massime_url)}" target="_blank" rel="noopener">Testo integrale e altre massime →</a>
      </div>`).join("");
    $("#massime-body").innerHTML =
      `<p class="block-title massime-title">Massime della Cassazione</p>${blocks}`;
  }
}

function renderFonti(hits, stato) {
  const box = $("#fonti-body");
  sourceIndex = buildIndex(hits);
  if (!hits || !hits.length) {
    box.innerHTML = notaVuoto(stato, "Nessuna fonte gratuita trovata. Usa le ricerche qui sotto.");
    return;
  }
  const items = hits.map((h) => {
    const n = sourceIndex.get(h.url)?.n;
    const verified = h.trusted ? ' <span class="verified">· fonte gratuita</span>' : "";
    return `<li id="fonte-${n}">
      <span class="fonte-n">[${n}]</span>
      <span class="fonte-main">
        <a href="${esc(h.url)}" target="_blank" rel="noopener">${esc(h.title)}</a>
        <span class="fonte-dom">${esc(h.source)}${verified}</span>
      </span>
    </li>`;
  }).join("");
  box.innerHTML = `<ul class="fonti-list numbered">${items}</ul>`;
}

/* Divide al primo " — ": prima il riferimento, poi la rubrica in grassetto.
   Senza trattino il titolo resta com'e'. */
function titoloConRubrica(titolo) {
  const i = titolo.indexOf(" — ");
  if (i < 0) return esc(titolo);
  return `${esc(titolo.slice(0, i))} — <strong>${esc(titolo.slice(i + 3))}</strong>`;
}

function renderArticle(a) {
  $("#card-index").classList.add("hidden");
  const card = $("#card-article");
  if (!a) { card.classList.add("hidden"); return; }
  card.classList.remove("hidden");

  const title = a.article_heading || a.query_label || a.act_title || "Articolo";
  /* "Art. 2043 — Risarcimento per fatto illecito": il numero serve a trovarlo,
     la rubrica a capire di cosa parla. In grassetto solo la seconda, cosi' si
     distinguono a colpo d'occhio. textContent del titolo resta il testo intero,
     quindi "Copia citazione" non cambia. */
  $("#art-title").innerHTML = titoloConRubrica(title);

  const meta = [];
  if (a.act_title) meta.push(metaItem("Atto", a.act_title));
  if (a.in_force_from) meta.push(metaItem("In vigore dal", a.in_force_from));
  if (a.versions > 1) meta.push(metaItem("Versioni dell'articolo", `${a.versions} (vigente: ultima)`));
  if (a.abrogato) meta.push('<span class="m-item m-abrogato">⚠ Articolo abrogato</span>');
  // Provenienza dichiarata: da dove viene il testo e QUANDO e' stato verificato.
  const prov = a.provenienza;
  if (prov && prov.verificato_il) {
    const quando = new Date(prov.verificato_il).toLocaleString("it-IT",
      { dateStyle: "short", timeStyle: "short" });
    meta.push(metaItem("Fonte", `${prov.fonte || "Normattiva"} · verificato il ${quando}`));
    if (prov.copia_non_aggiornata) {
      meta.push('<span class="m-item m-abrogato">⚠ Normattiva non risponde: questa è una copia non aggiornata, verifica sul link ufficiale</span>');
    }
  }
  $("#art-meta").innerHTML = meta.join("");

  const body = $("#art-body");
  if (a.ok && a.text) {
    /* La rubrica arriva dal server com'e' scritta nel testo: cambia solo il peso,
       textContent resta identico (copia, stampa, modelli di atto). */
    const rub = a.rubrica_testo || "";
    const i = rub ? a.text.indexOf(rub) : -1;
    if (i < 0) body.textContent = a.text;
    else body.innerHTML = esc(a.text.slice(0, i)) + "<strong>" + esc(rub) + "</strong>" + esc(a.text.slice(i + rub.length));
    body.classList.remove("empty-note");
  } else {
    body.classList.add("empty-note");
    body.textContent = a.error || "Testo non disponibile. Apri l'atto su Normattiva.";
  }

  const up = $("#art-updates");
  if (a.updates && a.updates.length) {
    up.innerHTML = "<strong>Aggiornamenti:</strong><ul>" +
      a.updates.map((u) => `<li>${esc(u)}</li>`).join("") + "</ul>";
    up.classList.remove("hidden");
  } else {
    up.classList.add("hidden");
  }

  // Il QUANDO e' nella riga "Fonte · verificato il" (provenienza); qui il valore legale.
  const fonte = $("#art-fonte");
  if (fonte) {
    if (a.ok && a.text) {
      fonte.textContent = "Fa fede la pubblicazione nella Gazzetta Ufficiale.";
      fonte.classList.remove("hidden");
    } else fonte.classList.add("hidden");
  }

  const link = $("#art-link");
  if (a.permalink) { link.href = a.permalink; link.classList.remove("hidden"); }
  else link.classList.add("hidden");
  const copia = $("#art-copia");
  if (copia) copia.classList.toggle("hidden", !(a.ok && a.text));
  $("#art-copia-esito").textContent = "";

  renderVigenza(a);
}

/* Multivigenza: apre il testo dell'articolo a una data storica su Normattiva. */
function renderVigenza(a) {
  const box = $("#art-vigenza");
  if (!box) return;
  if (!a.permalink) { box.innerHTML = ""; return; }
  const base = a.permalink.split("!vig=")[0];
  const preset = a.vigenza || "";
  box.innerHTML = `
    <label class="vig-label" for="vig-date">Testo a una data (multivigenza):</label>
    <input type="date" id="vig-date" class="vig-date" value="${esc(preset)}" max="${new Date().toISOString().slice(0,10)}" />
    <button type="button" id="vig-go" class="vig-go">Apri versione storica →</button>`;
  const openHist = () => {
    const d = $("#vig-date").value;
    if (d) window.open(base + "!vig=" + d, "_blank", "noopener");
  };
  $("#vig-go").addEventListener("click", openHist);
  if (preset) {
    box.insertAdjacentHTML("beforeend",
      `<p class="vig-note">Nella tua ricerca hai indicato una data: il testo qui sopra è quello <strong>vigente oggi</strong>; apri la versione al ${esc(preset)} per il testo storico.</p>`);
  }
}

function metaItem(label, val) {
  return `<span class="m-item">${esc(label)}: <strong>${esc(val)}</strong></span>`;
}

/* Indice della legge: partizioni + voci-articolo cliccabili (navigazione). */
function renderIndex(idx) {
  $("#card-article").classList.add("hidden");
  const card = $("#card-index");
  card.classList.remove("hidden");

  $("#index-title").textContent =
    `${idx.act_title || "Indice della legge"} · ${idx.total} articoli`;

  const groups = (idx.groups || []).map((g) => {
    // Link veri quando l'atto ha pagine (seguibili, apribili in una nuova scheda);
    // il clic normale resta nella ricerca, senza ricaricare la pagina.
    const chips = g.articles.map((a) => a.url
      ? `<a class="voce" href="${esc(a.url)}" data-q="${esc(a.q)}">Art. ${esc(a.num)}</a>`
      : `<button type="button" class="voce" data-q="${esc(a.q)}">Art. ${esc(a.num)}</button>`
    ).join("");
    const head = g.partition
      ? `<p class="index-part">${esc(g.partition)}</p>` : "";
    return `<div class="index-group">${head}<div class="voci">${chips}</div></div>`;
  }).join("");
  $("#index-body").innerHTML = groups;

  const link = $("#index-link");
  if (idx.permalink) { link.href = idx.permalink; link.classList.remove("hidden"); }
  else link.classList.add("hidden");

  // click su una voce -> apre quell'articolo
  $("#index-body").querySelectorAll(".voce").forEach((b) => {
    b.addEventListener("click", (ev) => {
      if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.button === 1) return;  // nuova scheda
      ev.preventDefault();
      const q = b.dataset.q;
      $("#q").value = q;
      // torna alla modalità libera e cerca
      const freeTab = document.querySelector('.mode-toggle [data-mode="free"]');
      if (freeTab) freeTab.click();
      $("#form-free").requestSubmit();
    });
  });
}

/* Approfondimento: risposta ESTRATTIVA a una domanda + rimando alle fonti. */
async function askQuestion(domanda) {
  const box = $("#domanda-risposta");
  box.innerHTML = '<div class="risposta"><p class="digest-unified provisional"><span class="spinner" aria-hidden="true"></span>Cerco la risposta nelle fonti…</p></div>';
  document.querySelectorAll("#form-domanda .go").forEach((b) => (b.disabled = true));
  try {
    const res = await fetch("/api/domanda", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: currentLabel, domanda }),
    });
    const d = await res.json();
    if (!d.ok) {
      box.innerHTML = `<p class="empty-note">${esc(d.error || "Riprova.")}</p>`;
      return;
    }
    const idx = buildIndex(d.fonti);
    const fonti = (d.fonti || []).map((h) => {
      const n = idx.get(h.url)?.n;
      return `<li id="dfonte-${n}"><span class="fonte-n">[${n}]</span>
        <span class="fonte-main"><a href="${esc(h.url)}" target="_blank" rel="noopener">${esc(h.title)}</a>
        <span class="fonte-dom">${esc(h.source)}</span></span></li>`;
    }).join("");
    const html = renderSegments(d.risposta, idx);
    const risposta = html
      ? `<div class="digest"><p class="block-title">Risposta dalle fonti</p><div class="digest-unified">${html}</div></div>`
      : notaVuoto(d.ricerca && d.ricerca.stato, fonti
        ? "Nessun passaggio pertinente. Prova a riformulare la domanda, o consulta le fonti qui sotto."
        : "Nessuna fonte per questa domanda. Prova a riformularla.");
    box.innerHTML = `<div class="risposta">
      <p class="domanda-eco">« ${esc(domanda)} »</p>
      ${risposta}
      ${fonti ? `<p class="block-title fonti-domanda-title">Fonti per approfondire</p><ul class="fonti-list numbered">${fonti}</ul>` : ""}
    </div>`;
  } catch (err) {
    box.innerHTML = '<p class="empty-note">Impossibile contattare il server. Riprova.</p>';
  } finally {
    document.querySelectorAll("#form-domanda .go").forEach((b) => (b.disabled = false));
  }
}

function renderBanche(links) {
  const box = $("#banche-links");
  if (!links || !links.length) { box.innerHTML = ""; return; }
  box.innerHTML = links.map((l) =>
    `<a href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.name)}</a>`
  ).join("");
}

/* Un blocco vuoto puo' voler dire due cose opposte: "ho guardato e non c'e'
   niente" oppure "non ho potuto guardare". Prima entrambe finivano nello
   stesso "Nessun risultato", e la seconda si leggeva come la prima: chi
   consulta ne ricavava che su quel punto non c'e' giurisprudenza. Ora il
   backend manda `stato` per ogni blocco e un riepilogo per la richiesta. */
const VUOTO = {
  bloccato: "Ricerca non eseguita: il motore ha rifiutato la richiesta.",
  errore: "Ricerca non eseguita: il motore non ha risposto.",
};
function notaVuoto(stato, testoNormale) {
  const muro = VUOTO[stato];
  return muro
    ? `<p class="empty-note empty-muro">${muro}</p>`
    : `<p class="empty-note">${testoNormale}</p>`;
}
/* Col muro, "0" accanto al nome della fonte si legge come "zero sentenze". */
function conta(b) {
  return VUOTO[b.stato] ? "&mdash;" : String((b.results || []).length);
}
/* Avviso unico in cima: se NESSUNA ricerca della richiesta e' andata a buon
   fine, il muro e' generale e va detto una volta, non blocco per blocco. */
function renderStatoRicerca(r, sel = "#stato-ricerca") {
  const box = $(sel);
  if (!box) return;
  const msg = r && r.messaggio;
  box.innerHTML = msg ? `<p class="avviso-muro">${esc(msg)}</p>` : "";
  box.hidden = !msg;
}

/* Un blocco per banca dati. Un blocco senza risultati NON sparisce: resta coi
   suoi link, cosi' l'utente ha comunque una via verificabile (e capisce che
   quella fonte e' stata interrogata, non dimenticata). */
function renderBancheBlocchi(blocchi) {
  const box = $("#banche-blocchi");
  if (!box) return;
  if (!blocchi || !blocchi.length) { box.innerHTML = ""; return; }
  box.innerHTML = blocchi.map((b) => {
    const voci = (b.results || []).map((h) => `
      <li><a href="${esc(h.url)}" target="_blank" rel="noopener">${esc(h.title)}</a>
      ${h.snippet ? `<span class="bd-snip">${esc(h.snippet)}</span>` : ""}</li>`).join("");
    const corpo = voci
      ? `<ul class="bd-list">${voci}</ul>`
      : notaVuoto(b.stato, "Nessun risultato diretto. Apri la ricerca sulla fonte.");
    const links = [
      `<a href="${esc(b.ricerca)}" target="_blank" rel="noopener">Cerca su questa fonte &rarr;</a>`,
      b.portale ? `<a href="${esc(b.portale.url)}" target="_blank" rel="noopener">${esc(b.portale.name)}</a>` : "",
    ].filter(Boolean).join("");
    return `<section class="bd-blocco">
      <h3 class="bd-nome">${esc(b.nome)} <span class="bd-conta">${conta(b)}</span></h3>
      ${corpo}<div class="bd-links">${links}</div></section>`;
  }).join("");
}

/* Contesto separato: non si apre ad ogni ricerca. Compare quando il backend
   segnala dei motivi (domanda sulla ratio, confronto col previgente, norma
   recente o stratificata); i lavori veri si caricano al clic. */
function preparaGenesi(genesi, payload) {
  const card = $("#card-genesi");
  const motivi = (genesi && genesi.motivi) || [];
  if (!card) return;
  $("#genesi-body").innerHTML = "";
  if (!motivi.length) { card.classList.add("hidden"); return; }
  card.classList.remove("hidden");
  $("#genesi-motivi").innerHTML =
    `<p class="genesi-perche">Per questa ricerca puo&#768; servire:</p><ul>` +
    motivi.map((m) => `<li>${esc(m)}</li>`).join("") + "</ul>";
  const btn = $("#genesi-apri");
  btn.hidden = false;
  btn.onclick = () => caricaGenesi(payload, btn);
}

async function caricaGenesi(payload, btn) {
  const body = $("#genesi-body");
  btn.disabled = true;
  body.innerHTML = '<p class="empty-note loading-note"><span class="spinner" aria-hidden="true"></span>Cerco gli atti parlamentari…</p>';
  try {
    const res = await fetch("/api/lavori", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const d = await res.json();
    if (!d.ok) { body.innerHTML = `<p class="empty-note">${esc(d.error || "Nessun risultato.")}</p>`; return; }
    const fasi = (d.fasi || []).map((f) => {
      const voci = (f.results || []).map((h) =>
        `<li><a href="${esc(h.url)}" target="_blank" rel="noopener">${esc(h.title)}</a></li>`).join("");
      return `<section class="bd-blocco">
        <h3 class="bd-nome">${esc(f.nome)} <span class="bd-conta">${conta(f)}</span></h3>
        <p class="bd-desc">${esc(f.descrizione)}</p>
        ${voci ? `<ul class="bd-list">${voci}</ul>`
               : notaVuoto(f.stato, "Nessun atto trovato per questa fase.")}
        <div class="bd-links"><a href="${esc(f.ricerca)}" target="_blank" rel="noopener">Cerca questa fase &rarr;</a></div>
      </section>`;
    }).join("");
    const portali = (d.portali || []).map((p) =>
      `<a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.name)}</a>`).join("");
    body.innerHTML = fasi +
      `<div class="banche"><p class="banche-label">Portali istituzionali</p>
       <div class="banche-links">${portali}</div></div>` +
      (d.disclaimer ? `<p class="disclaimer-min">${esc(d.disclaimer)}</p>` : "");
    btn.hidden = true;
  } catch (e) {
    body.innerHTML = '<p class="empty-note">Impossibile contattare il server. Riprova.</p>';
  } finally {
    btn.disabled = false;
  }
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/* --- Deep-link & modalità incorporata (embed) ---
   Permette di aprire l'app già su una ricerca precisa (?q=...) e in versione
   compatta (?embed=1). Serve per incorporarla DAL VIVO in un iframe (es. la
   scheda "Fonti Normattiva" di Astrea, pre-caricata sulla norma del
   caso): così l'incorporamento resta sempre allineato a questa app e ogni
   miglioria di Norma Express vi appare automaticamente. */
window.addEventListener("DOMContentLoaded", function initFromUrl() {
  const pre = document.getElementById("articolo-iniziale");
  if (pre) {
    try {
      const d = JSON.parse(pre.textContent);
      runSearch(d.payload, d.art);
    } catch (_) { /* il testo resta comunque visibile: e' nell'HTML */ }
    return;
  }
  const params = new URLSearchParams(location.search);
  if (params.get("embed") === "1") document.body.classList.add("embed");
  const q = (params.get("q") || "").trim();
  if (q) {
    const freeTab = document.querySelector('.mode-toggle [data-mode="free"]');
    if (freeTab) freeTab.click();
    $("#q").value = q;
    daIndirizzo = true;
    formFree.requestSubmit();
  } else if (window.AttiUI) {
    AttiUI.daIndirizzo(params);      // ?vista=atti oppure ?atto=<modello>
  }
});


/* Copia citazione: solo cio' che la scheda mostra (titolo, fonte, link, data). */
(function () {
  const btn = $("#art-copia");
  if (!btn) return;
  btn.addEventListener("click", async () => {
    const titolo = $("#art-title").textContent.trim();
    const url = $("#art-link").href || location.href;
    const quando = new Date().toLocaleDateString("it-IT");
    const testo = `${titolo}. Testo vigente da Normattiva (${url}), consultato il ${quando}.`;
    const esito = $("#art-copia-esito");
    try {
      await navigator.clipboard.writeText(testo);
      esito.textContent = "Citazione copiata.";
    } catch (e) {
      esito.textContent = "Copia non riuscita: selezionala a mano.";
    }
    setTimeout(() => { esito.textContent = ""; }, 4000);
  });
  // "/" porta il cursore sul campo di ricerca, come nei motori di ricerca.
  document.addEventListener("keydown", (e) => {
    if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey) return;
    const t = e.target;
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
    const q = $("#q");
    if (q && q.offsetParent) { e.preventDefault(); q.focus(); q.select(); }
  });
})();

/* Stampa: la data sul foglio e' quella di oggi, non quella di caricamento della pagina. */
window.addEventListener("beforeprint", () => {
  const c = $("#card-article");
  if (c) c.dataset.stampa = new Date().toLocaleDateString("it-IT");
});


/* ---- Giurisprudenza e orientamento (Brocardi + massime della Cassazione) ----
   Parte da sola e in parallelo: se la ricerca web e' bloccata o lenta, questo blocco
   compare lo stesso; se e' LUI a essere lento, il resto non cambia (tetto di 11 s). */
let giuriDbOk = false;

function caricaGiuriDb(payload, seq) {
  const card = $("#card-giuridb"), body = $("#giuridb-body");
  giuriDbOk = false;
  card.classList.remove("hidden");
  body.innerHTML = '<p class="digest-note"><span class="spinner" aria-hidden="true"></span> Leggo le massime della Cassazione…</p>';
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 11000);
  fetch("/api/giurisprudenza", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload), signal: ctrl.signal,
  }).then((r) => r.json()).then((d) => {
    if (seq !== undefined && seq !== searchSeq) return;
    renderGiuriDb(d, payload, seq);
  }).catch(() => {
    if (seq !== undefined && seq !== searchSeq) return;
    giuriDbMessaggio("Le massime non sono arrivate in tempo. Il resto della ricerca non cambia: riprova tra qualche secondo.", payload, seq, true);
  }).finally(() => clearTimeout(timer));
}

function giuriDbMessaggio(testo, payload, seq, riprova) {
  const body = $("#giuridb-body");
  body.innerHTML = `<p class="digest-note">${esc(testo)}</p>` +
    (riprova ? '<button type="button" class="src-link src-btn" id="giuridb-riprova">Riprova</button>' : "");
  const b = $("#giuridb-riprova");
  if (b) b.addEventListener("click", () => caricaGiuriDb(payload, seq));
}

const STATI_GIURIDB = {
  atto_non_coperto: "Per questo atto non c'è una scheda di giurisprudenza nella banca dati. Le fonti web qui sotto restano valide.",
  articolo_non_trovato: "Questo articolo non e' nella banca dati di giurisprudenza.",
  nessun_articolo: "Nessun articolo dei codici ha una rubrica che corrisponda a questo argomento. Prova con il numero dell'articolo (es. «art 595 c.p.»).",
  non_disponibile: "La banca dati di giurisprudenza non risponde in questo momento.",
};

function renderGiuriDb(d, payload, seq) {
  const body = $("#giuridb-body");
  if (!d.ok) { giuriDbMessaggio(d.error || "Errore nella lettura delle massime.", payload, seq, false); return; }
  if (!d.articoli || !d.articoli.length) {
    if (d.stato === "in_corso" || d.stato === "in_preparazione") {
      giuriDbMessaggio(d.stato === "in_preparazione"
        ? "Indice della banca dati in preparazione: succede dopo un riavvio del servizio. Riprova tra qualche secondo."
        : "La lettura è in corso e richiede qualche secondo in più. Il resto della ricerca non cambia.", payload, seq, true);
    } else {
      giuriDbMessaggio(STATI_GIURIDB[d.stato] || STATI_GIURIDB.non_disponibile, payload, seq,
        d.stato === "non_disponibile");
    }
    if (d.stato === "atto_non_coperto" || d.stato === "nessun_articolo") $("#card-giuridb").classList.add("hidden");
    return;
  }
  giuriDbOk = d.articoli.some((a) => a.massime && a.massime.length);
  if (giuriDbOk) $("#massime-body").innerHTML = "";     // niente duplicati dal vecchio blocco
  const fonti = new Map();                                // url -> n
  const cita = (url) => { if (!fonti.has(url)) fonti.set(url, fonti.size + 1); return fonti.get(url); };
  const parti = d.articoli.map((a) => {
    const sintesi = (a.sintesi || []).map((s) => {
      const n = cita(s.url);
      return `<li><strong>${esc(s.titolo)}.</strong> ${esc(s.text)} <a class="cite" href="${esc(s.url)}" target="_blank" rel="noopener" title="${esc(s.fonte)}">[${n}]</a></li>`;
    }).join("");
    const mass = (a.massime || []).map((m) => `
      <div class="massima${m.su ? " massima-su" : ""}">
        <span class="massima-ref">${esc(m.estremi || m.ref || "Massima")}${m.su ? " · Sezioni Unite" : ""}</span>
        <p>${esc(m.text)}</p>
        <a class="sum-link" href="${esc(m.url)}" target="_blank" rel="noopener">Testo e provenienza della massima →</a>
      </div>`).join("");
    const latino = (a.brocardi || []).length
      ? `<p class="giuridb-brocardi"><strong>Brocardi:</strong> ` +
        a.brocardi.map((b) => `<a href="${esc(b.url)}" target="_blank" rel="noopener">${esc(b.latino)}</a>${b.it ? " (" + esc(b.it) + ")" : ""}`).join(" · ") + "</p>"
      : "";
    const agg = a.aggiornato_al ? ` · scheda aggiornata al ${esc(a.aggiornato_al)}` : "";
    return `<section class="giuridb-art">
      <h3><a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.label)}${a.rubrica ? " — <strong>" + esc(a.rubrica) + "</strong>" : ""}</a></h3>
      <p class="giuridb-meta">${a.massime.length} di ${a.pertinenti} massime${d.tema ? " pertinenti" : ""} mostrate${agg}</p>
      ${sintesi ? `<ul class="giuridb-sintesi">${sintesi}</ul>` : ""}
      ${latino}
      ${mass ? `<p class="block-title massime-title">Massime${d.tema ? " pertinenti a «" + esc(d.tema) + "»" : ""}</p>${mass}` : '<p class="digest-note">Nessuna massima pertinente a questo argomento tra quelle esaminate.</p>'}
    </section>`;
  }).join("");
  const elenco = [...fonti.keys()].map((u, i) => `<li><span class="fonte-n">[${i + 1}]</span> <a href="${esc(u)}" target="_blank" rel="noopener">${esc(u.replace(/^https?:\/\/(www\.)?/, ""))}</a></li>`).join("");
  const nota = d.stato === "parziale"
    ? '<p class="digest-note">Alcune schede sono ancora in lettura: ricarica tra qualche secondo per vederle tutte.</p>' : "";
  body.innerHTML = parti + nota +
    `<details class="giuridb-fonti"><summary>Fonti citate (${fonti.size})</summary><ul class="fonti-list numbered">${elenco}</ul></details>` +
    '<p class="verify-cap">Estratti dalle massime e dalle schede di Brocardi.it, con link alla fonte. Non sono un parere né un giudizio sulla solidità dell\'orientamento: verifica le sentenze.</p>';
}
