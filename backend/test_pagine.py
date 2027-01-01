"""Test delle pagine server-rendered e della cache (nessuna rete).

Normattiva e' sostituita da funzioni finte: si verificano URL canonici, codici di
stato (200/301/404/503), cache (fresco, scaduto, negativo, lastmod reale), escaping
del testo, sitemap.

Avvio:  python3 -m pytest backend/test_pagine.py -q
        oppure  python3 backend/test_pagine.py
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="ne-test-"))
os.environ.pop("PUBLIC_URL", None)

from fastapi.testclient import TestClient  # noqa: E402

import app as app_mod  # noqa: E402
import cache  # noqa: E402
import catalogo  # noqa: E402
import normattiva  # noqa: E402
import pagine  # noqa: E402
from normattiva import ArticleResult, IndexResult  # noqa: E402

_PICK_ORIG = normattiva._pick_article_link

client = TestClient(app_mod.app)
CHIAMATE = []

TESTO = "Qualunque fatto doloso o colposo, che cagiona ad altri un danno ingiusto, " \
        "obbliga colui che ha commesso il fatto a risarcire il danno."


def _ok(ref):
    CHIAMATE.append(ref.articolo)
    return ArticleResult(ok=True, query_label=ref.label, act_title="REGIO DECRETO 16 marzo 1942, n. 262",
                         article_heading="Art. 2043 — (Risarcimento per fatto illecito)",
                         text=TESTO, in_force_from="21/04/1942",
                         permalink="https://www.normattiva.it/uri-res/N2Ls?urn:x", versions=1)


def _nontrovato(ref):
    CHIAMATE.append(ref.articolo)
    return ArticleResult(ok=False, query_label=ref.label, error="Articolo non individuato")


def _giu(ref):
    CHIAMATE.append(ref.articolo)
    return ArticleResult(ok=False, query_label=ref.label, error="timeout", network_error=True)


def _indice(ref):
    return IndexResult(ok=True, label="c.c.", act_title="Codice civile", total=3, groups=[
        {"partition": "LIBRO IV", "articles": [{"num": "2043"}, {"num": "2043 bis"},
                                                {"num": "2044"}, {"num": "2043"}]}])


def _drena():
    """Attende gli aggiornamenti in background (executor a 1 thread, FIFO)."""
    cache.store()._bg.submit(lambda: None).result(timeout=10)


def _setup(fetch=_ok, index=_indice):
    cache.reset(Path(tempfile.mkdtemp(prefix="ne-cache-")) / "c.sqlite", interval=0.0)
    normattiva.fetch_article = fetch
    normattiva.fetch_index = index
    # app.py li importa per nome: senza questo i test interrogherebbero Normattiva VERA
    app_mod.fetch_article = fetch
    app_mod.fetch_index = index
    CHIAMATE.clear()


# -------------------------------------------------------------- catalogo / URL
def test_slug_andata_e_ritorno_sul_catalogo():
    for slug, atto in catalogo.CATALOGO.items():
        assert catalogo.slug_di(atto.ref_articolo("1")) == slug
        assert catalogo.canonico(slug) == slug


def test_norm_articolo():
    assert catalogo.norm_articolo("2043") == "2043"
    for v in ("2-bis", "2bis", "2 bis", "2-BIS"):
        assert catalogo.norm_articolo(v) == "2-bis", v
    assert catalogo.norm_articolo("25-terdecies") == "25-terdecies"   # non "ter"
    assert catalogo.norm_articolo("2043-foo") is None
    assert catalogo.norm_articolo("abc") is None


def test_slug_numerici():
    a = catalogo.atto_da_slug("legge-241-1990")
    assert (a.ref.tipo, a.ref.numero, a.ref.anno) == ("legge", 241, 1990)
    assert not a.in_sitemap
    assert catalogo.atto_da_slug("dlgs-196-2003").ref.tipo == "decreto legislativo"
    assert catalogo.atto_da_slug("pippo-1-2000") is None
    # codice di procedura penale = d.P.R. 447/1988 senza allegato -> slug leggibile
    assert catalogo.canonico("dpr-447-1988") == "codice-procedura-penale"


def test_query_equivalente_e_riconosciuta_da_lawref():
    import lawref
    for slug, atto in catalogo.CATALOGO.items():
        r = lawref.parse(atto.query("2-bis"))
        assert r and r.articolo == "2-bis", slug
        assert catalogo.slug_di(r) == slug, (slug, r)


# --------------------------------------------------------------- stati HTTP
def test_200_testo_nell_html_senza_javascript():
    _setup()
    r = client.get("/codice-civile/art-2043")
    assert r.status_code == 200
    assert TESTO in r.text                       # il testo e' nell'HTML iniziale
    # La rubrica e' in grassetto: si distingue dal riferimento, che e' il numero.
    assert ("<h1 id=\"art-title\">Art. 2043 Codice civile — "
            "<strong>Risarcimento per fatto illecito</strong></h1>") in r.text
    assert "<title>Art. 2043 c.c. — Risarcimento per fatto illecito</title>" in r.text
    assert 'rel="canonical" href="http://testserver/codice-civile/art-2043"' in r.text
    assert 'content="index, follow"' in r.text
    assert "Fa fede la pubblicazione nella Gazzetta Ufficiale" in r.text
    assert r.headers["cache-control"].startswith("public")


def test_un_solo_h1_e_jsonld_valido():
    _setup()
    html = client.get("/codice-civile/art-2043").text
    assert len(re.findall(r"<h1\b", html)) == 1
    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    graph = json.loads(m.group(1))["@graph"]
    ld = next(x for x in graph if x["@type"] == "Legislation")
    assert ld["legislationLegalForce"].endswith("InForce")
    bc = next(x for x in graph if x["@type"] == "BreadcrumbList")
    assert [i["name"] for i in bc["itemListElement"]] == ["Norma Express", "Codice civile",
                                                          "Art. 2043"]
    ini = json.loads(re.search(r'id="articolo-iniziale">(.*?)</script>', html, re.S).group(1))
    assert ini["payload"]["query"] == "art 2043 codice civile"
    assert ini["art"]["article"]["text"] == TESTO


def test_301_verso_url_canonico():
    _setup()
    for v in ("/cc/art-2043", "/Codice-Civile/art-2043", "/codice-civile/art-2043BIS",
              "/dpr-447-1988/art-1"):
        r = client.get(v, follow_redirects=False)
        assert r.status_code == 301, v
    assert client.get("/cc/art-2043", follow_redirects=False).headers["location"] == \
        "/codice-civile/art-2043"
    assert client.get("/codice-civile/art-2043BIS", follow_redirects=False) \
        .headers["location"] == "/codice-civile/art-2043-bis"


def test_404_atto_o_articolo_non_validi_senza_chiamare_normattiva():
    _setup()
    assert client.get("/pippo/art-1").status_code == 404
    assert client.get("/codice-civile/art-xyz").status_code == 404
    assert CHIAMATE == []


def test_404_articolo_inesistente_e_cache_negativa():
    _setup(fetch=_nontrovato)
    r = client.get("/codice-civile/art-99999")
    assert r.status_code == 404
    assert 'content="noindex, follow"' in r.text
    client.get("/codice-civile/art-99999")
    assert CHIAMATE == ["99999"]                 # la seconda volta: cache negativa


def test_503_se_normattiva_giu_e_nessuna_copia():
    _setup(fetch=_giu)
    r = client.get("/codice-civile/art-2043")
    assert r.status_code == 503
    assert r.headers["retry-after"] == "3600"
    client.get("/codice-civile/art-2043")
    assert CHIAMATE == ["2043", "2043"]          # l'errore transitorio NON va in cache


def test_copia_vecchia_servita_se_normattiva_giu():
    _setup()
    client.get("/codice-civile/art-2043")
    st = cache.store()
    with st._db() as c:                           # copia oltre la finestra stale
        c.execute("UPDATE voci SET fetched_at=?", (time.time() - cache.STALE_MAX - 10,))
    normattiva.fetch_article = _giu
    r = client.get("/codice-civile/art-2043")
    assert r.status_code == 200 and TESTO in r.text


def test_cache_fresca_non_richiama_normattiva():
    _setup()
    client.get("/codice-civile/art-2043")
    client.get("/codice-civile/art-2043")
    assert CHIAMATE == ["2043"]


def test_scaduta_servita_subito_e_riaggiornata():
    _setup()
    client.get("/codice-civile/art-2043")
    st = cache.store()
    with st._db() as c:
        c.execute("UPDATE voci SET fetched_at=?", (time.time() - cache.FRESH - 10,))
    r = client.get("/codice-civile/art-2043")
    assert r.status_code == 200
    st._bg.submit(lambda: None).result(5)          # attende il refresh in background
    assert CHIAMATE == ["2043", "2043"]


def test_lastmod_cambia_solo_se_cambia_il_testo():
    _setup()
    st = cache.store()
    st._save("k", "g", "1", cache.OK, {"text": "a"})
    t1 = st._row("k")["changed_at"]
    time.sleep(0.01)
    st._save("k", "g", "1", cache.OK, {"text": "a"})
    assert st._row("k")["changed_at"] == t1
    st._save("k", "g", "1", cache.OK, {"text": "b"})
    assert st._row("k")["changed_at"] > t1


def test_etag_304():
    _setup()
    client.get("/codice-civile/art-2043")
    _drena()                                      # l'indice arriva in background
    r = client.get("/codice-civile/art-2043")
    r2 = client.get("/codice-civile/art-2043", headers={"If-None-Match": r.headers["etag"]})
    assert r2.status_code == 304


def test_testo_escapato():
    def cattivo(ref):
        return ArticleResult(ok=True, article_heading="Art. 1", permalink="https://x",
                             text='<script>alert(1)</script> "virgolette" </script>')
    _setup(fetch=cattivo)
    html = client.get("/costituzione/art-1").text
    assert "<script>alert(1)" not in html
    assert "&lt;script&gt;alert(1)" in html
    # anche dentro il JSON iniziale nessun </script> che chiuda il blocco
    blocco = re.search(r'id="articolo-iniziale">(.*?)</script>', html, re.S).group(1)
    assert "<" not in blocco


def test_rubrica():
    assert pagine.rubrica("Art. 2043 — (Risarcimento per fatto illecito)") == \
        "Risarcimento per fatto illecito"
    assert pagine.rubrica("Art. 416-bis. Associazioni di tipo mafioso") == \
        "Associazioni di tipo mafioso"
    assert pagine.rubrica("Art. 21") == ""


# ------------------------------------------------------------------ sitemap
def test_sitemap_index_e_per_atto():
    _setup()
    idx = client.get("/sitemap.xml").text
    assert "/sitemaps/home.xml" in idx and "/sitemaps/codice-civile.xml" in idx
    client.get("/codice-civile/art-2044")         # questo e' in cache -> ha lastmod
    sm = client.get("/sitemaps/codice-civile.xml").text
    locs = re.findall(r"<loc>(.*?)</loc>", sm)
    assert locs == ["http://testserver/codice-civile",
                    "http://testserver/codice-civile/art-2043",
                    "http://testserver/codice-civile/art-2043-bis",
                    "http://testserver/codice-civile/art-2044"]
    assert sm.count("<lastmod>") == 1
    assert client.get("/sitemaps/legge-241-1990.xml").status_code == 404


def test_sitemap_503_se_indice_irraggiungibile_e_cache_vuota():
    _setup(index=lambda ref: IndexResult(ok=False, network_error=True))
    assert client.get("/sitemaps/codice-penale.xml").status_code == 503


# ---------------------------------------------------------------- home
def test_home_invariata_e_rotte_esistenti():
    _setup()
    h = client.get("/")
    assert h.status_code == 200 and 'content="index, follow"' in h.text
    assert 'id="articolo-iniziale"' not in h.text and "<h1 class=\"brand-title\">" in h.text
    assert 'content="noindex, follow"' in client.get("/?q=licenziamento").text
    assert client.get("/assets/style.css").status_code == 200
    assert "Sitemap:" in client.get("/robots.txt").text
    assert client.get("/api/health").json()["status"] == "ok"


# ------------------------------------------- articoli bis/ter (bug 416-bis -> 416)
_FIX = Path(__file__).resolve().parent / "fixtures" / "cp_416_links.html"


def _scelto(articolo):
    url, versioni = _PICK_ORIG(_FIX.read_text(), articolo, "1")
    return url, versioni


def test_bis_ter_scelgono_il_sottoarticolo_giusto_su_link_reali():
    url, v = _scelto("416-bis")
    assert "idArticolo=416&art.idSottoArticolo=2&art.idSottoArticolo1=10" in url, url
    assert "imUpdate" not in url and v == 10          # vigente; 10 versioni del 416-bis
    url, _ = _scelto("416")
    assert "idSottoArticolo=1&" in url, url           # l'articolo base resta il base
    url, _ = _scelto("416-ter")
    assert "idSottoArticolo=3&" in url, url
    assert _scelto("416-quater") == (None, 0)          # non esiste: nessun ripiego sul 416


def test_articolo_coincide_rete_di_sicurezza():
    assert not normattiva.articolo_coincide("Art. 416. (Associazione per delinquere)", "416-bis")
    assert normattiva.articolo_coincide("Art. 416-bis. Associazioni di tipo mafioso", "416-bis")
    assert normattiva.articolo_coincide("Art. 2 bis Conseguenze per il ritardo", "2-bis")
    assert normattiva.articolo_coincide("Art. 21 Tutti hanno diritto", "21")
    assert normattiva.articolo_coincide("Tutti hanno diritto", "21")   # senza "Art.": si accetta
    assert not normattiva.articolo_coincide("Art. 25-undecies (Reati)", "25-duodecies")


def test_rubrica_dal_testo_se_manca_nell_intestazione():
    assert pagine.rubrica("Art. 2043", "Art. 2043. (Risarcimento per fatto illecito). Qualunque") \
        == "Risarcimento per fatto illecito"
    assert pagine.rubrica("Art. 21", "Art. 21 Tutti hanno diritto") == ""
    assert pagine.rubrica("Art. 416-bis", "Art. 416-bis. Associazioni di tipo mafioso") == ""


def test_rubrica_testo_e_una_porzione_esatta_del_testo():
    for t, atteso in [
        ("Art. 14-bis\n(((Regime di sorveglianza particolare). ))\n((\n1. Possono essere (a) altri.))",
         "(((Regime di sorveglianza particolare). ))"),
        ("Art. 2043.\n(Risarcimento per fatto illecito).\nQualunque fatto.", "(Risarcimento per fatto illecito)."),
        ("Art. 416-bis.\nAssociazioni di tipo mafioso anche straniere\nChiunque fa parte.",
         "Associazioni di tipo mafioso anche straniere"),
        ("Art. 3\n((ARTICOLO ABROGATO DAL D.LGS. 1/2000))", ""),
        ("Art. 5\n1. Il personale (di ruolo) svolge.\n2. Altro.", ""), ("", "")]:
        r = pagine.rubrica_testo(t)
        assert r == atteso and r in t, (t, r)
    assert pagine.rubrica_testo("Art. 21\nTutti hanno diritto\nAltro testo", riga=False) == ""


def test_versione_dati_svuota_la_cache_vecchia():
    path = Path(tempfile.mkdtemp(prefix="ne-ver-")) / "c.sqlite"
    st = cache.Store(path, 0)
    st._save("art:codice-penale:416-bis", "art:codice-penale", "416-bis", cache.OK,
             {"text": "Art. 416. (testo sbagliato)"})
    with st._db() as c:
        c.execute("PRAGMA user_version=1")                # dati della logica vecchia
    st2 = cache.Store(path, 0)
    assert st2._row("art:codice-penale:416-bis") is None



# --------------------------------------------- indice dei codici (bug sitemap)
_FIX_CC = Path(__file__).resolve().parent / "fixtures" / "cc_indice.html"


def test_indice_codice_solo_articoli_dell_allegato():
    """Bug produzione: l'indice del c.c. dava i 2 articoli del R.D. di approvazione
    (flagTipoArticolo=0) invece dei 3.218 del codice (allegato 2, etichette "art. N").
    Fixture = pagina Normattiva reale ridotta, con corpo, allegato 1 e allegato 2."""
    html = _FIX_CC.read_text()
    groups = normattiva._parse_index(html, catalogo.CATALOGO["codice-civile"].ref)
    nums = [a["num"] for g in groups for a in g["articles"]]
    attesi = []
    for link, lab in re.findall(r"showArticle\('(/atto/caricaArticolo\?[^']+)'[^>]*>([^<]+)</a>", html):
        lab = lab.strip()
        if "flagTipoArticolo=2" in link and lab.startswith("art.") and "idSottoArticolo1=10" in link:
            n = lab[4:].strip()
            if n not in attesi:
                attesi.append(n)
    assert nums == attesi and nums[:3] == ["1", "2", "3"]
    assert groups[0]["partition"].startswith("DELLE PERSONE E DELLA FAMIGLIA")
    assert all(re.fullmatch(r"\d+( [a-z]+)?", n) for n in nums)


# ------------------------------------------------ /api/articolo in cache
def _api(q, **kw):
    return client.post("/api/articolo", json={"query": q, **kw}).json()


def test_api_articolo_usa_la_cache_condivisa_con_le_pagine():
    _setup()
    client.get("/codice-civile/art-2043")              # la pagina riempie la cache
    r = _api("art 2043 cc")
    assert CHIAMATE == ["2043"]                         # nessuna seconda richiesta
    a = r["article"]
    assert a["ok"] and a["text"] == TESTO and a["provenienza"]["verificato_il"]
    assert r["page_url"] == r["url_condivisibile"] == "/codice-civile/art-2043"


def test_api_articolo_url_condivisibile_solo_per_puro_riferimento():
    _setup()
    assert _api("art 2043 cc risarcimento")["url_condivisibile"] is None
    r = _api("art 2043 cc al 6/3/2015")
    assert r["url_condivisibile"] is None and r["article"]["vigenza"] == "2015-03-06"
    assert CHIAMATE == ["2043"]                         # stessa voce di cache


def test_api_articolo_non_trovato_e_normattiva_giu():
    _setup(fetch=_nontrovato)
    r = _api("art 9999 cc")
    assert not r["article"]["ok"] and r["page_url"] is None and r["url_condivisibile"] is None
    _setup(fetch=_giu)
    a = _api("art 2043 cc")["article"]
    assert not a["ok"] and "Normattiva non risponde" in a["error"]


def test_api_indice_con_link_alle_pagine():
    _setup()
    r = _api("codice civile")
    assert r["mode"] == "index" and r["url_condivisibile"] == "/codice-civile"
    voci = r["index"]["groups"][0]["articles"]
    assert voci[1]["num"] == "2043 bis" and voci[1]["url"] == "/codice-civile/art-2043-bis"
    assert voci[1]["q"] == "art 2043 bis codice civile"
    # la query del chip deve riaprire lo STESSO articolo (bug: apriva il R.D. di approvazione)
    r2 = _api(voci[1]["q"])
    assert r2["page_url"] == "/codice-civile/art-2043-bis"


# ------------------------------------------------ fase 2: rete interna
def test_pagina_indice_atto():
    _setup()
    r = client.get("/codice-civile")
    assert r.status_code == 200 and len(re.findall(r"<h1\b", r.text)) == 1
    assert 'href="/codice-civile/art-2043-bis"' in r.text and 'id="p0"' in r.text
    assert '<link rel="canonical" href="http://testserver/codice-civile"' in r.text
    for alias in ("/cc", "/CODICE-CIVILE"):
        x = client.get(alias, follow_redirects=False)
        assert x.status_code == 301 and x.headers["location"] == "/codice-civile"
    assert client.get("/pippo").status_code == 404
    assert client.get("/robots.txt").text.startswith("User-agent")   # non intercettato


def test_home_linka_gli_indici():
    _setup()
    h = client.get("/").text
    for slug in catalogo.CATALOGO:
        assert f'href="/{slug}"' in h


def test_pagina_articolo_breadcrumb_prec_succ():
    _setup()
    client.get("/codice-civile/art-2043-bis")
    _drena()                                            # indice arrivato
    h = client.get("/codice-civile/art-2043-bis").text
    assert 'rel="prev" href="/codice-civile/art-2043"' in h
    assert 'rel="next" href="/codice-civile/art-2044"' in h
    assert 'href="/codice-civile#p0" class="bc-part">LIBRO IV<' in h


def test_rinvii_interni_prudenti():
    atto = catalogo.CATALOGO["codice-civile"]
    nums = {"2043", "2043-bis", "2044", "2059"}
    t = ("Si applica l'art. 2059 e l'articolo 2044, primo comma, del presente codice; "
         "non l'art. 7 della legge 241/1990, ne' la legge 24 novembre 1981, n. 689, art. 2044; "
         "l'art. 9999 non esiste; l'art. 2043 e' questo; art. 2043-bis. <b>x</b>")
    out = str(pagine.testo_con_rinvii(t, atto, "2043", nums))
    links = re.findall(r'href="([^"]+)"', out)
    assert links == ["/codice-civile/art-2059", "/codice-civile/art-2044",
                     "/codice-civile/art-2043-bis"]
    assert "&lt;b&gt;x&lt;/b&gt;" in out               # il testo resta escapato


def test_rinvii_casi_reali_codice_penale():
    """Testi REALI Normattiva (c.p. 157 e 416-bis) che davano link sbagliati."""
    cp = catalogo.CATALOGO["codice-penale"]
    nums = {"51", "69", "572", "7", "36", "61", "99", "407"}
    t157 = ("si applicano le disposizioni dell'articolo 69 e il tempo; per i reati di cui "
            "all' articolo 51, commi 3-bis e 3-quater, del codice di procedura penale e per "
            "il reato di cui all'articolo 572 e per i reati")
    assert re.findall(r'href="([^"]+)"', str(pagine.testo_con_rinvii(t157, cp, "157", nums))) \
        == ["/codice-penale/art-69", "/codice-penale/art-572"]
    # note di aggiornamento: articoli dell'atto MODIFICATIVO, mai collegati
    t416 = ("Chiunque fa parte, ai sensi dell'articolo 61, numero 5)...\n-------------\n"
            "AGGIORNAMENTO (12)\nLa L. 13 settembre 1982, n. 646 ha disposto (con l'art. 7, "
            "comma 1) che le pene; art. 99 del codice penale")
    assert re.findall(r'href="([^"]+)"', str(pagine.testo_con_rinvii(t416, cp, "416-bis", nums))) \
        == ["/codice-penale/art-61"]
    # c.c. 1418 (reale): la frase DOPO ("...stabiliti dalla legge") non annulla il rinvio
    cc = catalogo.CATALOGO["codice-civile"]
    t1418 = ("requisiti stabiliti dall'art. 1346. Il contratto e' altresi' nullo negli altri "
             "casi stabiliti dalla legge.")
    assert "/codice-civile/art-1346" in str(pagine.testo_con_rinvii(t1418, cc, "1418", {"1346"}))
    # sigle: esterne no, la propria si'
    assert "href" not in str(pagine.testo_con_rinvii("art. 5 l. 241/1990", cp, "1", {"5"}))
    assert "href" not in str(pagine.testo_con_rinvii("art. 99 c.p.p.", cp, "1", nums))
    assert "/codice-penale/art-99" in str(pagine.testo_con_rinvii("art. 99 c.p.", cp, "1", nums))
    # "del codice penale" dentro il codice penale e' un rinvio interno legittimo
    t = "le circostanze di cui all'art. 99, quarto comma, del codice penale"
    assert "/codice-penale/art-99" in str(pagine.testo_con_rinvii(t, cp, "1", nums))


def test_rubrica_su_riga_senza_parentesi():
    t = "Art. 416-bis.\nAssociazioni di tipo mafioso anche straniere\nChiunque fa parte..."
    assert pagine.rubrica("Art. 416-bis.", t) == "Associazioni di tipo mafioso anche straniere"
    # Costituzione: nessuna rubrica ufficiale, mai inventarla
    c = "Art. 21\nTutti hanno diritto di manifestare il proprio pensiero\nLa stampa..."
    assert pagine.rubrica("Art. 21", c, riga=False) == ""
    # un comma (punto finale / numero) non e' una rubrica
    assert pagine.rubrica("Art. 1", "Art. 1\nL'Italia e' una Repubblica.\nLa sovranita'") == ""
    assert pagine.rubrica("Art. 5", "Art. 5\n1. Il giudice decide\n2. Altro") == ""
    # parti modificate tra (( )) (testi reali Normattiva, c.c. 2545-quinquiesdecies e 2409-noviesdecies)
    assert pagine.rubrica("", "Art. 2545-quinquiesdecies.\n(( (Controllo giudiziario).))\n((I fatti...")\
        == "Controllo giudiziario"
    assert pagine.rubrica("", "Art. 2409-noviesdecies.\n((Revisione legale dei conti))\n((La revisione"
                              " legale dei conti...))") == "Revisione legale dei conti"


def test_q_di_puro_riferimento_reindirizza_alla_pagina():
    _setup()
    r = client.get("/?q=art 2043 cc", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/codice-civile/art-2043"
    assert client.get("/?q=art 2043 cc&embed=1", follow_redirects=False).status_code == 200
    r = client.get("/?q=licenziamento art 18 statuto lavoratori", follow_redirects=False)
    assert r.status_code == 200 and 'content="noindex, follow"' in r.text


def test_server_timing():
    _setup()
    assert client.get("/api/health").headers["server-timing"].startswith("app;dur=")


def test_suffissi_latini_coerenti_ovunque():
    """noviesdecies mancava da catalogo/lawref: art. 2409-noviesdecies c.c. fuori sitemap."""
    import lawref
    assert set(catalogo.LATINI) == set(normattiva.ORDINALI)
    for suf in catalogo.LATINI:
        assert catalogo.norm_articolo(f"12 {suf}") == f"12-{suf}"
        assert lawref.parse(f"art 12 {suf} cc").articolo == f"12-{suf}", suf

if __name__ == "__main__":
    falliti = 0
    orig = (normattiva.fetch_article, normattiva.fetch_index)
    for nome, fn in sorted(globals().items()):
        if not nome.startswith("test_") or not callable(fn):
            continue
        try:
            fn()
            print("  ok   " + nome)
        except Exception as e:                    # noqa: BLE001
            falliti += 1
            print("  FAIL " + nome + "  " + repr(e))
        finally:
            normattiva.fetch_article, normattiva.fetch_index = orig
            app_mod.fetch_article, app_mod.fetch_index = orig
    print(("TUTTI I TEST PASSATI" if not falliti else "%d TEST FALLITI" % falliti))
    sys.exit(1 if falliti else 0)


def test_asset_versionati_in_cache_lunga_e_font_locali():
    _setup()
    v = pagine.ASSET_V
    home = client.get("/")
    assert f"/assets/style.css?v={v}" in home.text and f"/assets/app.js?v={v}" in home.text
    assert "fonts.googleapis.com" not in home.text and "fonts.gstatic.com" not in home.text
    for url in (f"/assets/style.css?v={v}", f"/assets/app.js?v={v}", "/assets/fonts/inter.woff2"):
        r = client.get(url)
        assert r.status_code == 200 and "immutable" in r.headers["cache-control"], url
    # senza ?v= (o con un'impronta vecchia) si ricontrolla sempre: dopo un deploy niente CSS stantio
    assert client.get("/assets/style.css").headers["cache-control"] == "no-cache"
    assert client.get("/assets/style.css?v=vecchia").headers["cache-control"] == "no-cache"
    assert home.headers["cache-control"] == "no-cache"


def test_immagini_leggere_e_icona_dedicata():
    _setup()
    home = client.get("/").text
    assert "/assets/og-image.jpg" in home and "/assets/apple-touch-icon.png" in home
    assert len(client.get("/assets/og-image.jpg").content) < 60_000
    assert client.get("/assets/apple-touch-icon.png").status_code == 200


def test_titolo_non_supera_60_caratteri_o_perde_il_marchio():
    _setup()
    t = re.search(r"<title>(.*?)</title>", client.get("/codice-civile/art-2043").text, re.S).group(1)
    assert len(t) <= 60, t


def _fetch_con_rinvii(ref):
    CHIAMATE.append(ref.articolo)
    testo = ("Il danno si valuta secondo l'art. 2044 e l'articolo 2043-bis; ancora l'art. 2044. "
             "Non vale l'art. 5 l. 241/1990.")
    return ArticleResult(ok=True, query_label=ref.label, act_title="REGIO DECRETO 16 marzo 1942, n. 262",
                         article_heading=f"Art. {ref.articolo} — (Rubrica {ref.articolo})",
                         text=testo, in_force_from="21/04/1942",
                         permalink="https://www.normattiva.it/uri-res/N2Ls?urn:x", versions=1)


def test_articoli_citati_solo_rinvii_sicuri_senza_duplicati_e_in_ordine():
    _setup(fetch=_fetch_con_rinvii)
    client.get("/codice-civile/art-2043")
    _drena()
    h = client.get("/codice-civile/art-2043").text
    blocco = re.search(r'<nav class="art-collegati.*?</nav>', h, re.S).group(0)
    assert re.findall(r'href="([^"]+)"', blocco) == [
        "/codice-civile/art-2044", "/codice-civile/art-2043-bis"]     # ordine d'apparizione, 2044 una volta
    assert "l. 241/1990" not in blocco and "art-5" not in blocco     # sigla esterna: non citato
    assert "Art. 2043 bis c.c." in blocco


def test_articoli_citati_rubrica_solo_se_gia_in_cache_e_nessun_blocco_senza_rinvii():
    _setup(fetch=_fetch_con_rinvii)
    client.get("/codice-civile/art-2044")                # ora 2044 e' in cache
    client.get("/codice-civile/art-2043")
    _drena()
    n_prima = len(CHIAMATE)
    h = client.get("/codice-civile/art-2043").text
    assert len(CHIAMATE) == n_prima                      # il blocco non interroga Normattiva
    assert "Rubrica 2044" in h and "Rubrica 2043-bis" not in h   # 2043-bis non e' in cache: niente rubrica
    _setup()                                             # TESTO senza rinvii
    client.get("/codice-civile/art-2043"); _drena()
    assert "art-collegati" not in client.get("/codice-civile/art-2043").text
