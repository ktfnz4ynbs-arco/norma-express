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
        return [_hit("https://www.brocardi.it/a")], "ok"
    search._engines = lambda: [engine]
    r1 = search.web_search("art 2043 interpretazione", 6)
    r2 = search.web_search("art 2043 interpretazione", 6)
    assert len(n) == 1 and r1 == r2


def test_ogni_risultato_dichiara_quando_e_stato_consultato():
    search._engines = lambda: [lambda q, k, dedupe="domain": ([_hit("https://x.it/a")], "ok")]
    h = search.web_search("q1", 3)[0]
    assert h["consultato_il"].endswith("Z")


def test_ricerca_senza_risultati_non_resta_in_cache_a_lungo():
    """Un blocco momentaneo non deve diventare 'nessun risultato' per ore."""
    stato = {"n": 0}

    def engine(q, k, dedupe="domain"):
        stato["n"] += 1
        return ([], "bloccato") if stato["n"] == 1 else ([_hit("https://x.it/a")], "ok")
    search._engines = lambda: [engine]
    assert search.web_search("q2", 3) == []
    assert search.WEB_TTL_VUOTO < 120
    with search._web_lock:                       # simula il passare dei secondi
        for k, (scad, v, _esito) in list(search._web_cache.items()):
            search._web_cache[k] = (time.monotonic() - 1, v, _esito)
    assert len(search.web_search("q2", 3)) == 1


def test_richieste_identiche_in_parallelo_interrogano_il_motore_una_volta():
    n = []

    def engine(q, k, dedupe="domain"):
        n.append(1)
        time.sleep(0.15)
        return [_hit("https://x.it/a")], "ok"
    search._engines = lambda: [engine]
    ts = [threading.Thread(target=lambda: search.web_search("q3", 3)) for _ in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(n) == 1


def test_provider_che_fallisce_viene_saltato_poi_riprovato():
    def startpage(q, k, dedupe="domain"):
        search._provider_ko("startpage", "bloccato")
        return [], "bloccato"
    startpage.__name__ = "_startpage"
    chiamate = {"ddg": 0}

    def ddg(q, k, dedupe="domain"):
        chiamate["ddg"] += 1
        return [_hit("https://x.it/z")], "ok"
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
        return [_hit("https://x.it/s")], "ok"
    startpage.__name__ = "_startpage"
    search._engines = lambda: [startpage]
    assert len(search.web_search("solo", 3)) == 1


def test_provider_in_pausa_non_diventa_nessun_risultato():
    """Startpage bloccato e in pausa, DuckDuckGo tace: resta un muro, non un'assenza."""
    search._provider_ko("startpage", "bloccato")
    search._provider_ko("startpage", "bloccato")

    def startpage(q, k, dedupe="domain"):
        raise AssertionError("in pausa: non va interrogato")
    startpage.__name__ = "_startpage"
    search._engines = lambda: [startpage, lambda q, k, dedupe="domain": ([], "nessun_risultato")]
    assert search.cerca("z", 3) == ([], "bloccato")
    assert search.cerca("z", 3) == ([], "bloccato")      # anche dalla cache


class _Risposta:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass


@pytest.mark.parametrize("html,atteso", [
    ("<html>please complete the challenge</html>", "bloccato"),
    ("<html>No results found for your query</html>", "nessun_risultato"),
])
def test_startpage_e_ddg_distinguono_il_muro_dal_vuoto(monkeypatch, html, atteso):
    monkeypatch.setattr(search.rete, "get", lambda *a, **k: _Risposta(html))
    monkeypatch.setattr(search.rete, "post", lambda *a, **k: _Risposta(html))
    assert search._startpage("x", 3) == ([], atteso)
    assert search._ddg("x", 3) == ([], atteso)


def _api(percorso, corpo):
    from fastapi.testclient import TestClient
    return TestClient(app_mod.app).post(percorso, json=corpo).json()


def test_fonti_istituzionali_e_domande_dichiarano_il_blocco(store):
    search._engines = lambda: [lambda q, k, **o: ([], "bloccato")]
    d = _api("/api/istituzionali", {"query": "salario minimo"})
    assert d["ricerca"]["stato"] == "bloccato" and d["ricerca"]["messaggio"]
    assert all(d[k]["stato"] == "bloccato" for k in ("gazzetta", "parlamento", "regionale"))
    assert _api("/api/domanda", {"domanda": "quando si prescrive?"})["ricerca"]["stato"] == "bloccato"
    assert _api("/api/fonti", {"query": "art 2043 codice civile"})["stato_fonti"] == "bloccato"


def test_fonti_istituzionali_usano_la_catena_dei_provider_e_tengono_i_pdf():
    """Prima chiamavano Startpage e DuckDuckGo a mano: la chiave Brave non aveva effetto."""
    opzioni = []

    def brave(q, k, **o):
        opzioni.append(o)
        return [_hit("https://altro.it/a"), _hit("https://www.gazzettaufficiale.it/a.pdf")], "ok"
    search._engines = lambda: [brave]
    d = search.gazzetta_ufficiale("salario minimo")
    assert opzioni == [{"drop_docs": False}]
    assert d["stato"] == "ok" and d["results"][0]["url"].endswith("a.pdf")


def test_home_e_asset_vengono_ricontrollati_dal_browser():
    """Dopo un deploy il browser non deve restare sulla versione vecchia."""
    from fastapi.testclient import TestClient
    c = TestClient(app_mod.app)
    for url in ("/", "/assets/app.js", "/assets/style.css"):
        assert c.get(url).headers["cache-control"] == "no-cache", url
    etag = c.get("/assets/app.js").headers["etag"]
    r = c.get("/assets/app.js", headers={"If-None-Match": etag})
    assert r.status_code == 304 and r.headers["cache-control"] == "no-cache"


def test_brave_con_la_chiave_serve_anche_le_fonti_istituzionali(monkeypatch):
    risposta = _Risposta("")
    risposta.json = lambda: {"web": {"results": [
        {"url": "https://www.gazzettaufficiale.it/a.pdf", "title": "GU", "description": "d"}]}}
    monkeypatch.setattr(search, "BRAVE_KEY", "chiave-di-prova")
    monkeypatch.setattr(search.rete, "get", lambda *a, **k: risposta)
    search._engines = lambda: [search._brave]
    assert search.gazzetta_ufficiale("x")["results"][0]["url"].endswith("a.pdf")   # PDF tenuti
    assert search.cerca("x", 3) == ([], "nessun_risultato")                        # altrove scartati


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


def test_potatura_toglie_solo_le_voci_oltre_la_soglia():
    import cache, time, tempfile
    from pathlib import Path
    cache.reset(Path(tempfile.mkdtemp(prefix="ne-pot-")) / "c.sqlite", interval=0.0)
    st = cache.store()
    st._save("vecchia", "g", "1", cache.OK, {"a": 1})
    st._save("recente", "g", "2", cache.OK, {"a": 2})
    with st._db() as c:
        c.execute("UPDATE voci SET fetched_at=? WHERE chiave='vecchia'",
                  (time.time() - cache.STALE_MAX - 10,))
    assert st.potatura() == 1
    assert st._row("vecchia") is None and st._row("recente") is not None
