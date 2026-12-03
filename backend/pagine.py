"""
Pagine server-rendered (SEO) — fase 1 di docs/design-pagine-articolo.md.

  GET /{atto}/art-{numero}     pagina articolo: testo Normattiva gia' nell'HTML
  GET /{atto}                  indice dell'atto: snodo dei link interni (fase 2)
  GET /sitemap.xml             sitemap index
  GET /sitemaps/home.xml       la home
  GET /sitemaps/{atto}.xml     articoli dell'atto (dall'indice Normattiva, in cache)

Stati: 200 trovato · 301 URL non canonico · 404 inesistente · 503 Normattiva
irraggiungibile senza copia in cache (Google ritenta invece di de-indicizzare).

Nell'HTML indicizzato c'e' SOLO il testo dell'articolo (atto ufficiale, art. 5
L. 633/1941). Interpretazione e giurisprudenza le carica il browser, come nella SPA.
"""
from __future__ import annotations

import hashlib
import os
import re
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from xml.sax.saxutils import escape as xml_escape

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

import cache
import catalogo
import lawref
import normattiva

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
_env = Environment(loader=FileSystemLoader(str(FRONTEND)),
                   autoescape=select_autoescape(["html"]))
_TPL_HASH = hashlib.sha256((FRONTEND / "index.html").read_bytes()).hexdigest()[:12] \
    if (FRONTEND / "index.html").exists() else ""

router = APIRouter()
CACHE_HDR = "public, max-age=3600, stale-while-revalidate=86400"


# ------------------------------------------------------------------ base URL
def base_url(request: Request) -> str:
    """URL pubblico assoluto, senza barra finale.

    PUBLIC_URL (es. https://norma-express.up.railway.app) vince sempre: e' la forma
    canonica. Altrimenti si ricostruisce dagli header del proxy (Railway termina TLS e
    passa X-Forwarded-Proto/Host), con fallback alla richiesta.
    """
    env = os.environ.get("PUBLIC_URL", "").strip().rstrip("/")
    if env:
        return env
    h = request.headers
    proto = h.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = h.get("x-forwarded-host") or h.get("host") or request.url.netloc
    return f"{proto}://{host.split(',')[0].strip()}"


def render(request: Request, status: int = 200, robots: str = "index, follow",
           canonical_path: str = "/", **ctx) -> HTMLResponse:
    b = base_url(request)
    html = _env.get_template("index.html").render(
        BASE_URL=b, ROBOTS=robots, CANONICAL=b + canonical_path,
        ATTI=[a for a in catalogo.CATALOGO.values() if a.in_sitemap], **ctx)
    return HTMLResponse(html, status_code=status)


# Parole che possono stare in una ricerca "di solo riferimento" (art 2043 cc).
# Se ne resta un'altra (licenziamento, risarcimento...) la ricerca ha un contenuto
# proprio: si resta nella SPA, che usa quelle parole per le fonti.
_PAROLE_RIF = set("""art art. artt articolo articoli comma n n. nr numero del dello della dei
delle di e al codice civile penale procedura c.c. cc c.p. cp c.p.c. cpc c.p.p. cpp cod
cod. civ civ. pen pen. proc proc. legge l l. decreto legislativo dlgs d.lgs d.lgs. lgs
decreto-legge dl d.l. dpr d.p.r. regio r.d. rd costituzione cost cost. testo unico t.u.
""".split()) | set(catalogo.LATINI)


def solo_riferimento(q: str) -> bool:
    for t in re.findall(r"[^\s,;/()]+", (q or "").lower()):
        if t in _PAROLE_RIF or re.fullmatch(r"\d+[a-z]{0,3}\.?|\d+[-/]\d+", t):
            continue
        if re.fullmatch(r"\d+-(?:" + "|".join(catalogo.LATINI) + ")", t):
            continue
        return False
    return True


def pagina_per_query(q: str) -> Optional[str]:
    """'art 2043 cc' -> '/codice-civile/art-2043' (solo per ricerche di puro riferimento,
    senza data storica). Nessuna rete: parsing locale."""
    if not q or not solo_riferimento(q):
        return None
    ref = lawref.parse(q)
    if not ref or not ref.articolo or ref.vigenza:
        return None
    slug, art = catalogo.slug_di(ref), catalogo.norm_articolo(ref.articolo)
    if not slug or not art or not catalogo.atto_da_slug(slug):
        return None
    return catalogo.path_articolo(slug, art)


def render_home(request: Request):
    # /?q=art 2043 cc -> 302 alla pagina dell'articolo: un link condiviso apre la
    # pagina con il testo gia' nell'HTML. 302 (non 301): e' una ricerca, non un indirizzo.
    p = request.query_params
    if p.get("q") and not p.get("embed"):
        dest = pagina_per_query(p["q"])
        if dest:
            return RedirectResponse(dest, status_code=302)
    # Le pagine di ricerca (?q=) e l'incorporamento (?embed=1) non vanno indicizzate:
    # sono risultati dinamici, duplicati della home per Google.
    robots = "noindex, follow" if (p.get("q") or p.get("embed")) else "index, follow"
    return render(request, robots=robots)


def _errore(request: Request, status: int, msg: str) -> HTMLResponse:
    r = render(request, status=status, robots="noindex, follow", errore=msg)
    if status == 503:
        r.headers["Retry-After"] = "3600"
    return r


# ------------------------------------------------------------ dati (in cache)
def _fetch_articolo(ref):
    def f():
        a = normattiva.fetch_article(ref)
        if a.ok and a.text:
            return cache.OK, asdict(a)
        return (cache.UNAVAILABLE if a.network_error else cache.NOTFOUND), None
    return f


def _fetch_indice(ref):
    """Indice completo: partizioni con i loro articoli (numeri normalizzati)."""
    def f():
        idx = normattiva.fetch_index(ref)
        if not idx.ok:
            return (cache.UNAVAILABLE if idx.network_error else cache.NOTFOUND), None
        groups, nums, seen = [], [], set()
        for g in idx.groups:
            arts = []
            for voce in g.get("articles", []):
                n = catalogo.norm_articolo(voce.get("num", ""))
                if n and n not in seen:
                    seen.add(n)
                    nums.append(n)
                    arts.append(n)
            if arts:
                groups.append({"partition": g.get("partition", ""), "nums": arts})
        return cache.OK, {"nums": nums, "groups": groups, "act_title": idx.act_title,
                          "permalink": idx.permalink}
    return f


def indice_atto(atto: catalogo.Atto, attendi: bool = True) -> Optional[dict]:
    """Indice dell'atto dalla cache. attendi=False: solo se gia' presente (e intanto
    lo si scarica in background), per non rallentare la pagina articolo."""
    chiave = f"indice:{atto.slug}"
    if not attendi:
        return cache.store().peek(chiave, "indice", atto.slug, _fetch_indice(atto.ref))
    hit = cache.store().get(chiave, "indice", atto.slug, _fetch_indice(atto.ref))
    return hit["data"] if hit["status"] == cache.OK else None


# ------------------------------------------------- dati per la ricerca (SPA/API)
def articolo_api(ref) -> dict:
    """/api/articolo attraverso la STESSA cache delle pagine.

    Prima ogni ricerca costava 2 richieste a Normattiva (1,4-5 s misurati); ora la
    seconda ricerca dello stesso articolo e' immediata. La certezza della fonte non
    cambia: e' lo stesso testo Normattiva, con la data in cui e' stato estratto
    (`estratto_il`) e il permalink per verificarlo. Copia > 7 giorni: servita e
    riaggiornata in background."""
    vig = ref.vigenza
    base = replace(ref, vigenza=None)
    slug, art = catalogo.slug_di(base), catalogo.norm_articolo(base.articolo or "")
    atto = catalogo.atto_da_slug(slug) if slug and art else None
    if atto:
        fref = atto.ref_articolo(art)
        chiave, gruppo, sotto = f"art:{slug}:{art}", f"art:{slug}", art
        page_url = catalogo.path_articolo(slug, art)
    else:
        urn = base.urn() or base.permalink()
        if not urn:
            a = normattiva.fetch_article(ref)
            return {**asdict(a), "page_url": None, "estratto_il": None}
        fref, chiave, gruppo, sotto, page_url = base, f"urn:{urn}", "urn", base.articolo, None
    hit = cache.store().get(chiave, gruppo, sotto or "", _fetch_articolo(fref), limita=False)
    if hit["status"] == cache.OK:
        a = dict(hit["data"])
        a.update(vigenza=vig or "", query_label=ref.label or a.get("query_label", ""),
                 page_url=page_url, estratto_il=_data_it(hit["fetched_at"]))
        return a
    nf = hit["status"] == cache.NOTFOUND
    return {"ok": False, "query_label": ref.label, "permalink": fref.permalink() or "",
            "page_url": None, "estratto_il": None, "vigenza": vig or "",
            "error": (f"{ref.label or 'Articolo'}: non trovato su Normattiva. Controlla il "
                      "numero o apri l'atto su Normattiva.") if nf else
                     "Normattiva non risponde in questo momento. Riprova tra poco."}


def indice_api(law) -> Optional[dict]:
    """Indice per /api/articolo (modo "index"), in cache. Ogni voce porta, quando
    l'atto ha pagine, il link vero alla pagina dell'articolo."""
    slug = catalogo.slug_di(replace(law, articolo=None, vigenza=None))
    atto = catalogo.atto_da_slug(slug) if slug else None
    chiave = f"indice:{slug}" if atto else f"indice-urn:{law.urn() or law.permalink()}"
    hit = cache.store().get(chiave, "indice" if atto else "indice-urn", slug or "",
                            _fetch_indice(atto.ref if atto else law), limita=False)
    if hit["status"] != cache.OK:
        return None
    d = hit["data"]
    short = law.short()
    groups = [{"partition": g["partition"],
               # Codici: "art 3 codice penale", NON "art 3 regio decreto 1398/1930", che
               # perde l'allegato e apre l'art. 3 del decreto di approvazione.
               "articles": [{"num": n.replace("-", " "),
                             "q": atto.query(n.replace("-", " ")) if atto
                             else f"art {n.replace('-', ' ')} {short}",
                             "url": catalogo.path_articolo(slug, n) if atto else None}
                            for n in g["nums"]]} for g in d.get("groups", [])]
    return {"ok": True, "act_title": d.get("act_title", ""), "label": d.get("act_title", ""),
            "permalink": d.get("permalink") or law.permalink() or "", "groups": groups,
            "total": len(d.get("nums", [])), "error": "",
            "page_url": f"/{slug}" if atto else None,
            "estratto_il": _data_it(hit["fetched_at"])}


# --------------------------------------------------------- testi della pagina
_LAT = "|".join(catalogo.LATINI)
_HEAD_ART = re.compile(r"^\s*art(?:icolo)?\.?\s*\d+(?:[\s-]*(?:" + _LAT + r"))?\b\s*[.\-—–:]*\s*",
                       re.I)


_TESTO_RUB = re.compile(r"^\s*art(?:icolo)?\.?\s*\d+(?:[\s-]*(?:" + _LAT + r"))?\s*\.?\s*"
                        r"\(([^()]{3,160})\)", re.I)


_RIGA_ART = re.compile(r"^\s*art(?:icolo)?\.?\s*\d+(?:[\s-]*(?:" + _LAT + r"))?\s*\.?\s*$", re.I)


def _riga_rubrica(text: str) -> str:
    """Rubrica SENZA parentesi sulla riga dopo "Art. N" (es. 416-bis c.p.:
    "Art. 416-bis.\nAssociazioni di tipo mafioso anche straniere\nChiunque...").

    Si accetta solo una riga con la FORMA di un titolo: breve, senza punteggiatura
    finale di periodo, che non inizia con un numero di comma, seguita da altro testo.
    Nel dubbio nessuna rubrica: un title piu' povero e' meglio di uno sbagliato."""
    righe = [r.strip() for r in (text or "").split("\n") if r.strip()]
    if len(righe) < 3 or not _RIGA_ART.match(righe[0]):
        return ""
    r = righe[1]
    if (len(r) > 100 or len(r.split()) > 14 or r[-1] in ".;:,"
            or not r[0].isupper() or "((" in r or re.match(r"^\d", r)):
        return ""
    return re.sub(r"\s+", " ", r)


def rubrica(heading: str, text: str = "", riga: bool = True) -> str:
    """'Art. 2043 — (Risarcimento per fatto illecito)' -> 'Risarcimento per fatto illecito'.

    Ordine: 1) intestazione Normattiva; 2) "(Rubrica)" tra parentesi in apertura del
    testo; 3) riga-titolo senza parentesi (riga=False per gli atti che non hanno
    rubriche ufficiali, come la Costituzione: li' non si inventa niente)."""
    r = re.sub(r"\s+", " ", _HEAD_ART.sub("", heading or "")).strip(" ()[]—–-.:")
    if r:
        return r
    # "((...))" = marcatori Normattiva delle parti modificate: per RICONOSCERE la
    # rubrica si tolgono (il testo mostrato resta com'e').
    text = re.sub(r"\(\(|\)\)", "", text or "")
    m = _TESTO_RUB.match(text)
    if m:
        return re.sub(r"\s+", " ", m.group(1)).strip(" .")
    return _riga_rubrica(text) if riga else ""


def _taglia(s: str, n: int) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    if len(s) <= n:
        return s
    return s[:n].rsplit(" ", 1)[0].rstrip(",;:.") + "…"


def _data_it(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%d/%m/%Y")


# ------------------------------------------------------------ rinvii interni
# "art. 2059" nel testo del c.c. -> link a /codice-civile/art-2059. Regola: meglio un
# rinvio mancato che uno sbagliato. Si collega SOLO se
#   - il numero esiste nell'indice dell'atto (nessun link a pagine inesistenti);
#   - subito dopo non si nomina un ALTRO atto ("art. 7 della legge 241/1990");
#   - subito prima non c'e' un atto ("legge 689/1981, art. 3");
#   - non e' l'articolo stesso.
# "artt." e "articoli" (elenchi) non si toccano.
_RINVIO = re.compile(r"\b(art(?:icolo|\.)\s*)(\d{1,4})(?:[\s-]?(" + _LAT + r"))?\b", re.I)
_PRE_COMMA = (r"^[\s,]*(?:(?:\w+\s+comma|comma\s+\S+?|n(?:umero|\.)\s*\d+\)?|"
              r"lettera\s+\w\)?|numero\s+\d+)[\s,]*)*")
# Sigla di un atto SUBITO dopo il numero ("art. 5 l. 241/1990", "art. 3 d.lgs. 196/2003").
# Le forme "del/della ..." le valuta _rinvio_esterno sull'intera proposizione.
_ALTRO_ATTO = re.compile(_PRE_COMMA + r"(?:d\.\s?lgs|d\.\s?l\.|d\.\s?p\.\s?r|l\.\s|legge\b|"
                         r"decreto\b|r\.\s?d\.|t\.\s?u\.|reg\.|(c\.\s?p\.\s?[cp]\.?|c\.\s?[cp]\.))",
                         re.I)
_STESSO_ATTO = re.compile(_PRE_COMMA + r"(?:del\s+presente\s+codice|di\s+questo\s+codice|"
                          r"della\s+presente\s+legge|del\s+presente\s+decreto|"
                          r"della\s+(?:presente\s+)?costituzione)", re.I)
_ATTO_PRIMA = re.compile(r"(?:\bn\.\s*\d+\s*,?|\b(?:legge|decreto|d\.\s?lgs\.?|d\.\s?l\.|"
                         r"d\.\s?p\.\s?r\.|r\.\s?d\.|codice|cod\.)[^.;:]{0,40})\s*$", re.I)


_NOTE = re.compile(r"\n\s*-{5,}\s*\n")
# Un atto nominato nella proposizione che segue il rinvio ("..., commi 3-bis e 3-quater,
# del codice di procedura penale"): se non e' l'atto della pagina, il rinvio e' esterno.
_ATTO_NOMINATO = re.compile(
    r"\b(?:del|della|dello|dei|delle|dal|dalla|nel|nella)\s+"
    r"((?:presente\s+)?(?:codice(?:\s+(?:di\s+procedura\s+)?(?:civile|penale))?|legge|decreto|"
    r"testo\s+unico|regolamento|costituzione|disposizioni)|d\.\s?lgs|d\.\s?l\.|d\.\s?p\.\s?r|r\.\s?d"
    r"|c\.\s?p\.\s?[cp]\.?|c\.\s?[cp]\.)", re.I)
_PROPRI = {"codice-civile": ("presente codice", "codice civile", "c.c.", "c. c."),
           "codice-penale": ("presente codice", "codice penale", "c.p.", "c. p."),
           "codice-procedura-civile": ("presente codice", "codice di procedura civile", "c.p.c."),
           "codice-procedura-penale": ("presente codice", "codice di procedura penale", "c.p.p."),
           "costituzione": ("costituzione", "presente costituzione")}


def _rinvio_esterno(dopo: str, atto: catalogo.Atto) -> bool:
    """True se la proposizione dopo il numero nomina un ALTRO atto."""
    # fine della proposizione: ";", fine frase (". Il contratto...") o un altro rinvio
    stop = re.search(r";|\.\s+[A-ZÀ-Ý]|\b[Aa]rt(?:icol[oi]|t?\.)", dopo)
    prop = dopo[:stop.start()] if stop else dopo
    m = _ATTO_NOMINATO.search(prop)
    if not m:
        return False
    nome = re.sub(r"\s+", " ", m.group(1).lower()).rstrip(".")
    return not any(nome == p.rstrip(".") or nome == p for p in _PROPRI.get(atto.slug, ()))


def testo_con_rinvii(testo: str, atto: catalogo.Atto, art: str, nums: set) -> Markup:
    """Solo nel CORPO dell'articolo. Dopo la riga di trattini Normattiva mette le note
    "AGGIORNAMENTO (n)": li' "art. 7" e' un articolo dell'atto MODIFICATIVO
    ("La L. 646/1982 ha disposto (con l'art. 7 ...)"), non di questo. Bug trovato
    sul testo reale dell'art. 416-bis c.p. prima del rilascio."""
    testo = testo or ""
    note = _NOTE.search(testo)
    corpo, coda = (testo[:note.start()], testo[note.start():]) if note else (testo, "")
    return Markup("").join([_collega(corpo, atto, art, nums), escape(coda)])


def _collega(testo: str, atto: catalogo.Atto, art: str, nums: set) -> Markup:
    out, pos = [], 0
    for m in _RINVIO.finditer(testo):
        n = catalogo.norm_articolo(m.group(2) + (f"-{m.group(3).lower()}" if m.group(3) else ""))
        dopo, prima = testo[m.end():m.end() + 70], testo[max(0, m.start() - 50):m.start()]
        if _rinvio_esterno(testo[m.end():m.end() + 120], atto):
            continue
        stesso = bool(_STESSO_ATTO.match(dopo))
        sigla = _ALTRO_ATTO.match(dopo)
        sigla_esterna = bool(sigla) and not (
            sigla.group(1) and re.sub(r"\s", "", sigla.group(1).lower()).rstrip(".") ==
            atto.abbr.replace(" ", "").lower().rstrip("."))
        if (not n or n == art or n not in nums or _ATTO_PRIMA.search(prima)
                or re.search(r"\bcon\s+l['’]?\s*$", prima, re.I)
                or (sigla_esterna and not stesso)):
            continue
        if stesso and "costituzione" in dopo[:60].lower() and atto.slug != "costituzione":
            continue
        out.append(escape(testo[pos:m.start()]))
        out.append(Markup('<a class="rinvio" href="{}">{}</a>').format(
            catalogo.path_articolo(atto.slug, n), testo[m.start():m.end()]))
        pos = m.end()
    out.append(escape(testo[pos:]))
    return Markup("").join(out)


def navigazione(atto: catalogo.Atto, art: str, idx: Optional[dict]) -> dict:
    """Partizione (breadcrumb) e articolo precedente/successivo, dall'indice in cache."""
    if not idx:
        return {}
    nums = idx.get("nums", [])
    nav = {"indice": f"/{atto.slug}"}
    if art in nums:
        i = nums.index(art)
        if i > 0:
            nav["prec"] = nums[i - 1]
        if i + 1 < len(nums):
            nav["succ"] = nums[i + 1]
    for gi, g in enumerate(idx.get("groups", [])):
        if art in g.get("nums", []) and g.get("partition"):
            nav["partizione"] = g["partition"]
            nav["partizione_url"] = f"/{atto.slug}#p{gi}"
            break
    return nav


def contesto_pagina(atto: catalogo.Atto, art: str, a: dict, url: str,
                    fetched_at: float, idx: Optional[dict] = None) -> dict:
    rub = rubrica(a.get("article_heading", ""), a.get("text", ""),
                  riga=atto.slug != "costituzione")
    nome_art = f"Art. {art} {atto.abbr}"
    h1 = f"Art. {art} {atto.nome}" + (f" — {rub}" if rub else "")
    # Senza rubrica (Costituzione, articoli senza titolo): nome completo dell'atto e
    # "testo vigente", che e' cio' che la pagina garantisce. Mai una rubrica inventata.
    title = (nome_art + f" — {_taglia(rub, 58 - len(nome_art))}") if rub else \
        f"Art. {art} {atto.nome} — testo vigente"
    meta = []
    if a.get("act_title"):
        meta.append(("Atto", a["act_title"]))
    if a.get("in_force_from"):
        meta.append(("In vigore dal", a["in_force_from"]))
    if (a.get("versions") or 0) > 1:
        meta.append(("Versioni dell'articolo", f"{a['versions']} (vigente: ultima)"))
    query = atto.query(art)
    ref = atto.ref_articolo(art)
    nav = navigazione(atto, art, idx)
    base = url.split(catalogo.path_articolo(atto.slug, art))[0]
    legislation = {
        "@type": "Legislation",
        "name": h1, "url": url, "inLanguage": "it-IT",
        "legislationIdentifier": ref.urn(),
        "legislationJurisdiction": "IT",
        "legislationLegalForce": "https://schema.org/" +
                                 ("NotInForce" if a.get("abrogato") else "InForce"),
        "isPartOf": {"@type": "Legislation", "name": atto.nome, "url": f"{base}/{atto.slug}"},
        "sameAs": a.get("permalink") or None,
    }
    briciole = [("Norma Express", base + "/"), (atto.nome, f"{base}/{atto.slug}"),
                (f"Art. {art}", url)]
    breadcrumb = {"@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, "item": u}
        for i, (n, u) in enumerate(briciole)]}
    article = {k: a.get(k) for k in (
        "ok", "query_label", "act_title", "article_heading", "text", "in_force_from",
        "permalink", "updates", "error", "abrogato", "versions", "vigenza")}
    article["page_url"] = catalogo.path_articolo(atto.slug, art)
    article["estratto_il"] = _data_it(fetched_at)
    return {
        "title": f"{title} | Norma Express",
        "title_og": title,
        "description": _taglia(("Articolo abrogato. " if a.get("abrogato") else "") +
                               (a.get("text") or ""), 155),
        "h1": h1, "atto_nome": atto.nome, "atto_slug": atto.slug, "articolo": art,
        "query": query, "a": a, "meta": meta, "data_estrazione": _data_it(fetched_at),
        "testo_html": testo_con_rinvii(a.get("text") or "", atto, art,
                                       set((idx or {}).get("nums", []))),
        "nav": nav,
        "jsonld": {"@context": "https://schema.org", "@graph": [
            {k: v for k, v in legislation.items() if v is not None}, breadcrumb]},
        "iniziale": {"payload": {"query": query},
                     "art": {"ok": True, "mode": "article", "label": nome_art,
                             "reference_found": True, "article": article}},
    }


# --------------------------------------------------------------------- route
@router.get("/{atto_slug}/art-{num}", response_class=HTMLResponse, include_in_schema=False)
def pagina_articolo(atto_slug: str, num: str, request: Request):
    slug = catalogo.canonico(atto_slug)
    art = catalogo.norm_articolo(num)
    if not slug or not art:
        return _errore(request, 404, "Pagina non trovata. Cerca l'articolo qui sopra.")
    path = catalogo.path_articolo(slug, art)
    if path != request.url.path:
        return RedirectResponse(path, status_code=301)

    atto = catalogo.atto_da_slug(slug)
    hit = cache.store().get(f"art:{slug}:{art}", f"art:{slug}", art,
                            _fetch_articolo(atto.ref_articolo(art)))
    idx = indice_atto(atto, attendi=False) if hit["status"] == cache.OK else None
    if hit["status"] == cache.NOTFOUND:
        return _errore(request, 404, f"L'articolo {art} non risulta in {atto.nome} su "
                                     "Normattiva. Controlla il numero o cerca qui sopra.")
    if hit["status"] != cache.OK:
        return _errore(request, 503, "Normattiva non risponde in questo momento. "
                                     "Riprova tra qualche minuto.")

    etag = '"' + hashlib.sha256(
        (repr(hit["changed_at"]) + _TPL_HASH + base_url(request) +
         repr(len((idx or {}).get("nums", [])))).encode()).hexdigest()[:20] + '"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": CACHE_HDR})

    ctx = contesto_pagina(atto, art, hit["data"], base_url(request) + path, hit["fetched_at"],
                          idx)
    r = render(request, canonical_path=path, pagina=ctx)
    r.headers["ETag"] = etag
    r.headers["Cache-Control"] = CACHE_HDR
    return r


def pagina_indice(atto_slug: str, request: Request):
    """/{atto}: indice dell'atto con link veri a ogni articolo (snodo dei link interni).

    Registrata da app.py DOPO robots.txt/favicon.ico: /{qualcosa} e' un percorso
    molto generico."""
    slug = catalogo.canonico(atto_slug)
    if not slug:
        return _errore(request, 404, "Pagina non trovata. Cerca un articolo qui sopra.")
    if f"/{slug}" != request.url.path:
        return RedirectResponse(f"/{slug}", status_code=301)
    atto = catalogo.atto_da_slug(slug)
    chiave = f"indice:{slug}"
    hit = cache.store().get(chiave, "indice", slug, _fetch_indice(atto.ref))
    if hit["status"] == cache.NOTFOUND:
        return _errore(request, 404, f"Indice di {atto.nome} non disponibile su Normattiva.")
    if hit["status"] != cache.OK:
        return _errore(request, 503, "Normattiva non risponde in questo momento. "
                                     "Riprova tra qualche minuto.")
    d = hit["data"]
    b = base_url(request)
    etag = '"' + hashlib.sha256((repr(hit["changed_at"]) + _TPL_HASH + b)
                                .encode()).hexdigest()[:20] + '"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": CACHE_HDR})
    tot = len(d.get("nums", []))
    gruppi = [{"id": f"p{i}", "partizione": g["partition"],
               "voci": [(n, catalogo.path_articolo(slug, n)) for n in g["nums"]]}
              for i, g in enumerate(d.get("groups", []))]
    url = f"{b}/{slug}"
    ctx = {
        "title": f"{atto.nome}: indice degli articoli | Norma Express",
        "title_og": f"{atto.nome}: indice degli articoli",
        "description": _taglia(f"{atto.nome}: indice dei {tot} articoli, con il testo vigente "
                               "di ciascuno tratto da Normattiva, l'interpretazione e la "
                               "giurisprudenza con fonti verificabili.", 155),
        "h1": f"{atto.nome} — indice degli articoli", "atto_nome": atto.nome,
        "act_title": d.get("act_title", ""), "permalink": d.get("permalink", ""),
        "totale": tot, "gruppi": gruppi, "data_estrazione": _data_it(hit["fetched_at"]),
        "jsonld": {"@context": "https://schema.org", "@graph": [
            {"@type": "Legislation", "name": atto.nome, "url": url, "inLanguage": "it-IT",
             "legislationIdentifier": atto.ref.urn(), "legislationJurisdiction": "IT",
             **({"sameAs": d["permalink"]} if d.get("permalink") else {})},
            {"@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Norma Express", "item": b + "/"},
                {"@type": "ListItem", "position": 2, "name": atto.nome, "item": url}]}]},
    }
    r = render(request, canonical_path=f"/{slug}", indice=ctx)
    r.headers["ETag"] = etag
    r.headers["Cache-Control"] = CACHE_HDR
    return r


# ------------------------------------------------------------------- sitemap
def _xml(body: str) -> Response:
    return Response('<?xml version="1.0" encoding="UTF-8"?>\n' + body,
                    media_type="application/xml",
                    headers={"Cache-Control": "public, max-age=3600"})


@router.get("/sitemap.xml", include_in_schema=False)
def sitemap_index(request: Request):
    b = base_url(request)
    nomi = ["home"] + [a.slug for a in catalogo.CATALOGO.values() if a.in_sitemap]
    righe = "".join(f"  <sitemap><loc>{xml_escape(b)}/sitemaps/{n}.xml</loc></sitemap>\n"
                    for n in nomi)
    return _xml('<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                + righe + "</sitemapindex>\n")


@router.get("/sitemaps/{nome}.xml", include_in_schema=False)
def sitemap_atto(nome: str, request: Request):
    b = xml_escape(base_url(request))
    ns = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    if nome == "home":
        return _xml(ns + f"  <url><loc>{b}/</loc></url>\n</urlset>\n")
    atto = catalogo.CATALOGO.get(nome)
    if not atto or not atto.in_sitemap:
        return Response("Not found", status_code=404)

    st = cache.store()
    idx = st.get(f"indice:{nome}", "indice", nome, _fetch_indice(atto.ref))
    in_cache = {r["sotto"]: r["changed_at"] for r in st.gruppo(f"art:{nome}")}
    if idx["status"] != cache.OK and not in_cache:
        if idx["status"] == cache.UNAVAILABLE:
            return Response("Normattiva non raggiungibile", status_code=503,
                            headers={"Retry-After": "3600"})
    nums = list((idx["data"] or {}).get("nums", [])) if idx["status"] == cache.OK else []
    nums += [n for n in in_cache if n not in set(nums)]

    righe = [f"  <url><loc>{b}/{nome}</loc></url>\n"]
    for n in nums:
        loc = f"{b}{catalogo.path_articolo(nome, n)}"
        lm = in_cache.get(n)
        lastmod = (f"<lastmod>{datetime.fromtimestamp(lm, timezone.utc):%Y-%m-%d}</lastmod>"
                   if lm else "")
        righe.append(f"  <url><loc>{loc}</loc>{lastmod}</url>\n")
    return _xml(ns + "".join(righe) + "</urlset>\n")
