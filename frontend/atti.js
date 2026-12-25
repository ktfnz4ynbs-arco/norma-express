"use strict";
/* Istanze e reclami: interfaccia. I modelli e le regole stanno in atti-modelli.js.
   I dati personali NON partono mai verso il server: al backend si chiede solo
   lo stato delle norme citate (/api/articolo). */
(function () {
  const M = window.AttiModelli;
  const box = $("#results-atti");
  const CHIAVE = "nx_atti";
  let aperto = null;          // modello in compilazione
  let modificato = false;     // l'utente ha corretto il testo a mano
  let dati = {};
  try { dati = JSON.parse(sessionStorage.getItem(CHIAVE) || "{}"); } catch (_) { dati = {}; }
  const salva = () => { try { sessionStorage.setItem(CHIAVE, JSON.stringify(dati)); } catch (_) { /* solo in memoria */ } };
  const oggi = () => { const d = new Date(); return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10); };
  // Dati anagrafici e di invio comuni a tutti gli atti; il resto e' del singolo modello.
  const COMUNI = ["genere", "nome", "nascita", "residenza", "recapito", "qualifica", "servizio", "luogo"];
  const valori = (a) => Object.assign({}, dati.comuni, (dati.atti || {})[a.id]);
  function imposta(a, k, x) {
    if (COMUNI.includes(k)) { dati.comuni = dati.comuni || {}; dati.comuni[k] = x; }
    else { dati.atti = dati.atti || {}; (dati.atti[a.id] = dati.atti[a.id] || {})[k] = x; }
    salva();
  }

  const voce = (a) => `<li><button type="button" class="atto-voce" data-atto="${esc(a.id)}">
    <strong>${esc(a.nome)}</strong><span>${esc(a.quando)}</span></button></li>`;
  const lista = (l) => `<ul class="atti-lista">${l.map(voce).join("")}</ul>`;
  function vaiA(ctx) {
    const t = document.querySelector(`.ctx-tab[data-ctx="${ctx}"]`);
    if (t && !t.classList.contains("active")) t.click();
  }

  function mostraScelta(richiesta) {
    aperto = null;
    const s = richiesta ? M.suggerisci(richiesta) : [];
    const altri = M.ATTI.filter((a) => !s.includes(a));
    box.innerHTML = `<article class="card">
      ${richiesta ? (s.length ? `<h2 class="atti-h">${s.length === 1 ? "Il modello adatto" : "I modelli più vicini"}</h2>${lista(s)}`
        : `<p class="empty-note">Non ho riconosciuto un modello specifico. Scegli dall'elenco o usa l'istanza generica.</p>`) : ""}
      ${s.length ? `<details class="atti-altri"><summary>Tutti gli altri modelli</summary>${lista(altri)}</details>`
        : `<h2 class="atti-h">Tutti i modelli</h2>${lista(altri)}`}
    </article>`;
    box.hidden = false;
    if (richiesta) portaInVista(box);
  }

  function campo(a, f, v) {
    const [id, et, tipo, ob, es] = f;
    const n = `atto-${id}`;
    const x = v[id] || "";
    const lab = `<label for="${n}">${esc(et)}${ob ? "" : " <span>(facoltativo)</span>"}</label>`;
    let c;
    if (tipo === "lungo") c = `<textarea id="${n}" data-k="${id}" rows="${id === "destinatario" || id === "allegati" ? 2 : 4}" placeholder="${esc(es || "")}">${esc(x)}</textarea>`;
    else if (tipo === "scelta") {
      if (!x) { imposta(a, id, es[0]); v[id] = es[0]; }
      c = `<select id="${n}" data-k="${id}">${es.map((o) => `<option${o === (x || es[0]) ? " selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
    } else c = `<input id="${n}" data-k="${id}" type="${tipo === "data" ? "date" : "text"}" value="${esc(x)}" placeholder="${esc(es || "")}" />`;
    return `<div class="field${tipo === "lungo" ? " largo" : ""}">${lab}${c}</div>`;
  }
  const gruppo = (a, t, cc, v) => `<fieldset class="atti-gruppo"><legend>${t}</legend><div class="atti-campi">${cc.map((f) => campo(a, f, v)).join("")}</div></fieldset>`;

  function apri(id, richiesta) {
    const a = M.trova(id);
    if (!a) return mostraScelta(richiesta);
    vaiA("atti");
    aperto = a; modificato = false;
    if (richiesta && a.campi.some((f) => f[0] === "fatti") && !valori(a).fatti) imposta(a, "fatti", richiesta);
    const v = valori(a);
    const c = M.campi(a);
    box.innerHTML = `<article class="card" id="atto-form">
        <button type="button" class="src-link src-btn atti-indietro" id="atto-indietro">Cambia modello</button>
        <h2 class="atti-h">${esc(a.nome)}</h2>
        <p class="atti-quando">${esc(a.quando)}</p>
        ${a.norme.length ? `<ul class="atti-norme">${a.norme.map((n, i) => `<li><button type="button" class="src-link src-btn" data-norma="${esc(n.q)}">${esc(n.et)}</button> <span id="atto-norma-${i}">${n.letto ? `testo riletto il ${M.dataIt(n.letto)}` : "da rileggere prima dell'invio"}</span></li>`).join("")}</ul>` : ""}
        ${a.note.length ? `<ul class="atti-note">${a.note.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}
        <p id="atto-scadenza" class="atti-scadenza" role="status" hidden></p>
        <form id="atto-campi" autocomplete="off">
          ${gruppo(a, "I tuoi dati", c.tuoi, v)}${gruppo(a, "Il caso", c.atto, v)}${gruppo(a, "Invio", c.invio, v)}
        </form>
      </article>
      <article class="card" id="atto-testo-card">
        <h2 class="atti-h"><label for="atto-testo">Testo dell'atto</label></h2>
        <p id="atto-mancanti" class="atti-quando" role="status"></p>
        <textarea id="atto-testo" class="atto-testo" rows="24" spellcheck="true"></textarea>
        <div class="atti-azioni">
          <button type="button" class="go" id="atto-word">Scarica per Word</button>
          <button type="button" class="btn-ghost" id="atto-copia">Copia</button>
          <button type="button" class="btn-ghost" id="atto-stampa">Stampa o PDF</button>
          <button type="button" class="btn-ghost" id="atto-athena"${ospite ? "" : " hidden"}>Rivedi in Astrea</button>
          <button type="button" class="btn-ghost" id="atto-rifai" hidden>Ricomponi dai campi</button>
        </div>
        <p id="atto-esito" class="copia-esito" role="status"></p>
        <p class="disclaimer-min">Modello informativo, non un parere legale. Rileggi il testo, controlla termini e destinatario e, se la questione è importante, fallo vedere a un professionista.
          <button type="button" class="src-link src-btn" id="atto-cancella">Cancella i dati inseriti</button></p>
      </article>`;
    box.hidden = false;
    aggiorna();
    statoNorme(a);
    portaInVista(box);
  }

  function aggiorna() {
    const a = aperto;
    if (!a) return;
    const v = valori(a);
    const manca = M.mancanti(a, v);
    const ta = $("#atto-testo");
    if (!modificato) ta.value = M.componi(a, v, oggi());
    $("#atto-rifai").hidden = !modificato;
    $("#atto-mancanti").textContent = modificato
      ? "Hai modificato il testo a mano: i campi non lo cambiano più."
      : manca.length ? `Da completare (tra parentesi quadre nel testo): ${manca.map((f) => f[1].replace(/\?$/, "").toLowerCase()).join(", ")}.`
        : "Tutti i campi necessari sono compilati. Puoi ancora correggere il testo qui sotto.";
    const s = M.scadenza(a, v, oggi());
    const p = $("#atto-scadenza");
    p.hidden = !s;
    if (s) {
      p.classList.toggle("scaduto", s.scaduto);
      p.textContent = s.scaduto
        ? `Il termine di ${s.giorni} giorni ${s.cosa} risulta scaduto il ${s.it}. Verifica date ed eventuali proroghe prima di inviare.`
        : `Ultimo giorno ${s.cosa}: ${s.it} (${s.giorni} giorni).${s.festivo ? " È domenica: non contare sulla proroga, invia prima." : ""}`;
    }
  }

  /* Avvisa se una norma citata risulta abrogata oggi. Se Normattiva non risponde
     resta la scritta di partenza: mai "vigente" senza averlo verificato. */
  function statoNorme(a) {
    a.norme.forEach((n, i) => {
      postJson("/api/articolo", { query: n.q }).then((r) => {
        const el = $(`#atto-norma-${i}`);
        if (aperto !== a || !el || !r || !r.ok || !r.article || !r.article.ok) return;
        if (r.article.abrogato) { el.textContent = "ABROGATO secondo Normattiva: non usare questo modello"; el.className = "abrogata"; }
        else el.textContent += ", vigente su Normattiva";
      }).catch(() => {});
    });
  }

  const esito = (t) => { $("#atto-esito").textContent = t; };
  const nomeFile = () => `${aperto.id}-${oggi()}.rtf`;
  function scarica() {
    const url = URL.createObjectURL(new Blob([M.rtf($("#atto-testo").value)], { type: "application/rtf" }));
    const l = document.createElement("a");
    l.href = url; l.download = nomeFile(); document.body.appendChild(l); l.click(); l.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
    esito(`File ${nomeFile()} pronto: si apre con Word, Pages e LibreOffice.`);
  }
  async function copia() {
    const ta = $("#atto-testo");
    try { await navigator.clipboard.writeText(ta.value); esito("Testo copiato."); }
    catch (_) { ta.focus(); ta.select(); esito("Testo selezionato: copialo dal menu."); }
  }
  function stampa() {
    let f = $("#atto-stampabile");
    if (!f) { f = document.createElement("div"); f.id = "atto-stampabile"; document.body.appendChild(f); }
    f.innerHTML = $("#atto-testo").value.split("\n").map((r) => `<p class="${M.TITOLO.test(r.trim()) ? "t" : /^Oggetto:/.test(r) ? "o" : ""}">${esc(r) || "&nbsp;"}</p>`).join("");
    document.body.classList.add("stampa-atto");
    window.print();
    setTimeout(() => document.body.classList.remove("stampa-atto"), 500);
  }

  $("#form-atti").addEventListener("submit", (e) => { e.preventDefault(); mostraScelta($("#qa").value.trim()); });
  box.addEventListener("input", (e) => {
    if (e.target.id === "atto-testo") { if (!modificato) { modificato = true; aggiorna(); } return; }
    if (e.target.dataset.k && aperto) { imposta(aperto, e.target.dataset.k, e.target.value); aggiorna(); }
  });
  document.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.atto) return apri(b.dataset.atto, $("#qa").value.trim());
    if (b.dataset.norma) { vaiA("norma"); $("#q").value = b.dataset.norma; document.querySelector('.mode-toggle [data-mode="free"]').click(); formFree.requestSubmit(); return; }
    if (b.id === "atto-indietro") { mostraScelta($("#qa").value.trim()); portaInVista(box); }
    else if (b.id === "atto-word") scarica();
    else if (b.id === "atto-copia") copia();
    else if (b.id === "atto-stampa") stampa();
    else if (b.id === "atto-rifai") { modificato = false; aggiorna(); }
    else if (b.id === "atto-athena" && ospite) { invia({ tipo: "atto", nome: aperto.nome, testo: $("#atto-testo").value }, ospite); }
    else if (b.id === "atto-cancella") { dati = { sessione: dati.sessione }; salva(); $("#qa").value = ""; const id = aperto.id; apri(id); esito("Dati cancellati."); }
    else if (b.dataset.ctx === "atti" && !box.innerHTML.trim()) mostraScelta("");
  });

  /* --- Ponte con Astrea (postMessage) ---
     Contratto, da cambiare solo da entrambi i lati ("athena" e' il nome precedente
     dell'app: resta come identificativo tecnico, non si vede):
     Astrea -> qui: {app:"athena", tipo:"profilo", sessione, nome, qualifica, sede}
                    {app:"athena", tipo:"tema", tema:"giorno"|"sera"}
                    {app:"athena", tipo:"apri", vista:"norma"|"atti", q, richiesta, atto}
     qui -> Astrea: {app:"norma-express", tipo:"pronto"|"altezza"|"scorri"|"vista"|"atto"}
     Il testo dell'atto va SOLO a un'origine in elenco e solo su clic dell'utente. */
  const ORIGINI = /^(https:\/\/(astrea-assistente|athena-assistente|dap-assistant)\.vercel\.app|https:\/\/astrea-assistente\.up\.railway\.app|http:\/\/(localhost|127\.0\.0\.1)(:\d+)?)$/;
  const incorporata = window.parent !== window;
  var ospite = "";
  function invia(m, dove) { if (incorporata) window.parent.postMessage(Object.assign({ app: "norma-express" }, m), dove || "*"); }
  window.addEventListener("message", (e) => {
    const m = e.data;
    if (e.source !== window.parent || !ORIGINI.test(e.origin) || !m || m.app !== "athena") return;
    if (!ospite) { ospite = e.origin; const b = $("#atto-athena"); if (b) b.hidden = false; misura(); }
    if (m.tipo === "tema") document.documentElement.dataset.athena = m.tema === "sera" ? "sera" : "giorno";
    else if (m.tipo === "profilo") {
      // Sessione diversa = in Astrea e' uscito un utente: i suoi dati non vanno mostrati al prossimo.
      if (m.sessione && dati.sessione !== m.sessione) {
        if (dati.sessione) { box.innerHTML = ""; aperto = null; $("#qa").value = ""; dati = {}; }
        dati.sessione = m.sessione;
      }
      dati.comuni = dati.comuni || {};
      [["nome", m.nome], ["qualifica", m.qualifica], ["servizio", m.sede]].forEach(([k, x]) => {
        if (x && !dati.comuni[k]) { dati.comuni[k] = String(x).slice(0, 200); const el = $(`#atto-${k}`); if (el) el.value = dati.comuni[k]; }
      });
      salva(); aggiorna();
    } else if (m.tipo === "apri") {
      if (m.vista === "atti") {
        vaiA("atti");
        if (m.richiesta) $("#qa").value = String(m.richiesta).slice(0, 4000);
        if (m.atto) apri(String(m.atto), m.richiesta); else if (m.richiesta || !aperto) mostraScelta($("#qa").value.trim());
      } else {
        vaiA("norma");
        if (m.q) { $("#q").value = String(m.q).slice(0, 500); formFree.requestSubmit(); }
      }
    }
  });
  let ultima = 0;
  function misura() {
    if (!ospite) return;
    const h = Math.ceil(document.querySelector(".page").getBoundingClientRect().height);
    if (Math.abs(h - ultima) > 1) { ultima = h; document.documentElement.classList.add("altezza-piena"); invia({ tipo: "altezza", px: h }); }
  }
  if (incorporata && window.ResizeObserver) new ResizeObserver(misura).observe(document.querySelector(".page"));

  window.AttiPonte = {
    scorri(el) { if (!ospite) return false; invia({ tipo: "scorri", y: Math.round(el.getBoundingClientRect().top + window.scrollY) }); return true; },
  };
  window.AttiUI = {
    apri,
    collegati(query, label) {
      const l = M.perNorma(label);
      M.suggerisci(query).forEach((a) => { if (!a.generico && !l.includes(a)) l.push(a); });
      $("#card-atti").classList.toggle("hidden", !l.length);
      $("#card-atti-body").innerHTML = l.length ? lista(l.slice(0, 3)) : "";
    },
    daIndirizzo(p) {
      if (p.get("atto")) apri(p.get("atto"));
      else if (p.get("vista") === "atti") vaiA("atti");
    },
  };
  document.querySelector('.ctx-tab[data-ctx="atti"]').addEventListener("click", () => { if (!box.innerHTML.trim()) mostraScelta(""); });
  document.querySelectorAll(".ctx-tab").forEach((t) => t.addEventListener("click", () => invia({ tipo: "vista", vista: t.dataset.ctx })));
  invia({ tipo: "pronto" });
})();
