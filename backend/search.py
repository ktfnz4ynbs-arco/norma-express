"""
Ricerca web di INTERPRETAZIONI e GIURISPRUDENZA reali (con link verificabili).

Nessuna generazione AI. Catena di provider, dal piu' affidabile al fallback:

  1. Brave Search API  -> se e' impostata la variabile d'ambiente BRAVE_API_KEY.
     Free tier 2000 query/mese, JSON stabile: consigliato in produzione (Railway),
     dove gli IP datacenter vengono spesso bloccati dai motori scrapati.
  2. DuckDuckGo (HTML)  -> best-effort, funziona da IP "residenziali" ma puo'
     essere bloccato/limitato.
  3. Link diretti alle banche dati ufficiali -> sempre disponibili (deep_links),
     cosi' l'utente ha comunque una via verificabile anche se 1 e 2 falliscono.
"""
from __future__ import annotations

import html as _html
import os
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from urllib.parse import unquote, urlparse, quote_plus

import requests
from concurrent.futures import ThreadPoolExecutor

import rete

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 " \
     "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
TIMEOUT = rete.TIMEOUT   # (connessione, lettura): prima 20 s secchi, per OGNI tentativo
DDG = "https://html.duckduckgo.com/html/"
STARTPAGE = "https://www.startpage.com/sp/search"
BRAVE_ENDPOINT = "https://api.search.brave.com/res/v1/web/search"
BRAVE_KEY = os.environ.get("BRAVE_API_KEY", "").strip()

# Fonti giuridiche note AD ACCESSO GRATUITO -> punteggio (piu' alto = piu' su)
TRUSTED = {
    "cortedicassazione.it": 10,
    "italgiure.giustizia.it": 10,
    "giustizia-amministrativa.it": 9,
    "cortecostituzionale.it": 9,
    "giurcost.org": 8,
    "brocardi.it": 8,
    "normattiva.it": 6,
    "gazzettaufficiale.it": 6,
    "laleggepertutti.it": 6,
    "giurisprudenzapenale.com": 6,
    "giustiziainsieme.it": 6,
    "bosettiegatti.eu": 6,
    "diritto.it": 5,
    "ilprocessocivile.it": 5,
    "salvisjuribus.it": 4,
    "wikilabour.it": 4,
}

# Esclusi: rumore + SERVIZI A PAGAMENTO (paywall/abbonamento)
BLOCK = ("youtube.com", "facebook.com", "amazon.", "wikipedia.org", "pinterest.",
         "instagram.com", "tiktok.com", "studocu.com",
         # banche dati / editoria giuridica a pagamento
         "dejure.it", "leggiditalia.it", "quotidianogiuridico.it", "altalex.com",
         "onelegale.wolterskluwer.it", "wolterskluwer.it", "giuffre.it",
         "giuffrefrancislefebvre.it", "giuffrefl.it", "plusplus24diritto",
         "ilsole24ore.com", "24o.it", "giappichelli.it", "zanichelli.it",
         "edotto.com", "dirittoegiustizia.it", "iusexplorer.it", "lexology.com",
         "shop.")


@dataclass
class Hit:
    title: str
    url: str
    snippet: str
    source: str
    trusted: bool


def _domain(url: str) -> str:
    try:
        return urlparse(url).netloc.replace("www.", "").lower()
    except Exception:
        return ""


def _strip(s: str) -> str:
    s = re.sub(r"<[^>]+>", "", s or "")
    return _html.unescape(s).strip()


_DOC_RE = re.compile(r"\.(pdf|docx?|pptx?|xlsx?|rtf|zip)(?:$|[?#])", re.I)


def _rank(hits: list, n: int, drop_docs: bool = True) -> list:
    # di norma niente documenti binari (non riassumibili); ma per le fonti
    # istituzionali (es. Gazzetta Ufficiale) i PDF ufficiali vanno tenuti.
    if drop_docs:
        hits = [h for h in hits if not _DOC_RE.search(h.url)]
    hits.sort(key=lambda h: TRUSTED.get(h.source, 0), reverse=True)
    return hits[:n]


# ------------------------------------------- INTERRUTTORE per provider bloccati
# Da IP datacenter (Railway) Startpage e DuckDuckGo rispondono spesso con errori
# o pagine "challenge". Prima ogni ricerca ritentava SEMPRE entrambi, uno dopo
# l'altro, ciascuno con 20 s di timeout: fino a 40 s per ottenere zero risultati.
# Ora, dopo FALLIMENTI_MAX fallimenti consecutivi un provider viene saltato per
# PAUSA_PROVIDER secondi. Conta solo il FALLIMENTO (errore di rete, blocco,
# challenge), mai una ricerca legittimamente senza risultati.
FALLIMENTI_MAX = 2
PAUSA_PROVIDER = 90.0
_stato_provider: dict = {}          # nome -> {"fail": n, "fino": timestamp}
_stato_lock = threading.Lock()


def _provider_ok(nome: str) -> None:
    with _stato_lock:
        _stato_provider.pop(nome, None)


def _provider_ko(nome: str, esito: str = "errore") -> None:
    with _stato_lock:
        st = _stato_provider.setdefault(nome, {"fail": 0, "fino": 0.0})
        st["fail"] += 1
        st["esito"] = esito
        if st["fail"] >= FALLIMENTI_MAX:
            st["fino"] = time.monotonic() + PAUSA_PROVIDER


def _provider_in_pausa(nome: str) -> bool:
    with _stato_lock:
        st = _stato_provider.get(nome)
        return bool(st and st["fino"] > time.monotonic())


def _provider_ultimo_esito(nome: str) -> str:
    """Perche' il provider e' in pausa: "bloccato" oppure "errore"."""
    with _stato_lock:
        return (_stato_provider.get(nome) or {}).get("esito", "errore")


def reset_provider() -> None:
    """Per i test: azzera lo stato dell'interruttore."""
    with _stato_lock:
        _stato_provider.clear()


# --------------------------------------------- CACHE delle ricerche web (in RAM)
# Stessa ricerca = stessa risposta, senza ricontattare il motore: e' anche la
# difesa migliore contro i blocchi anti-bot, che scattano sul NUMERO di richieste.
# Una ricerca andata a vuoto resta in cache solo pochi secondi, cosi' un blocco
# momentaneo non diventa "nessun risultato" per ore.
WEB_TTL = float(os.environ.get("WEB_CACHE_TTL", str(6 * 3600)))
WEB_TTL_VUOTO = 45.0
WEB_MAX = 512
WEB_BUDGET = 12.0       # secondi: oltre, non si provano altri provider
_web_cache: "OrderedDict" = OrderedDict()   # chiave -> (scadenza, risultati, esito)
_web_inflight: dict = {}
_web_lock = threading.Lock()


def cache_clear() -> None:
    """Per i test: svuota cache ricerche e stato dell'interruttore."""
    with _web_lock:
        _web_cache.clear()
    reset_provider()


def _cache_get(chiave):
    with _web_lock:
        voce = _web_cache.get(chiave)
        if voce is None:
            return None
        if voce[0] < time.monotonic():
            _web_cache.pop(chiave, None)
            return None
        _web_cache.move_to_end(chiave)
        return [dict(h) for h in voce[1]], voce[2]


def _cache_put(chiave, risultati: list, esito: str = "ok") -> None:
    ttl = WEB_TTL if risultati else WEB_TTL_VUOTO
    with _web_lock:
        _web_cache[chiave] = (time.monotonic() + ttl, [dict(h) for h in risultati], esito)
        _web_cache.move_to_end(chiave)
        while len(_web_cache) > WEB_MAX:
            _web_cache.popitem(last=False)


# La pagina dichiara essa stessa di non aver trovato nulla (it/en).
_SENZA_ESITI_RE = re.compile(
    r"no results (?:found|were found)|did not match any|class=[\"'][^\"']*no-results"
    r"|nessun risultato|non ha prodotto risultati", re.I)


# ---------------------------------------------------------------- Brave API
def _brave(query: str, n: int, drop_docs: bool = True, dedupe: str = "domain") -> tuple:
    try:
        r = rete.get(
            BRAVE_ENDPOINT,
            headers={"X-Subscription-Token": BRAVE_KEY, "Accept": "application/json"},
            params={"q": query, "count": max(n * 2, 10), "country": "it",
                    "search_lang": "it", "result_filter": "web"},
            timeout=TIMEOUT,
        )
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError):
        _provider_ko("brave", "errore")
        return [], "errore"
    _provider_ok("brave")

    hits, seen = [], set()
    for item in (data.get("web", {}) or {}).get("results", []):
        url = item.get("url", "")
        dom = _domain(url)
        key = dom if dedupe == "domain" else url
        if not url.startswith("http") or not dom or key in seen:
            continue
        if any(x in dom for x in BLOCK):
            continue
        seen.add(key)
        hits.append(Hit(title=_strip(item.get("title", "")), url=url,
                        snippet=_strip(item.get("description", "")),
                        source=dom, trusted=dom in TRUSTED))
    out = _rank(hits, n, drop_docs)
    return out, ("ok" if out else "nessun_risultato")


# ------------------------------------------------------------ DuckDuckGo HTML
def _unwrap(url: str) -> str:
    m = re.search(r"[?&]uddg=([^&]+)", url)
    if m:
        return unquote(m.group(1))
    if url.startswith("//"):
        return "https:" + url
    return url


def _ddg(query: str, n: int, drop_docs: bool = True, dedupe: str = "domain") -> tuple:
    try:
        r = rete.post(DDG, data={"q": query}, headers={"User-Agent": UA}, timeout=TIMEOUT)
        r.raise_for_status()
    except requests.RequestException:
        _provider_ko("ddg", "errore")
        return [], "errore"
    # Pagina di challenge/anomaly: il motore ha risposto, ma con un muro. Vuol dire
    # l'opposto di una ricerca senza esiti, quindi l'esito lo dice.
    if "result__a" not in r.text:
        if _SENZA_ESITI_RE.search(r.text):
            _provider_ok("ddg")
            return [], "nessun_risultato"
        _provider_ko("ddg", "bloccato")
        return [], "bloccato"
    _provider_ok("ddg")

    hits, seen = [], set()
    for b in re.split(r'class="result[ _]', r.text)[1:]:
        mu = re.search(r'result__a"?[^>]*href="([^"]+)"[^>]*>(.*?)</a>', 'class="result_' + b, re.S)
        if not mu:
            continue
        url = _unwrap(mu.group(1))
        title = _strip(mu.group(2))
        ms = re.search(r'result__snippet[^>]*>(.*?)</a>', b, re.S) or \
             re.search(r'result__snippet[^>]*>(.*?)</div>', b, re.S)
        snippet = _strip(ms.group(1)) if ms else ""
        dom = _domain(url)
        key = (dom + title[:20]) if dedupe == "domain" else url
        if not url.startswith("http") or not dom or key in seen:
            continue
        if any(x in dom for x in BLOCK):
            continue
        seen.add(key)
        hits.append(Hit(title=title, url=url, snippet=snippet, source=dom,
                        trusted=dom in TRUSTED))
    out = _rank(hits, n, drop_docs)
    return out, ("ok" if out else "nessun_risultato")


# --------------------------------------------------------- Startpage (keyless)
def _startpage(query: str, n: int, drop_docs: bool = True, dedupe: str = "domain") -> tuple:
    """Risultati Google via Startpage: nessuna API key, nessuna registrazione."""
    try:
        r = rete.get(
            STARTPAGE, params={"query": query, "cat": "web"},
            headers={"User-Agent": UA, "Accept-Language": "it-IT,it;q=0.9",
                     "Accept": "text/html,application/xhtml+xml"},
            timeout=TIMEOUT,
        )
        r.raise_for_status()
    except requests.RequestException:
        _provider_ko("startpage", "errore")
        return [], "errore"

    # 200 ma senza risultati: o lo dice la pagina ("nessun risultato"), o e' una
    # verifica anti-bot. Nel dubbio e' un muro: mai far passare un blocco per assenza.
    if "result-title" not in r.text:
        if _SENZA_ESITI_RE.search(r.text):
            _provider_ok("startpage")
            return [], "nessun_risultato"
        _provider_ko("startpage", "bloccato")
        return [], "bloccato"
    _provider_ok("startpage")

    clean = re.sub(r"(?is)<(style|script)[^>]*>.*?</\1>", " ", r.text)
    snips = [_strip(s) for s in re.findall(
        r'<p class="description[^"]*"[^>]*>(.*?)</p>', clean, re.S)]

    hits, seen = [], set()
    for i, m in enumerate(re.finditer(
            r'<a\b([^>]*\bclass="[^"]*result-title[^"]*"[^>]*)>(.*?)</a>', clean, re.S)):
        hm = re.search(r'href="([^"]+)"', m.group(1))
        url = hm.group(1) if hm else ""
        title = _strip(m.group(2))
        dom = _domain(url)
        key = dom if dedupe == "domain" else url
        if not url.startswith("http") or not dom or key in seen or not title:
            continue
        if any(x in dom for x in BLOCK):
            continue
        seen.add(key)
        hits.append(Hit(title=title, url=url, snippet=snips[i] if i < len(snips) else "",
                        source=dom, trusted=dom in TRUSTED))
    out = _rank(hits, n, drop_docs)
    return out, ("ok" if out else "nessun_risultato")


# --------------------------------------------------------------------- public
def _engines():
    """Provider in ordine di preferenza. Brave solo se c'e' la key (opzionale)."""
    chain = []
    if BRAVE_KEY:
        chain.append(_brave)
    chain += [_startpage, _ddg]
    return chain


_NOMI_PROVIDER = {"_brave": "brave", "_startpage": "startpage", "_ddg": "ddg"}


def _nome_provider(engine) -> str:
    return _NOMI_PROVIDER.get(getattr(engine, "__name__", ""), "")


# Esiti di una ricerca, dal piu' informativo al meno:
#   ok               -> almeno un risultato
#   nessun_risultato -> il motore ha risposto per davvero, ma non c'era nulla
#   errore           -> il motore non ha risposto (rete, timeout, 5xx)
#   bloccato         -> il motore ha risposto con una pagina di verifica/anomaly
# La distinzione non e' pedanteria: "non esiste giurisprudenza su questo punto"
# e "non ho potuto guardare" portano chi legge a due conclusioni opposte, e la
# seconda non deve mai passare per la prima.
_GRAVITA = {"nessun_risultato": 1, "errore": 2, "bloccato": 3}


def _prova_provider(query: str, n: int, engines: list, **opzioni) -> tuple:
    """Prova i provider in ordine, saltando quelli in pausa, entro WEB_BUDGET secondi.

    Restituisce (risultati, esito). Se nessun provider da' risultati, l'esito e' il
    piu' grave incontrato: un muro conta piu' di un silenzio. Un provider saltato
    perche' in pausa porta con se' l'esito che ce l'ha messo: non averlo interrogato
    non e' un'assenza di risultati.

    Ogni risultato porta `consultato_il` (UTC): QUANDO la ricerca e' stata fatta
    davvero, anche se poi viene servita dalla cache. Una fonte terza va sempre
    letta insieme alla data in cui e' stata consultata.
    """
    t0 = time.monotonic()
    attivi = [e for e in engines if not _provider_in_pausa(_nome_provider(e))]
    esiti = [_provider_ultimo_esito(_nome_provider(e)) for e in engines if e not in attivi]
    # se TUTTI i provider sono in pausa si prova comunque: meglio un tentativo che il vuoto
    candidati = attivi or engines
    consultato = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for engine in candidati:
        if time.monotonic() - t0 > WEB_BUDGET:
            esiti.append("errore")
            break
        try:
            hits, esito = engine(query, n, **opzioni)
        except Exception:
            hits, esito = [], "errore"
        if hits:
            return [dict(asdict(h), consultato_il=consultato) for h in hits], "ok"
        esiti.append(esito)
    return [], max(esiti, key=lambda e: _GRAVITA.get(e, 0), default="errore")


def cerca(query: str, n: int = 6, dedupe: str = "domain") -> tuple:
    """Cerca sul web con la catena di provider, con cache e single-flight.

    Restituisce (risultati, esito): vedi `_GRAVITA` per gli esiti possibili.

    `dedupe="url"` serve alle ricerche ristrette a un singolo dominio
    (operatore `site:`): deduplicando per dominio tornerebbe UN solo risultato.

    Single-flight: se due richieste identiche arrivano insieme, il motore viene
    interrogato UNA volta e la seconda aspetta il risultato della prima.
    """
    engines = _engines()
    chiave = (query, n, dedupe, tuple(id(e) for e in engines))
    hit = _cache_get(chiave)
    if hit is not None:
        return hit

    with _web_lock:
        ev = _web_inflight.get(chiave)
        owner = ev is None
        if owner:
            ev = _web_inflight[chiave] = threading.Event()
    if not owner:
        ev.wait(WEB_BUDGET + 5)
        hit = _cache_get(chiave)
        if hit is not None:
            return hit

    try:
        risultati, esito = _prova_provider(query, n, engines, dedupe=dedupe)
        _cache_put(chiave, risultati, esito)
        return [dict(h) for h in risultati], esito
    finally:
        if owner:
            with _web_lock:
                _web_inflight.pop(chiave, None)
            ev.set()


def web_search(query: str, n: int = 6, dedupe: str = "domain") -> list:
    """Solo i risultati di `cerca`, per chi non ha bisogno di sapere com'e' andata."""
    return cerca(query, n, dedupe)[0]


def riepilogo_ricerca(*gruppi) -> dict:
    """Come e' andata la ricerca NEL SUO INSIEME, per la richiesta corrente.

    Serve perche' un blocco vuoto, da solo, non distingue "non c'e' nulla" da
    "non ho potuto guardare": se pero' NESSUNA delle ricerche della stessa
    richiesta ha prodotto un risultato e almeno una ha sbattuto contro un muro,
    il muro e' generale e va detto una volta sola, in cima.

    `gruppi` sono liste di blocchi (quelli con la chiave "stato") oppure esiti
    gia' pronti (stringhe).
    """
    esiti = []
    for g in gruppi:
        for x in (g or []):
            if isinstance(x, str):
                esiti.append(x)
            elif isinstance(x, dict) and "stato" in x:
                esiti.append(x["stato"])
    if not esiti:
        return {"stato": "nessun_risultato", "provider": provider_status(), "messaggio": ""}
    if "ok" in esiti:
        return {"stato": "ok", "provider": provider_status(), "messaggio": ""}
    if "bloccato" in esiti:
        return {"stato": "bloccato", "provider": provider_status(),
                "messaggio": "I motori di ricerca hanno rifiutato le richieste. "
                             "I risultati mancano perché non è stato possibile "
                             "interrogarli, non perché non esistano. "
                             "Usa i link alle banche dati."}
    if "errore" in esiti:
        return {"stato": "errore", "provider": provider_status(),
                "messaggio": "I motori di ricerca non hanno risposto. I risultati "
                             "mancano per un problema di collegamento, non perché "
                             "non esistano. Usa i link alle banche dati."}
    return {"stato": "nessun_risultato", "provider": provider_status(), "messaggio": ""}


def interpretazione(label: str, extra: str = "") -> tuple:
    """(risultati, esito) - vedi `cerca`."""
    q = f"{label} {extra} interpretazione spiegazione commento dottrina".strip()
    return cerca(q, 6)


def giurisprudenza(label: str, extra: str = "") -> tuple:
    """(risultati, esito) - vedi `cerca`."""
    q = f"{label} {extra} giurisprudenza sentenza cassazione massima".strip()
    return cerca(q, 6)


def deep_links(ref_label: str, extra: str = "") -> list:
    """Ricerche pronte verso banche dati GRATUITE (sempre disponibili).

    `extra` e' il testo scritto dall'utente: ci finisce l'argomento, che deve
    arrivare fino al link, non fermarsi alla ricerca lato server.
    """
    q = quote_plus(_con_argomento(ref_label, extra))
    links = []
    for b in BANCHE:
        links.append({"name": b["ricerca_nome"], "url": _url_ricerca(b, ref_label, extra)})
        if b.get("portale"):
            links.append(b["portale"])
    links += [
        {"name": "Giurisprudenza su Google Scholar",
         "url": f"https://scholar.google.com/scholar?q={q}"},
        {"name": "Ricerca web generale",
         "url": f"https://duckduckgo.com/?q={q}+giurisprudenza"},
    ]
    return links


# ======================================= BANCHE DATI INTERROGATE PER DOMINIO
# Finche' la giurisprudenza arriva da UNA ricerca generica, che compaia la
# Cassazione o la Consulta e' questione di fortuna: TRUSTED si limita a
# riordinare cio' che il motore ha gia' restituito. Qui invece ogni banca dati
# viene interrogata CON UNA RICERCA RISTRETTA AL SUO DOMINIO (operatore
# `site:`), cosi' i risultati sono attribuibili alla corte che li ha emessi.
#
# Nessuno scraping dei portali: si passa sempre dai provider gia' in uso, che
# reggono i blocchi anti-bot molto meglio di un client nostro verso siti
# (Italgiure in primis) notoriamente ostili ai client automatici.
BANCHE = (
    {"id": "cassazione", "nome": "Corte di Cassazione",
     "domini": ("italgiure.giustizia.it", "cortedicassazione.it"),
     "termini": "sentenza massima",
     "ricerca_nome": "Cassazione - cerca questa norma",
     "portale": {"name": "Corte di Cassazione (ItalgiureWeb)",
                 "url": "https://www.italgiure.giustizia.it/sncass/"}},
    {"id": "costituzionale", "nome": "Corte Costituzionale",
     "domini": ("cortecostituzionale.it", "giurcost.org"),
     "termini": "sentenza ordinanza illegittimita costituzionale",
     "ricerca_nome": "Corte Costituzionale - cerca questa norma",
     "portale": {"name": "Corte Costituzionale - pronunce",
                 "url": "https://www.cortecostituzionale.it/actionPronuncia.do"}},
    {"id": "gazzetta", "nome": "Gazzetta Ufficiale",
     "domini": ("gazzettaufficiale.it",),
     "termini": "pubblicazione testo",
     "ricerca_nome": "Gazzetta Ufficiale - cerca questa norma",
     "portale": {"name": "Gazzetta Ufficiale", "url": "https://www.gazzettaufficiale.it/"}},
    {"id": "brocardi", "nome": "Brocardi",
     "domini": ("brocardi.it",),
     "termini": "spiegazione massime",
     "ricerca_nome": "Brocardi - spiegazioni e massime",
     "portale": None},
)


def _con_argomento(label: str, extra: str) -> str:
    """`label` piu' le parole di `extra` che non ci sono gia'.

    `label` e' solo il riferimento normalizzato ("art. 2043 codice civile");
    l'ARGOMENTO - quello che l'utente voleva davvero sapere - sta in `extra`,
    cioe' nel testo come l'ha scritto lui. Le ricerche lato server lo usavano
    gia'; i LINK di ricerca no, e siccome con i motori bloccati il blocco resta
    quasi sempre vuoto, quel link e' l'unica cosa che l'utente ha in mano:
    portarlo su una ricerca senza il suo argomento vuol dire fargli ridigitare
    tutto. Le parole gia' presenti nel riferimento non si ripetono.
    """
    base = (label or "").strip()
    noti = set(re.findall(r"\w+", base.lower()))
    agg = [t for t in (extra or "").split()
           if re.sub(r"\W", "", t.lower()) and re.sub(r"\W", "", t.lower()) not in noti]
    return " ".join(x for x in (base, " ".join(agg)) if x).strip()


def _url_ricerca(banca: dict, label: str, extra: str = "") -> str:
    """Link che PORTA CON SE' la query.

    I portali di Cassazione e Consulta espongono form che non accettano la
    ricerca in query string: linkarli e basta scarica sull'utente il compito di
    ridigitare tutto. Si passa quindi da un motore con l'operatore `site:`, la
    cui forma di URL e' stabile e verificabile.
    """
    siti = " OR ".join("site:" + d for d in banca["domini"])
    return "https://duckduckgo.com/?q=" + quote_plus(f"{siti} {_con_argomento(label, extra)}")


def _cerca_banca(banca: dict, label: str, extra: str, n: int) -> dict:
    siti = " OR ".join("site:" + d for d in banca["domini"])
    q = " ".join(x for x in (siti, label, extra, banca["termini"]) if x)
    try:
        hits, esito = cerca(q, n, dedupe="url")
    except Exception:
        hits, esito = [], "errore"
    # L'operatore site: non e' onorato allo stesso modo da tutti i provider:
    # si filtra comunque per dominio, cosi' l'attribuzione alla corte e' certa.
    hits = [h for h in hits if any(d in h.get("source", "") for d in banca["domini"])]
    # Il motore ha risposto ma da questa banca dati non e' uscito nulla: e'
    # un'assenza vera, non un muro.
    if esito == "ok" and not hits:
        esito = "nessun_risultato"
    return {"id": banca["id"], "nome": banca["nome"], "results": hits[:n], "stato": esito,
            "ricerca": _url_ricerca(banca, label, extra), "portale": banca.get("portale")}


def banche_dati(label: str, extra: str = "", n: int = 4) -> list:
    """Interroga in parallelo ogni banca dati e restituisce i blocchi per corte.

    Un blocco senza risultati NON viene nascosto: resta con i suoi link, cosi'
    l'utente ha sempre una via verificabile (stesso principio dei deep_links).
    """
    if not label:
        return []
    with ThreadPoolExecutor(max_workers=len(BANCHE)) as ex:
        futures = [ex.submit(_cerca_banca, b, label, extra, n) for b in BANCHE]
        return [f.result() for f in futures]


# ============================================ ITER PARLAMENTARE (contesto a parte)
# La vecchia funzione `parlamento()` faceva UNA ricerca indistinta. Una norma
# pero' attraversa fasi diverse, e un giurista cerca quasi sempre UNA di
# quelle: il testo presentato, cosa si e' detto in commissione, quali
# emendamenti sono passati, come e' uscita la legge. Qui ogni fase e'
# interrogata per conto suo, cosi' il risultato dice A CHE PUNTO DELL'ITER
# appartiene invece di mescolare tutto.
FASI_ITER = (
    {"id": "ddl", "nome": "Disegni e proposte di legge",
     "descrizione": "Il testo come è stato presentato alle Camere.",
     "domini": ("camera.it", "senato.it"),
     "termini": "disegno di legge proposta di legge testo presentato"},
    {"id": "lavori", "nome": "Lavori preparatori",
     "descrizione": "Relazione illustrativa, esame in commissione, discussione in aula.",
     "domini": ("camera.it", "senato.it"),
     "termini": "lavori preparatori relazione illustrativa commissione discussione aula resoconto"},
    {"id": "emendamenti", "nome": "Emendamenti",
     "descrizione": "Proposte di modifica al testo, approvate o respinte.",
     "domini": ("camera.it", "senato.it"),
     "termini": "emendamenti fascicolo approvati respinti"},
    {"id": "legge", "nome": "Legge approvata",
     "descrizione": "Il testo definitivo e la sua pubblicazione.",
     "domini": ("gazzettaufficiale.it", "normattiva.it", "camera.it", "senato.it"),
     "termini": "legge approvata testo definitivo pubblicata in gazzetta ufficiale"},
)

PORTALI_ITER = (
    {"name": "Camera - Progetti di legge", "url": "https://www.camera.it/leg19/126"},
    {"name": "Senato - Disegni di legge (iter)",
     "url": "https://www.senato.it/leg/19/BGT/Schede/Ddliter/index.html"},
    {"name": "Normattiva - testo vigente e multivigenza", "url": "https://www.normattiva.it/"},
)


def _cerca_fase(fase: dict, label: str, extra: str, n: int) -> dict:
    siti = " OR ".join("site:" + d for d in fase["domini"])
    q = " ".join(x for x in (siti, label, extra, fase["termini"]) if x)
    try:
        hits, esito = cerca(q, n, dedupe="url")
    except Exception:
        hits, esito = [], "errore"
    hits = [h for h in hits if any(d in h.get("source", "") for d in fase["domini"])]
    if esito == "ok" and not hits:
        esito = "nessun_risultato"
    return {"id": fase["id"], "nome": fase["nome"], "descrizione": fase["descrizione"],
            "results": hits[:n], "stato": esito,
            "ricerca": "https://duckduckgo.com/?q=" + quote_plus(
                " ".join((siti, _con_argomento(label, extra), fase["termini"])))}


def iter_parlamentare(label: str, extra: str = "", n: int = 4) -> list:
    """Blocchi per fase dell'iter: ddl -> lavori -> emendamenti -> legge."""
    if not label:
        return []
    with ThreadPoolExecutor(max_workers=len(FASI_ITER)) as ex:
        futures = [ex.submit(_cerca_fase, f, label, extra, n) for f in FASI_ITER]
        return [f.result() for f in futures]


# -------- quando conviene richiamare il contesto "genesi della norma"
# I numeri di articolo collidono con gli anni ("art. 2043 c.c." non e' il 2043):
# si toglie prima il riferimento all'articolo, poi si cerca l'anno SOLO dove e'
# davvero un anno - dopo la barra ("241/1990") o in una data ("7 agosto 1990").
_ART_RE = re.compile(
    r"\bart(?:icolo)?\.?\s*\d+(?:[-\s]?(?:bis|ter|quater|quinquies|sexies|septies|octies))?",
    re.I)
_ANNO_RE = re.compile(
    r"(?:/\s*|\bdel\s+|\bn\.?\s*\d{1,5}\s+del\s+|\b\d{1,2}\s+[a-z]+\s+)((?:18|19|20)\d{2})\b",
    re.I)
_SEGNALI = (
    ("ratio", ("ratio", "perche", "perché", "finalita", "finalità", "scopo",
               "intenzione del legislatore", "spirito della norma")),
    ("confronto", ("differenz", "novita", "novità", "riforma", "riformat", "modific",
                   "previgente", "prima della", "rispetto alla precedente", "abrogat")),
    ("applicazione", ("applicazione", "applicare", "si applica", "entrata in vigore",
                      "transitori", "decorrenza")),
)


def motivi_genesi(label: str, extra: str = "", versioni: int = 0,
                  abrogato: bool = False, anno_corrente: int = 0) -> list:
    """Perche' valga la pena aprire i lavori parlamentari, in parole chiare.

    Niente AI: sono segnali osservabili (eta' della norma, stratificazione,
    parole della domanda). Lista vuota = il contesto resta chiuso.
    """
    testo = (label + " " + (extra or "")).lower()
    motivi = []

    for _id, parole in _SEGNALI:
        if any(p in testo for p in parole):
            motivi.append({
                "ratio": "La domanda riguarda la ratio della norma: i lavori "
                         "preparatori dicono cosa il legislatore voleva ottenere.",
                "confronto": "La domanda tocca il confronto con la disciplina "
                             "precedente: l'iter mostra cosa e' cambiato e perche'.",
                "applicazione": "La domanda riguarda l'applicazione: nei lavori si "
                                "trovano regime transitorio e decorrenze.",
            }[_id])

    if versioni and versioni > 1:
        motivi.append("La norma ha %d versioni successive: l'iter spiega le modifiche."
                      % versioni)
    if abrogato:
        motivi.append("La norma risulta abrogata: i lavori aiutano a capire da cosa "
                      "è stata sostituita.")

    if anno_corrente:
        anni = [int(m.group(1)) for m in _ANNO_RE.finditer(_ART_RE.sub(" ", label))]
        if anni and max(anni) >= anno_corrente - 3:
            motivi.append("Norma recente (%d): per le nuove discipline la "
                          "giurisprudenza è ancora scarsa e i lavori preparatori "
                          "sono spesso la fonte più solida." % max(anni))

    # dedup conservando l'ordine
    visti, out = set(), []
    for m in motivi:
        if m not in visti:
            visti.add(m)
            out.append(m)
    return out


# ================================================== FONTI ISTITUZIONALI
def _institutional(query: str, prefer: list, n: int = 8) -> tuple:
    """Ricerca web (keyless) ri-ordinata dando priorita' ai domini del contesto.
    Tiene i PDF: per le fonti istituzionali sono i documenti ufficiali.
    Restituisce (risultati, esito) e usa la stessa catena di provider delle altre
    ricerche, Brave compreso quando c'e' la chiave."""
    chiave = ("ist", query, tuple(prefer), n)
    gia = _cache_get(chiave)
    if gia is not None:
        return gia

    hits, esito = _prova_provider(query, 14, _engines(), drop_docs=False)

    def pref_score(h):
        for i, d in enumerate(prefer):
            if d in h["source"]:
                return len(prefer) - i
        return -1  # domini non prioritari in coda ma non esclusi

    hits.sort(key=pref_score, reverse=True)
    out = hits[:n]
    _cache_put(chiave, out, esito)
    return out, esito


def gazzetta_ufficiale(query: str) -> dict:
    hits, esito = _institutional(f"gazzetta ufficiale {query}", ["gazzettaufficiale.it"])
    return {"results": hits, "stato": esito, "portali": [
        {"name": "Gazzetta Ufficiale — ricerca", "url": "https://www.gazzettaufficiale.it/"},
        {"name": "GU Serie Generale", "url": "https://www.gazzettaufficiale.it/gazzetta/serie_generale/caricaDettaglio"},
    ]}


def parlamento(query: str) -> dict:
    hits, esito = _institutional(
        f"{query} disegno di legge proposta di legge iter parlamentare",
        ["camera.it", "senato.it", "openpolis.it"])
    return {"results": hits, "stato": esito, "portali": [
        {"name": "Camera — Progetti di legge", "url": "https://www.camera.it/leg19/126"},
        {"name": "Senato — Disegni di legge (iter)", "url": "https://www.senato.it/leg/19/BGT/Schede/Ddliter/index.html"},
    ]}


def regionale(query: str) -> dict:
    hits, esito = _institutional(
        f"{query} legge regionale consiglio regionale",
        ["consiglio.regione", "regione.", "normelombardia", "arianna"])
    return {"results": hits, "stato": esito, "portali": [
        {"name": "Normattiva — Motore federato regionale",
         "url": "https://www.normattiva.it/legislazioneRegionale"},
    ]}


def normattiva_url(query: str) -> str:
    """Trova il permalink Normattiva della legge che corrisponde alla parola chiave."""
    chiave = ("nurl", query)
    gia = _cache_get(chiave)
    if gia:
        return gia[0][0]["url"]
    nome, engine = ("brave", _brave) if BRAVE_KEY else ("startpage", _startpage)
    if _provider_in_pausa(nome):
        return ""
    for h in engine(f"{query} normattiva", 10, dedupe="url")[0]:
        if "normattiva.it" in h.url and ("uri-res" in h.url or "N2Ls" in h.url):
            _cache_put(chiave, [{"url": h.url}])
            return h.url
    return ""


def provider_status() -> str:
    return "brave" if BRAVE_KEY else "startpage+duckduckgo"
