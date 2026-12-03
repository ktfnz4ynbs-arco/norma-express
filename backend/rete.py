"""
Client HTTP condiviso per le ricerche web e il recupero delle pagine fonte.

Perche' esiste: prima ogni richiesta apriva una connessione nuova (handshake TLS
compreso) e aspettava fino a 20 s. Ora:
- le connessioni verso lo stesso host si RIUTILIZZANO (keep-alive);
- nessun cookie viene conservato tra una richiesta e l'altra (il comportamento di
  prima, e l'unico sicuro con una sessione condivisa tra thread);
- timeout BREVI (connessione 3 s, lettura 8 s): un sito lento non deve tenere in
  ostaggio tutta la ricerca.

NON usato per Normattiva: li' serve una sessione CON cookie per ogni recupero.
(Il nome non e' `http.py` per non oscurare il modulo `http` della libreria standard.)
"""
from __future__ import annotations

from http.cookiejar import DefaultCookiePolicy

import requests
from requests.adapters import HTTPAdapter

TIMEOUT = (3.05, 8)   # (connessione, lettura) in secondi

_s = requests.Session()
_s.cookies.set_policy(DefaultCookiePolicy(allowed_domains=[]))   # nessun cookie
_adapter = HTTPAdapter(pool_connections=16, pool_maxsize=32, max_retries=0)
_s.mount("https://", _adapter)
_s.mount("http://", _adapter)


def get(url: str, **kw) -> requests.Response:
    kw.setdefault("timeout", TIMEOUT)
    return _s.get(url, **kw)


def post(url: str, **kw) -> requests.Response:
    kw.setdefault("timeout", TIMEOUT)
    return _s.post(url, **kw)
