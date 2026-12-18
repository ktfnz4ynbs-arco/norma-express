"""Test (senza rete) della banca dati giurisprudenziale: Brocardi + massime della Cassazione.

La pagina di prova e' un ESTRATTO di una pagina reale (fixtures/brocardi_art2043.html):
cosi' i selettori sono verificati sulla struttura vera, non su una struttura immaginata."""
import gzip
import pytest
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="ne-giuridb-"))

from fastapi.testclient import TestClient  # noqa: E402

import app as app_mod  # noqa: E402
import brocardi  # noqa: E402
import cache  # noqa: E402
import enrich  # noqa: E402
import lawref  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"
PAGINA = (FIX / "brocardi_art2043.html").read_text(encoding="cp1252")
LIBRO = (FIX / "brocardi_libro.html").read_text(encoding="cp1252")
URL = "https://www.brocardi.it/codice-civile/libro-quarto/titolo-ix/art2043.html"
client = TestClient(app_mod.app)


_SCARICA = enrich._scarica


@pytest.fixture(autouse=True)
def _ripristina():
    yield
    enrich._scarica = _SCARICA          # i test sostituiscono la rete: non lasciarla finta agli altri


def _setup(pagina=PAGINA, ritardo=0.0):
    cache.reset(Path(tempfile.mkdtemp(prefix="ne-gdb-")) / "c.sqlite", interval=0.0)
    brocardi.reset()
    brocardi._mappa_mem.update(dati=None, quando=0.0)
    enrich.cache_clear()
    chiamate = []

    def finta(url, max_bytes=0, deadline=0):
        chiamate.append(url)
        time.sleep(ritardo)
        return pagina
    enrich._scarica = finta
    brocardi._store().get("bro-map", "bro", "map", lambda: (cache.OK, {
        "articoli": {"codice-civile": {"2043": "/codice-civile/libro-quarto/titolo-ix/art2043.html",
                                       "2059": "/codice-civile/libro-quarto/titolo-ix/art2059.html"}},
        "strutture": {"codice-civile": ["/codice-civile/libro-quarto/"]}}))
    return chiamate


def test_parse_scheda_su_pagina_reale():
    s = brocardi.parse_scheda(PAGINA, URL)
    assert s["rubrica"] == "Risarcimento per fatto illecito"
    assert s["aggiornato_al"] == "31/10/2026"
    assert "neminem laedere" in s["ratio"] and " ," not in s["ratio"]
    assert s["brocardi"] and s["brocardi"][0]["url"].startswith("https://www.brocardi.it/A/")
    assert "fatto illecito" in s["spiegazione"].lower()
    assert len(s["massime"]) == 10 and s["massime_totali"] == 10
    m = s["massime"][0]
    assert m["ref"].startswith("Cass.") and m["anno"] and m["numero"] and m["organo"].startswith("Cassazione")
    assert m["url"].startswith("https://www.brocardi.it/massimario/")
    assert "�" not in m["text"] and "responsabilità" in " ".join(x["text"] for x in s["massime"])  # accenti ok
    assert any(x["su"] for x in s["massime"])


def test_massime_pertinenti_tutti_i_termini_e_non_il_generico():
    s = brocardi.parse_scheda(PAGINA, URL)
    assert brocardi.massime_pertinenti(s, "", n=3)[0]["su"]          # senza tema: Sezioni Unite prima
    for m in brocardi.massime_pertinenti(s, "responsabilità pubblica amministrazione", n=5):
        t = m["text"].lower()
        assert "pubblica amministrazione" in t or ("amministrazione" in t and "pubblic" in t)
    assert brocardi.massime_pertinenti(s, "parola inesistente xyz", n=5) == []


def test_rubriche_e_radici():
    r = brocardi.parse_rubriche(LIBRO)
    assert r["2043"]["r"] == "Risarcimento per fatto illecito" and r["2043"]["p"].endswith("art2043.html")
    assert brocardi._radice("medica").search("lo studio medico") and not brocardi._radice("medica").search("medicinali")


def test_sitemap_in_streaming_estrae_solo_articoli_e_strutture():
    xml = ("<urlset>"
           "<url><loc>https://www.brocardi.it/codice-civile/libro-quarto/titolo-ix/art2043.html</loc></url>"
           "<url><loc>https://www.brocardi.it/codice-penale/libro-secondo/titolo-v/art416bis.html</loc></url>"
           "<url><loc>https://www.brocardi.it/codice-civile/libro-quarto/</loc></url>"
           "<url><loc>https://www.brocardi.it/tag/danno/</loc></url></urlset>").encode()
    pezzi = gzip.compress(xml)

    class R:
        def raise_for_status(self): pass
        def iter_content(self, n): return iter([pezzi[:20], pezzi[20:]])      # spezzata a meta'
        def close(self): pass
    orig = brocardi.rete.get
    brocardi.rete.get = lambda *a, **k: R()
    try:
        art, strutt = {}, {}
        brocardi._leggi_sitemap("x", {"codice-civile", "codice-penale"}, art, strutt)
    finally:
        brocardi.rete.get = orig
    assert art["codice-civile"]["2043"].endswith("titolo-ix/art2043.html")
    assert art["codice-penale"]["416bis"].endswith("art416bis.html")
    assert strutt["codice-civile"] == ["/codice-civile/libro-quarto/"] and "tag" not in art


def test_atti_coperti_e_non():
    assert brocardi.cartella(lawref.parse("art 2043 codice civile")) == "codice-civile"
    assert brocardi.cartella(lawref.parse("art 416-bis c.p.")) == "codice-penale"
    assert brocardi.cartella(lawref.parse("art 18 d.lgs 81/2008")) == "testo-unico-sicurezza-sul-lavoro"
    assert brocardi.cartella(lawref.parse("art 5 legge 241/1990")) is None


def test_pacchetto_articolo_con_massime_estremi_e_link():
    ch = _setup()
    r = brocardi.pacchetto(lawref.parse("art 2043 codice civile"), "art 2043 codice civile")
    assert r["stato"] == "ok" and len(r["articoli"]) == 1
    a = r["articoli"][0]
    assert a["massime"] and all(m["url"].startswith("https://www.brocardi.it/") for m in a["massime"])
    tipi = [s["tipo"] for s in a["sintesi"]]
    assert "ratio" in tipi and "spiegazione" in tipi and "orientamento" in tipi
    assert not a["spiegazione"].startswith("Definizione")          # il titoletto non si fonde col testo
    assert all(s["url"] for s in a["sintesi"])                   # ogni passaggio ha il suo collegamento
    assert "non un giudizio" in a["orientamento"]
    n = len(ch)
    brocardi.pacchetto(lawref.parse("art 2043 codice civile"), "art 2043 codice civile")
    assert len(ch) == n                                           # seconda volta: dalla cache


def test_pacchetto_non_blocca_e_la_lettura_prosegue_in_background():
    ch = _setup(ritardo=1.2)
    t = time.time()
    r = brocardi.pacchetto(lawref.parse("art 2043 codice civile"), "art 2043 codice civile", deadline=0.3)
    assert time.time() - t < 0.9 and r["stato"] == "in_corso" and r["articoli"] == []
    time.sleep(1.6)                                               # la lettura e' finita da sola
    t = time.time()
    r = brocardi.pacchetto(lawref.parse("art 2043 codice civile"), "art 2043 codice civile", deadline=0.3)
    assert r["stato"] == "ok" and time.time() - t < 0.3


def test_pacchetto_stati_onesti():
    _setup()
    assert brocardi.pacchetto(lawref.parse("art 5 legge 241/1990"), "art 5 legge 241/1990")["stato"] == "atto_non_coperto"
    assert brocardi.pacchetto(lawref.parse("art 9999 codice civile"), "art 9999 codice civile")["stato"] == "articolo_non_trovato"
    assert brocardi.pacchetto(None, "")["stato"] == "nessun_articolo"
    enrich._scarica = lambda *a, **k: None                        # Brocardi non risponde
    brocardi.reset(); cache.reset(Path(tempfile.mkdtemp()) / "c.sqlite", interval=0.0)
    brocardi._store().get("bro-map", "bro", "map", lambda: (cache.OK, {"articoli": {"codice-civile": {"2043": "/x/art2043.html"}}, "strutture": {}}))
    brocardi._mappa_mem.update(dati=None, quando=0.0)
    assert brocardi.pacchetto(lawref.parse("art 2043 cc"), "art 2043 cc")["stato"] == "non_disponibile"


def test_per_argomento_dalle_rubriche_in_cache():
    _setup()
    brocardi._store().get("bro-rub:codice-civile", "bro", "codice-civile",
                          lambda: (cache.OK, {"rubriche": brocardi.parse_rubriche(LIBRO)}))
    c = brocardi.cerca_per_argomento("danni non patrimoniali")
    assert c and c[0]["art"] == "2059"
    r = brocardi.pacchetto(None, "fatto illecito")
    assert r["stato"] == "ok" and r["articoli"][0]["label"].startswith("Art. 2043")
    assert brocardi.pacchetto(None, "argomento sconosciutissimo")["stato"] in ("nessun_articolo", "in_preparazione")


def test_api_giurisprudenza_e_indipendente():
    _setup()
    r = client.post("/api/giurisprudenza", json={"query": "art 2043 codice civile"}).json()
    assert r["ok"] and r["stato"] == "ok" and r["articoli"][0]["massime"]
    assert client.post("/api/giurisprudenza", json={"query": ""}).json()["ok"] is False
    orig = brocardi.pacchetto
    brocardi.pacchetto = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
    try:                                                          # un errore interno non diventa un 500
        r = client.post("/api/giurisprudenza", json={"query": "art 2043 codice civile"})
        assert r.status_code == 200 and r.json()["stato"] == "non_disponibile"
    finally:
        brocardi.pacchetto = orig
