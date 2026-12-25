const test = require("node:test");
const assert = require("node:assert");
const M = require("../frontend/atti-modelli.js");
const primo = (q) => (M.suggerisci(q)[0] || {}).id;
const pieno = (a) => { const v = {}; const c = M.campi(a);
  [].concat(c.tuoi, c.atto, c.invio).forEach((f) => { v[f[0]] = f[2] === "data" ? "2026-12-01" : f[2] === "scelta" ? f[4][0] : "Valore " + f[0]; }); return v; };

test("la richiesta individua il modello", () => {
  assert.equal(primo("Mi hanno negato il congedo straordinario"), "ricorso-gerarchico");
  assert.equal(primo("ho fatto domanda e non ho ricevuto nessuna risposta"), "sollecito");
  assert.equal(primo("vorrei copia del verbale della commissione"), "accesso-atti");
  assert.equal(primo("Ho chiesto copia di un verbale e non mi hanno risposto"), "riesame-accesso");
  assert.equal(primo("mi hanno negato l'accesso agli atti"), "riesame-accesso");
  assert.equal(primo("ho preso una MULTA con l'autovelox"), "multa-prefetto");
  assert.equal(primo("assisto mia madre disabile, legge 104"), "legge-104");
  assert.equal(primo("infermità dipendente da causa di servizio"), "causa-servizio");
  assert.equal(primo("art. 25 legge 241/1990"), "accesso-atti");
});
test("nessun modello inventato se la richiesta non c'entra", () => {
  assert.deepEqual(M.suggerisci("ciao"), []);
  assert.deepEqual(M.suggerisci("art. 2043 codice civile"), []);
  assert.ok(!M.suggerisci("ho preso il treno").some((a) => a.id === "recesso"));
});
test("la norma cercata porta agli atti che la citano, non a quelli vicini", () => {
  assert.deepEqual(M.perNorma("art. 2 legge 241/1990").map((a) => a.id), ["sollecito"]);
  assert.deepEqual(M.perNorma("art. 10-bis legge 241/1990").map((a) => a.id), ["osservazioni"]);
  assert.deepEqual(M.perNorma("art. 10 legge 241/1990"), []);
});
test("ogni modello completo non lascia segnaposto ne' valori rotti", () => {
  for (const a of M.ATTI) {
    const t = M.componi(a, pieno(a), "2026-12-25");
    assert.ok(!/undefined|\bnull\b|NaN|\[[a-zà-ù]/.test(t), a.id + "\n" + t);
    assert.ok(t.includes("Oggetto: ") && t.includes("Firma"), a.id);
    assert.deepEqual(M.mancanti(a, pieno(a)), [], a.id);
  }
});
test("i dati mancanti restano visibili fra parentesi quadre", () => {
  const a = M.trova("accesso-atti");
  assert.ok(M.componi(a, {}, "2026-12-25").includes("[quali documenti chiedi]"));
  assert.ok(M.mancanti(a, {}).length > 3);
});
test("genere femminile", () => {
  const t = M.componi(M.trova("reclamo-35bis"), Object.assign(pieno(M.trova("reclamo-35bis")), { genere: "La sottoscritta" }), "2026-12-25");
  assert.ok(/La sottoscritta Valore nome, ristretta/.test(t) && /nata a/.test(t));
});
test("scadenze: giorno iniziale escluso, fine mese, scaduto", () => {
  const g = M.trova("ricorso-gerarchico");
  assert.equal(M.scadenza(g, { dataNotifica: "2026-12-01" }, "2026-12-25").iso, "2026-12-31");
  assert.equal(M.scadenza(g, { dataNotifica: "2026-10-01" }, "2026-12-25").scaduto, true);
  assert.equal(M.scadenza(g, {}, "2026-12-25"), null);
  const r = M.trova("reclamo-35bis");
  assert.equal(M.scadenza(r, { dataNotifica: "2026-12-20", materia: "sanzione disciplinare" }, "2026-12-25").iso, "2026-12-30");
  assert.equal(M.scadenza(r, { dataNotifica: "2026-12-20", materia: "pregiudizio all'esercizio di un diritto" }, "2026-12-25"), null);
});
test("RTF: accenti e caratteri speciali", () => {
  const t = M.rtf("è {x} \\ €\nCHIEDE");
  assert.ok(t.includes("\\u232? \\{x\\} \\\\ \\u8364?") && t.includes("\\qc\\b CHIEDE"));
});
