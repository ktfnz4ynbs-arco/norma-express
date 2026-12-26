# CLAUDE.md — Norma Express

Contesto di progetto per sessioni Claude Code future. Leggere prima di modificare il codice.

## Lavoro a più agenti
- La chat principale (Opus, da scegliere con /model) coordina, delega e controlla.
- `explorer` cerca; `writer` scrive codice e test; `verifier` controlla e non corregge.
- Parti dal minimo: i compiti piccoli si fanno senza delegare.
- Prima di creare o riorganizzare file, mostra il piano e aspetta l'ok.
- Non passare agli agenti dati personali, sanitari o di detenuti, né credenziali.

## Documenti da leggere prima di modificare

- `backend/CLAUDE.md`: regole di ricerca, fonti, Normattiva, velocità.
- `docs/frontend.md`: interfaccia, pagine, SEO. Leggilo prima di toccare `frontend/`.
- `docs/api.md`: endpoint. Aggiornalo se cambia lo scambio dati.
- `docs/todo.md`: estensioni possibili.

## Cos'è
App di **ricerca giuridica rapida**. Da un **articolo di legge** (o una richiesta libera)
restituisce tre sezioni:
1. **Articolo** — testo ufficiale da **Normattiva** (versione in vigore).
2. **Interpretazione giuridica** — risultati da ricerca web reale, con link (nessuna AI).
3. **Giurisprudenza** — sentenze/massime da ricerca web + link diretti alle banche dati ufficiali.

> ⚖️ Strumento informativo, **non** parere legale. Interpretazioni/giurisprudenza sono
> fonti terze da verificare; solo il testo dell'articolo è ufficiale (Normattiva).

## Stack & struttura
- **Backend:** FastAPI + requests + BeautifulSoup (Python 3.11). Serve anche il frontend.
- **Frontend:** statico, `frontend/` (HTML/CSS/JS vanilla, nessun build step).
- **Deploy:** Railway (Nixpacks). Avvio: `uvicorn app:app --host 0.0.0.0 --port $PORT --app-dir backend`.

```
backend/
  app.py         # FastAPI: /api/ricerca, /api/riassunti (+ /api/health) e serve il frontend
  lawref.py      # parsing riferimento normativo (testo libero o campi) → URN Normattiva
  normattiva.py  # recupero testo articolo da Normattiva (+ flag abrogato, n. versioni)
  search.py      # ricerca web: Brave(opz.) → Startpage(keyless) → DuckDuckGo → deep-link
  enrich.py      # riassunti ESTRATTIVI dalle fonti + Brocardi (Spiegazione/Massime)
frontend/        # index.html, style.css, app.js  (montato su /assets, index su /)
```

## Test (`backend/test_banche.py`)
21 test **senza rete**: i provider sono sostituiti con una finta SERP, cosi' la logica
(deduplica, restrizione al dominio, attribuzione, degrado a vuoto, trigger della genesi)
e' verificabile in modo deterministico.
```bash
.venv/bin/python backend/test_banche.py     # oppure: python3 -m pytest backend/test_banche.py -q
```
Le pagine hanno la loro suite: `python3 backend/test_pagine.py`.
Girano anche in CI (`.github/workflows/test.yml`, su ogni push e PR), insieme a un
`import app` che prende gli errori di sintassi che romperebbero il deploy.
⚠️ I **domini giuridici e i motori di ricerca sono bloccati** nell'ambiente di sviluppo
Claude Code (proxy: 403 su CONNECT). Qui i risultati sono sempre vuoti **per progetto**:
la resa reale si verifica solo sul deploy Railway o da una macchina con rete libera.

## Decisioni chiave (fissate con l'utente)
- **Niente generazione AI** delle interpretazioni: solo ricerca web reale con link, per
  evitare citazioni giurisprudenziali inventate. Non introdurre chiamate a LLM per questo.
- Testo articoli **solo da Normattiva** (leggi/decreti; i codici funzionano via regio decreto).
- Ricerca web con catena di fallback (vedi sotto).

## Avvio locale
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m uvicorn app:app --app-dir backend --port 8077
# http://127.0.0.1:8077
```
