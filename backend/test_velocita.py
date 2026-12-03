"""Test di VELOCITA' e CERTEZZA DELLA FONTE (nessuna rete).

Verificano che le ottimizzazioni (cache, single-flight, interruttore dei provider)
non cambino MAI cio' che l'utente vede come fonte: il testo dell'articolo resta
quello di Normattiva, con data di verifica, e una copia troppo vecchia non viene
servita come se fosse aggiornata.

Avvio:  python3 -m pytest backend/test_velocita.py -q
"""
from __future__ import annotations

import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402

import app as app_mod  # noqa: E402
import cache  # noqa: E402
import enrich  # noqa: E402
import lawref  # noqa: E402
import normattiva  # noqa: E402
import search  # noqa: E402


def _hit(url):
    return search.Hit(title="t", url=url, snippet="s",
                      source=search._domain(url), trusted=False)


def _articolo_ok(testo="Art. 2043 (Risarcimento per fatto illecito)\nQualunque fatto doloso o "
                 "colposo, che cagiona ad altri un danno ingiusto, obbliga colui che ha "
                 "commesso il fatto a risarcire il danno."):
    return normattiva.ArticleResult(
        ok=True, query_label="Art. 2043 c.c.", act_title="REGIO DECRETO 16 marzo 1942, n. 262",
        article_heading="Art. 2043 — Risarcimento per fatto illecito", text=testo,
        in_force_from="04/07/1942", permalink="https://www.normattiva.it/uri-res/N2Ls?urn",
        versions=1)


@pytest.fixture()
def store(tmp_path):
    return cache.reset(tmp_path / "c.sqlite", interval=0.0)


@pytest.fixture(autouse=True)
def pulito():
    search.cache_clear()
    enrich.cache_clear()
    yield
    search.cache_clear()
    enrich.cache_clear()


# ----------------------------------------------------------- ARTICOLO (Normattiva)
def test_articolo_secondo_giro_dalla_cache_senza_ricontattare_normattiva(store, monkeypatch):
    chiamate = []
    monkeypatch.setattr(normattiva, "fetch_article",
                        lambda ref: chiamate.append(1) or _articolo_ok())
    ref = lawref.parse("art 2043 codice civile")

    a1 = app_mod._articolo_payload(ref)
    a2 = app_mod._articolo_payload(ref)

    assert len(chiamate) == 1, "il secondo giro deve uscire dalla cache"
    assert a1["text"] == a2["text"] and a1["ok"] and a2["ok"]


def test_articolo_dichiara_fonte_e_data_di_verifica(store, monkeypatch):
    monkeypatch.setattr(normattiva, "fetch_article", lambda ref: _articolo_ok())
    a = app_mod._articolo_payload(lawref.parse("art 2043 codice civile"))
    p = a["provenienza"]
    assert p["fonte"] == "Normattiva"
    assert p["verificato_il"].endswith("Z") and p["copia_non_aggiornata"] is False
    assert "network_error" not in a            # dettaglio interno, non va esposto


def test_articolo_il_formato_storico_non_cambia(store, monkeypatch):
    """Il frontend dipende da queste chiavi: la cache non deve toglierne nessuna."""
    monkeypatch.setattr(normattiva, "fetch_article", lambda ref: _articolo_ok())
    a = app_mod._articolo_payload(lawref.parse("art 2043 codice civile"))
    for k in ("ok", "query_label", "act_title", "article_heading", "text", "in_force_from",
              "permalink", "updates", "error", "abrogato", "versions", "vigenza"):
        assert k in a


def test_copia_vecchia_non_si_serve_come_aggiornata(store, monkeypatch):
    """Oltre la soglia il testo si RICONTROLLA su Normattiva: se e' cambiato, si vede il nuovo."""
    monkeypatch.setattr(app_mod, "FRESCO_RICERCA", 0.05)     # 50 ms
    versioni = iter([_articolo_ok("Art. 2043 vecchio testo " * 4),
                     _articolo_ok("Art. 2043 TESTO MODIFICATO " * 4)])
    monkeypatch.setattr(normattiva, "fetch_article", lambda ref: next(versioni))
    ref = lawref.parse("art 2043 codice civile")

    assert "vecchio" in app_mod._articolo_payload(ref)["text"]
    time.sleep(0.1)
    nuovo = app_mod._articolo_payload(ref)
    assert "MODIFICATO" in nuovo["text"], "scaduta la soglia va ricontrollata, non servita"
    assert nuovo["provenienza"]["copia_non_aggiornata"] is False


def test_normattiva_giu_copia_vecchia_solo_se_segnalata(store, monkeypatch):
    monkeypatch.setattr(app_mod, "FRESCO_RICERCA", 0.05)
    stato = {"giu": False}

    def fetch(ref):
        if stato["giu"]:
            return normattiva.ArticleResult(ok=False, error="down", network_error=True)
        return _articolo_ok()
    monkeypatch.setattr(normattiva, "fetch_article", fetch)
    ref = lawref.parse("art 2043 codice civile")

    app_mod._articolo_payload(ref)
    time.sleep(0.1)
    stato["giu"] = True
    a = app_mod._articolo_payload(ref)
    assert a["ok"] and a["provenienza"]["copia_non_aggiornata"] is True


def test_normattiva_giu_e_nessuna_copia_errore_onesto(store, monkeypatch):
    monkeypatch.setattr(normattiva, "fetch_article", lambda ref: normattiva.ArticleResult(
        ok=False, error="down", network_error=True))
    a = app_mod._articolo_payload(lawref.parse("art 2043 codice civile"))
    assert a["ok"] is False and a["text"] == ""
    assert "Normattiva non risponde" in a["error"]      # nessun testo inventato


def test_articolo_inesistente_mantiene_il_messaggio_preciso(store, monkeypatch):
    finto = lambda ref: normattiva.ArticleResult(      # noqa: E731
        ok=False, error="Articolo 99999 non individuato nell'atto.")
    monkeypatch.setattr(normattiva, "fetch_article", finto)
    monkeypatch.setattr(app_mod, "fetch_article", finto)   # app.py lo importa per nome
    a = app_mod._articolo_payload(lawref.parse("art 99999 codice civile"))
    assert a["ok"] is False and "non individuato" in a["error"]


def test_richieste_concorrenti_stesso_articolo_un_solo_recupero(store, monkeypatch):
    chiamate = []

    def lento(ref):
        chiamate.append(1)
        time.sleep(0.15)
        return _articolo_ok()
    monkeypatch.setattr(normattiva, "fetch_article", lento)
    ref = lawref.parse("art 2043 codice civile")

    out = []
    ts = [threading.Thread(target=lambda: out.append(app_mod._articolo_payload(ref)))
          for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(chiamate) == 1 and all(o["ok"] for o in out) and len(out) == 6


def test_cache_condivisa_con_le_pagine_articolo(store, monkeypatch):
    """Una ricerca scalda la pagina SEO e viceversa: stessa chiave di cache."""
    import pagine
    chiamate = []
    monkeypatch.setattr(normattiva, "fetch_article",
                        lambda ref: chiamate.append(1) or _articolo_ok())
    app_mod._articolo_payload(lawref.parse("art 2043 codice civile"))

    from fastapi.testclient import TestClient
    r = TestClient(app_mod.app).get("/codice-civile/art-2043")
    assert r.status_code == 200 and len(chiamate) == 1
    assert pagine  # (importato per chiarezza: stesso modulo che serve la pagina)


# ----------------------------------------------------------------- RICERCA WEB
def test_ricerca_web_ripetuta_non_ricontatta_il_motore():
    n = []

    def engine(q, k, dedupe="domain"):
        n.append(1)
        return [_hit("https://www.brocardi.it/a")]
    search._engines = lambda: [engine]
    r1 = search.web_search("art 2043 interpretazione", 6)
    r2 = search.web_search("art 2043 interpretazione", 6)
    assert len(n) == 1 and r1 == r2


def test_ogni_risultato_dichiara_quando_e_stato_consultato():
    search._engines = lambda: [lambda q, k, dedupe="domain": [_hit("https://x.it/a")]]
    h = search.web_search("q1", 3)[0]
    assert h["consultato_il"].endswith("Z")


def test_ricerca_senza_risultati_non_resta_in_cache_a_lungo():
    """Un blocco momentaneo non deve diventare 'nessun risultato' per ore."""
    stato = {"n": 0}

    def engine(q, k, dedupe="domain"):
        stato["n"] += 1
        return [] if stato["n"] == 1 else [_hit("https://x.it/a")]
    search._engines = lambda: [engine]
    assert search.web_search("q2", 3) == []
    assert search.WEB_TTL_VUOTO < 120
    with search._web_lock:                       # simula il passare dei secondi
        for k, (scad, v) in list(search._web_cache.items()):
            search._web_cache[k] = (time.monotonic() - 1, v)
    assert len(search.web_search("q2", 3)) == 1


def test_richieste_identiche_in_parallelo_interrogano_il_motore_una_volta():
    n = []

    def engine(q, k, dedupe="domain"):
        n.append(1)
        time.sleep(0.15)
        return [_hit("https://x.it/a")]
    search._engines = lambda: [engine]
    ts = [threading.Thread(target=lambda: search.web_search("q3", 3)) for _ in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(n) == 1


def test_provider_che_fallisce_viene_saltato_poi_riprovato():
    def startpage(q, k, dedupe="domain"):
        search._provider_ko("startpage")
        return []
    startpage.__name__ = "_startpage"
    chiamate = {"ddg": 0}

    def ddg(q, k, dedupe="domain"):
        chiamate["ddg"] += 1
        return [_hit("https://x.it/z")]
    ddg.__name__ = "_ddg"
    search._engines = lambda: [startpage, ddg]

    search.web_search("a", 3)
    search.web_search("b", 3)                       # secondo fallimento -> pausa
    assert search._provider_in_pausa("startpage")
    search.web_search("c", 3)                       # startpage saltato, si va dritti a ddg
    assert chiamate["ddg"] == 3


def test_tutti_i_provider_in_pausa_si_prova_comunque():
    search._provider_ko("startpage"); search._provider_ko("startpage")

    def startpage(q, k, dedupe="domain"):
        return [_hit("https://x.it/s")]
    startpage.__name__ = "_startpage"
    search._engines = lambda: [startpage]
    assert len(search.web_search("solo", 3)) == 1


# ----------------------------------------------------------------- PAGINE FONTE
def test_pagina_fonte_scaricata_una_volta(monkeypatch):
    n = []
    monkeypatch.setattr(enrich, "_scarica", lambda url: n.append(url) or "<p>testo</p>")
    enrich._get("https://x.it/p")
    enrich._get("https://x.it/p")
    assert len(n) == 1


def test_pagina_fallita_non_si_ritenta_subito_ma_neppure_per_sempre(monkeypatch):
    n = []
    monkeypatch.setattr(enrich, "_scarica", lambda url: n.append(url) or None)
    assert enrich._get("https://x.it/q") is None
    assert enrich._get("https://x.it/q") is None
    assert len(n) == 1 and enrich.PAGINA_TTL_FALLITA <= 300


def test_decodifica_utf8_e_latin1():
    assert enrich._decodifica("perché è già".encode("utf-8"), None) == "perché è già"
    assert "perché" in enrich._decodifica("perché è già".encode("latin-1"), "ISO-8859-1")


def test_sintesi_identica_servita_dalla_cache(monkeypatch):
    n = []
    monkeypatch.setattr(enrich, "_enrich",
                        lambda q, urls: n.append(1) or {"sintesi": [{"text": "x"}],
                                                       "brocardi": {}})
    enrich.enrich("Art. 2043", ["https://a.it/1"], ["https://b.it/2"])
    enrich.enrich("Art. 2043", ["https://a.it/1"], ["https://b.it/2"])
    assert len(n) == 1


def test_sintesi_vuota_per_errore_momentaneo_non_resta_a_lungo(monkeypatch):
    monkeypatch.setattr(enrich, "_enrich", lambda q, urls: {"sintesi": [], "brocardi": {}})
    enrich.enrich("Art. 1", ["https://a.it/1"], [])
    (scad, _), = [v for v in enrich._sintesi.values()]
    assert scad - time.monotonic() <= enrich.PAGINA_TTL_FALLITA + 1


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
