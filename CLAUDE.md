# CLAUDE.md — Norma Express

Contesto di progetto per sessioni Claude Code future. Leggere prima di modificare il codice.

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

## Riassunti dalle fonti (`enrich.py` + `/api/riassunti`)
Meccanismo stile RegTech (Aptus.AI/Daitomic) ma **estrattivo, mai generativo**: frasi reali
prese dalla pagina fonte, selezionate per pertinenza (scoring keyword), max ~420 char,
sempre con link "Approfondisci alla fonte →". Il frontend chiama `/api/riassunti` DOPO aver
mostrato i risultati (progressive enhancement: prima i link, poi i riassunti).
- Caso speciale **brocardi.it** (pagina articolo `/artNNNN.html`): estrae la sezione
  "Spiegazione" (→ interpretazione) e le **Massime** in `div.sentenza.corpoDelTesto`
  (→ giurisprudenza, card verdi con estremi Cassazione). Attenzione all'encoding:
  impostare `r.encoding = r.apparent_encoding`.
- Frasi: proteggere le abbreviazioni giuridiche (art., Cass., n., …) prima dello split.
- Aptus-style nel risultato articolo: `abrogato` (badge rosso) e `versions` (multivigenza).

## Banche dati interrogate per dominio (2026-11-04)
Prima la giurisprudenza veniva da **una sola ricerca generica**: che comparissero
Cassazione o Consulta era questione di fortuna, `TRUSTED` si limitava a riordinare cio'
che il motore aveva gia' restituito. E i deep-link a Cassazione/Consulta **buttavano via
la query**, scaricando sull'utente il compito di ridigitare tutto in un form vuoto.

- `search.BANCHE` + `banche_dati(label, extra)`: ogni fonte (Cassazione: italgiure +
  cortedicassazione · Consulta: cortecostituzionale + giurcost · Gazzetta Ufficiale ·
  Brocardi) e' interrogata con una ricerca **ristretta al suo dominio** (`site:`), in
  parallelo. Risultato: blocchi **attribuibili** a chi li ha emessi. Esposti in
  `/api/fonti` come `banche_dati_risultati` (le chiavi vecchie restano intatte).
- **Nessuno scraping dei portali**: si passa sempre dai provider gia' in uso, che reggono
  i blocchi anti-bot molto meglio di un client nostro verso siti (Italgiure in primis)
  notoriamente ostili. Il filtro per dominio si applica comunque ai risultati, perche'
  l'operatore `site:` non e' onorato allo stesso modo da tutti i motori.
- ⚠️ **Trappola**: i provider deduplicavano **per dominio** → una ricerca `site:` avrebbe
  restituito **un solo risultato**. Aggiunto `dedupe="url"` a `_brave`/`_ddg`/`_startpage`
  e a `web_search`. Non rimuoverlo.
- `deep_links()` ora include, per ogni banca dati, un link che **porta con se' la query**
  (motore + operatore `site:`, forma di URL stabile) oltre al portale ufficiale.
- ⚠️ **Il link deve portare l'ARGOMENTO, non solo la norma** (2026-11-09). `label` e'
  il riferimento normalizzato; l'argomento sta in `extra`, il testo come l'utente l'ha
  scritto. Le ricerche lato server lo usavano gia', i link no: si arrivava su una
  ricerca del solo "art. 2043 codice civile", senza "responsabilita' del medico". E
  siccome coi motori bloccati il blocco resta vuoto, quel link e' l'unica cosa in mano
  all'utente. Ora `_con_argomento(label, extra)` li unisce senza ripetere le parole
  gia' presenti, ed e' usato da `_url_ricerca()`, dai blocchi banca dati, dalle fasi
  dell'iter e da `deep_links()`. Chi aggiunge un link di ricerca passi da li'.
- Un blocco **senza risultati non sparisce**: resta coi suoi link, cosi' si vede che la
  fonte e' stata interrogata e non dimenticata.
- ⚠️ **"Non c'e' nulla" e "non ho potuto guardare" non sono la stessa cosa** (2026-11-09).
  Prima entrambi finivano in un `[]` indistinguibile e il frontend scriveva "Nessun
  risultato": chi consulta ne deduceva che su quel punto non c'e' giurisprudenza. Ora
  i provider restituiscono `(risultati, esito)` con esito `ok` / `bloccato` (pagina di
  verifica anti-bot: DuckDuckGo e Startpage la riconoscono dall'assenza dei marcatori
  dei risultati) / `errore` (rete) / `nessun_risultato`. `cerca()` e' `web_search()` che
  dice anche com'e' andata, e quando nessun provider da' risultati tiene **l'esito piu'
  grave**: un muro conta piu' di un silenzio. Ogni blocco porta `stato`;
  `riepilogo_ricerca()` guarda la richiesta nel suo insieme e, se NESSUNA ricerca e'
  riuscita, lo dice una volta in cima (`ricerca` in `/api/fonti`, `/api/ricerca`,
  `/api/lavori`). Il frontend mostra "&mdash;" invece di "0" e un riquadro d'avviso,
  non il grigio dell'assenza. **Chi aggiunge un provider restituisca l'esito**, non un
  `[]` muto.
- **Vale per ogni ricerca** (2026-12-11): anche `/api/istituzionali` e `/api/domanda` mandano
  `ricerca`, e `/api/fonti` manda `stato_fonti` (le due ricerche generiche da sole). Un provider
  in pausa conserva l'esito che ce l'ha messo: saltarlo non e' "nessun risultato". Le fonti
  istituzionali passano da `_engines()`, quindi usano Brave quando c'e' `BRAVE_API_KEY`.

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

## Banca dati giurisprudenziale: Brocardi + massime Cassazione (2026-12-18)
`brocardi.py` + `giurisprudenza.py` + `POST /api/giurisprudenza` + card `#card-giuridb`. Verificato su pagine
REALI (fixture = estratti in `fixtures/brocardi_*.html`).
- **Indirizzi senza motori di ricerca**: la sitemap di Brocardi (`/sitemap_index.xml.gz`, robots.txt la dichiara)
  elenca l'URL esatto di ogni articolo (Libro/Titolo/Capo non deducibili dal numero). Una scarica in streaming
  (~1 s), salvata in cache 7 gg; preparata all'avvio da `brocardi.riscalda()` (env `BROCARDI_WARM=0` la spegne).
  Atti coperti: i 4 codici + Costituzione + l.fall. + 9 testi unici/codici verificati (`_CODICI`, `_ALTRI`).
  ⚠️ l'URL breve `/art2043.html` e' un **404**: non costruire URL a mano.
- **Scheda articolo** (`parse_scheda`, pagina ~1 MB con fino a 500 massime): ratio legis, brocardi (latino),
  spiegazione (solo prime frasi), massime con estremi completi (`div.sentenza` + `.extended-judgment`) e link alla
  singola massima (`/massimario/ID.html`). Si salva la scheda gia' estratta, non l'HTML: max 150 massime + 20 Sezioni
  Unite. Cache 3 gg (poi aggiornata in background), freno proprio (`BROCARDI_INTERVAL`), non quello di Normattiva.
- **Mai bloccante** (vincolo utente): `pacchetto()` ha un tetto (`BROCARDI_API_DEADLINE`, 9 s); se scade risponde
  `in_corso` e la lettura prosegue in background. Il frontend (`caricaGiuriDb`) parte in parallelo, indipendente da
  `/api/fonti` (che da Railway puo' essere bloccata), con tetto di 11 s e pulsante "Riprova". Stati onesti:
  `atto_non_coperto`, `articolo_non_trovato`, `nessun_articolo`, `in_preparazione`, `non_disponibile`.
- **Per argomento senza motori**: le pagine dei Libri elencano "Art. N — Rubrica": `cerca_per_argomento` cerca i
  termini SPECIFICI (rari nelle rubriche) e, se una rubrica li contiene tutti, tiene solo quelle. Poi le massime si
  filtrano con TUTTI i termini (`massime_pertinenti`). Solo i 4 codici; la Costituzione non ha rubriche. Se nessuna
  rubrica corrisponde ("responsabilita' medica" da sola) si dice, non si inventa un articolo.
- **"Giurisprudenza consolidata"**: `giurisprudenza.segnali()` CONTA (massime, Sezioni Unite, anni) e riporta le formule
  presenti nei testi ("orientamento consolidato/costante") e i segnali di contrasto. E' un riscontro, mai un verdetto:
  il testo lo dice ("non un giudizio"). Non trasformarlo in un giudizio automatico.
- ⚠️ **Italgiure non e' raggiungibile** dall'ambiente di sviluppo (TLS chiuso a monte): la Cassazione arriva dal
  massimario di Brocardi, non da una ricerca diretta su Italgiure. Resta il deep-link in `search.BANCHE`.
- ⚠️ I **termini d'uso di Brocardi non sono stati letti**: si mostrano estratti brevi con link alla fonte (come gia'
  per `enrich.brocardi_extract`) e robots.txt consente la scansione. Se serve piu' certezza, leggerli o scrivere a Brocardi.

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

## Genesi della norma: contesto separato richiamato quando serve (2026-11-04)
Richiesta utente: distinguere **disegno di legge · lavori preparatori · emendamenti ·
legge approvata**, in un contesto a parte che si apra quando l'argomento lo merita
(ratio della norma, differenze con la disciplina previgente, applicazione di una norma
nuova).

- `search.FASI_ITER` + `iter_parlamentare()`: una ricerca per **fase**, su camera.it e
  senato.it (la fase "legge approvata" guarda anche GU e Normattiva). La vecchia
  `parlamento()` faceva una ricerca indistinta e resta per `/api/istituzionali`.
- `POST /api/lavori` = il contesto separato. **Non si apre ad ogni ricerca**: `/api/fonti`
  restituisce `genesi.motivi` e il frontend mostra la card solo se la lista non e' vuota;
  gli atti si caricano al clic.
- `motivi_genesi()` decide **senza AI**, da segnali osservabili: parole della domanda
  (ratio/perche'/finalita' · differenze/riforma/previgente · applicazione/decorrenza),
  norma **recente** (≤3 anni), `versioni>1`, `abrogato`. Lista vuota = card chiusa.
- ⚠️ **Trappola (bug trovato dai test)**: i numeri di articolo collidono con gli anni —
  "art. 2043 c.c." veniva letto come l'anno 2043 e marcato "norma recente". `_ART_RE`
  toglie prima il riferimento all'articolo e `_ANNO_RE` riconosce l'anno **solo** dove e'
  davvero tale (dopo la barra, "241/1990", o in una data). C'e' un test di regressione.
- Frontend: card `#card-banche` (blocchi per fonte) e `#card-genesi` (motivi + pulsante
  che carica le fasi).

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

## Istanze e reclami (2026-12-25)
Terza scheda dell'app (`?vista=atti`, `?atto=<id>`): la richiesta a parole, o la norma cercata, porta al
modello; si compila e si scarica in RTF, si copia o si stampa.
- `frontend/atti-modelli.js`: catalogo `ATTI` e funzioni pure (abbinamento, scadenza, testo, RTF), usato
  anche dai test (`node --test frontend-test/*.test.js`). `frontend/atti.js`: interfaccia e ponte con Astrea.
- **Niente AI e niente dati personali al server**: abbinamento e testo si fanno nel browser. Al backend si
  chiede solo se la norma citata e' abrogata (`/api/articolo`). I dati stanno in `sessionStorage`.
- `norme[].letto` = data in cui il testo vigente e' stato riletto davvero: senza data la scheda scrive
  "da rileggere prima dell'invio". Non metterla a memoria. Al 2026-12-25 mancano: 10-bis e 22 L. 241/1990,
  1 D.P.R. 1199/1971, 203 C.d.S., 42-bis D.Lgs. 151/2001, 33 L. 104/1992, 69 O.P., 133 e 135-bis cod. consumo.
- I termini (`termine`) si contano a giorni pieni, giorno iniziale escluso; i festivi si segnalano, non si prorogano.
- **Ponte con Astrea** (postMessage, contratto scritto in testa alla sezione di `atti.js`): messaggi accettati
  solo da `ORIGINI`; il testo dell'atto parte solo su clic e solo verso quell'origine. Dopo il saluto la pagina
  prende i colori di Astrea (`html[data-athena]`) e comunica la propria altezza. Se cambia l'indirizzo di Astrea
  va aggiornato `ORIGINI`. Cambiare il contratto solo insieme ad Astrea.

## Velocita' + fase 2 "rete interna" (2026-12-03)
Misure in produzione PRIMA: `/api/fonti` 20 s con **zero** risultati (motori scrapati
bloccati da Railway, 20 s di timeout per motore, in sequenza); `/api/articolo` 1,4-5 s
a ogni ricerca (Normattiva senza cache).
- La parte VELOCITA' e' della PR #7 (altra sessione, unita prima): `rete.py` (client
  condiviso, timeout 3/8 s), interruttore + cache + budget in `search.py`,
  `/api/articolo` in cache con freschezza 24 h e `provenienza.verificato_il`, fonti in
  parallelo nel frontend. Test in `test_velocita.py`. Questa PR aggiunge solo
  `Server-Timing` (+ log `lento:` oltre 3 s), `page_url` e `url_condivisibile` (solo per
  ricerche di puro riferimento: `pagine.solo_riferimento`) e i link nell'indice.
- ⚠️ **Test:** `app.py` importa `fetch_article`/`fetch_index` PER NOME. Nei test vanno
  sostituiti anche `app.fetch_*`, altrimenti si interroga Normattiva vera (successo: test
  lenti e risultati reali al posto dei finti).
- ⚠️ **Bug trovato (era in produzione): indice dei codici.** `_parse_index` scartava le
  etichette "art. N" e non filtrava l'allegato -> l'indice del c.c. erano i 2 articoli del
  R.D. di approvazione (sitemap c.c. 4 URL, c.p. 6, c.p.c. 3). Ora filtra
  `flagTipoArticolo=allegato` (fixture reale `fixtures/cc_indice.html`). `VERSIONE_DATI=3`.
- ⚠️ **Trappola: query dei chip dell'indice.** Per i codici va `atto.query(n)`
  ("art 3 codice penale"); `ref.short()` ("regio decreto 1398/1930") perde l'allegato e
  apre l'art. 3 del DECRETO. Corretto in `app._collega_indice`. Test di andata e ritorno.
- Suffissi latini: `catalogo.LATINI` == `normattiva.ORDINALI` (test). Normattiva usa anche
  `noviesdecies`, `quindecies`, `sexdecies` (c.c. 2409-noviesdecies, 2545-quindecies).
- Fase 2: pagina indice `/{atto}` (registrata PER ULTIMA in app.py), sezione "Codici e
  Costituzione" in home, breadcrumb con partizione + `BreadcrumbList`, prec/succ (dall'indice
  in cache via `Store.peek`, mai bloccante), `/?q=<puro riferimento>` -> 302.
- **Rinvii interni** (`pagine.testo_con_rinvii`): solo nel CORPO (le note "AGGIORNAMENTO"
  dopo la riga di trattini citano articoli dell'atto MODIFICATIVO), solo numeri presenti
  nell'indice, niente se la proposizione nomina un altro atto ("..., commi 3-bis e 3-quater,
  del codice di procedura penale") o se c'e' una sigla esterna. Regola: meglio un rinvio
  mancato che uno sbagliato. Casi reali c.p. 157/416-bis e c.c. 1418 nei test.
- Rubriche: anche senza parentesi sulla riga dopo "Art. N" (416-bis c.p.) e dentro i
  marcatori di modifica `(( ))`. **Mai per la Costituzione** (non ha rubriche ufficiali):
  title "Art. 21 Costituzione — testo vigente".
- `_parse_updates` restituiva frammenti di HTML ("AggiornamentiAllArticolo?..."): ora `[]`.
  Le note vere sono gia' nel testo.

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

## Correttezza codici + multivigenza (da avvocati-e-mac/skill-legali, 2026-07-09)
- **Codici = allegati numerati di R.D.**: `LawRef.allegato` (c.c.=2, c.p.c./c.p./l.fall.=1).
  L'URN include `:{allegato}` e `_pick_article_link` filtra per `flagTipoArticolo={allegato}`
  (0=corpo atto). SENZA questo, gli articoli a numero basso risolvono nel preambolo del R.D.
  (bug storico: art.1 c.c. dava "approvazione del testo" invece di "Capacità giuridica").
- **Multivigenza `!vig=AAAA-MM-GG`**: `LawRef.vigenza` (parsata da "al 6/3/2015", "vigente al
  2022"). L'ESTRAZIONE resta il testo vigente; il frontend offre un controllo data
  ("Testo a una data") che apre `permalink + !vig=data` su Normattiva (versione storica).
- **Lookup esteso**: `KNOWN_LAWS` e `CODES` coprono cod. crisi 14/2019, contratti pubblici
  36/2023, assicurazioni, TUEL, TUIR, pubblico impiego 165/2001, jobs act, 231/2001, 81/2008,
  l.fall., cod. navigazione. `URN_TYPES` include dpcm e legge costituzionale.

## Come funziona Normattiva (`normattiva.py`)
- URN: `urn:nir:stato:{tipo}:{anno};{numero}~art{N}` — funziona con **solo anno+numero**
  (non serve la data di promulgazione). Permalink: `https://www.normattiva.it/uri-res/N2Ls?<URN>`.
- Flusso: GET permalink con **sessione cookie** → dalla pagina si ricavano `codiceRedazionale`
  e `dataPubblicazioneGazzetta` e i link `caricaArticolo`. La versione **vigente** dell'articolo
  è quella **senza** `imUpdate=true`. GET di `caricaArticolo` → testo in `div.bodyTesto`
  (heading `.article-heading-akn`, vigenza `.vigore`).
- Gestisce articoli **abrogati** (mostra la nota "ARTICOLO ABROGATO…").
- ⚠️ **Trappola (bug trovato in produzione, 2026-11-08): articoli bis/ter.** Il suffisso
  latino NON e' in `idArticolo` ma in `art.idSottoArticolo` (1 = base, 2 = bis, 3 = ter …
  12 = duodecies; `normattiva.ORDINALI`), e `art.idSottoArticolo1` distingue le varianti
  puntate (10 = 416-bis, 20 = 416-bis.1). Il vecchio codice confrontava solo `idArticolo`:
  **"art. 416-bis c.p." restituiva il testo del 416**. Ora `_pick_article_link` filtra anche
  per sotto-articolo e `articolo_coincide()` scarta un testo che apre con un articolo diverso.
  Test su link REALI in `backend/fixtures/cp_416_links.html`. Se cambia l'estrazione,
  incrementare `cache.VERSIONE_DATI`: la cache delle pagine viene svuotata al riavvio.

## Ricerca web (`search.py`) — ⚠️ punto delicato
Catena di provider:
1. **Brave Search API** se è impostata `BRAVE_API_KEY` (free tier 2000/mese). **Consigliato in
   produzione**: gli IP datacenter (Railway) vengono bloccati dai motori scrapati.
2. **DuckDuckGo HTML** (best-effort). Da IP datacenter torna spesso HTTP 202 "challenge" → 0 risultati.
3. **Deep-link banche dati GRATUITE** (Cassazione/ItalgiureWeb, Corte Costituzionale,
   Google Scholar, Brocardi) — sempre presenti nella risposta.

**VINCOLO UTENTE (2026-07-08): niente servizi a pagamento.** `search.py::BLOCK` esclude
Giuffrè/DeJure, Altalex, Leggi d'Italia, Wolters Kluwer, Sole 24 Ore, Giappichelli, ecc.
Non aggiungere fonti paywall nei risultati né nelle banche dati.

**Flusso UI (vincolo utente): prima l'articolo, poi il resto.** Il frontend chiama in
sequenza: `/api/articolo` (rapido, solo Normattiva → card articolo subito) →
`/api/fonti` (ricerca web) → `/api/riassunti`. `/api/ricerca` resta per compatibilità.

**Ricerca per parole chiave → INDICE della legge (vincolo utente 2026-07-08).** Se la query
non individua un articolo preciso, `/api/articolo` risponde con `mode:"index"`: risolve la
legge (`lawref.resolve_known` mappa curata `KNOWN_LAWS` → fallback `search.normattiva_url`
via Startpage → `lawref.from_urn`) e `normattiva.fetch_index` estrae l'albero Normattiva
(partizioni Titoli/Capi + numeri articolo dai link `numero_articolo`, scartando versioni
storiche `agg./orig.` e il chrome di pagina). Il frontend mostra la **card Indice** con
chip-voci cliccabili; ogni voce porta una query `art N <legge>` che apre l'articolo.
Modi: `article` (ref con articolo) · `index` (legge senza articolo o keyword) · `none`.

**Fonti istituzionali (vincolo utente 2026-07-09) — CONTESTO SEPARATO.** Nav in alto
("Ricerca norma" | "Fonti istituzionali"). `POST /api/istituzionali` risponde con tre
blocchi: `gazzetta`, `parlamento`, `regionale`, ognuno `{results, portali}`. Implementati
in `search.py::_institutional(query, prefer, n)` = ricerca web keyless (`_startpage`
`drop_docs=False` → la Gazzetta pubblica PDF ufficiali!) ri-ordinata per priorita' dei
domini del contesto (gazzettaufficiale.it; camera.it/senato.it; consigli/banche dati
regionali) senza escludere gli altri. `portali` = link ufficiali (GU; Camera "Progetti di
legge" leg19/126; Senato DDL iter; Normattiva `/legislazioneRegionale` = motore federato
regionale). Frontend: vista `#results-ist` con 3 card (`#gu-body`, `#parl-body`, `#reg-body`).

**Layout risultati (vincolo utente 2026-07-08):** 4 card in ordine —
1. **Articolo** (Normattiva).
2. **Sintesi "Interpretazione e giurisprudenza"**: UNA SOLA sintesi che fonde interpretazione
   + giurisprudenza di tutte le fonti. **VERIFICABILE (vincolo utente 2026-07-08):**
   `unified_summary` ritorna una LISTA di segmenti tracciabili `{text,url,source}`; il
   frontend mostra accanto a ogni passaggio una **citazione cliccabile `[n]`** collegata alla
   fonte (numero coerente con l'elenco "Fonti consultabili"). `enrich()` ritorna
   `{sintesi:[segmenti], brocardi{massime}}`. La pagina Brocardi grezza e' esclusa dal pool
   (rumore "Consulenze legali/Q-code"): la sua parte utile entra via `extra` (spiegazione).
   Sotto, le **Massime della Cassazione** (Brocardi).
3. **Fonti consultabili**: elenco combinato dei link (interp+giuri, deduplicati) + banche dati.
4. **Approfondisci con una domanda**: box Q&A → `POST /api/domanda {query,domanda}`. Risposta
   **ESTRATTIVA** (nessuna generazione AI): cerca sul web `label+domanda`, estrae con
   `unified_summary` i passaggi piu' pertinenti alla DOMANDA, e restituisce `{risposta, fonti[]}`
   con i rimandi. `_clean()` rimuove i marcatori-nota `(1)`/`[2058]` tipici di Brocardi.

**VINCOLO UTENTE (2026-07-08): mai contenuto illeggibile.** I PDF/documenti binari sono
esclusi dai risultati (`search.py::_DOC_RE`) e comunque scartati in `enrich.py`
(check Content-Type HTML, magic bytes `%PDF-`, euristica `_readable`). Se un risultato
resta senza riassunto né snippet, il frontend lo rimuove del tutto.

Se le liste web sono vuote il frontend mostra un empty-state + i deep-link. È il comportamento atteso.

## Frontend / design
Estetica "studio legale premium": hero gradiente **navy** con bagliore **oro**, icona bilancia,
wordmark serif **Fraunces** + body **Inter**, search card che fluttua sull'hero, card risultati
con icone/badge/pill, dark mode completo. **Mantenere questa direzione.**
`app.js` dipende dagli **ID** in `index.html` (`#q`, `#form-free`, `#form-struct`, `#art-title`,
`#art-body`, `#interp-list`, `#giuri-list`, `#banche-links`, …): non rinominarli senza aggiornare il JS.

## Avvio locale
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m uvicorn app:app --app-dir backend --port 8077
# http://127.0.0.1:8077
```

## API
`POST /api/ricerca`
```jsonc
{ "query": "art. 1 legge 241/1990" }                                  // libera
{ "tipo": "legge", "numero": "241", "anno": "1990", "articolo": "1" } // strutturata
```
Tipi: `legge`, `decreto legislativo`, `decreto-legge`, `dpr`, `regio decreto`.
Riconosce anche i codici in testo libero (`art 2043 codice civile`, `art 18 c.p.`).

## TODO / possibili estensioni
- Aggiungere la **Costituzione** nel form strutturato (il parsing la già supporta in testo libero).
- Cache dei risultati Normattiva.
- Ricerca per rubrica / per parola chiave nell'atto.
