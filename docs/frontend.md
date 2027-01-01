# Frontend, interfaccia e SEO

## Pesi, cache e font (2026-12-18)
- **Font locali** (`frontend/fonts/*.woff2`, subset latino, variabili, assi limitati con `fonttools`): niente
  Google Fonts (richieste a terzi + IP dei visitatori a Google = problema GDPR). Se si cambiano, rinominare il file.
- **Asset versionati**: `pagine.ASSET_V` = impronta di `style.css`+`app.js`, nell'URL (`?v=`) e nell'ETag delle
  pagine. Con `?v=` corretto o `.woff2` -> `immutable` 1 anno; altrimenti `no-cache`. Non linkare CSS/JS senza `?v={{ ASSET_V }}`.
- `og-image.jpg` (33 KB) e `apple-touch-icon.png`: tenerli leggeri.
- Cache SQLite: `Store.potatura()` toglie le voci oltre `STALE_MAX` (all'avvio e ogni 6 h): il volume si paga a GB.
- Azioni articolo: "Copia citazione" (solo dati mostrati) e "Stampa" (CSS `@media print`: solo la norma); tasto `/` = ricerca.
- Titoli articolo: marchio omesso se il titolo supera 40 caratteri (limite SERP ~60).
- Audit SEO aggiornato: `docs/audit-seo-2026-12-18.md`.

## Interfaccia: regole dalla revisione del 2026-12-11
- **Cronologia**: ogni ricerca aggiunge un passo (`syncUrl` -> `pushState`), Indietro ricarica
  l'indirizzo precedente. In embed e con `?q=` all'apertura si sostituisce, non si aggiunge.
- **Cache del browser**: home e `/assets` escono con `Cache-Control: no-cache` (ETag -> 304).
- **Colori**: solo i token di `:root`, mai valori di riserva fissi: nel tema scuro non cambiano.
  `--ink-faint` e' gia' al minimo leggibile (4,5:1) su tutti gli sfondi: non schiarirlo.
- **Campi** a 16px (sotto, Safari su iPhone ingrandisce la pagina) e griglie con `minmax(0, ...)`.

### Come si scrive nell'interfaccia (2026-12-25)
I testi del sito seguono la skill `scrittura-umana` e quella di frontend design. In pratica:
- **Niente terna col punto a mezza altezza** (`A · B · C`) come sottotitolo o occhiello: era
  il tic piu' visibile, in cima alla home. Il punto resta solo dove separa due dati veri.
- **Etichette in lettere normali.** Nessun `text-transform: uppercase` nel foglio di stile:
  gli occhielli dicono la stessa cosa senza gridarla. Se ne serve uno nuovo, 13px/600, tondo.
- **Niente voci di elenco che attaccano in grassetto** seguito da due punti. Fanno eccezione
  le etichette di Brocardi (`Ratio legis`, `Spiegazione`, `Orientamento`): li' distinguono
  tipi di contenuto diversi, quindi sono informazione, non decorazione.
- **Trattino lungo** solo nei titoli di pagina e dove separa label e rubrica di un articolo,
  mai come pausa retorica in una frase.
- **La rubrica dell'articolo va in grassetto** (2026-12-30, chiesto dal proprietario). Nei
  titoli "Art. 2043 Codice civile — Risarcimento per fatto illecito" il numero serve a
  trovare l'articolo, la rubrica a capire di cosa parla: pesi diversi, 600 e 700. Vale per
  l'`<h1>` della pagina articolo (`pagine.py` espone `h1_rif` e `h1_rubrica`; `h1` resta
  testo semplice perche' finisce nel JSON-LD), per il titolo caricato dalla ricerca
  (`titoloConRubrica()` in `app.js`) e per l'`h3` della scheda Brocardi. Non e' il
  "grassetto su una parola del titolo" che la guida di design sconsiglia: qui separa due
  informazioni diverse. `textContent` resta il titolo intero, quindi "Copia citazione" non
  cambia. Dal 2027-01-01 anche **dentro il testo** (la riga sotto "Art. N"): il server manda
  `rubrica_testo`, la porzione esatta del testo, e chi mostra il testo la mette in `<strong>`.
- **L'interfaccia parla come interfaccia**: "Nessun passaggio pertinente", non "Non ho trovato".
  Un messaggio di vuoto dice anche cosa si puo' fare.

### Movimento (2026-12-25)
- **Si muove cio' che e' cambiato, non la pagina che si apre.** Le schede entravano a cascata
  (`rise` + `nth-child` delay) a ogni caricamento, anche aprendo un articolo da un link, dove
  non era successo niente. Ora c'e' **una sola dissolvenza**, sul blocco dei risultati, e solo
  quando arrivano da una ricerca: classe `appena-arrivati` messa da `segnalaArrivo()` e tolta a
  fine animazione, cosi' la ricerca successiva la rifa.
- **`prefers-reduced-motion`** vale anche per lo scorrimento: `portaInVista()` passa a `auto`.
  Le regole che annullano le animazioni stanno **in fondo** a `style.css`: a parita' di
  specificita' vince l'ultima scritta, e prima stavano sopra, quindi non annullavano nulla.

## SEO (2026-11-08)
- `index.html` ora ha `<!doctype html>` + `<html lang="it">` (prima era in **quirks mode**, senza lingua).
  Head: title/description con keyword, canonical, Open Graph/Twitter (`frontend/og-image.jpg`
  1200×630), favicon SVG, JSON-LD `WebApplication`.
- Il backend serve `/` sostituendo `{{BASE_URL}}` e `{{ROBOTS}}`: base da env **`PUBLIC_URL`**
  (impostarla su Railway con il dominio definitivo) o, in mancanza, dagli header
  `X-Forwarded-*`. `?q=` e `?embed=1` → `noindex, follow` (pagine di risultati dinamici:
  non vanno indicizzate). `/robots.txt` (Disallow `/api/`), `/sitemap.xml`, `/favicon.ico`, GZip.
- Sezione statica `#about` ("Come funziona"): unico testo indicizzabile della home, nascosta
  con `body.has-results` ed in embed. Se cambiano le funzioni, aggiornarla (non promettere
  fonti/codici non supportati).
- `app.js`: `syncUrl()` scrive `?q=` nell'URL (condivisibile) e il titolo scheda diventa
  la norma trovata.
- Limite strutturale: i risultati sono resi via JS su ricerca → non posizionabili.
  Le pagine server-rendered per articolo risolvono questo limite: vedi sotto.

## Pagine articolo server-rendered (fase 1, 2026-11-08)
Progetto completo: `docs/design-pagine-articolo.md`. URL `/{atto}/art-{n}` (es.
`/codice-civile/art-2043`, `/codice-penale/art-416-bis`, `/legge-241-1990/art-1`).
- `catalogo.py`: slug <-> LawRef. Catalogo (slug leggibili, in sitemap): 4 codici +
  Costituzione. Altri atti: slug numerici (`legge|dlgs|dl|dpr|rd-N-AAAA`), serviti ma non
  in sitemap. Alias/maiuscole -> **301**. **Gli slug pubblicati non si cambiano.**
- `cache.py`: SQLite in `DATA_DIR` (Railway: volume su `/data`). Fresco 7 gg, poi
  stale-while-revalidate fino a 180 gg; "non trovato" in cache 24 h; errori di rete MAI in
  cache. Freno: un recupero ogni `NORMATTIVA_FETCH_INTERVAL` s (default 2 = ~1 req/s).
- `pagine.py`: 200 / 301 / 404 / **503 + Retry-After** se Normattiva e' giu' e non c'e'
  copia (mai 404: Google de-indicizzerebbe). `ArticleResult.network_error` distingue i due casi.
  Sitemap index `/sitemap.xml` -> `/sitemaps/{atto}.xml` (numeri dall'indice Normattiva).
- `frontend/index.html` e' un **template Jinja** (servito solo da `pagine.render`): stessa
  pagina per home e articolo. Sull'articolo: H1 = articolo, testo nell'HTML, JSON-LD
  `Legislation`, `#articolo-iniziale` (JSON) da cui `app.js` riparte dalla fase 2 senza
  richiamare `/api/articolo`. Hero compatto (`body.pagina-articolo`).
- Nell'HTML indicizzato SOLO il testo normativo (art. 5 L. 633/1941). Interpretazione e
  giurisprudenza restano caricate dal browser (estratti di terzi, duplicati, ricerca live).
- Test: `backend/test_pagine.py` (senza rete; serve `httpx` per TestClient).

## Frontend / design
Estetica "studio legale premium": hero gradiente **navy** con bagliore **oro**, icona bilancia,
wordmark serif **Fraunces** + body **Inter**, search card che fluttua sull'hero, card risultati
con icone/badge/pill, dark mode completo. **Mantenere questa direzione.**
`app.js` dipende dagli **ID** in `index.html` (`#q`, `#form-free`, `#form-struct`, `#art-title`,
`#art-body`, `#interp-list`, `#giuri-list`, `#banche-links`, …): non rinominarli senza aggiornare il JS.
