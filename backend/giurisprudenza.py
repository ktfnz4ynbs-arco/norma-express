"""Giurisprudenza: lettura degli estremi di una pronuncia e SEGNALI di orientamento.

Nessuna AI e nessun giudizio: qui si leggono solo dati che stanno gia' nel testo della
fonte (organo, sezione, numero, anno, formule come "orientamento consolidato") e si
contano. Il risultato e' un SEGNALE osservabile ("3 massime, 1 a Sezioni Unite"), mai
una conclusione ("l'orientamento e' consolidato"): quella spetta a chi legge le sentenze.
"""
from __future__ import annotations

import re
from typing import Optional

_SEZ_UN = re.compile(r"\bSez(?:ioni)?\.?\s*Un(?:ite|\.)?\b|\bS\.?\s?U\.?\b(?=[ ,.]*n)", re.I)
_SEZ = re.compile(r"\bSez(?:ione)?\.?\s*([IVX]+|\d+|lav|L|un)\b", re.I)
_ORGANO = re.compile(r"\b(Cass(?:azione)?\.?(?:\s*(?:civ|pen|lav)\w*\.?)?|Corte\s+cost\w*\.?|"
                     r"Cons\.?\s*(?:di\s*)?Stato|Trib\w*\.?|App\w*\.?)", re.I)
_TIPO = re.compile(r"\b(sentenza|ordinanza|decreto)\b", re.I)
_DATA = re.compile(r"\bdel\s+(\d{1,2}\s*[°º]?\s+\w+\s+\d{4})", re.I)
_NUM_ANNO = re.compile(r"\bn\.?\s*(\d{1,6})\s*(?:/|\s+del\s+|,\s*)\s*(\d{4})\b", re.I)
_ANNO = re.compile(r"\b(19[4-9]\d|20[0-4]\d)\b")

# Formule con cui le stesse massime dichiarano la continuita' dell'orientamento.
_FORMULE = re.compile(
    r"(orientamento\s+(?:ormai\s+|oramai\s+)?(?:consolidat\w+|costante|prevalente|dominante)|"
    r"giurisprudenza\s+(?:ormai\s+|oramai\s+)?(?:consolidat\w+|costante|prevalente|pacifica)|"
    r"principio\s+(?:ormai\s+|oramai\s+)?consolidat\w+|"
    r"\bcostante\s+(?:giurisprudenza|orientamento)|"
    r"\bpacifico\s+(?:in\s+giurisprudenza|orientamento))", re.I)
_CONTRASTO = re.compile(r"(contrasto\s+(?:di\s+)?giurisprudenzial\w+|orientament\w+\s+contrast\w+|"
                        r"rimess\w+\s+(?:alle|alla)\s+Sezion\w+\s+Unite|"
                        r"diverso\s+orientamento)", re.I)


def leggi_estremi(ref: str) -> dict:
    """'Cass. civ. Sez. Un., n. 500/1999' -> {organo, sezioni_unite, sezione, numero, anno}.
    Campi non riconosciuti restano vuoti: mai indovinati."""
    ref = ref or ""
    out: dict = {"organo": "", "sezioni_unite": False, "sezione": "", "numero": "", "anno": "",
                 "tipo": "", "data": ""}
    m = _ORGANO.search(ref)
    if m:
        out["organo"] = re.sub(r"\s+", " ", m.group(1)).strip(" .")
    if _SEZ_UN.search(ref):
        out["sezioni_unite"] = True
    else:
        s = _SEZ.search(ref)
        if s:
            out["sezione"] = s.group(1).upper()
    na = _NUM_ANNO.search(ref)
    if na:
        out["numero"], out["anno"] = na.group(1), na.group(2)
    else:
        n = re.search(r"\bn\.?\s*(\d{1,6})\b", ref, re.I)
        if n:
            out["numero"] = n.group(1)
        anni = _ANNO.findall(ref[n.end():] if n else ref)
        if anni:                       # l'ULTIMO: "n. 2043 del 5 maggio 2010" -> 2010
            out["anno"] = anni[-1]
    t = _TIPO.search(ref)
    if t:
        out["tipo"] = t.group(1).lower()
    d = _DATA.search(ref)
    if d:
        out["data"] = re.sub(r"\s+", " ", d.group(1))
    return out


def segnali(massime: list) -> dict:
    """Da una lista [{ref, text}] ricava dati contabili, mai valutazioni.

    n: massime considerate · su_sezioni_unite · anni (min,max) · formule: frasi del
    TESTO che dichiarano continuita' · contrasto: frasi che segnalano un contrasto
    (cosi' un "consolidato" non nasconde un'indicazione opposta). Ogni formula riporta
    la massima da cui viene, per poterla controllare."""
    n = len(massime or [])
    su = 0
    anni = []
    formule, contrasti = [], []
    distinte = set()
    for i, m in enumerate(massime or []):
        est = leggi_estremi(m.get("ref", ""))
        if est["sezioni_unite"]:
            su += 1
        if est["anno"]:
            anni.append(int(est["anno"]))
        if est["numero"] and est["anno"]:
            distinte.add((est["organo"], est["numero"], est["anno"]))
        testo = m.get("text", "")
        f = _FORMULE.search(testo)
        if f:
            formule.append({"formula": f.group(1), "massima": i, "ref": m.get("ref", "")})
        c = _CONTRASTO.search(testo)
        if c:
            contrasti.append({"formula": c.group(1), "massima": i, "ref": m.get("ref", "")})
    return {
        "n": n,
        "su_sezioni_unite": su,
        "anni": [min(anni), max(anni)] if anni else [],
        "formule": formule,
        "contrasto": contrasti,
        # indizio, non verdetto: almeno 3 pronunce distinte in anni diversi
        "continuita_osservata": len(distinte) >= 3 and len({a for _, _, a in distinte}) >= 2,
    }


def descrizione(seg: dict, soggetto: str = "") -> str:
    """Frase prudente, solo con cio' che e' stato contato. `soggetto`: "pertinenti a «X»"."""
    if not seg.get("n"):
        return ""
    parti = [f"{seg['n']} massime" + (f" {soggetto}" if soggetto else "") + (f" ({seg['anni'][0]}–{seg['anni'][1]})"
                                      if len(seg.get("anni", [])) == 2 and seg["anni"][0] != seg["anni"][1] else "")]
    if seg.get("su_sezioni_unite"):
        parti.append(f"{seg['su_sezioni_unite']} a Sezioni Unite")
    if seg.get("formule"):
        parti.append(f"{len(seg['formule'])} ribadisc{'e' if len(seg['formule']) == 1 else 'ono'} "
                     "l'orientamento con formule come «consolidato» o «costante»")
    if seg.get("contrasto"):
        parti.append("segnalato anche un contrasto: leggi le massime")
    return "; ".join(parti) + ". È un riscontro sui testi, non un giudizio: verifica le sentenze."
