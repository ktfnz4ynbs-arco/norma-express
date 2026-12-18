"""Brocardi.it come banca dati giurisprudenziale: ratio, brocardi, spiegazione e MASSIME
della Cassazione per articolo, con estremi completi e link alla singola massima.

Perche' cosi' (verificato sulle pagine reali il 2026-12-18):
- L'indirizzo di un articolo contiene Libro/Titolo/Capo, non deducibili dal numero. Ma la
  sitemap di Brocardi (robots.txt) li elenca TUTTI: una scarica (~230 KB) e si sa l'URL
  esatto di ogni articolo dei codici, senza passare dai motori di ricerca (che da Railway
  sono bloccati). Le pagine dei Libri elencano "Art. N — Rubrica": serve a cercare per
  argomento (rubrica) senza motori.
- La pagina di un articolo pesa ~1 MB e contiene fino a 500 massime: si legge UNA volta,
  si salva la scheda gia' estratta (non l'HTML) e si serve dalla cache.
- Mai bloccante: chi chiama (app.py) fissa un tempo massimo; se Brocardi e' lento la
  lettura prosegue in background e la richiesta dopo trova la scheda pronta.

Solo estrazione di testo reale con link alla fonte (nessuna AI). Il testo ufficiale
dell'articolo resta Normattiva. Brocardi consente la scansione (robots.txt: Disallow
solo /admin/, /backoffice/, /ws.php, /search/?q=): non si usa la sua ricerca interna.
"""
from __future__ import annotations

import html as _html
import json
import os
import re
import threading
import time
import unicodedata
import zlib
from typing import Optional

from bs4 import BeautifulSoup

import cache
import enrich
import giurisprudenza
import lawref
import rete

BASE = "https://www.brocardi.it"
SITEMAP_INDEX = BASE + "/sitemap_index.xml.gz"
UA = enrich.UA
DEADLINE_PAGINA = float(os.environ.get("BROCARDI_DEADLINE", "8"))
MAX_BYTES = 3_000_000
INTERVALLO = float(os.environ.get("BROCARDI_INTERVAL", "0.25"))   # s tra due letture
FRESCO = 3 * 86400                       # scheda: 3 giorni, poi aggiornata in background
STALE_MAX = 60 * 86400
MAX_MASSIME = 150                        # per articolo (le piu' recenti) + le Sezioni Unite
MAX_SU_EXTRA = 20
TESTO_MASSIMA = 400                      # caratteri tenuti per massima

# ---- Atto (LawRef) -> cartella Brocardi. Solo atti VERIFICATI nella sitemap.
_CODICI = {                              # (tipo, anno, numero, allegato)
    ("regio decreto", 1942, 262, "2"): "codice-civile",
    ("regio decreto", 1930, 1398, "1"): "codice-penale",
    ("regio decreto", 1940, 1443, "1"): "codice-di-procedura-civile",
    ("dpr", 1988, 447, None): "codice-di-procedura-penale",
    ("regio decreto", 1942, 267, "1"): "legge-fallimentare",
    ("costituzione", None, None, None): "costituzione",
}
_ALTRI = {                               # (tipo, anno, numero) senza allegato
    ("decreto legislativo", 2008, 81): "testo-unico-sicurezza-sul-lavoro",
    ("decreto legislativo", 2003, 196): "codice-della-privacy",
    ("decreto legislativo", 2005, 206): "codice-del-consumo",
    ("decreto legislativo", 1992, 285): "codice-della-strada",
    ("decreto legislativo", 2023, 36): "codice-dei-contratti-pubblici",
    ("decreto legislativo", 2000, 267): "testo-unico-enti-locali",
    ("dpr", 2001, 380): "testo-unico-edilizia",
    ("decreto legislativo", 2006, 152): "codice-dell-ambiente",
    ("legge", 1941, 633): "legge-diritto-autore",
}
CARTELLE = sorted(set(_CODICI.values()) | set(_ALTRI.values()))
# Per la ricerca per ARGOMENTO si usano solo i codici (i testi unici hanno rubriche meno
# uniformi): meno pagine da leggere, meno rischio di collegamenti fuori tema.
CARTELLE_ARGOMENTO = ["codice-civile", "codice-penale", "codice-di-procedura-civile",
                      "codice-di-procedura-penale"]      # la Costituzione non ha rubriche ufficiali


def cartella(ref) -> Optional[str]:
    if ref is None:
        return None
    k = (ref.tipo, ref.anno, ref.numero, ref.allegato)
    if k in _CODICI:
        return _CODICI[k]
    return _ALTRI.get((ref.tipo, ref.anno, ref.numero)) if not ref.allegato else None


def _chiave_art(art: str) -> str:
    """'416-bis' -> '416bis' (come nell'URL di Brocardi)."""
    return (art or "").lower().replace("-", "")


# ------------------------------------------------------------------ cache propria
_store_lock = threading.Lock()
_store_cache: dict = {}


def _store() -> cache.Store:
    """Stesso file SQLite, freno PROPRIO: le letture di Brocardi non fanno la coda dietro
    a Normattiva (e viceversa)."""
    path = cache.store().path
    with _store_lock:
        st = _store_cache.get(path)
        if st is None:
            st = _store_cache[path] = cache.Store(path=__import__("pathlib").Path(path),
                                                  interval=INTERVALLO)
        return st


def reset() -> None:
    with _store_lock:
        _store_cache.clear()


# ------------------------------------------------------------------ mappa (sitemap)
def _leggi_sitemap(url: str, cartelle: set, out: dict, strutt: dict) -> None:
    """Scorre una sitemap .gz in streaming (8 MB scompressa): non la tiene in memoria."""
    r = rete.get(url, headers={"User-Agent": UA}, stream=True, timeout=(3.05, 20))
    r.raise_for_status()
    dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
    resto = ""
    pat = re.compile(r"<loc>https://www\.brocardi\.it/([a-z0-9-]+)/([^<]*)</loc>")
    fine = time.monotonic() + 45
    try:
        for blocco in r.iter_content(65536):
            if time.monotonic() > fine:
                raise TimeoutError("sitemap troppo lenta")
            testo = resto + dec.decompress(blocco).decode("utf-8", "ignore")
            ultimo = testo.rfind("</loc>")
            resto = testo[ultimo + 6:] if ultimo >= 0 else testo
            for cart, percorso in pat.findall(testo):
                if cart not in cartelle:
                    continue
                m = re.search(r"/?art(\d+[a-z]*)\.html$", percorso)
                if m:
                    out.setdefault(cart, {})[m.group(1)] = f"/{cart}/{percorso}"
                elif percorso.endswith("/") and percorso.count("/") == 1:
                    strutt.setdefault(cart, []).append(f"/{cart}/{percorso}")
    finally:
        r.close()


def _mappa_fetcher():
    try:
        r = rete.get(SITEMAP_INDEX, headers={"User-Agent": UA}, timeout=(3.05, 10))
        r.raise_for_status()
        raw = zlib.decompress(r.content, 16 + zlib.MAX_WBITS).decode("utf-8", "ignore")
        mappe = [u for u in re.findall(r"<loc>([^<]+)</loc>", raw) if "news" not in u]
        if not mappe:
            return cache.UNAVAILABLE, None
        articoli, strutt = {}, {}
        for u in mappe:
            _leggi_sitemap(u, set(CARTELLE), articoli, strutt)
        if not articoli:
            return cache.UNAVAILABLE, None
        return cache.OK, {"articoli": articoli, "strutture": strutt}
    except Exception:
        return cache.UNAVAILABLE, None


_mappa_mem: dict = {"dati": None, "quando": 0.0}


def mappa(attendi: bool = False) -> Optional[dict]:
    """{'articoli': {cartella: {'2043': '/percorso'}}, 'strutture': {...}} oppure None se
    non ancora pronta. `attendi=False` NON blocca: se manca parte la lettura in
    background (all'avvio c'e' gia' `riscalda()`)."""
    if _mappa_mem["dati"] and time.time() - _mappa_mem["quando"] < 3600:
        return _mappa_mem["dati"]
    st = _store()
    if attendi:
        hit = st.get("bro-map", "bro", "map", _mappa_fetcher, fresh=7 * 86400,
                     stale_max=60 * 86400, utente=True)
        dati = hit["data"] if hit["status"] == cache.OK else None
    else:
        dati = st.peek("bro-map", "bro", "map", _mappa_fetcher)
    if dati:
        _mappa_mem.update(dati=dati, quando=time.time())
    return dati


def _scalda() -> None:
    if not mappa(attendi=True):
        return
    ths = [threading.Thread(target=lambda c=c: _store().get(
        f"bro-rub:{c}", "bro", c, _rubriche_fetcher(c), fresh=7 * 86400,
        stale_max=60 * 86400), daemon=True) for c in CARTELLE_ARGOMENTO]
    for t in ths:
        t.start()


def riscalda() -> None:
    """All'avvio: mappa e rubriche si preparano in un thread, senza ritardare l'apertura
    del sito (e senza che la prima ricerca debba aspettarle)."""
    threading.Thread(target=_scalda, daemon=True, name="bro-warm").start()


def url_articolo(ref) -> Optional[str]:
    cart = cartella(ref)
    m = mappa()
    if not (cart and ref.articolo and m):
        return None
    p = m["articoli"].get(cart, {}).get(_chiave_art(ref.articolo))
    return BASE + p if p else None


# ------------------------------------------------------------------ rubriche
_RUB = re.compile(r'<a href="(/[a-z0-9-]+/[^"]*?art(\d+[a-z]*)\.html)">\s*Art\.[^<]*?(?:&mdash;|—)\s*([^<]*?)\s*</a>')


def parse_rubriche(html: str) -> dict:
    """{'2043': {'r': 'Risarcimento per fatto illecito', 'p': '/percorso'}}"""
    out = {}
    for percorso, num, rub in _RUB.findall(html or ""):
        r = _html.unescape(rub).strip()
        if "[ABROGATO]" in r.upper():          # un articolo abrogato non e' un buon rinvio per tema
            continue
        out.setdefault(num, {"r": r, "p": percorso})
    return out


def _rubriche_fetcher(cart: str):
    def f():
        m = mappa()
        if not m:
            return cache.UNAVAILABLE, None
        strutt = sorted(m["strutture"].get(cart, []), key=lambda u: u.count("/"))
        pagine = [u for u in strutt if u.count("/") == 3] or [f"/{cart}/"]   # /cart/libro-x/
        rub = {}
        for p in pagine:
            html = enrich._scarica(BASE + p, max_bytes=MAX_BYTES, deadline=DEADLINE_PAGINA)
            if html:
                rub.update(parse_rubriche(html))
        return (cache.OK, {"rubriche": rub}) if rub else (cache.UNAVAILABLE, None)
    return f


def rubriche(cart: str) -> Optional[dict]:
    """Solo da cache (mai attese); se manca parte la lettura in background."""
    d = _store().peek(f"bro-rub:{cart}", "bro", cart, _rubriche_fetcher(cart))
    return d["rubriche"] if d else None


_STOP = set(enrich.STOPWORDS) | set("""art articolo articoli codice civile penale procedura
legge decreto responsabilita diritto sentenza sentenze cassazione giurisprudenza massima
massime caso casi quando come cosa sono della dello degli delle nel nella per con che non""".split())


def _senza_accenti(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")


def _termini(testo: str) -> list:
    t = re.sub(r"[^\w\s]", " ", _senza_accenti((testo or "").lower()))
    return [w for w in t.split() if len(w) >= 4 and w not in _STOP]


def _radice(w: str):
    """Espressione per una PAROLA e le sue flessioni (fino a 2 lettere in piu'):
    "medica" -> medic(o|a|i|he); NON "medicina" ne' "medicinali" (altro significato)."""
    stem = w[:-1] if w[-1] in "aeio" else w
    return re.compile(r"\b" + re.escape(stem) + r"\w{0,2}\b")


def cerca_per_argomento(testo: str, n: int = 3) -> list:
    """Articoli le cui RUBRICHE contengono termini SPECIFICI dell'argomento, SOLO dalle
    rubriche gia' in cache (nessuna attesa). [{cartella, art, rubrica, url, punti}].
    Un termine e' "specifico" se compare in poche rubriche (<= SPECIFICO): "diffamazione"
    si', "responsabilita'" no. Poi, sull'articolo, le massime si filtrano con TUTTI i
    termini: un candidato debole non produce risultati fuori tema."""
    termini = [_radice(w) for w in _termini(testo)]
    if not termini:
        return []
    voci = []
    for cart in CARTELLE_ARGOMENTO:
        rub = rubriche(cart)
        for num, d in (rub or {}).items():
            voci.append((cart, num, d, _senza_accenti(d["r"].lower())))
    if not voci:
        return []
    df = {t: sum(1 for *_, r in voci if t.search(r)) for t in termini}
    specifici = [t for t in termini if 0 < df[t] <= SPECIFICO]
    if not specifici:
        return []
    out = []
    for cart, num, d, r in voci:
        peso = sum(1.0 / df[t] for t in specifici if t.search(r))     # termine raro = vale di piu'
        if peso:
            out.append({"cartella": cart, "art": num, "rubrica": d["r"], "url": BASE + d["p"],
                        "punti": round(peso, 3), "_tutti": all(t.search(r) for t in termini)})
    if any(x["_tutti"] for x in out):          # se una rubrica li contiene TUTTI, solo quelle
        out = [x for x in out if x["_tutti"]]
    for x in out:
        x.pop("_tutti")
    out.sort(key=lambda x: (-x["punti"], len(x["rubrica"])))
    return out[:n]


SPECIFICO = 40       # un termine in piu' di 40 rubriche e' troppo generico per scegliere un articolo


# ------------------------------------------------------------------ scheda articolo
def _testo(nodo) -> str:
    """Testo di un nodo. I <br> diventano spazi; i tag in linea (<em>, <a>) NON aggiungono
    spazi: altrimenti "neminem laedere ," e "( 2 Cost. )"."""
    if nodo is None:
        return ""
    for br in nodo.find_all("br"):
        br.replace_with(" ")
    t = re.sub(r"\s+", " ", nodo.get_text("")).strip()
    return re.sub(r"\s+([,.;:)])", r"\1", re.sub(r"\(\s+", "(", t))


def _sezione(html: str, titolo_inizia: str) -> str:
    """HTML tra <h3 class="tab-title">titolo...</h3> e il successivo tab-title."""
    m = re.search(r'<h3 class="tab-title">\s*' + re.escape(titolo_inizia), html)
    if not m:
        return ""
    fine = re.search(r'<h3 class="tab-title">', html[m.end():])
    return html[m.start(): m.end() + fine.start()] if fine else html[m.start():]


def _prime_frasi(testo: str, n: int, max_car: int) -> str:
    fr = enrich._sentences(testo) or [testo]
    out = " ".join(fr[:n])
    return out if len(out) <= max_car else out[:max_car].rsplit(" ", 1)[0] + "…"


def parse_scheda(html: str, url: str) -> dict:
    """Pagina articolo Brocardi -> scheda compatta. Funzione PURA (testata su pagina reale)."""
    out: dict = {"url": url, "ratio": "", "brocardi": [], "spiegazione": "", "massime": []}
    m = re.search(r'<h3 class="hbox-content">\s*([^<]+?)\s*</h3>', html)
    out["rubrica"] = _html.unescape(m.group(1)).strip() if m else ""
    m = re.search(r"\[Aggiornato al (\d{1,2}/\d{1,2}/\d{4})\]", html)
    out["aggiornato_al"] = m.group(1) if m else ""

    sez = _sezione(html, "Ratio Legis")
    if sez:
        out["ratio"] = _prime_frasi(_testo(BeautifulSoup(sez, "html.parser").select_one(".corpoDelTesto")), 3, 500)

    for blocco in re.findall(r'<div class="brocardi-content">(.*?)</div>\s*</div>', html, re.S)[:6]:
        a = re.search(r'<a href="(/A/[^"]+)">([^<]+)</a>', blocco)
        foot = re.search(r'brocardi-footer">\s*([^<]*?)\s*<', blocco + "<")
        if a:
            out["brocardi"].append({"latino": _html.unescape(a.group(2)).strip(),
                                    "it": _html.unescape(foot.group(1)).strip() if foot else "",
                                    "url": BASE + a.group(1)})

    sez = _sezione(html, "Spiegazione dell")
    if sez:
        nodo = BeautifulSoup(sez, "html.parser").select_one(".corpoDelTesto")
        if nodo is not None:                      # il titoletto in grassetto ("Definizione ... Estremi")
            primo = nodo.find("strong")           # non va fuso con la prima frase
            if primo is not None and primo.find_next_sibling("br") is not None:
                primo.extract()
        out["spiegazione"] = _prime_frasi(_testo(nodo), 4, 700)

    sez = _sezione(html, "Massime relative")
    massime, su_extra, n_viste = [], [], 0
    if sez:
        soup = BeautifulSoup(sez, "html.parser")
        for blocco in soup.select("div.sentenza"):
            strong = blocco.select_one("p strong")
            ref = _testo(strong)
            ext = blocco.select_one(".extended-judgment")
            estremi = _testo(ext).strip("() ")
            link = ext.select_one("a") if ext else None
            for rimuovi in blocco.select("p, .extended-judgment"):
                rimuovi.extract()
            testo = _testo(blocco)
            if len(testo) < 40:
                continue
            n_viste += 1
            ext_p = giurisprudenza.leggi_estremi(estremi or ref)
            voce = {"ref": ref, "estremi": estremi, "organo": ext_p["organo"],
                    "sezione": ext_p["sezione"], "su": ext_p["sezioni_unite"],
                    "tipo": ext_p["tipo"], "numero": ext_p["numero"], "anno": ext_p["anno"],
                    "data": ext_p["data"],
                    "text": testo if len(testo) <= TESTO_MASSIMA else testo[:TESTO_MASSIMA].rsplit(" ", 1)[0] + "…",
                    "url": (BASE + link["href"]) if link and link.get("href", "").startswith("/") else url}
            if len(massime) < MAX_MASSIME:
                massime.append(voce)
            elif voce["su"] and len(su_extra) < MAX_SU_EXTRA:
                su_extra.append(voce)
    out["massime"] = massime + su_extra
    out["massime_totali"] = n_viste
    return out


def _scheda_fetcher(url: str):
    def f():
        html = enrich._scarica(url, max_bytes=MAX_BYTES, deadline=DEADLINE_PAGINA)
        if not html:
            return cache.UNAVAILABLE, None
        if "tab-title" not in html:                  # pagina che non e' un articolo
            return cache.NOTFOUND, None
        return cache.OK, parse_scheda(html, url)
    return f


def scheda(url: str, attendi: bool = True) -> Optional[dict]:
    """Scheda in cache; se manca la legge (<= DEADLINE_PAGINA) e la salva. None se non
    disponibile. Con attendi=False solo da cache (e avvia l'aggiornamento)."""
    chiave = "bro:" + url.replace(BASE, "")
    st = _store()
    if not attendi:
        return st.peek(chiave, "bro", url, _scheda_fetcher(url))
    hit = st.get(chiave, "bro", url, _scheda_fetcher(url), fresh=FRESCO,
                 stale_max=STALE_MAX, utente=True)
    return hit["data"] if hit["status"] == cache.OK else None


# ------------------------------------------------------------------ pertinenza
def massime_pertinenti(sch: dict, tema: str, n: int = 6) -> list:
    """Le massime pertinenti all'ARGOMENTO scritto dall'utente. Devono contenere TUTTI i
    termini significativi (se sono piu' di 3, tutti meno uno): "responsabilita' medica"
    non deve restituire ogni massima che parla di responsabilita'. Senza argomento: Sezioni
    Unite prima, poi le piu' recenti. L'ordine e' un criterio di LETTURA, non di autorevolezza:
    ogni voce porta gli estremi per controllarla."""
    massime = sch.get("massime", [])
    termini = [_radice(w) for w in _termini(tema)]
    if not termini:
        ordine = sorted(massime, key=lambda m: (not m["su"], -int(m["anno"] or 0)))
        return ordine[:n]
    soglia = len(termini) if len(termini) <= 3 else len(termini) - 1
    punteggiate = []
    for i, m in enumerate(massime):
        t = _senza_accenti(m["text"].lower())
        punti = sum(1 for x in termini if x.search(t))
        if punti >= soglia:
            punteggiate.append((punti + (1.5 if m["su"] else 0), -i, m))
    punteggiate.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [m for _, _, m in punteggiate[:n]]


# ------------------------------------------------------------------ pacchetto per la ricerca
_ABBR_CART = {"codice-civile": "c.c.", "codice-penale": "c.p.", "codice-di-procedura-civile": "c.p.c.",
              "codice-di-procedura-penale": "c.p.p.", "costituzione": "Cost."}


def tema(query: str) -> str:
    """L'ARGOMENTO scritto dall'utente, senza il riferimento all'articolo e senza numeri."""
    return " ".join(w for w in _termini(query) if not re.search(r"\d", w))


def _segnali_testo(sch: dict, sel: list, tema_: str) -> tuple:
    seg = giurisprudenza.segnali(sel if tema_ else sch.get("massime", []))
    testo = giurisprudenza.descrizione(seg, f"pertinenti a «{tema_}»" if tema_ else "esaminate")
    if testo and not tema_:
        viste, tot = len(sch.get("massime", [])), sch.get("massime_totali", 0)
        if tot > viste:
            testo += f" Esaminate {viste} massime su {tot} presenti: le più recenti e tutte le Sezioni Unite."
    return seg, testo


def _articolo_pacchetto(info: dict, sch: dict, tema_: str, n_massime: int) -> dict:
    tutte = massime_pertinenti(sch, tema_, n=10_000) if tema_ else sch.get("massime", [])
    sel = massime_pertinenti(sch, tema_, n=n_massime)
    seg, descr = _segnali_testo(sch, tutte, tema_)
    segmenti = []
    if sch.get("ratio"):
        segmenti.append({"tipo": "ratio", "titolo": "Ratio legis", "text": sch["ratio"],
                         "url": sch["url"] + "#ratio", "fonte": "Brocardi.it"})
    if sch.get("spiegazione"):
        segmenti.append({"tipo": "spiegazione", "titolo": "Spiegazione", "text": sch["spiegazione"],
                         "url": sch["url"] + "#spiegazione", "fonte": "Brocardi.it"})
    if descr:
        segmenti.append({"tipo": "orientamento", "titolo": "Orientamento (riscontro sui testi)",
                         "text": descr, "url": sch["url"] + "#massime", "fonte": "Brocardi.it · massimario"})
    return {
        "label": info["label"], "rubrica": sch.get("rubrica") or info.get("rubrica", ""),
        "url": sch["url"], "aggiornato_al": sch.get("aggiornato_al", ""),
        "ratio": sch.get("ratio", ""), "spiegazione": sch.get("spiegazione", ""),
        "brocardi": sch.get("brocardi", []),
        "massime": sel, "pertinenti": len(tutte), "massime_totali": sch.get("massime_totali", 0),
        "segnali": seg, "orientamento": descr, "sintesi": segmenti,
    }


def pacchetto(ref, query: str, deadline: float = 9.0, n_massime: int = 6) -> dict:
    """Tutto cio' che Brocardi sa dell'articolo (o degli articoli per l'argomento), senza
    MAI bloccare oltre `deadline`. Stati: ok · parziale (alcune schede ancora in lettura)
    · in_corso (nessuna ancora pronta: la lettura prosegue, la prossima richiesta e'
    immediata) · in_preparazione (indice di Brocardi non ancora pronto) ·
    atto_non_coperto · articolo_non_trovato · nessun_articolo · non_disponibile."""
    from concurrent.futures import ThreadPoolExecutor, wait

    tema_ = tema(query)
    cands = []                                    # [{label, rubrica, url}]
    if ref is not None and ref.articolo:
        cart = cartella(ref)
        if not cart:
            return {"fonte": "Brocardi.it", "stato": "atto_non_coperto", "articoli": []}
        if mappa() is None:
            mappa(attendi=False)
            return {"fonte": "Brocardi.it", "stato": "in_preparazione", "articoli": []}
        u = url_articolo(ref)
        if not u:
            return {"fonte": "Brocardi.it", "stato": "articolo_non_trovato", "articoli": []}
        cands.append({"label": ref.label or f"Art. {ref.articolo}", "rubrica": "", "url": u})
    elif tema_:
        if mappa() is None:
            mappa(attendi=False)
            return {"fonte": "Brocardi.it", "stato": "in_preparazione", "articoli": []}
        for c in cerca_per_argomento(tema_, n=3):
            cands.append({"label": f"Art. {c['art']} {_ABBR_CART.get(c['cartella'], '')}".strip(),
                          "rubrica": c["rubrica"], "url": c["url"]})
        if not cands:
            pronte = sum(1 for c in CARTELLE_ARGOMENTO if rubriche(c))
            return {"fonte": "Brocardi.it", "stato": "nessun_articolo" if pronte else "in_preparazione",
                    "articoli": []}
    else:
        return {"fonte": "Brocardi.it", "stato": "nessun_articolo", "articoli": []}

    ex = ThreadPoolExecutor(max_workers=3, thread_name_prefix="bro")
    futs = {ex.submit(scheda, c["url"]): c for c in cands}
    fatte, non_fatte = wait(futs, timeout=deadline)
    ex.shutdown(wait=False)                       # le letture in corso finiscono da sole e riempiono la cache
    articoli = []
    for f, c in futs.items():
        if f in fatte:
            try:
                sch = f.result()
            except Exception:
                sch = None
            if sch:
                articoli.append(_articolo_pacchetto(c, sch, tema_, n_massime))
    if articoli:
        stato = "ok" if not non_fatte and len(articoli) == len(cands) else "parziale"
    else:
        stato = "in_corso" if non_fatte else "non_disponibile"
    return {"fonte": "Brocardi.it", "stato": stato, "tema": tema_, "articoli": articoli}
