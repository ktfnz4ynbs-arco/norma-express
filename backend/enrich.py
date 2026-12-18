"""
Arricchimento dei risultati con RIASSUNTI ESTRATTIVI dalle fonti reali.

Meccanismo ispirato alle piattaforme RegTech (es. Aptus.AI/Daitomic):
ogni sintesi e' tracciabile alla fonte — ma qui NIENTE testo generato:
si estraggono frasi reali dalla pagina fonte, selezionate per rilevanza
rispetto alla ricerca. Per l'approfondimento si rimanda alla fonte diretta.

Casi speciali:
- brocardi.it: pagine articolo strutturate -> "Spiegazione" (interpretazione)
  e "Massime" (giurisprudenza reale con estremi di Cassazione).
"""
from __future__ import annotations

import html as _html
import re
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional
from urllib.parse import urlparse

import requests

import rete


def _domain(url: str) -> str:
    try:
        return urlparse(url).netloc.replace("www.", "").lower()
    except Exception:
        return ""

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 " \
     "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
TIMEOUT = (3.05, 6)        # (connessione, lettura) per singola pagina fonte
PAGINA_DEADLINE = 8.0      # secondi TOTALI per una pagina (anche se il sito "gocciola")
PAGINA_MAX_BYTES = 1_500_000
MAX_SUMMARY = 420

# Cache delle pagine fonte (in RAM): la stessa pagina serve alla sintesi, alle massime e
# alle domande di approfondimento. Un recupero fallito si ricorda per poco, cosi' non si
# ritenta subito ma nemmeno si resta "ciechi" a lungo.
PAGINA_TTL = 6 * 3600
PAGINA_TTL_FALLITA = 120
PAGINA_MAX_VOCI = 80
PAGINA_MAX_CHARS = 400_000
_pagine: "OrderedDict" = OrderedDict()     # url -> (scadenza, html|None)
_sintesi: "OrderedDict" = OrderedDict()    # chiave -> (scadenza, risultato)
SINTESI_MAX_VOCI = 64
_lock = threading.Lock()


def cache_clear() -> None:
    """Per i test."""
    with _lock:
        _pagine.clear()
        _sintesi.clear()


def _lru_get(d: "OrderedDict", k):
    with _lock:
        v = d.get(k)
        if v is None:
            return False, None
        if v[0] < time.monotonic():
            d.pop(k, None)
            return False, None
        d.move_to_end(k)
        return True, v[1]


def _lru_put(d: "OrderedDict", k, val, ttl: float, cap: int) -> None:
    with _lock:
        d[k] = (time.monotonic() + ttl, val)
        d.move_to_end(k)
        while len(d) > cap:
            d.popitem(last=False)
STOPWORDS = {"della", "delle", "degli", "dello", "nella", "nelle", "sulla", "sulle",
             "con", "per", "che", "una", "uno", "gli", "dei", "del", "alla", "alle",
             "art", "articolo", "legge", "codice", "comma"}


# ------------------------------------------------------------------ fetching
def _decodifica(raw: bytes, header_charset: Optional[str]) -> str:
    """Testo da byte grezzi. Brocardi & co. non sempre dichiarano bene la codifica
    (vedi CLAUDE.md): UTF-8 se valido, altrimenti si rileva, altrimenti latin-1."""
    if header_charset and header_charset.lower() not in ("iso-8859-1", "latin-1", "latin1"):
        try:
            return raw.decode(header_charset)
        except (LookupError, UnicodeDecodeError):
            pass
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    # Il server dichiara latin-1 e non e' UTF-8: ci si fida (cp1252 ne e' il superinsieme).
    if header_charset:
        return raw.decode("cp1252", errors="replace")
    # Nessuna dichiarazione: si rileva, ma solo con buona confidenza (su testi brevi
    # il rilevatore sbaglia); altrimenti cp1252, la scelta piu' probabile per l'italiano.
    try:
        from requests.compat import chardet
        res = chardet.detect(raw[:60000]) or {}
        if res.get("encoding") and (res.get("confidence") or 0) >= 0.8:
            return raw.decode(res["encoding"], errors="replace")
    except Exception:
        pass
    return raw.decode("cp1252", errors="replace")


def _scarica(url: str, max_bytes: int = PAGINA_MAX_BYTES,
             deadline: float = PAGINA_DEADLINE) -> Optional[str]:
    """Scarica UNA pagina HTML con tetto di tempo e di dimensione."""
    r = None
    try:
        r = rete.get(url, headers={"User-Agent": UA, "Accept-Language": "it-IT,it;q=0.9"},
                     timeout=TIMEOUT, stream=True)
        r.raise_for_status()
        # solo HTML: PDF/Office/binari produrrebbero testo illeggibile
        ctype = (r.headers.get("Content-Type") or "").lower()
        if ctype and "html" not in ctype and "text/plain" not in ctype:
            return None
        fine = time.monotonic() + deadline
        pezzi, tot = [], 0
        for blocco in r.iter_content(65536):
            pezzi.append(blocco)
            tot += len(blocco)
            if tot >= max_bytes or time.monotonic() > fine:
                break
        raw = b"".join(pezzi)
        if raw[:5] == b"%PDF-":
            return None
        charset = None
        m = re.search(r"charset=([\w-]+)", ctype)
        if m:
            charset = m.group(1)
        return _decodifica(raw, charset)
    except requests.RequestException:
        return None
    finally:
        if r is not None:
            r.close()


def _get(url: str) -> Optional[str]:
    """Pagina HTML della fonte, dalla cache se gia' vista da poco."""
    trovato, html = _lru_get(_pagine, url)
    if trovato:
        return html
    html = _scarica(url)
    if html is None:
        _lru_put(_pagine, url, None, PAGINA_TTL_FALLITA, PAGINA_MAX_VOCI)
        return None
    html = html[:PAGINA_MAX_CHARS]      # stesso testo alla prima chiamata e dalla cache
    _lru_put(_pagine, url, html, PAGINA_TTL, PAGINA_MAX_VOCI)
    return html


def _readable(text: str) -> bool:
    """True se il testo sembra linguaggio naturale (non spazzatura binaria)."""
    if not text or len(text) < 60:
        return False
    sample = text[:600]
    word_chars = sum(1 for c in sample if c.isalpha() or c.isspace() or c in ".,;:'()-–«»0123456789")
    return word_chars / len(sample) > 0.85


def _clean(s: str) -> str:
    s = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = _html.unescape(s)
    # rimuovi marcatori-nota e rimandi tipici (es. Brocardi): "(1)", "[ 2058 ]"
    s = re.sub(r"\(\s*\d+\s*\)", "", s)
    s = re.sub(r"\[\s*\d+[\d,\s]*\]", "", s)
    # rumore Brocardi: rimandi a "Consulenza legale Qxxxxx" e codici quesito
    s = re.sub(r"Consulenz[ae] legal[ei]\s*Q?\d+", "", s, flags=re.I)
    s = re.sub(r"\bQ\d{6,}\b", "", s)
    s = re.sub(r"\s+([.,;:)])", r"\1", s)
    return re.sub(r"\s+", " ", s).strip()


# --------------------------------------------------------- extractive summary
_ABBR = re.compile(r"\b(art|artt|n|cass|civ|pen|sez|cod|proc|lett|co|comma|d|lgs|reg|par|pag|cfr|ss|op|cit|cost)\.",
                   re.I)


def _sentences(text: str) -> list:
    # proteggi le abbreviazioni giuridiche ("art.", "Cass. civ. n.") dallo split
    guarded = _ABBR.sub(lambda m: m.group(1) + "\x00", text)
    parts = re.split(r"(?<=[.;!?])\s+(?=[A-ZÀ-Ú«(0-9])", guarded)
    return [p.replace("\x00", ".").strip() for p in parts if len(p.strip()) > 40]


def _terms(query: str) -> set:
    words = re.findall(r"[a-zà-ú]{3,}|\d{1,5}", query.lower())
    return {w for w in words if w not in STOPWORDS}


def _score(sentence: str, terms: set) -> float:
    low = sentence.lower()
    hits = sum(1 for t in terms if t in low)
    bonus = 1.5 if re.search(r"cass\.|cassazione|sentenza|corte|risarc|responsabilit", low) else 0
    return hits + bonus


def _main_text(html: str) -> str:
    """Estrae il testo principale: paragrafi dal blocco piu' denso della pagina."""
    body = re.sub(r"(?is)<(script|style|noscript|nav|header|footer|aside|form)[^>]*>.*?</\1>",
                  " ", html)
    paras = [_clean(p) for p in re.findall(r"<p[^>]*>(.*?)</p>", body, re.S)]
    paras = [p for p in paras if len(p) > 60]
    if not paras:
        return _clean(body)[:4000]
    return " ".join(paras[:40])


def summarize_page(url: str, query: str) -> str:
    """Riassunto estrattivo: frasi reali della pagina, le piu' pertinenti.
    Ritorna "" se il contenuto non e' testo leggibile (PDF/binari)."""
    html = _get(url)
    if not html:
        return ""
    text = _main_text(html)
    if not _readable(text):
        return ""
    sents = _sentences(text)
    if not sents:
        return text[:MAX_SUMMARY] if _readable(text[:MAX_SUMMARY]) else ""
    terms = _terms(query)
    ranked = sorted(enumerate(sents), key=lambda x: _score(x[1], terms), reverse=True)
    picked = sorted(i for i, _ in ranked[:3])
    out = " ".join(sents[i] for i in picked)
    if len(out) > MAX_SUMMARY:
        out = out[:MAX_SUMMARY].rsplit(" ", 1)[0] + "…"
    return out if _readable(out) else ""


def batch_summaries(urls: list, query: str, max_workers: int = 6) -> dict:
    """Riassunti in parallelo per una lista di URL. {url: summary}"""
    out = {}
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(summarize_page, u, query): u for u in urls[:12]}
        for f in as_completed(futs):
            u = futs[f]
            try:
                out[u] = f.result()
            except Exception:
                out[u] = ""
    return out


# ----------------------------------------------------- SINTESI UNICA (merge)
def _scored_sentences(url: str, query: str, per_source: int = 4) -> list:
    """Le frasi piu' pertinenti di una singola pagina: [(frase, punteggio, url)]."""
    html = _get(url)
    if not html:
        return []
    text = _main_text(html)
    if not _readable(text):
        return []
    terms = _terms(query)
    scored = [(s, _score(s, terms), url) for s in _sentences(text) if _readable(s)]
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored[:per_source]


def unified_summary(urls: list, query: str, extra_sentences: Optional[list] = None,
                    max_sentences: int = 6, max_chars: int = 950) -> list:
    """UNA sola sintesi estrattiva che fonde le frasi piu' rilevanti di TUTTE le
    fonti. Ritorna una LISTA di segmenti tracciabili: [{text, url, source}],
    cosi' ogni passaggio e' verificabile aprendo la fonte da cui proviene."""
    pool = []  # (frase, punteggio, url)
    if urls:
        with ThreadPoolExecutor(max_workers=6) as ex:
            futs = [ex.submit(_scored_sentences, u, query) for u in urls[:10]]
            for f in as_completed(futs):
                try:
                    pool.extend(f.result())
                except Exception:
                    pass
    if extra_sentences:  # es. la spiegazione di Brocardi (lista di (frase, url)): boost
        terms = _terms(query)
        pool.extend((s, _score(s, terms) + 2, u) for s, u in extra_sentences
                    if _readable(s))

    seen, segments, total = set(), [], 0
    for s, sc, u in sorted(pool, key=lambda x: x[1], reverse=True):
        key = re.sub(r"[^a-z0-9]", "", s.lower())[:60]
        if not key or key in seen:
            continue
        seen.add(key)
        segments.append({"text": s, "url": u, "source": _domain(u)})
        total += len(s)
        if len(segments) >= max_sentences or total >= max_chars:
            break
    return segments


# ----------------------------------------------------------------- Brocardi
def _is_brocardi_article(url: str) -> bool:
    return "brocardi.it" in url and re.search(r"/art\d+[a-z]*\.html", url) is not None


def brocardi_extract(url: str) -> dict:
    """Da una pagina articolo Brocardi: spiegazione + massime (Cassazione)."""
    html = _get(url)
    if not html:
        return {}
    out = {}

    m = re.search(r"Spiegazione dell'art[^<]*</h\d>(.*?)<h\d", html, re.S)
    if m:
        sp = re.search(r'class="corpoDelTesto[^"]*"[^>]*>(.*?)</div>', m.group(1), re.S)
        if sp:
            text = _clean(sp.group(1))
            sents = _sentences(text) or [text]
            out["spiegazione"] = " ".join(sents[:3])[:600]

    massime = []
    for raw in re.findall(r'class="sentenza corpoDelTesto"[^>]*>(.*?)</div>', html, re.S):
        t = _clean(raw)
        ref = re.match(r"((?:Cass|Corte|Cons|Trib|App)[^0-9]*n\.?\s*[\d/]+)", t)
        if ref:
            t = t[ref.end():].strip()  # il riferimento va solo nell'intestazione
        if len(t) > 60:
            massime.append({
                "ref": ref.group(1).strip() if ref else "",
                "text": t[:380] + ("…" if len(t) > 380 else ""),
            })
        if len(massime) >= 4:
            break
    if massime:
        out["massime"] = massime
        out["massime_url"] = url
    return out


def enrich(query: str, interp_urls: list, giuri_urls: list) -> dict:
    """Core: UNA sola sintesi che fonde interpretazione + giurisprudenza di TUTTE
    le fonti (merge estrattivo) + massime Cassazione da Brocardi."""
    interp_urls = interp_urls or []
    giuri_urls = giuri_urls or []
    all_urls = list(dict.fromkeys(interp_urls + giuri_urls))

    # Stessa norma + stesse fonti = stessa sintesi: istantanea alla seconda richiesta.
    chiave = (query, tuple(all_urls))
    trovato, gia = _lru_get(_sintesi, chiave)
    if trovato:
        return gia
    risultato = _enrich(query, all_urls)
    # una sintesi vuota per un fallimento momentaneo non va ricordata a lungo
    ttl = PAGINA_TTL if risultato.get("sintesi") else PAGINA_TTL_FALLITA
    _lru_put(_sintesi, chiave, risultato, ttl, SINTESI_MAX_VOCI)
    return risultato


def _enrich(query: str, all_urls: list) -> dict:
    brocardi_url = next((u for u in all_urls if _is_brocardi_article(u)), None)
    bro = brocardi_extract(brocardi_url) if brocardi_url else {}
    extra = ([(s, brocardi_url) for s in _sentences(bro["spiegazione"])]
             if bro.get("spiegazione") else None)

    # il testo grezzo della pagina Brocardi contiene sezioni rumorose
    # ("Consulenze legali" ecc.): la sua parte utile entra gia' via `extra`.
    summary_urls = [u for u in all_urls if u != brocardi_url]
    sintesi = unified_summary(summary_urls, query, extra,
                              max_sentences=9, max_chars=1400)

    return {
        "sintesi": sintesi,
        "brocardi": {"massime": bro.get("massime", []),
                     "massime_url": bro.get("massime_url", "")},
    }
