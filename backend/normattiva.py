"""
Recupero del testo ufficiale di un articolo da Normattiva.

Strategia (verificata):
  1. GET del permalink URN con sessione (cookie JSESSIONID) -> pagina dell'atto.
     Da qui si estraggono: titolo, codiceRedazionale, dataPubblicazioneGazzetta
     e i link 'caricaArticolo' (uno per versione/articolo).
  2. Si sceglie il link dell'articolo richiesto nella versione VIGENTE
     (quella senza il parametro imUpdate=true).
  3. GET di caricaArticolo -> HTML del singolo articolo, si estrae il testo
     dal contenitore div.bodyTesto (heading + commi + data di vigenza).
"""
from __future__ import annotations

import re
import warnings
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import unquote

import html as _html

import requests
from bs4 import BeautifulSoup

try:
    from bs4 import XMLParsedAsHTMLWarning
    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
except ImportError:
    pass

import lawref
import search
from lawref import LawRef

BASE = "https://www.normattiva.it"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 " \
     "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
TIMEOUT = (5, 20)   # (connessione, lettura): Normattiva e' lenta ma non va aspettata 25 s


@dataclass
class ArticleResult:
    ok: bool
    query_label: str = ""
    act_title: str = ""
    article_heading: str = ""
    text: str = ""
    in_force_from: str = ""
    permalink: str = ""
    updates: list = field(default_factory=list)
    error: str = ""
    abrogato: bool = False      # rilevamento automatico stato abrogazione
    versions: int = 0           # numero versioni dell'articolo (multivigenza)
    vigenza: str = ""           # data storica richiesta (AAAA-MM-GG) per il link !vig=
    # Errore TRANSITORIO (rete, timeout, pagina non interpretabile): per le pagine
    # server-rendered vale 503 "riprova", non 404 "non esiste".
    network_error: bool = False


def _session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "it-IT,it;q=0.9"})
    return s


def _clean(node) -> str:
    for bad in node.select("script, style"):
        bad.decompose()
    txt = node.get_text("\n", strip=True)
    txt = re.sub(r"\n{3,}", "\n\n", txt)
    return txt.strip()


# Normattiva codifica il suffisso latino in art.idSottoArticolo: 1 = articolo base,
# 2 = bis, 3 = ter ... 12 = duodecies (verificato su c.p. 416-bis, L. 241/1990 2-bis,
# D.Lgs. 231/2001 25-duodecies). art.idSottoArticolo1: 10 = articolo, 20/30 = ".1"/".2".
# BUG STORICO: si confrontava solo idArticolo, cosi' "416-bis" restituiva l'art. 416.
ORDINALI = {"bis": 2, "ter": 3, "quater": 4, "quinquies": 5, "sexies": 6, "septies": 7,
            "octies": 8, "novies": 9, "nonies": 9, "decies": 10, "undecies": 11,
            "duodecies": 12, "terdecies": 13, "quaterdecies": 14, "quinquiesdecies": 15,
            "sexiesdecies": 16, "quindecies": 15, "sexdecies": 16, "septiesdecies": 17, "octiesdecies": 18, "duodevicies": 18,
            "novesdecies": 19, "noviesdecies": 19, "undevicies": 19, "vicies": 20}


def _split_articolo(articolo: str):
    """'416-bis' -> ('416', 2); '2043' -> ('2043', 1); suffisso ignoto -> (None, None)."""
    m = re.match(r"^\s*(\d+)\s*(?:[-\s]?\s*([a-z]+))?\s*$", (articolo or "").lower())
    if not m:
        return None, None
    if not m.group(2):
        return m.group(1), 1
    sotto = ORDINALI.get(m.group(2))
    return (m.group(1), sotto) if sotto else (None, None)


def _sotto(link: str) -> int:
    m = re.search(r"art\.idSottoArticolo=(\d+)", link)
    return int(m.group(1)) if m else 1


def _sotto1(link: str):
    m = re.search(r"art\.idSottoArticolo1=(\d+)", link)
    return int(m.group(1)) if m else None


def articolo_coincide(text: str, articolo: str) -> bool:
    """Il testo estratto apre con "Art. N[-suffisso]": deve essere QUELLO richiesto.
    Rete di sicurezza contro il ritorno di bug come 416-bis -> 416. Se il testo non
    apre con "Art." non si puo' dire nulla: si accetta."""
    m = re.match(r"\s*art(?:icolo)?\.?\s*(\d+)\s*-?\s*([a-z]+)?", text or "", re.I)
    if not m:
        return True
    # una parola che non e' un ordinale latino ("Tutti", "Conseguenze") = articolo base
    trovato = (m.group(1), ORDINALI.get((m.group(2) or "").lower(), 1))
    return trovato == _split_articolo(articolo)


def _pick_article_link(html: str, articolo: Optional[str], flag: str = "0") -> tuple:
    """Trova il link caricaArticolo dell'articolo richiesto (versione vigente)
    e il numero di versioni esistenti (multivigenza). `flag` = flagTipoArticolo:
    per i codici (allegati di R.D.) seleziona l'annesso giusto (0=corpo atto,
    1/2/... = allegato), evitando di prendere l'articolo omonimo del preambolo."""
    links = re.findall(r'caricaArticolo\?[^"\'<> ]+', html)
    if not links:
        return None, 0
    links = [unquote(l) for l in links]

    if articolo:
        num, sotto = _split_articolo(articolo)
        if num is None:
            return None, 0
        cands = [l for l in links if re.search(rf"art\.idArticolo={num}(?:&|$)", l)
                 and _sotto(l) == sotto]
        # idSottoArticolo1=10 e' l'articolo "pieno"; 20, 30... sono le varianti
        # puntate (416-bis.1, 416-bis.2): non vanno confuse con l'articolo richiesto.
        principali = [l for l in cands if _sotto1(l) in (None, 10)]
        cands = principali or cands
        if not cands:
            return None, 0
    else:
        cands = links

    versions = 0
    for l in cands:
        m = re.search(r"art\.versione=(\d+)", l)
        if m:
            versions = max(versions, int(m.group(1)))

    # Seleziona l'annesso corretto (flagTipoArticolo); ripiega su tutti se assente
    flagged = [l for l in cands if f"art.flagTipoArticolo={flag}" in l]
    pool = flagged or cands
    # Versione vigente = senza imUpdate=true (le storiche lo hanno)
    current = [l for l in pool if "imUpdate=true" not in l]
    chosen = current[0] if current else pool[0]
    return BASE + "/atto/" + chosen, versions


def _parse_article(html: str) -> tuple[str, str, str]:
    """Ritorna (heading, testo, in_force_from) dal contenitore bodyTesto."""
    soup = BeautifulSoup(html, "html.parser")

    heading = ""
    h = soup.select_one(".article-heading-akn")
    if h:
        heading = _clean(h)

    in_force = ""
    v = soup.select_one(".vigore")
    if v:
        m = re.search(r"in vigore dal[:\s]*([0-9./-]+)", v.get_text(" ", strip=True), re.I)
        if m:
            in_force = m.group(1).strip()

    body = soup.select_one(".bodyTesto")
    if body:
        # rimuovi elementi non testuali: toolbar, vigenza duplicata e
        # preambolo di promulgazione ("La Camera... PROMULGA la seguente legge")
        for sel in [".vigore", ".d-flex", ".preamble-before-title-akn",
                    ".formula-introduttiva", ".preamble", ".formula-promulgazione"]:
            for n in body.select(sel):
                n.decompose()
        text = _clean(body)
    else:
        text = _clean(soup)

    # Rete di sicurezza: taglia un eventuale preambolo residuo prima di "Art. N"
    m = re.search(r"\bArt\.?\s*\d", text)
    if m and m.start() > 0 and m.start() < 400:
        text = text[m.start():]

    # Se manca l'heading, prova a ricavarlo dalla prima riga "Art. N (...)"
    if not heading:
        m = re.search(r"(Art\.\s*\d+[^\n]*)", text)
        if m:
            heading = m.group(1).strip()

    # Leggibilita': unisci il numero di comma ("1.", "1-bis.", "a)") al testo che segue
    text = re.sub(
        r"\n\s*(\d+(?:-(?:bis|ter|quater|quinquies|sexies|septies|octies|novies|decies))?[.)]"
        r"|[a-z][.)])\s*\n",
        r"\n\1 ", text)
    return heading, text, in_force


def _parse_updates(page_html: str, articolo: Optional[str]) -> list:
    """Non estrae piu' nulla: cercava "aggiornamento" nell'HTML GREZZO e restituiva
    frammenti di attributi e URL ("AggiornamentiAllArticolo?art.data..."), mostrati
    all'utente come "Aggiornamenti" (contenuto illeggibile, vincolo violato). Le note
    di aggiornamento VERE sono gia' nel testo dell'articolo, complete, dopo la riga
    di trattini ("AGGIORNAMENTO (n)"). Il campo resta per compatibilita' dell'API."""
    return []


def fetch_article(ref: LawRef) -> ArticleResult:
    # per l'ESTRAZIONE usiamo sempre il testo vigente (permalink senza !vig=);
    # la data storica eventuale serve solo a costruire il link "testo a una data".
    requested_vig = ref.vigenza
    ref.vigenza = None
    urn = ref.urn()
    permalink = ref.permalink()
    ref.vigenza = requested_vig
    if not urn or not permalink:
        return ArticleResult(ok=False, query_label=ref.label,
                             error="Riferimento normativo non valido o incompleto.")

    s = _session()
    try:
        r = s.get(permalink, timeout=TIMEOUT)
        r.raise_for_status()
    except requests.RequestException as e:
        return ArticleResult(ok=False, query_label=ref.label, permalink=permalink,
                             error=f"Normattiva non raggiungibile: {e}", network_error=True)

    page = r.text
    title_m = re.search(r"<title>(.*?)</title>", page, re.S | re.I)
    act_title = re.sub(r"\s*-\s*Normattiva\s*$", "", title_m.group(1).strip()) if title_m else ""

    if re.search(r"nessun\s+(risultat|att)", page, re.I) and not title_m:
        return ArticleResult(ok=False, query_label=ref.label, permalink=permalink,
                             error="Atto non trovato su Normattiva. Verifica tipo, numero e anno.")

    # Se non e' richiesto un articolo specifico, restituiamo titolo + link
    if not ref.articolo:
        return ArticleResult(ok=True, query_label=ref.label, act_title=act_title,
                             article_heading="", text="",
                             permalink=permalink,
                             error="Indica un numero di articolo per il testo completo. "
                                   "Apri l'atto su Normattiva dal link.")

    art_url, versions = _pick_article_link(page, ref.articolo, ref.flag_allegato())
    if not art_url:
        return ArticleResult(ok=False, query_label=ref.label, act_title=act_title,
                             permalink=permalink,
                             error=f"Articolo {ref.articolo} non individuato nell'atto. "
                                   "Puo' avere numerazione bis/ter o non esistere: apri Normattiva.")

    try:
        ra = s.get(art_url, timeout=TIMEOUT)
        ra.raise_for_status()
    except requests.RequestException as e:
        return ArticleResult(ok=False, query_label=ref.label, act_title=act_title,
                             permalink=permalink, error=f"Errore nel caricamento dell'articolo: {e}",
                             network_error=True)

    heading, text, in_force = _parse_article(ra.text)
    updates = _parse_updates(ra.text, ref.articolo)

    # Intestazione leggibile: "Art. N — (rubrica)"
    if heading and not re.match(r"\s*art", heading, re.I):
        heading = f"Art. {ref.articolo} — {heading}"
    elif not heading:
        heading = f"Art. {ref.articolo}"

    if not text or len(text) < 15:
        return ArticleResult(ok=False, query_label=ref.label, act_title=act_title,
                             permalink=permalink,
                             error="Testo dell'articolo non estraibile. Apri l'atto su Normattiva.",
                             network_error=True)

    if not articolo_coincide(text, ref.articolo):
        return ArticleResult(ok=False, query_label=ref.label, act_title=act_title,
                             permalink=permalink,
                             error=f"Articolo {ref.articolo} non individuato con certezza nell'atto. "
                                   "Apri Normattiva dal link.")

    abrogato = bool(re.search(r"ARTICOLO ABROGATO", text, re.I))
    return ArticleResult(ok=True, query_label=ref.label, act_title=act_title,
                         article_heading=heading, text=text, in_force_from=in_force,
                         permalink=permalink, updates=updates,
                         abrogato=abrogato, versions=versions,
                         vigenza=requested_vig or "")


# ============================================================ INDICE / VOCI
@dataclass
class IndexResult:
    ok: bool
    label: str = ""
    act_title: str = ""
    permalink: str = ""
    groups: list = field(default_factory=list)  # [{partition, articles:[{num,q}]}]
    total: int = 0
    error: str = ""
    network_error: bool = False


_PARTIZ = re.compile(r"\b(LIBRO|TITOLO|CAPO|SEZIONE|PARTE|Capo|Titolo|Libro|Sezione|Parte)\b")
_CHROME = ("normattiva", "presidenza del consiglio", "portale", "ita eng", "vai al")


def _is_partition(lab: str) -> bool:
    low = lab.lower()
    if any(c in low for c in _CHROME) or len(lab) > 110:
        return False
    letters = [c for c in lab if c.isalpha()]
    up = sum(1 for c in letters if c.isupper())
    return bool(_PARTIZ.search(lab)) or (bool(letters) and up / len(letters) > 0.7)


def resolve_law(query: str):
    """Da una parola chiave alla legge: prima le leggi note, poi ricerca su Normattiva."""
    ref = lawref.resolve_known(query)
    if ref:
        return ref
    url = search.normattiva_url(query)
    if not url:
        return None
    m = re.search(r"urn:nir:[^&\"'!]+", url)
    if not m:
        return None
    clean_permalink = "https://www.normattiva.it/uri-res/N2Ls?" + m.group(0)
    return lawref.from_urn(m.group(0), permalink_url=clean_permalink)


def _parse_index(html: str, ref: "lawref.LawRef") -> list:
    """Estrae l'albero: partizioni (Titoli/Capi) e articoli con la query per aprirli."""
    # heading = div di sola partizione (testo + <br>), non inghiotte l'header pagina
    heading_re = r"<div[^>]*>([^<][^>]*?(?:<br\s*/?>[^<]*)*)</div></span></div></li>"
    art_re = (r"showArticle\('(/atto/caricaArticolo\?[^']+)',\s*this\);\""
              r"\s*class=\"numero_articolo\"[^>]*>([^<]+)</a>")
    combined = re.compile(heading_re + "|" + art_re, re.S)
    # Codici = allegati di un R.D.: la stessa pagina elenca il corpo del decreto
    # (flagTipoArticolo=0) e gli allegati (1, 2, ...). Si tengono SOLO gli articoli
    # dell'allegato giusto, altrimenti l'indice del c.c. sono i 2 articoli del R.D.
    flag = ref.flag_allegato() if getattr(ref, "allegato", None) else None

    short = ref.short()
    groups, seen = [], set()
    current = {"partition": "", "articles": []}
    for m in combined.finditer(html):
        if m.group(1) is not None:
            lab = re.sub(r"<br/?>", " — ", m.group(1))
            lab = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", lab)).strip(" —")
            lab = re.sub(r"&agrave;", "à", lab)
            lab = (lab.replace("&Agrave;", "À").replace("&egrave;", "è")
                      .replace("&ograve;", "ò").replace("&eacute;", "é"))
            lab = re.sub(r"(\s*—\s*){2,}", " — ", lab).strip(" —")
            if _is_partition(lab):
                if current["articles"]:
                    groups.append(current)
                current = {"partition": lab, "articles": []}
        else:
            link = _html.unescape(m.group(2))
            if flag is not None:
                fm = re.search(r"flagTipoArticolo=(\d+)", link)
                if not fm or fm.group(1) != flag:
                    continue
            # varianti puntate (416-bis.1) e numerazioni anomale (314/2): non sono
            # articoli autonomi apribili con un riferimento "art N": fuori indice.
            if _sotto1(link) not in (None, 10):
                continue
            num = re.sub(r"\s+", " ", m.group(3)).strip()
            num = re.sub(r"^art(?:icolo)?\.?\s*", "", num, flags=re.I)
            if not re.fullmatch(r"\d+(?: [a-z]+)?", num):
                continue                      # "orig.", "agg.2", "314/2", ...
            if num in seen:
                continue
            seen.add(num)
            current["articles"].append({"num": num, "q": f"art {num} {short}"})
    if current["articles"]:
        groups.append(current)
    return groups


def fetch_index(ref: "lawref.LawRef") -> IndexResult:
    permalink = ref.permalink()
    if not permalink:
        return IndexResult(ok=False, label=ref.label, error="Legge non individuata.")
    s = _session()
    try:
        r = s.get(permalink, timeout=TIMEOUT)
        r.raise_for_status()
    except requests.RequestException as e:
        return IndexResult(ok=False, label=ref.label, permalink=permalink,
                           error=f"Normattiva non raggiungibile: {e}", network_error=True)
    page = r.text
    title_m = re.search(r"<title>(.*?)</title>", page, re.S | re.I)
    act_title = (re.sub(r"\s*-\s*Normattiva\s*$", "", title_m.group(1).strip())
                 if title_m else ref.label)

    groups = _parse_index(page, ref)
    total = sum(len(g["articles"]) for g in groups)
    if not total:
        return IndexResult(ok=False, label=ref.label, act_title=act_title,
                           permalink=permalink,
                           error="Indice non estraibile. Apri l'atto su Normattiva.")
    return IndexResult(ok=True, label=act_title, act_title=act_title,
                       permalink=permalink, groups=groups, total=total)
