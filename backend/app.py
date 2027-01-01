"""
Norma Express — API + frontend.

Endpoint:
  GET  /                     -> frontend
  GET  /api/health           -> stato
  POST /api/ricerca          -> { query } oppure { tipo, numero, anno, articolo }
                                risponde con articolo Normattiva + interpretazioni +
                                giurisprudenza (ricerca web reale) + link banche dati.
"""
from __future__ import annotations

import logging
from dataclasses import replace
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import brocardi
import cache
import catalogo
import enrich
import lawref
import pagine
import search
from normattiva import fetch_article, fetch_index, resolve_law

# Quanto puo' essere vecchia una copia del testo di legge servita da una RICERCA.
# Le pagine SEO tollerano 7 giorni (+ aggiornamento in background fino a 180):
# per una ricerca giuridica e' troppo. Qui oltre questa soglia il testo viene
# SEMPRE ricontrollato su Normattiva prima di essere mostrato; la copia vecchia
# resta solo come ultima risorsa se Normattiva non risponde, ed e' dichiarata tale.
# ARTICOLO_FRESCO_ORE=0 => sempre in diretta (nessuna copia).
log = logging.getLogger("norma-express")
BRO_DEADLINE = float(os.environ.get("BROCARDI_API_DEADLINE", "9"))
FRESCO_RICERCA = float(os.environ.get("ARTICOLO_FRESCO_ORE", "24")) * 3600

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(title="Norma Express", version="1.0")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.middleware("http")
async def tempi(request: Request, call_next):
    """Server-Timing: il tempo di ogni risposta e' visibile nel browser (DevTools >
    Network) e con curl, cosi' la lentezza si misura invece di supporla."""
    t = time.perf_counter()
    resp = await call_next(request)
    ms = (time.perf_counter() - t) * 1000
    resp.headers["Server-Timing"] = f"app;dur={ms:.0f}"
    if request.url.path.startswith("/api/"):
        # Le risposte /api/ (anche i contenuti di Brocardi) non vanno mai in un indice.
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
        if ms > 3000:
            log.warning("lento: %s %.0f ms", request.url.path, ms)
    return resp


class Query(BaseModel):
    query: Optional[str] = None
    tipo: Optional[str] = None
    numero: Optional[str] = None
    anno: Optional[str] = None
    articolo: Optional[str] = None


class EnrichReq(BaseModel):
    query: str = ""
    interp_urls: list = []
    giuri_urls: list = []


class DomandaReq(BaseModel):
    query: str = ""      # contesto: etichetta articolo (es. "Art. 2043 c.c.")
    domanda: str = ""


@app.on_event("startup")
def _all_avvio():
    # Indice di Brocardi (indirizzi esatti degli articoli, rubriche) in un thread: la prima
    # ricerca non lo aspetta e l'apertura del sito non ritarda.
    if os.environ.get("BROCARDI_WARM", "1") == "1":
        brocardi.riscalda()


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "norma-express"}


@app.post("/api/ricerca")
def ricerca(q: Query):
    # 1) Determina il riferimento normativo
    ref = None
    if q.tipo:
        ref = lawref.from_fields(q.tipo, q.numero or "", q.anno or "", q.articolo or "")
    if ref is None and q.query:
        ref = lawref.parse(q.query)

    label = ref.label if ref else (q.query or "").strip()
    if not label:
        return {"ok": False, "error": "Inserisci un articolo di legge o una richiesta."}

    # 2) In parallelo: articolo (Normattiva) + interpretazione + giurisprudenza (web)
    free_terms = (q.query or "") if (q.query and ref and ref.articolo) else (q.query or "")
    with ThreadPoolExecutor(max_workers=3) as ex:
        f_art = ex.submit(fetch_article, ref) if ref else None
        f_int = ex.submit(search.interpretazione, label, free_terms)
        f_giu = ex.submit(search.giurisprudenza, label, free_terms)

        article = None
        if f_art is not None:
            a = f_art.result()
            article = {
                "ok": a.ok, "query_label": a.query_label, "act_title": a.act_title,
                "article_heading": a.article_heading, "text": a.text,
                "in_force_from": a.in_force_from, "permalink": a.permalink,
                "updates": a.updates, "error": a.error,
                "abrogato": a.abrogato, "versions": a.versions,
            }
        interpretazioni, e_int = f_int.result()
        giurisprudenza, e_giu = f_giu.result()

    return {
        "ok": True,
        "label": label,
        "reference_found": ref is not None,
        "search_provider": search.provider_status(),
        "ricerca": search.riepilogo_ricerca([e_int, e_giu]),
        "article": article,
        "interpretazioni": interpretazioni,
        "giurisprudenza": giurisprudenza,
        "banche_dati": search.deep_links(label, free_terms),
        "disclaimer": "Interpretazioni e giurisprudenza provengono da ricerche web su fonti "
                      "terze e vanno verificate. Il testo dell'articolo è tratto da Normattiva. "
                      "Questo strumento non costituisce parere legale.",
    }


def _resolve_ref(q: Query):
    ref = None
    if q.tipo:
        ref = lawref.from_fields(q.tipo, q.numero or "", q.anno or "", q.articolo or "")
    if ref is None and q.query:
        ref = lawref.parse(q.query)
    label = ref.label if ref else (q.query or "").strip()
    return ref, label


def _index_payload(idx):
    return {"ok": idx.ok, "act_title": idx.act_title, "label": idx.label,
            "permalink": idx.permalink, "groups": idx.groups, "total": idx.total,
            "error": idx.error}


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _article_dict(a) -> dict:
    return {
        "ok": a.ok, "query_label": a.query_label, "act_title": a.act_title,
        "article_heading": a.article_heading, "text": a.text,
        "in_force_from": a.in_force_from, "permalink": a.permalink,
        "updates": a.updates, "error": a.error,
        "abrogato": a.abrogato, "versions": a.versions, "vigenza": a.vigenza,
    }


def _articolo_payload(ref) -> dict:
    """Testo ufficiale dell'articolo da Normattiva, con cache e PROVENIENZA dichiarata.

    Condivide la cache con le pagine /{atto}/art-{n} (stessa chiave): un articolo gia'
    visto da una ricerca o da un crawler non costa piu' le 2 richieste a Normattiva.
    Il testo e' sempre quello estratto da Normattiva, mai rielaborato; la risposta dice
    DA DOVE viene (`provenienza.fonte`) e QUANDO e' stato verificato (`verificato_il`).
    """
    slug = catalogo.slug_di(ref)
    art = catalogo.norm_articolo(ref.articolo or "")
    atto = catalogo.atto_da_slug(slug) if slug else None
    if atto and art:
        hit = cache.store().get(
            f"art:{slug}:{art}", f"art:{slug}", art,
            pagine._fetch_articolo(atto.ref_articolo(art)),
            fresh=FRESCO_RICERCA, stale_max=0, utente=True)
        if hit["status"] == cache.OK:
            d = {k: v for k, v in hit["data"].items() if k != "network_error"}
            d["query_label"] = ref.label            # l'etichetta e' quella della ricerca
            d["vigenza"] = ref.vigenza or ""
            d["provenienza"] = {"fonte": "Normattiva", "url": d.get("permalink", ""),
                                "verificato_il": _iso(hit["fetched_at"]),
                                # True = Normattiva non rispondeva: copia piu' vecchia della soglia
                                "copia_non_aggiornata": bool(hit["stale"])}
            return d
        if hit["status"] == cache.UNAVAILABLE:
            return {"ok": False, "query_label": ref.label, "act_title": "",
                    "article_heading": "", "text": "", "in_force_from": "",
                    "permalink": ref.permalink() or "", "updates": [],
                    "error": "Normattiva non risponde in questo momento e non ho una copia "
                             "verificata di questo articolo. Riprova tra poco o aprilo "
                             "direttamente su Normattiva.",
                    "abrogato": False, "versions": 0, "vigenza": ref.vigenza or ""}
        # NOTFOUND: si rifa' il recupero per restituire il messaggio d'errore preciso
    return _article_dict(fetch_article(ref))


def _indice_payload(law):
    """Indice della legge (Titoli/Capi + numeri di articolo), in cache. None se non estraibile."""
    permalink = law.permalink()
    if not permalink:
        return None

    def f():
        idx = fetch_index(law)
        if idx.ok:
            return cache.OK, _index_payload(idx)
        return (cache.UNAVAILABLE if idx.network_error else cache.NOTFOUND), None

    hit = cache.store().get(f"api-idx:{permalink}", "api-idx", permalink, f,
                            fresh=FRESCO_RICERCA, stale_max=0, utente=True)
    if hit["status"] != cache.OK:
        return None
    return dict(hit["data"], verificato_il=_iso(hit["fetched_at"]))


def _pagina_articolo(ref) -> Optional[str]:
    """/codice-civile/art-2043 per un riferimento che ha una pagina server-rendered."""
    slug, art = catalogo.slug_di(ref), catalogo.norm_articolo(ref.articolo or "")
    if slug and art and catalogo.atto_da_slug(slug):
        return catalogo.path_articolo(slug, art)
    return None


def _collega_indice(idx: dict, law) -> dict:
    """Voci dell'indice con il link vero alla pagina dell'articolo e, per gli atti del
    registro, la query giusta.

    TRAPPOLA: la query costruita da `_parse_index` per i codici e' "art 3 regio decreto
    1398/1930", che perde l'allegato e apre l'art. 3 del DECRETO di approvazione, non del
    codice. Per gli atti del registro si usa `atto.query()` ("art 3 codice penale")."""
    slug = catalogo.slug_di(replace(law, articolo=None, vigenza=None))
    atto = catalogo.atto_da_slug(slug) if slug else None
    if not atto:
        return idx
    groups = []
    for g in idx.get("groups", []):
        voci = []
        for a in g.get("articles", []):
            n = catalogo.norm_articolo(a.get("num", ""))
            voci.append(dict(a, q=atto.query(a["num"]) if n else a.get("q"),
                             url=catalogo.path_articolo(slug, n) if n else None))
        groups.append(dict(g, articles=voci))
    return dict(idx, groups=groups, page_url=f"/{slug}")


def _condivisibile(q: Query, page_url, ref) -> Optional[str]:
    """URL da mettere nella barra del browser al posto di ?q=. Solo se la ricerca e'
    un puro riferimento (o dal form strutturato) e senza data storica: altrimenti
    ricaricando si perderebbero le parole della richiesta o la data."""
    if not page_url or getattr(ref, "vigenza", None):
        return None
    return page_url if (q.tipo or pagine.solo_riferimento(q.query or "")) else None


@app.post("/api/articolo")
def articolo(q: Query):
    """Articolo preciso, OPPURE indice della legge se la ricerca e' per parole chiave."""
    ref, label = _resolve_ref(q)
    if not label:
        return {"ok": False, "error": "Inserisci un articolo di legge o una richiesta."}

    # 1) Riferimento con articolo -> il testo dell'articolo
    if ref and ref.articolo:
        article = _articolo_payload(ref)
        page_url = _pagina_articolo(ref) if article.get("ok") else None
        return {"ok": True, "mode": "article", "label": label,
                "reference_found": True, "article": article, "page_url": page_url,
                "url_condivisibile": _condivisibile(q, page_url, ref)}

    # 2) Legge senza articolo, o parola chiave -> INDICE / voci della legge
    law = ref or resolve_law(q.query or label)
    if law:
        idx = _indice_payload(law)
        if idx:
            idx = _collega_indice(idx, law)
            return {"ok": True, "mode": "index", "label": idx["label"],
                    "reference_found": True, "index": idx, "page_url": idx.get("page_url"),
                    "url_condivisibile": _condivisibile(q, idx.get("page_url"), law)}

    # 3) Nessuna legge individuata -> solo ricerca web (interpretazione/giurisprudenza)
    return {"ok": True, "mode": "none", "label": label,
            "reference_found": False, "article": None}


@app.post("/api/fonti")
def fonti(q: Query):
    """Interpretazioni + giurisprudenza (ricerca web su fonti gratuite)."""
    ref, label = _resolve_ref(q)
    if not label:
        return {"ok": False, "error": "Inserisci un articolo di legge o una richiesta."}
    free_terms = q.query or ""
    with ThreadPoolExecutor(max_workers=3) as ex:
        f_int = ex.submit(search.interpretazione, label, free_terms)
        f_giu = ex.submit(search.giurisprudenza, label, free_terms)
        f_ban = ex.submit(search.banche_dati, label, free_terms)
        interpretazioni, e_int = f_int.result()
        giurisprudenza, e_giu = f_giu.result()
        banche = f_ban.result()
    return {
        "ok": True, "label": label,
        "search_provider": search.provider_status(),
        # Com'e' andata la ricerca nel suo insieme: distingue "non c'e' nulla"
        # da "non ho potuto guardare". Senza, un blocco vuoto per un muro
        # anti-bot si legge come un'assenza di giurisprudenza.
        "ricerca": search.riepilogo_ricerca([e_int, e_giu], banche),
        # Le due ricerche generiche da sole: i blocchi per corte possono riuscire anche
        # quando queste sono bloccate, e allora l'elenco vuoto va spiegato lo stesso.
        "stato_fonti": search.riepilogo_ricerca([e_int, e_giu])["stato"],
        "interpretazioni": interpretazioni,
        "giurisprudenza": giurisprudenza,
        # Blocchi per corte: ogni banca dati e' interrogata con una ricerca
        # ristretta al suo dominio, cosi' il risultato e' attribuibile a chi
        # l'ha emesso invece di dipendere da una ricerca generica.
        "banche_dati_risultati": banche,
        "banche_dati": search.deep_links(label, free_terms),
        # Contesto a parte (vedi /api/lavori). Qui si dice solo SE conviene
        # aprirlo e perche': il frontend lo richiama quando "motivi" non e' vuoto.
        "genesi": {"motivi": search.motivi_genesi(
            label, free_terms, anno_corrente=date.today().year)},
        "disclaimer": "Interpretazioni e giurisprudenza provengono da ricerche web su fonti "
                      "gratuite e vanno verificate. Il testo dell'articolo è tratto da "
                      "Normattiva. Questo strumento non costituisce parere legale.",
    }


@app.post("/api/giurisprudenza")
def giurisprudenza_db(q: Query):
    """Banca dati giurisprudenziale (Brocardi + massime della Cassazione) per l'articolo o,
    se la ricerca e' per argomento, per gli articoli le cui rubriche lo riguardano.

    NON BLOCCA: tetto di tempo fisso; se Brocardi e' lento la risposta dice `in_corso` e la
    lettura prosegue in background (la richiesta dopo e' immediata). Indipendente da
    /api/fonti: se i motori di ricerca sono bloccati questo blocco funziona lo stesso."""
    ref, label = _resolve_ref(q)
    if not (q.query or "").strip() and not (ref and ref.articolo):
        return {"ok": False, "error": "Inserisci un articolo di legge o una richiesta."}
    try:
        out = brocardi.pacchetto(ref, q.query or label, deadline=BRO_DEADLINE)
    except Exception:
        log.exception("giurisprudenza")
        out = {"fonte": "Brocardi.it", "stato": "non_disponibile", "articoli": []}
    out["ok"] = True
    return out


@app.post("/api/lavori")
def lavori(q: Query):
    """CONTESTO SEPARATO: genesi della norma, fase per fase.

    Non si apre da solo ad ogni ricerca: il frontend lo richiama quando
    `/api/fonti` segnala dei `genesi.motivi` (domanda sulla ratio, confronto
    con la disciplina previgente, norma recente o stratificata), oppure quando
    l'utente lo chiede. Le fasi sono distinte - disegno di legge, lavori
    preparatori, emendamenti, legge approvata - perche' un giurista cerca
    quasi sempre UNA di quelle, non il mucchio indistinto.
    """
    ref, label = _resolve_ref(q)
    if not label:
        return {"ok": False, "error": "Inserisci un articolo di legge o una richiesta."}
    free_terms = q.query or ""
    fasi = search.iter_parlamentare(label, free_terms)
    riepilogo = search.riepilogo_ricerca(fasi)
    return {
        "ok": True, "label": label,
        "search_provider": search.provider_status(),
        "ricerca": riepilogo,
        "fasi": fasi,
        "portali": list(search.PORTALI_ITER),
        "motivi": search.motivi_genesi(label, free_terms,
                                       anno_corrente=date.today().year),
        "disclaimer": "Atti parlamentari da ricerca su camera.it, senato.it, "
                      "Gazzetta Ufficiale e Normattiva. I lavori preparatori "
                      "aiutano a ricostruire la ratio, ma non sono fonte del "
                      "diritto: fa testo la legge pubblicata.",
    }


@app.post("/api/istituzionali")
def istituzionali(q: Query):
    """Contesto separato: Gazzetta Ufficiale, lavori parlamentari (proposte di
    legge) e motore federato regionale di Normattiva. Ricerca web keyless per
    contesto, con link ai portali ufficiali."""
    query = (q.query or "").strip()
    if not query:
        return {"ok": False, "error": "Inserisci una parola chiave o un riferimento."}
    with ThreadPoolExecutor(max_workers=3) as ex:
        fg = ex.submit(search.gazzetta_ufficiale, query)
        fp = ex.submit(search.parlamento, query)
        fr = ex.submit(search.regionale, query)
        gazzetta, parlamento, regionale = fg.result(), fp.result(), fr.result()
        return {
            "ok": True, "query": query,
            "ricerca": search.riepilogo_ricerca([gazzetta, parlamento, regionale]),
            "gazzetta": gazzetta,
            "parlamento": parlamento,
            "regionale": regionale,
            "disclaimer": "Risultati da ricerca web su portali istituzionali, da "
                          "verificare sulle fonti ufficiali. Non costituisce parere legale.",
        }


@app.post("/api/riassunti")
def riassunti(req: EnrichReq):
    """Sintesi unica estrattiva (interpretazione + giurisprudenza) + massime Brocardi."""
    return enrich.enrich(req.query, req.interp_urls, req.giuri_urls)


@app.post("/api/domanda")
def domanda(req: DomandaReq):
    """Risposta ESTRATTIVA a una domanda: cerca sul web (fonti gratuite), estrae i
    passaggi piu' pertinenti alla domanda e rimanda alle fonti. Nessuna generazione AI."""
    dom = (req.domanda or "").strip()
    if not dom:
        return {"ok": False, "error": "Scrivi una domanda."}
    ctx = (req.query or "").strip()
    hits, esito = search.cerca(f"{ctx} {dom}".strip(), 6)
    urls = [h["url"] for h in hits]
    risposta = enrich.unified_summary(urls, dom, max_sentences=7, max_chars=1200)
    fonti = [{"title": h["title"], "url": h["url"], "source": h["source"],
              "trusted": h["trusted"]} for h in hits]
    return {"ok": True, "risposta": risposta, "fonti": fonti,
            "ricerca": search.riepilogo_ricerca([esito])}


# --- Pagine server-rendered (SEO) + sitemap: vedi pagine.py ---------------
app.include_router(pagine.router)

# --- Frontend statico (montato per ultimo cosi' le API hanno precedenza) ---
# "no-cache" = il browser tiene la copia ma chiede sempre conferma (ETag -> 304).
# Senza, decide lui per quanto fidarsi: dopo un deploy si vedeva la versione vecchia.
RICONTROLLA = {"Cache-Control": "no-cache"}
# CSS/JS escono con ?v=<impronta> (pagine.ASSET_V): l'URL cambia quando cambia il file,
# quindi si possono tenere un anno senza ricontrollare (zero richieste alla seconda
# visita). I font non cambiano mai: stesso criterio.
PER_SEMPRE = {"Cache-Control": "public, max-age=31536000, immutable"}


class AssetRicontrollati(StaticFiles):
    def file_response(self, full_path, stat_result, scope, status_code=200):
        resp = super().file_response(full_path, stat_result, scope, status_code)
        qs = scope.get("query_string", b"")
        versionato = qs.startswith(b"v=") and qs[2:].decode("ascii", "ignore") == pagine.ASSET_V
        resp.headers.update(PER_SEMPRE if (versionato or str(full_path).endswith(".woff2"))
                            else RICONTROLLA)
        return resp


if FRONTEND.exists():
    app.mount("/assets", AssetRicontrollati(directory=str(FRONTEND)), name="assets")

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request):
        resp = pagine.render_home(request)
        resp.headers.update(RICONTROLLA)
        return resp

    @app.get("/robots.txt", include_in_schema=False)
    def robots(request: Request):
        return PlainTextResponse(
            "User-agent: *\nAllow: /\nDisallow: /api/\n\n"
            f"Sitemap: {pagine.base_url(request)}/sitemap.xml\n")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return FileResponse(str(FRONTEND / "favicon.svg"), media_type="image/svg+xml")

    # Indice dell'atto (/codice-civile): percorso generico, va registrato PER ULTIMO.
    app.add_api_route("/{atto_slug}", pagine.pagina_indice, methods=["GET"],
                      response_class=HTMLResponse, include_in_schema=False)


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run("app:app", host="0.0.0.0", port=port, reload=False)
