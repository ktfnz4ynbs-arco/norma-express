"use strict";
/* Istanze e reclami: catalogo dei modelli e funzioni pure (niente DOM, niente rete).
   Il testo NON e' generato da un'AI: ogni modello e' scritto a mano e si compila coi
   dati dell'utente, che restano nel browser.
   Per aggiungere un atto basta una voce in ATTI. Regole:
   - `norme[].letto` = data in cui il testo vigente e' stato riletto. Se manca, la scheda
     dice che va riletto: non metterla senza averlo fatto davvero.
   - `termine` solo se il numero di giorni e' scritto nella norma citata.
   - `parole` = radici senza accenti, col peso; servono a riconoscere la richiesta. */
(function (radice) {
  const R = "2026-12-25";
  const N = {
    a2: { et: "art. 2 L. 241/1990", q: "art. 2 legge 241/1990", letto: R },
    a10bis: { et: "art. 10-bis L. 241/1990", q: "art. 10-bis legge 241/1990" },
    a21nonies: { et: "art. 21-nonies L. 241/1990", q: "art. 21-nonies legge 241/1990", letto: R },
    a22: { et: "art. 22 L. 241/1990", q: "art. 22 legge 241/1990" },
    a25: { et: "art. 25 L. 241/1990", q: "art. 25 legge 241/1990", letto: R },
    civico: { et: "art. 5 D.Lgs. 33/2013", q: "art. 5 dlgs 33/2013", letto: R },
    ger1: { et: "art. 1 D.P.R. 1199/1971", q: "art. 1 dpr 1199/1971" },
    ger2: { et: "art. 2 D.P.R. 1199/1971", q: "art. 2 dpr 1199/1971", letto: R },
    ger6: { et: "art. 6 D.P.R. 1199/1971", q: "art. 6 dpr 1199/1971", letto: R },
    a18: { et: "art. 18 L. 689/1981", q: "art. 18 legge 689/1981", letto: R },
    cds: { et: "art. 203 D.Lgs. 285/1992", q: "art. 203 dlgs 285/1992" },
    causa: { et: "art. 2 D.P.R. 461/2001", q: "art. 2 dpr 461/2001", letto: R },
    figli: { et: "art. 42-bis D.Lgs. 151/2001", q: "art. 42-bis dlgs 151/2001" },
    l104: { et: "art. 33 L. 104/1992", q: "art. 33 legge 104/1992" },
    op35bis: { et: "art. 35-bis L. 354/1975", q: "art. 35-bis legge 354/1975", letto: R },
    op69: { et: "art. 69 L. 354/1975", q: "art. 69 legge 354/1975" },
    recesso: { et: "art. 52 D.Lgs. 206/2005", q: "art. 52 dlgs 206/2005", letto: R },
    garanzia: { et: "art. 135-bis D.Lgs. 206/2005", q: "art. 135-bis dlgs 206/2005" },
    garanzia2: { et: "art. 133 D.Lgs. 206/2005", q: "art. 133 dlgs 206/2005" },
  };

  // Campo: [id, etichetta, tipo, obbligatorio, esempio]. Tipi: testo, data, lungo, scelta.
  const F = {
    fatti: ["fatti", "Che cosa è successo", "lungo", 1, "Date, luoghi e fatti, in ordine"],
    protocollo: ["protocollo", "Protocollo o numero dell'atto", "testo", 0, "Prot. n. 1234/2026"],
    dataAtto: ["dataAtto", "Data dell'atto", "data", 1],
    dataNotifica: ["dataNotifica", "Data in cui lo hai ricevuto", "data", 1],
    motivi: ["motivi", "Perché lo ritieni sbagliato", "lungo", 1, "Un motivo per riga"],
  };
  const riga = (t) => String(t || "").split(/\n+/).map((x) => x.trim()).filter(Boolean);
  const numera = (t) => riga(t).map((x, i) => `${i + 1}. ${x}`);
  const atto = (v) => `${v.attoTipo || "il provvedimento"}${v.protocollo ? ` ${v.protocollo}` : ""} del ${v.dataAtto}`;

  const ATTI = [
    {
      id: "accesso-atti", tipo: "Istanza", nome: "Accesso ai documenti amministrativi",
      quando: "Vuoi vedere o avere copia di atti che riguardano una tua situazione. Serve una motivazione.",
      parole: { access: 3, "document amministrativ": 3, "copia d": 5, "visione": 2, fascicol: 2, verbal: 1, graduator: 1, "accesso agli atti": 4 },
      norme: [N.a22, N.a25],
      note: ["Dopo 30 giorni senza risposta la richiesta si intende respinta. Da quel momento decorrono i termini per il TAR o per il riesame (difensore civico, oppure Commissione per l'accesso se l'atto è di un'amministrazione statale)."],
      campi: [["documenti", "Quali documenti chiedi", "lungo", 1, "Un documento per riga"],
        ["interesse", "Perché ti servono", "lungo", 1, "L'interesse concreto collegato ai documenti"],
        ["modo", "Come li vuoi", "scelta", 1, ["copia semplice in formato digitale", "copia conforme", "sola visione"]]],
      oggetto: () => "istanza di accesso ai documenti amministrativi",
      testo: (v, s) => [`${s.il}, titolare di un interesse diretto, concreto e attuale all'accesso, per il seguente motivo:`, v.interesse, "", "CHIEDE", "",
        `ai sensi degli articoli 22 e 25 della legge 7 agosto 1990, n. 241, di accedere ai seguenti documenti, mediante ${v.modo}:`, ...numera(v.documenti), "",
        "Chiede inoltre che l'eventuale rifiuto, differimento o limitazione dell'accesso sia motivato per iscritto, come prevede l'articolo 25, comma 3, della stessa legge."],
    },
    {
      id: "riesame-accesso", tipo: "Istanza", nome: "Riesame del diniego di accesso agli atti",
      quando: "Hai chiesto documenti e l'accesso è stato negato, oppure sono passati 30 giorni senza risposta.",
      parole: { riesam: 6, "negato l'access": 7, "negato access": 7, "diniego di access": 7, "copia d": 4, "access": 2, "mi hanno risposto": 3, "non rispond": 3, "non ho ricevuto": 1 },
      norme: [N.a25], termine: { campo: "dataNotifica", giorni: 30, cosa: "per il riesame" },
      note: ["Per atti di Comuni, Province e Regioni si scrive al difensore civico; per atti di amministrazioni statali alla Commissione per l'accesso ai documenti amministrativi.", "Una copia va inviata anche all'amministrazione che ha negato l'accesso.", "In alternativa si può ricorrere al TAR: se hai chiesto il riesame, quel termine decorre da quando ne ricevi l'esito."],
      campi: [["dataAtto", "Data della tua richiesta di accesso", "data", 1], ["emanante", "Amministrazione a cui l'hai rivolta", "testo", 1], ["caso", "Che cosa è successo", "scelta", 1, ["l'accesso è stato negato", "sono passati 30 giorni senza risposta"]], ["dataNotifica", "Data del diniego, o trentesimo giorno senza risposta", "data", 1], ["documenti", "Documenti richiesti", "lungo", 1, "Un documento per riga"], F.motivi],
      oggetto: (v) => `richiesta di riesame del diniego di accesso (istanza del ${v.dataAtto})`,
      testo: (v, s) => ["PREMESSO CHE", "", `il ${v.dataAtto} ha chiesto a ${v.emanante} l'accesso ai seguenti documenti:`, ...numera(v.documenti), "",
        v.caso === "l'accesso è stato negato" ? `l'accesso è stato negato il ${v.dataNotifica};` : `la richiesta si intende respinta dal ${v.dataNotifica}, per il decorso di 30 giorni senza risposta;`, "", "CONSIDERATO CHE", "", "il diniego è illegittimo per i seguenti motivi:", ...numera(v.motivi), "", s.il, "", "CHIEDE", "",
        "ai sensi dell'articolo 25, comma 4, della legge 7 agosto 1990, n. 241, il riesame della determinazione e l'accesso ai documenti indicati."],
    },
    {
      id: "accesso-civico", tipo: "Istanza", nome: "Accesso civico generalizzato",
      quando: "Vuoi dati o documenti di una pubblica amministrazione senza dover spiegare il motivo.",
      parole: { "accesso civico": 5, foia: 5, trasparenz: 3, generalizzat: 3, "dati pubblic": 2 },
      norme: [N.civico],
      note: ["L'amministrazione risponde entro 30 giorni. In caso di diniego o silenzio puoi chiedere il riesame al responsabile della trasparenza, che decide entro 20 giorni."],
      campi: [["documenti", "Quali dati o documenti chiedi", "lungo", 1, "Un documento per riga"]],
      oggetto: () => "istanza di accesso civico generalizzato",
      testo: (v, s) => [s.il, "", "CHIEDE", "", "ai sensi dell'articolo 5, comma 2, del decreto legislativo 14 marzo 2013, n. 33, i seguenti dati e documenti:", ...numera(v.documenti), "",
        "Come prevede il comma 3 dello stesso articolo, l'istanza non richiede motivazione.",
        "Chiede di ricevere la risposta al recapito indicato sopra, in formato digitale."],
    },
    {
      id: "sollecito", tipo: "Istanza", nome: "Sollecito per una pratica ferma",
      quando: "Hai presentato una domanda e il termine è passato senza risposta: chiedi l'intervento di chi ha il potere sostitutivo.",
      parole: { ritard: 3, silenzi: 3, sollecit: 4, inerzia: 4, "non rispond": 4, "mi hanno risposto": 4, "hanno mai risposto": 4, "nessuna risposta": 4, "non ho ricevuto": 2, "non mi hanno": 1, sostitutiv: 5, "mancata risposta": 4, attesa: 1 },
      norme: [N.a2],
      note: ["Se nessuna norma fissa un termine diverso, le amministrazioni statali e gli enti pubblici nazionali concludono il procedimento in 30 giorni. Il titolare del potere sostitutivo ha la metà del termine originario.", "Il nome del titolare è pubblicato sul sito dell'amministrazione.", "Non usare questo modello quando la legge dà al silenzio un significato, come nell'accesso agli atti o nel ricorso gerarchico."],
      campi: [["domanda", "Che domanda avevi presentato", "testo", 1, "Istanza di congedo straordinario"], ["dataAtto", "Data di presentazione", "data", 1], F.protocollo,
        ["giorni", "Termine previsto (giorni)", "testo", 1, "30"]],
      oggetto: (v) => `richiesta di intervento sostitutivo per mancata conclusione del procedimento (${v.domanda})`,
      testo: (v, s) => ["PREMESSO CHE", "", `il ${v.dataAtto} ha presentato la seguente domanda: ${v.domanda}${v.protocollo ? ` (${v.protocollo})` : ""};`,
        `il termine di ${v.giorni} giorni per concludere il procedimento è trascorso senza una decisione;`, "", s.il, "", "CHIEDE", "",
        "che il titolare del potere sostitutivo, ai sensi dell'articolo 2, commi 9-bis e 9-ter, della legge 7 agosto 1990, n. 241, concluda il procedimento entro la metà del termine originariamente previsto, attraverso le strutture competenti o con la nomina di un commissario.", "",
        "Chiede inoltre di conoscere il nome del responsabile del procedimento e lo stato della pratica."],
    },
    {
      id: "osservazioni", tipo: "Osservazioni", nome: "Risposta al preavviso di rigetto",
      quando: "L'amministrazione ti ha comunicato i motivi per cui intende respingere la tua domanda.",
      parole: { "preavviso di rigetto": 6, "preavviso di diniego": 6, preavvis: 3, "motivi ostativ": 6, "10-bis": 6, osservazion: 2, "intende respinger": 5 },
      norme: [N.a10bis], termine: { campo: "dataNotifica", giorni: 10, cosa: "per presentare le osservazioni" },
      note: ["Porta fatti e documenti nuovi: se le osservazioni non vengono accolte, l'amministrazione deve spiegarne i motivi nel provvedimento finale."],
      campi: [["domanda", "Domanda a cui si riferisce", "testo", 1, "Istanza di trasferimento"], F.protocollo, F.dataAtto, F.dataNotifica, ["motivi", "Le tue osservazioni", "lungo", 1, "Una per riga"]],
      oggetto: (v) => `osservazioni al preavviso di rigetto del ${v.dataAtto} (${v.domanda})`,
      testo: (v, s) => ["PREMESSO CHE", "", `con comunicazione del ${v.dataAtto}${v.protocollo ? ` (${v.protocollo})` : ""}, ricevuta il ${v.dataNotifica}, codesta Amministrazione ha indicato i motivi che ostano all'accoglimento della domanda: ${v.domanda};`, "", s.il, "", "OSSERVA", "",
        ...numera(v.motivi), "", "CHIEDE", "", "che le osservazioni siano valutate ai sensi dell'articolo 10-bis della legge 7 agosto 1990, n. 241, che la domanda sia accolta e che, in caso contrario, il provvedimento finale indichi le ragioni del mancato accoglimento."],
    },
    {
      id: "autotutela", tipo: "Istanza", nome: "Annullamento in autotutela",
      quando: "Chiedi all'amministrazione di annullare un proprio atto illegittimo.",
      parole: { autotutel: 6, annullament: 3, annullar: 3, illegittim: 2, revoc: 2, error: 1, "provvedimento sbagliat": 4 },
      norme: [N.a21nonies],
      note: ["L'istanza NON sospende i termini per fare ricorso, e di regola l'amministrazione non è obbligata a riesaminare un atto divenuto definitivo. Se il termine sta per scadere, presenta il ricorso.", "Per le autorizzazioni e i vantaggi economici l'annullamento d'ufficio è possibile entro 6 mesi: il termine era di 12 fino alla legge 182/2025."],
      campi: [["attoTipo", "Che atto è", "testo", 1, "il provvedimento di diniego"], F.protocollo, F.dataAtto, F.fatti, F.motivi],
      oggetto: (v) => `istanza di annullamento in autotutela: ${atto(v)}`,
      testo: (v, s) => ["PREMESSO CHE", "", ...riga(v.fatti), "", "CONSIDERATO CHE", "", `l'atto (${atto(v)}) è illegittimo per i seguenti motivi:`, ...numera(v.motivi), "", s.il, "", "CHIEDE", "",
        "che codesta Amministrazione annulli l'atto indicato, ai sensi dell'articolo 21-nonies della legge 7 agosto 1990, n. 241, e comunichi per iscritto l'esito."],
    },
    {
      id: "ricorso-gerarchico", tipo: "Ricorso", nome: "Ricorso gerarchico",
      quando: "Contesti un atto non definitivo davanti all'organo superiore a quello che lo ha emanato.",
      parole: { gerarchic: 6, ricors: 2, "rapporto informativ": 4, impugn: 2, superior: 1, "sanzione disciplinar": 2, diniego: 2, negat: 2, respint: 2, rigett: 2 },
      norme: [N.ger1, N.ger2, N.ger6], termine: { campo: "dataNotifica", giorni: 30, cosa: "per il ricorso gerarchico" },
      note: ["Dopo 90 giorni senza decisione il ricorso si intende respinto e si può andare davanti al giudice.", "Controlla nell'atto quale organo è indicato e se una norma speciale prevede un termine o una via diversa."],
      campi: [["attoTipo", "Che atto contesti", "testo", 1, "il provvedimento di diniego"], F.protocollo, F.dataAtto, F.dataNotifica, ["emanante", "Chi lo ha emanato", "testo", 1, "Direzione della Casa circondariale di ..."], F.fatti, F.motivi,
        ["sospensione", "Chiedi anche di sospenderne gli effetti?", "scelta", 1, ["no", "sì"]]],
      oggetto: (v) => `ricorso gerarchico contro ${atto(v)}`,
      testo: (v, s) => [`${s.il} propone ricorso gerarchico, ai sensi degli articoli 1 e seguenti del D.P.R. 24 novembre 1971, n. 1199, contro ${atto(v)}, emanato da ${v.emanante} e ricevuto il ${v.dataNotifica}.`, "", "FATTO", "", ...riga(v.fatti), "", "MOTIVI", "", ...numera(v.motivi), "", "CHIEDE", "",
        "l'annullamento dell'atto impugnato, con ogni conseguenza di legge.",
        ...(v.sospensione === "sì" ? ["Chiede inoltre, ai sensi dell'articolo 3 dello stesso decreto, la sospensione dell'esecuzione dell'atto per gravi motivi."] : [])],
    },
    {
      id: "causa-servizio", tipo: "Istanza", nome: "Riconoscimento della causa di servizio", personale: true,
      quando: "Una lesione o un'infermità dipende da fatti di servizio.",
      parole: { "causa di servizio": 7, infermit: 4, infortuni: 3, "equo indennizz": 6, lesion: 3, malatti: 2, aggression: 2 },
      norme: [N.causa],
      note: ["Per i benefici previsti la domanda va presentata entro 6 mesi dall'evento o da quando hai conosciuto l'infermità, la lesione o l'aggravamento.", "Si presenta all'ufficio o comando dove presti servizio, con tutti i documenti utili.", "Contiene dati sulla salute: inviala solo all'ufficio competente."],
      campi: [["dataAtto", "Data dell'evento o della conoscenza", "data", 1], ["infermita", "Natura dell'infermità o lesione", "lungo", 1], ["fatti", "Fatti di servizio che l'hanno causata", "lungo", 1], ["conseguenze", "Conseguenze sull'integrità e sull'idoneità al servizio", "lungo", 0], ["indennizzo", "Chiedi anche l'equo indennizzo?", "scelta", 1, ["sì", "no"]]],
      oggetto: (v) => `domanda di riconoscimento della dipendenza da causa di servizio${v.indennizzo === "sì" ? " e di equo indennizzo" : ""}`,
      testo: (v, s) => ["PREMESSO CHE", "", `il ${v.dataAtto} si è verificato l'evento, o ne ha avuto conoscenza, da cui deriva la seguente infermità o lesione:`, v.infermita, "", "i fatti di servizio che vi hanno concorso sono:", ...riga(v.fatti), ...(v.conseguenze ? ["", "le conseguenze sull'integrità fisica, psichica o sensoriale e sull'idoneità al servizio sono:", v.conseguenze] : []), "", s.il, "", "CHIEDE", "",
        `ai sensi dell'articolo 2 del D.P.R. 29 ottobre 2001, n. 461, il riconoscimento della dipendenza da causa di servizio dell'infermità o lesione descritta${v.indennizzo === "sì" ? " e la concessione dell'equo indennizzo" : ""}.`],
    },
    {
      id: "figli-tre-anni", tipo: "Istanza", nome: "Assegnazione temporanea con figli fino a tre anni", personale: true,
      quando: "Lavori in una pubblica amministrazione, hai un figlio fino a tre anni e l'altro genitore lavora in un'altra provincia o regione.",
      parole: { "42-bis": 7, "assegnazione temporane": 5, "figli": 2, "tre anni": 3, "minore": 1, "ricongiung": 4, "avvicinament": 3 },
      norme: [N.figli],
      note: ["Serve un posto vacante e disponibile di pari posizione retributiva, oltre all'assenso delle amministrazioni.", "Per le Forze di polizia il diniego segue una regola propria (art. 45, comma 31-bis, D.Lgs. 95/2017): rileggila prima di presentare la domanda."],
      campi: [["figlio", "Nome del figlio e data di nascita", "testo", 1], ["genitore", "Altro genitore e sede di lavoro", "testo", 1], ["sede", "Sede richiesta", "testo", 1], ["durata", "Per quanto tempo", "testo", 1, "fino a un massimo di tre anni"]],
      oggetto: () => "istanza di assegnazione temporanea ai sensi dell'articolo 42-bis del D.Lgs. 151/2001",
      testo: (v, s) => ["PREMESSO CHE", "", `è genitore di ${v.figlio};`, `l'altro genitore esercita la propria attività lavorativa nella seguente sede: ${v.genitore};`, "", s.il, "", "CHIEDE", "",
        `ai sensi dell'articolo 42-bis del decreto legislativo 26 marzo 2001, n. 151, l'assegnazione temporanea alla sede di ${v.sede}, per la seguente durata: ${v.durata}.`, "", "Chiede che l'eventuale dissenso sia motivato e comunicato per iscritto."],
    },
    {
      id: "legge-104", tipo: "Istanza", nome: "Sede più vicina per assistere un familiare (legge 104)", personale: true,
      quando: "Assisti una persona con disabilità in situazione di gravità e chiedi una sede più vicina al suo domicilio.",
      parole: { "104": 6, disabil: 4, handicap: 4, assister: 2, assistenz: 2, "avvicinament": 3, "sede piu vicin": 4, trasferiment: 2 },
      norme: [N.l104],
      note: ["La norma dà diritto alla scelta della sede «ove possibile»: spiega perché il posto richiesto è disponibile.", "Contiene dati sulla salute di un'altra persona: allega solo i documenti necessari."],
      campi: [["familiare", "Persona assistita e grado di parentela", "testo", 1], ["domicilio", "Dove abita", "testo", 1], ["verbale", "Verbale che accerta la gravità", "testo", 1, "Verbale INPS del ..."], ["sede", "Sede richiesta", "testo", 1], ["fatti", "Come presti assistenza", "lungo", 1]],
      oggetto: () => "istanza di assegnazione alla sede più vicina al domicilio della persona assistita (articolo 33, comma 5, legge 104/1992)",
      testo: (v, s) => ["PREMESSO CHE", "", `assiste la seguente persona: ${v.familiare}, domiciliata in ${v.domicilio};`, `la situazione di gravità è accertata da: ${v.verbale};`, ...riga(v.fatti), "", s.il, "", "CHIEDE", "",
        `ai sensi dell'articolo 33, comma 5, della legge 5 febbraio 1992, n. 104, l'assegnazione alla sede di ${v.sede}, più vicina al domicilio della persona assistita.`, "", "Chiede che l'eventuale diniego indichi le specifiche esigenze di servizio che lo giustificano."],
    },
    {
      id: "scritti-difensivi", tipo: "Scritti difensivi", nome: "Difesa contro una sanzione amministrativa",
      quando: "Ti hanno contestato una violazione amministrativa (non una multa stradale) e non c'è ancora l'ordinanza.",
      parole: { "scritti difensiv": 7, "689": 5, "sanzione amministrativ": 5, contestazion: 2, ordinanz: 2, verbal: 1 },
      norme: [N.a18], termine: { campo: "dataNotifica", giorni: 30, cosa: "per gli scritti difensivi" },
      note: ["Si presentano all'autorità che riceve il rapporto, di solito indicata nel verbale. Se chiedi l'audizione, l'autorità deve sentirti prima di decidere."],
      campi: [["protocollo", "Numero del verbale", "testo", 1], F.dataAtto, F.dataNotifica, F.motivi, ["audizione", "Vuoi essere sentito?", "scelta", 1, ["sì", "no"]]],
      oggetto: (v) => `scritti difensivi sul verbale ${v.protocollo} del ${v.dataAtto}`,
      testo: (v, s) => [`${s.il}, destinatario del verbale ${v.protocollo} del ${v.dataAtto}, ricevuto il ${v.dataNotifica}, presenta i seguenti scritti difensivi ai sensi dell'articolo 18 della legge 24 novembre 1981, n. 689:`, "", ...numera(v.motivi), "", "CHIEDE", "", "l'archiviazione degli atti.", ...(v.audizione === "sì" ? ["Chiede inoltre di essere sentito personalmente prima della decisione."] : [])],
    },
    {
      id: "multa-prefetto", tipo: "Ricorso", nome: "Ricorso al Prefetto contro una multa stradale",
      quando: "Contesti un verbale del codice della strada che non hai ancora pagato.",
      parole: { multa: 6, multe: 6, prefett: 5, autovelox: 6, "codice della strada": 6, ztl: 6, "divieto di sosta": 6, stradal: 3, targa: 2 },
      norme: [N.cds], termine: { campo: "dataNotifica", giorni: 60, cosa: "per il ricorso al Prefetto" },
      note: ["Se il Prefetto respinge il ricorso, la somma ingiunta non è inferiore al doppio del minimo. L'alternativa è il giudice di pace: le due strade non si sommano.", "Il pagamento in misura ridotta chiude la possibilità di ricorrere."],
      campi: [["protocollo", "Numero del verbale", "testo", 1], F.dataAtto, F.dataNotifica, ["targa", "Targa del veicolo", "testo", 1], ["emanante", "Comando che ha accertato la violazione", "testo", 1], F.motivi, ["audizione", "Vuoi essere sentito?", "scelta", 1, ["sì", "no"]]],
      oggetto: (v) => `ricorso contro il verbale ${v.protocollo} del ${v.dataAtto}, veicolo targato ${v.targa}`,
      testo: (v, s) => [`${s.il} propone ricorso, ai sensi dell'articolo 203 del decreto legislativo 30 aprile 1992, n. 285, contro il verbale ${v.protocollo} del ${v.dataAtto}, redatto da ${v.emanante} e notificato il ${v.dataNotifica}, relativo al veicolo targato ${v.targa}.`, "", "MOTIVI", "", ...numera(v.motivi), "", "CHIEDE", "", "l'archiviazione del verbale.", ...(v.audizione === "sì" ? ["Chiede inoltre di essere sentito personalmente."] : [])],
    },
    {
      id: "reclamo-35bis", tipo: "Reclamo", nome: "Reclamo giurisdizionale del detenuto",
      quando: "Reclamo al magistrato di sorveglianza su una sanzione disciplinare o su un pregiudizio grave e attuale a un diritto.",
      parole: { "35-bis": 7, "35 bis": 7, detenut: 4, sorveglianz: 5, "reclamo giurisdizional": 7, internat: 3, carcer: 2 },
      norme: [N.op35bis, N.op69], termine: { campo: "dataNotifica", giorni: 10, cosa: "per il reclamo disciplinare", se: (v) => v.materia === "sanzione disciplinare" },
      note: ["Il termine di 10 giorni vale per i provvedimenti disciplinari."],
      campi: [["istituto", "Istituto in cui si trova", "testo", 1], ["materia", "Oggetto del reclamo", "scelta", 1, ["sanzione disciplinare", "pregiudizio all'esercizio di un diritto"]], ["dataNotifica", "Data in cui è stato comunicato il provvedimento o si è verificato il fatto", "data", 1], F.fatti, ["motivi", "Motivi del reclamo", "lungo", 1, "Un motivo per riga"], ["richiesta", "Che cosa si chiede di ordinare", "lungo", 1]],
      oggetto: (v) => `reclamo ai sensi dell'articolo 35-bis della legge 354/1975 (${v.materia})`,
      testo: (v, s) => [`${s.il}, ristretto presso ${v.istituto}, propone reclamo ai sensi degli articoli 35-bis e 69, comma 6, lettera ${v.materia === "sanzione disciplinare" ? "a" : "b"}), della legge 26 luglio 1975, n. 354.`.replace("ristretto", s.f ? "ristretta" : "ristretto"), "", "FATTO", "", `${v.materia === "sanzione disciplinare" ? "Il provvedimento è stato comunicato" : "Il fatto si è verificato"} il ${v.dataNotifica}.`, ...riga(v.fatti), "", "MOTIVI", "", ...numera(v.motivi), "", "CHIEDE", "", ...riga(v.richiesta)],
    },
    {
      id: "garanzia", tipo: "Reclamo", nome: "Prodotto difettoso: garanzia legale",
      quando: "Hai comprato come consumatore un bene che non funziona o non è conforme.",
      parole: { garanzi: 5, difett: 4, difettos: 4, "non funzion": 3, rotto: 3, riparazion: 3, sostituzion: 2, rimbors: 3, venditor: 3, negozi: 2, acquist: 2, prodott: 2 },
      norme: [N.garanzia, N.garanzia2],
      note: ["Il reclamo va al venditore, non al produttore.", "Di regola si chiede prima la riparazione o la sostituzione. La riduzione del prezzo o la risoluzione arrivano nei casi elencati dall'articolo 135-bis, per esempio se la riparazione non è riuscita."],
      campi: [["prodotto", "Prodotto (marca e modello)", "testo", 1], ["dataAtto", "Data di consegna", "data", 1], ["prova", "Scontrino, fattura o ordine", "testo", 1], ["fatti", "Qual è il difetto e quando è comparso", "lungo", 1], ["rimedio", "Che cosa chiedi", "scelta", 1, ["la riparazione", "la sostituzione", "la riduzione del prezzo", "la risoluzione del contratto e il rimborso"]], ["giorni", "Entro quanti giorni", "testo", 1, "15"]],
      oggetto: (v) => `reclamo per difetto di conformità: ${v.prodotto}`,
      testo: (v, s) => ["PREMESSO CHE", "", `ha acquistato il seguente bene: ${v.prodotto}, consegnato il ${v.dataAtto} (${v.prova});`, "il bene presenta il seguente difetto di conformità:", ...riga(v.fatti), "", s.il, "", "CHIEDE", "",
        `ai sensi degli articoli 133 e 135-bis del decreto legislativo 6 settembre 2005, n. 206, ${v.rimedio}, senza spese a proprio carico, entro ${v.giorni} giorni dal ricevimento di questo reclamo.`, "", "In mancanza di riscontro si riserva di tutelare i propri diritti nelle sedi competenti."],
    },
    {
      id: "recesso", tipo: "Comunicazione", nome: "Recesso da un acquisto a distanza",
      quando: "Hai comprato online, per telefono o a domicilio e vuoi annullare il contratto.",
      parole: { recess: 6, "acquisto online": 5, internet: 2, ripensament: 6, reso: 3, telefon: 1, "a distanza": 4, domicili: 1 },
      norme: [N.recesso], termine: { campo: "dataAtto", giorni: 14, cosa: "per il recesso ordinario" },
      note: ["Per i beni i 14 giorni decorrono dalla consegna, per i servizi dalla conclusione del contratto. Diventano 30 per le visite non richieste a casa e per le escursioni organizzate per vendere.", "Alcuni contratti sono esclusi dal recesso: controlla l'articolo 59 dello stesso decreto."],
      campi: [["prodotto", "Bene o servizio", "testo", 1], ["protocollo", "Numero dell'ordine o del contratto", "testo", 1], ["dataAtto", "Data di consegna (beni) o del contratto (servizi)", "data", 1]],
      oggetto: (v) => `recesso dal contratto ${v.protocollo}`,
      testo: (v, s) => [s.il, "", "COMUNICA", "", `di recedere, ai sensi degli articoli 52 e seguenti del decreto legislativo 6 settembre 2005, n. 206, dal contratto ${v.protocollo}, relativo a: ${v.prodotto} (data di consegna o di conclusione: ${v.dataAtto}).`, "", "Chiede il rimborso delle somme versate con lo stesso mezzo di pagamento usato per l'acquisto."],
    },
    {
      id: "istanza-generica", tipo: "Istanza", nome: "Istanza generica", generico: true,
      quando: "Nessun modello specifico corrisponde e devi chiedere qualcosa a un ufficio.",
      parole: { istanz: 1, domand: 1 }, norme: [], note: ["Se conosci la norma su cui si fonda la richiesta, indicala: cercala prima in «Ricerca norma»."],
      campi: [["argomento", "Oggetto", "testo", 1], F.fatti, ["riferimento", "Norma di riferimento", "testo", 0, "art. ... legge ..."], ["richiesta", "Che cosa chiedi", "lungo", 1]],
      oggetto: (v) => v.argomento,
      testo: (v, s) => ["PREMESSO CHE", "", ...riga(v.fatti), ...(v.riferimento ? ["", `Visto: ${v.riferimento};`] : []), "", s.il, "", "CHIEDE", "", ...riga(v.richiesta), "", "Chiede di ricevere risposta scritta al recapito indicato sopra."],
    },
    {
      id: "reclamo-generico", tipo: "Reclamo", nome: "Reclamo per un disservizio", generico: true,
      quando: "Segnali un disservizio a un ente, un ufficio o un'azienda.",
      parole: { reclam: 2, disserviz: 5, bollett: 4, segnal: 1, protest: 2, disguid: 3 }, norme: [], note: ["Per luce, gas, acqua, telefono e trasporti esistono regole e tempi propri: controlla la carta dei servizi del gestore."],
      campi: [["argomento", "Oggetto", "testo", 1], F.fatti, ["protocollo", "Codice cliente o numero della pratica", "testo", 0], ["richiesta", "Che cosa chiedi", "lungo", 1]],
      oggetto: (v) => `reclamo: ${v.argomento}${v.protocollo ? ` (${v.protocollo})` : ""}`,
      testo: (v, s) => [`${s.il} presenta reclamo per i seguenti fatti:`, ...riga(v.fatti), "", "CHIEDE", "", ...riga(v.richiesta), "", "Chiede di ricevere risposta scritta al recapito indicato sopra."],
    },
  ];

  const COMUNI = [
    ["genere", "Come vuoi firmare", "scelta", 1, ["Il sottoscritto", "La sottoscritta"]],
    ["nome", "Nome e cognome", "testo", 1],
    ["nascita", "Luogo e data di nascita", "testo", 0, "Mantova, 1° gennaio 1980"],
    ["residenza", "Residenza", "testo", 0, "Via, numero, comune"],
    ["recapito", "Recapito per la risposta", "testo", 1, "PEC, email o telefono"],
  ];
  const SERVIZIO = [["qualifica", "Qualifica o profilo", "testo", 1], ["servizio", "Sede di servizio", "testo", 1]];
  const FINALI = [["destinatario", "A chi è diretto", "lungo", 1, "Ufficio e indirizzo o PEC"], ["allegati", "Allegati", "lungo", 0, "Uno per riga"], ["luogo", "Luogo", "testo", 1]];

  const piatto = (s) => String(s || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[’`]/g, "'").replace(/\s+/g, " ").trim();
  const trova = (id) => ATTI.find((a) => a.id === id) || null;
  const campi = (a) => ({ tuoi: a.personale ? COMUNI.concat(SERVIZIO) : COMUNI, atto: a.campi, invio: FINALI });

  /* La radice deve stare a inizio parola: "reso" non deve scattare dentro "preso". */
  function punti(a, testo) {
    let p = 0;
    for (const k of Object.keys(a.parole)) {
      const re = new RegExp("(^|[^a-z0-9])" + k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
      if (re.test(testo)) p += a.parole[k];
    }
    return p;
  }
  /* Atti che citano la norma cercata ("art. 25 legge 241/1990"). */
  function perNorma(rif) {
    const chiave = (s) => {
      const t = piatto(s);
      const art = /\bart(?:icolo|\.)?\s*(\d+(?:[- ]?(?:bis|ter|quater|quinquies|sexies|septies|octies|nonies|decies))?)/.exec(t);
      const n = /(\d{1,4})\s*\/\s*(\d{4})/.exec(t) || /n\.?\s*(\d{1,4})\b.*?(\d{4})/.exec(t);
      return art && n ? `${art[1].replace(/[- ]/g, "")}|${n[1]}/${n[2]}` : "";
    };
    const k = chiave(rif);
    return k ? ATTI.filter((a) => a.norme.some((n) => chiave(n.q) === k)) : [];
  }
  function suggerisci(richiesta, max) {
    const t = piatto(richiesta);
    const daNorma = perNorma(richiesta).map((a) => a.id);
    return ATTI.map((a) => ({ a, p: punti(a, t) + (daNorma.includes(a.id) ? 5 : 0) }))
      .filter((x) => x.p >= (x.a.generico ? 1 : 2))
      .sort((x, y) => y.p - x.p).slice(0, max || 3).map((x) => x.a);
  }

  const dataIt = (iso) => { const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || ""); return m ? `${m[3]}/${m[2]}/${m[1]}` : ""; };
  /* Ultimo giorno utile: il giorno iniziale non si conta (art. 155 c.p.c.). Non proroga
     da solo i festivi: lo segnala, perche' la regola va verificata caso per caso. */
  function scadenza(a, v, oggi) {
    const t = a.termine;
    const m = t && /^(\d{4})-(\d{2})-(\d{2})$/.exec(v[t.campo] || "");
    if (!m || (t.se && !t.se(v))) return null;
    const d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3] + t.giorni));
    const iso = d.toISOString().slice(0, 10);
    return { iso, it: dataIt(iso), giorni: t.giorni, cosa: t.cosa, scaduto: iso < oggi, festivo: d.getUTCDay() === 0 };
  }

  function mancanti(a, v) {
    const c = campi(a);
    return [].concat(c.tuoi, c.atto, c.invio).filter((f) => f[3] && !String(v[f[0]] || "").trim());
  }
  function componi(a, dati, oggi) {
    const c = campi(a);
    const v = {};
    [].concat(c.tuoi, c.atto, c.invio).forEach((f) => {
      let x = String(dati[f[0]] || "").trim();
      if (x && f[2] === "data") x = dataIt(x);
      v[f[0]] = x || (f[3] ? `[${f[1].replace(/\?$/, "").toLowerCase()}]` : "");
    });
    const fem = v.genere === "La sottoscritta";
    const chi = `${fem ? "La sottoscritta" : "Il sottoscritto"} ${v.nome}`;
    const s = { il: chi, f: fem };
    const intest = [v.nome, v.nascita && `${fem ? "nata" : "nato"} a ${v.nascita}`, v.residenza && `residente in ${v.residenza}`,
      a.personale && `${v.qualifica}, in servizio presso ${v.servizio}`, `recapito: ${v.recapito}`].filter(Boolean);
    const all = riga(v.allegati);
    return [...intest, "", "A:", ...riga(v.destinatario), "", `Oggetto: ${a.oggetto(v)}`, "", ...a.testo(v, s), "",
      ...(all.length ? ["Allegati:", ...all.map((x, i) => `${i + 1}. ${x}`), ""] : []),
      `${v.luogo}, ${dataIt(oggi)}`, "", "Firma", "", v.nome].join("\n").replace(/\n{3,}/g, "\n\n");
  }

  /* RTF: lo aprono Word, Pages e LibreOffice, e si crea senza librerie. */
  const TITOLO = /^(CHIEDE|COMUNICA|OSSERVA|FATTO|MOTIVI|PREMESSO CHE|CONSIDERATO CHE)$/;
  function rtf(testo) {
    const e = (s) => s.replace(/[\\{}]/g, "\\$&").replace(/[^\x00-\x7f]/g, (ch) => { const n = ch.charCodeAt(0); return `\\u${n > 32767 ? n - 65536 : n}?`; });
    const corpo = String(testo).split("\n").map((l) =>
      TITOLO.test(l.trim()) ? `\\pard\\qc\\b ${e(l)}\\b0\\par` : /^Oggetto:/.test(l) ? `\\pard\\qj\\b ${e(l)}\\b0\\par` : `\\pard\\qj ${e(l)}\\par`).join("\n");
    return `{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0 Times New Roman;}}\\paperw11906\\paperh16838\\margl1134\\margr1134\\margt1134\\margb1134\\f0\\fs24\\sa60\n${corpo}\n}`;
  }

  const api = { ATTI, trova, campi, suggerisci, perNorma, scadenza, mancanti, componi, rtf, dataIt, TITOLO };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else radice.AttiModelli = api;
})(this);
