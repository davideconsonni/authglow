# Baseline di stima — AuthGlow

Misura quanto tempo è costato ogni tipo di sviluppo, a partire da git e dalle sessioni
OpenCode, e lo rende riusabile come metro per stimare altri progetti.

Apri **`index.html`** nel browser: funziona offline, senza rete. Tieni `index.html` e
`echarts.min.js` nella stessa cartella (la piramide dei costi usa ECharts). Ha tre viste,
**Stima**, **Staffing** e **Statistiche**, più la **Configurazione** in un drawer laterale.

## File

| File | Cosa contiene |
|---|---|
| `index.html` | calcolatore (dati iniziali incorporati) |
| `echarts.min.js` | libreria grafica locale per la piramide dei costi |
| `extract.py` | pipeline di estrazione e calcolo, rilanciabile |
| `stats.json` | tutti i numeri aggregati usati dal report |
| `items.csv` | una riga per (sessione, archetipo) con le ore ripartite |
| `clusters.csv` | una riga per unità di lavoro, con titoli e commit |
| `menu.csv` | la rate card in formato tabellare |

## Come è calcolato

1. **Tempo attivo.** Si prendono i timestamp dei messaggi di ogni sessione OpenCode e si
   spezza il lavoro quando passa più di 10 minuti. Notti, weekend e pause non contano.
2. **Attribuzione.** Ogni commit viene assegnato alla sessione attiva in quel momento
   (±15 minuti). L'83% dei commit cade dentro un blocco; gli altri sono per la maggior parte
   il prototipo di ottobre 2025, precedente alle sessioni tracciate.
3. **Classificazione.** Ogni commit è classificato da file toccati, tipo convenzionale
   (`feat`, `fix`, ...), presenza di nuovi endpoint nei diff e ID di piano (`PERF-`, `VAPT-`, ...).
4. **Ripartizione.** Le ore di una sessione si dividono tra gli archetipi presenti in
   proporzione alle righe cambiate, non al numero di commit.
5. **Unità di lavoro.** Sessioni entro 5 giorni che condividono file, titolo o ID di piano
   vengono fuse: è l'unità usata dal menu.
6. **Riciclo.** Per ogni unità si conta se entro 14 giorni arriva una `fix` sugli stessi file.

## Numeri chiave

- 666 commit, 254 sessioni, **228,5 ore attive** (184,6 con commit, 44 senza).
  La soglia di inattività è 10 minuti: sera, notte e weekend contano, le pause no.
  Con 5 minuti il totale scende a 199 ore, con 30 sale a 270, con 60 a 297.
- 105 unità di lavoro, 38% delle quali ha richiesto riciclo entro 14 giorni.
- **Giornate uomo**: 228,5 h = 38,1 giornate da 6 h = 28,6 da 8 h. I giorni di calendario
  toccati sono 63, con mediana 2,9 h: il lavoro è frammentato, quindi "giorni toccati" e
  "giornate uomo" non coincidono.
- AuthGlow come metro: **0,97 h per endpoint**, **5,1 h per pagina**, **2,7 h per 1.000 righe**,
  **2,7 minuti per test**.

## Il catalogo agentico

La pagina **Stima** è una dashboard densa: KPI commerciali in alto, matrice a sinistra,
conto economico e impostazioni di commessa nel pannello destro sticky.

- **Righe e gruppi liberi**: si aggiungono, rinominano inline, duplicano (`⧉`, con i conteggi,
  per le stime differenziali), eliminano (con Annulla) e riordinano per trascinamento (le righe;
  i gruppi seguono l'ordine del flusso di progetto).
- **Un colore per gruppo**: ogni gruppo ha un colore assegnato automaticamente (indaco, ciano,
  arancio, viola, rosa, verde, marrone, rosso) e mostrato come filo laterale e pallino
  nell'intestazione. Lo stesso colore identifica le attività nello Staffing.
- Ogni gruppo ha un **tipo** — analisi, sviluppo, setup, altro — che decide come entra nella durata.
- L'input è una **matrice**: per ogni attività si contano le unità per taglia.
- **Nota di riga**: l'icona `✎` in fondo alla riga apre un campo libero, anche su più righe, per
  spiegare l'attività a chi la modificherà. L'icona sta accanto al nome e resta accesa quando la nota
  c'è; un popover leggibile la mostra passando sul nome o sulla matita (o col focus da tastiera),
  con il testo su più righe; la nota segue la riga quando la duplichi, finisce nel CSV e nella
  scheda per l'LLM.
- Le ore per taglia restano l'unità del catalogo in Configurazione; nella Stima i totali sono
  in **giornate** (`ore / 6 / maturità × produttività`), così coincidono con lo Staffing.
- La cella dei giorni mostra i **pallini del mix ruoli** (uno per figura, con il colore della
  corsia e il dettaglio nel tooltip); cliccandola si apre il pannello con i sei ruoli, il
  €/giornata del grado e il costo della riga. Cambiando i giorni di un ruolo gli altri si
  ribilanciano: il totale resta quello dell'attività e cambia il costo.
- **Unità di piano: 0,25 giornata.** Righe, attività di progetto, contingency e budget di corsia sono
  tutti multipli di 0,5, così la somma delle parti è sempre uguale al totale mostrato.
- **Tab** e **Shift+Tab** tra le celle, **Invio** scende e sull'ultima riga ne crea una nuova.
- Catalogo predefinito pensato per l'agentic: **funzionalità verticale**, integrazione esterna,
  evolutiva, bug fix, refactor, **test e review**, **hypercare post go-live**, migrazioni dati/ETL,
  upgrade con factory, scaffolding, **contesto per agenti, skill, guardrail, ambienti effimeri**,
  kickoff. Endpoint, pagina e componente non sono più voci predefinite: non servono quando si stima
  per funzionalità.
- L'ordine dei gruppi segue il flusso: **analisi → setup → sviluppo → test e review →
  migrazioni**. Il setup viene prima dello sviluppo perché scaffolding, contesto e ambienti
  esistono prima della prima feature.
- Le ore per taglia sono modificabili in Configurazione, comprese le righe aggiunte a mano.

## Test e review

Gruppo **Test e review**, quattro righe, da contare una per unità — non una per feature:

| Riga | Driver |
|---|---|
| Characterization Test | codice esistente da mettere in sicurezza, 1 per modulo |
| Collaudo automatico dei flussi | flusso critico, 1 per flusso |
| Dati e ambienti di test | dominio o servizio esterno, 1 per dominio |
| Review dei diff a rischio | PR a rischio, 1 per PR |

- **Regola anti-doppio conteggio**: i test di una funzionalità e la lettura del suo diff sono
  già dentro le ore della funzionalità. Queste righe coprono solo ciò che la funzionalità non
  copre: codice preesistente, flussi di sistema, dati, review mirata.
- **Quota di controllo**: test e review / sviluppo. Sotto il **15%** la stima è ottimistica,
  **15–35%** è il range normale, sopra il 35% c'è molto legacy o verifica sproporzionata.
  Il controllo è nella salute della stima.
- Il **QA di progetto** scende al **4%**: copre policy, triage e quality gate, non il volume dei
  test, che ora ha le sue righe.
- La **contingency** sale al **20%** e copre esplicitamente i cicli di correzione; nel baseline il
  52% dei fix tocca feature appena fatte.
- Le soglie sono una regola di progetto, non un dato misurato: servono a impedire che la
  verifica sparisca, non a prevedere il futuro.

## Post go-live

Gruppo **Post go-live** con la riga **Hypercare**: una unità nella taglia che serve, S/M/L/XL =
**5 / 10 / 20 / 30 giorni**. La riga è `fixed`: le taglie sono giorni, non ore, e la durata non
viene divisa per maturità e produttività, perché è supporto calendarizzato e non lavoro di
produzione. Costo e mix ruoli seguono il tipo `altro` (AI engineer). Conta 0 se il contratto non
prevede hypercare.

## Team, gradi e produttività

Team, gradi e disponibilità vivono in **Configurazione**; la Stima mostra solo la maturità e
usa il team come sorgente per costo, licenze e durata minima.

- **Ruoli**: AI engineer, team leader, solution architect, funzionale, PM, AI champion.
  La disponibilità è libera a passi di 0,25 FTE (1 = tempo pieno). `+ squadra` aggiunge 1 TL e
  1 AI engineer; `+ riga team` aggiunge una seconda riga dello stesso ruolo con un grado diverso
  (2 senior + 1 junior).
- **Gradi A–F**: ognuno ha solo un **costo interno €/giornata** (A 750, B 640, C 540, D 440,
  E 350, F 260). Si assegnano ai ruoli in Configurazione e il grado determina il costo, non la
  velocità. Se una figura ha più gradi, il costo della corsia è la media ponderata sugli FTE.
- **Produttività del team**: un unico moltiplicatore (100% = ritmo misurato) in Convenzioni.
- **Maturità agentica**: L4 ×1,00, L3 ×0,75, L2 ×0,55, L1 ×0,35, con override manuale.
  Il moltiplicatore è un'**assunzione**, non una misura: non ci sono prove solide che un team
  agentico consegni più velocemente, quindi non va usato come promessa commerciale.
  Maturità e produttività agiscono sulle **giornate**, non sulla durata: un team L2 impiega
  e costa 1,82 volte tanto.
- **Durata minima**: si calcola dal mix reale dei ruoli e include attività di progetto e contingency.
  Se una figura ha 0 FTE, le sue giornate restano a budget ma non si possono piazzare: la
  criticità nello Staffing dice quale figura manca.

## Staffing

La pagina **Staffing** distribuisce le giornate della stima su un calendario, senza toccare
il conto economico.

- **Durata e inizio** li imposti tu (1–208 settimane, lunedì di partenza). Se non li tocchi,
  la durata parte dal minimo calcolato sui ruoli (marcata `auto`).
- **Unità sempre esplicite**: `gg` per le giornate, `sett` per la durata, `% FTE` solo nei
  riepiloghi. Regola: 1 FTE = 5 gg/settimana, quindi 1 gg = 20% FTE.
- **`80/80 gg` è piazzate/budget, non giorni di calendario**: accanto c'è il carico medio
  (`38%`), cioè effort diviso i giorni del periodo in cui la riga compare. Un PM da 80 gg uomo
  su 42 settimane lavora ~1,9 gg/settimana, non 210. Il carico settimanale si legge nei quadretti:
  FTE complessivo dell'attività in **Attività**, FTE per ruolo in **Figure**.
- **Toolbar**: giornate piazzate, carico medio in %FTE, picco settimanale, criticità.
- **Vista per attività**: il toggle **Righe** (`Figure` / `Attività`) piega le corsie dei ruoli e
  lascia una riga per attività con un **quadretto per settimana**, pieno del colore del gruppo, con
  dentro il FTE complessivo dell'attività (5 gg = 1, mezzo FTE = 0,5). Il tooltip di ogni quadretto
  riporta settimana, giorni e FTE; il tooltip della riga riporta la ripartizione per figura.
  In questa modalità il piano è in
  **sola lettura** (niente click, trascinamento o selezione) e si legge dall'alto. La scelta
  resta memorizzata.
- **Quadretti settimanali in FTE**: ogni settimana lavorata è un quadretto pieno del colore del
  ruolo con dentro il carico in FTE (`1` = settimana piena, `0,5` = mezzo FTE, `2` = due persone);
  il tooltip riporta giorni e FTE. Le settimane vuote restano griglia pulita e la riga attività è
  una linea sottile che copre i periodi lavorati. Niente heatmap e niente legenda.
- **Viste**: **Settimane** è modificabile, **Mesi** è un riepilogo in sola lettura. La vista giorni
  non c'è: la cella settimana è l'unità di pianificazione. In **Mesi** una settimana appartiene
  interamente al mese del suo lunedì (stessa regola delle intestazioni), quindi i totali mensili
  sono la somma delle celle settimanali e nessuna settimana viene spezzata a metà mese.
- **Festività**: le nazionali (con la Pasqua calcolata) e le chiusure aziendali configurabili
  compaiono con un **pallino rosso** sull'intestazione della settimana o del mese; il tooltip
  elenca date e nomi. Solo colore: nessun effetto su capacità, giornate, budget o costo.
- **Collegamento bidirezionale**: `⇄` su una riga della Stima apre la stessa attività nello
  Staffing; `⇄` nello Staffing riporta alla riga della matrice. In entrambi i casi l'attività
  viene centrata ed evidenziata per un istante. Lo stesso avviene cambiando scheda: l'ultima
  attività toccata pulsa nell'altra vista, senza dover usare il pulsante.
- **Righe**: una per attività, con sotto le corsie per ruolo. Ogni attività porta il **colore del
  gruppo** (filo a sinistra, linea dell'intervallo e barra compatta) e mostra `piazzate/budget`
  e una barra; l'intervallo (`S2–S7 · 12 gg`) è nel tooltip. Le righe derivate (PM, QA, UAT,
  documentazione, formazione, contingency) usano il grigio «attività di progetto» e coprono
  l'overhead, così il calendario arriva al totale lavoro.
- **Budget per ruolo in sola lettura**: ogni corsia mostra `piazzate/budget`; il budget si
  definisce nel pannello ruoli della Stima. Così pianificare non cambia il prezzo.
- **Gesti**: click = settimana piena (5 gg), Shift = svuota, **tasto destro = 1 → 2 → 3 → 4 → 5
  giorni** (su una cella vuota parte dall'ultimo valore usato). Trascina da una cella vuota =
  riempie le settimane, da una piena = sposta, Ctrl+trascina = selezione rettangolare, Ctrl+click =
  aggiunge/toglie una cella, Esc = deseleziona. Le giornate sono scritte nella barra quando c'è
  spazio. Spostamento solo orizzontale; se la destinazione è occupata da un giorno non
  selezionato viene bloccato. Durante il trascinamento un badge mostra `+1 sett.` e le celle
  di destinazione si illuminano.
- **Gerarchia visiva**: l'attività ha nome più grande e conteggio attenuato; i ruoli sono
  rientrati sotto una linea guida, con pallino colorato e nome più piccolo.
- **Carico** per colonna (giorni piazzati / capacità), con verde-giallo-rosso; il contatore
  **criticità** elenca settimane oltre capacità, attività fuori budget e giornate di figure
  senza FTE.
- **Proposta**: livella le attività invece di impacchettarle, con allocazioni a scatti di **0,25 FTE**
  (0,25 / 0,5 / 0,75 / 1 …) e blocchi costanti: ogni riga/ruolo prende un FTE dalla griglia per un
  periodo continuo, al massimo due blocchi per chiudere il budget, ultima settimana parziale.
  Analisi → setup → sviluppo → gruppi fuori standard; il rilascio è l'ultima settimana prima
  dell'hypercare, non una quota della durata. Deploy in tre blocchi (walking skeleton, intermedio,
  finale), QA 30% dopo l'analisi e il resto prima del rilascio, UAT nelle 3 settimane prima,
  documentazione 30% dopo l'analisi e il resto in fase avanzata, formazione subito prima
  dell'hypercare, hypercare uniforme nelle ultime settimane. PM e contingency su tutto il progetto.
  Se la capacità non basta avvisa e propone di allungare. Reversibile con Annulla.
- **Salvataggio**: ogni cella è una settimana piena o parziale; al caricamento i valori vengono
  riallineati a 0,25 gg per settimana, così i piani vecchi restano coerenti.
- Le **licenze** sono una per persona, non per FTE: ogni riga della squadra con FTE > 0 occupa
  una licenza intera. I mesi sono interi (`ceil(settimane / 4,33)`, minimo 1) e il costo è
  `persone × mesi × €/mese`. Una persona al 50% paga la licenza intera; nessun prorata.
- Il calendario è a **5 giorni/settimana, senza festivi**: le assenze si coprono spostando i giorni.

## Conto economico

Tre grandezze sempre distinte: **costo interno**, **prezzo al cliente**, **margine**.

| Voce | Costo | Prezzo |
|---|---|---|
| Giornate di lavoro | giornate dell'attività × quota per figura × €/giornata del grado | costo / (1 − margine lavoro) |
| Licenze AI | persone (una per riga con FTE > 0) × mesi interi × €/mese | costo / (1 − margine licenze e consumi) |
| Consumo agenti | quantità × €/unità (run, Mtoken, ora-agente) | costo / (1 − margine licenze e consumi) |
| Trasferte | volte × persone × importo a persona | costo / (1 − margine trasferte) |

- **Consumo agenti**: le licenze pagano i posti, non le esecuzioni. Run in CI, eval notturne e
  refactor lunghi si pagano a consumo; la card nella pagina Stima ha righe libere con quantità,
  unità e €/unità, default a zero. Se resta a zero non cambia nulla.
- **Prezzo di uscita**: campo nella card «Conto economico». Vuoto = prezzo calcolato dai margini.
  Se compilato, il prezzo totale è quello e il margine diventa `prezzo − costo`; le righe restano
  ai margini impostati e una riga **Rettifica prezzo** chiude la differenza (sconto o sovrapprezzo).
- Il costo del lavoro nasce dalle **giornate di effort ripartite per figura**, non dalla
  presenza del team: la durata e il calendario non lo cambiano.
- Il **margine è sul prezzo**, non un ricarico sul costo: 30% significa prezzo = costo / 0,70.
- Margini distinti per linea, da impostare sulla pagina Stima: default **lavoro 30%,
  licenze e consumi 10%, trasferte 0%**. Licenze, consumi e trasferte hanno la loro marginalità,
  più bassa di quella delle ore, e quindi **diluiscono il margine effettivo** del progetto.
- Il pannello mostra per ogni riga costo, margine in euro e in percentuale, e in fondo il
  prezzo del progetto con il margine complessivo. Una barra costo→prezzo rende visibile
  quanto aggiunge il margine; i margini bassi (sotto il 15%) diventano rossi.
- **Quadratura**: costo, prezzo e margine sono arrotondati all'euro *prima* di essere sommati,
  quindi sullo schermo `costo + margine = prezzo` e la somma delle righe è il totale.

## Statistiche

Dashboard di analisi della stima, pensata per il project manager:

- **KPI**: giornate (con overhead e contingency), settimane e date, FTE, costo e prezzo al giorno, margine.
- **Salute della stima**: margine, copertura del piano, contingency, **quota di test e review**, figure mancanti, attività fuori budget, concentrazione delle prime tre attività, con soglie esplicite.
- **Dove va il tempo**: barra 100% e giornate per fase (analisi, setup, sviluppo, attività di progetto, contingency).
- **Costo per grado**: piramide ECharts a fasce continue con **licenze e consumi alla base** (la quota dei consumi è nel sottotitolo), poi i gradi **A–F** verso l'alto; larghezza proporzionale al costo, legenda a fianco con euro, giornate e percentuale. Le trasferte restano fuori da questa vista.
- **Cosa pesa di più**: Pareto delle attività per costo del lavoro, con quota e cumulata; la riga che supera l'80% è marcata.
- **Il team regge?**: FTE, giornate piazzate su budget, costo, quota sul lavoro, occupazione media e picco settimanale per ruolo.
- **Sensibilità**: giornate, costo, prezzo e margine con team L3, L2 o produttività all'80% (licenze, consumi e trasferte invariati).
- **Azioni e rischi**: elenco generato dai semafori, con la correzione suggerita.

La piramide usa **ECharts** (file locale `echarts.min.js`), quindi la cartella va tenuta insieme.

## Attività di progetto

Nel pannello destro della Stima, sotto la card Maturità, **Attività di progetto** rende esplicite
le giornate che prima erano solo percentuali:

- sei voci (PM, QA, UAT, deploy, documentazione, formazione) più la contingency;
  default **PM 12%, QA 4%, UAT 10%, deploy 5%, documentazione 6%, formazione 5%,
  contingency 20%**;
- per ognuna la **percentuale di default** (da Configurazione) e il campo **giornate**;
- il campo vuoto usa la percentuale (placeholder in grigio); un numero è un **override per la
  commessa**, cancellabile con `×`;
- la **contingency** si ricalcola su lavoro + attività di progetto, salvo override;
- la riga finale riconcilia: `attività + progetto + contingency = totale`.

Lo Staffing legge gli stessi budget: la riga Project management, UAT, ecc. ha esattamente le
giornate della card, e il pannello `ruoli` le ripartisce per figura. Il costo segue le giornate
effettive, quindi override e costo restano coerenti.

## Configurazione, salvataggio e backup

In Configurazione c'è solo l'anagrafica e i valori predefiniti; quello che cambia da commessa
a commessa sta nella pagina Stima.

- catalogo: nome, descrizione e ore S/M/L/XL, con aggiunta/duplicazione/eliminazione delle righe;
- **team e disponibilità**: figure attive, grado e FTE (da qui costo, licenze e durata minima);
- percentuali di PM, QA, UAT, deploy, documentazione, formazione (default 12/4/10/5/6/5,
  sovrascrivibili per commessa nella card «Attività di progetto»);
- ore per giornata, soglia di inattività, contingency, produttività del team;
- **gradi A–F**: descrizione e costo interno €/giornata;
- **licenze AI**: €/mese predefinito per persona (poi modificabile per ruolo nella pagina Stima);
- **trasferte predefinite**: voci tipo, applicabili alle trasferte della stima con un pulsante;
- **chiusure aziendali**: intervalli ricorrenti `MM-GG` in aggiunta alle festività nazionali
  (default Ferragosto 14–16 agosto, fine anno 31 dicembre–1 gennaio).

Nella pagina Stima si gestiscono **mix ruoli per attività**, margini, licenze attive
(persone e mesi calcolati, €/mese modificabile, esclusione per ruolo, righe libere), **consumo
agenti** (quantità × €/unità) e trasferte.

Tutto è salvato in `localStorage` alla voce `stima-v8` a ogni modifica, con l'ora dell'ultimo
salvataggio; viene ricordato anche l'ultimo tab aperto (Stima, Staffing o Statistiche) e la
vista dello Staffing (Figure/Attività, Settimane/Mesi). I formati precedenti (`stima-v7`, `v6`, `v5`, `v4`, `v3`) vengono migrati automaticamente:
la migrazione aggiunge i gruppi e le righe nuove senza toccare i conteggi, e porta QA a 4% e
contingency a 20% solo se erano ancora ai vecchi default (10% e 15%).
Il localStorage è legato al browser, non al file: per spostare la configurazione su un altro PC
servono download e upload.

- **Scarica JSON**: catalogo, quantità, team e gradi, margini, licenze, consumi, trasferte, staffing e convenzioni.
- **Carica JSON**: sostituisce la configurazione attiva e ricarica la pagina.
- **Scarica CSV**: matrice compilata, commento di riga e conto economico per Excel.
- **Scarica scheda MD / Carica scheda MD**: giro completo con un LLM, descritto sotto.
- **Ripristina tutto**: cancella le modifiche e torna ai valori predefiniti.

## Scheda per un LLM

Due pulsanti in Configurazione → Backup: **Scarica scheda MD** e **Carica scheda MD**. La scheda è
un file unico da dare a un modello che non conosce l'app; il modello la compila e l'app la rilegge.

Contiene, in quest'ordine:

1. **Prompt** — scritto in seconda persona per il modello: cosa rappresenta una riga, che `c.s/m/l/xl`
   sono le unità e `s/m/l/xl` le ore per unità (giorni per le righe `fixed`), che costo e durata li
   calcola l'app, cosa si può modificare, cosa non toccare (id, campi derivati, piazzamenti),
   vincoli numerici e criteri di sanità (test 15–35% dello sviluppo, contingency 20%, margine ≥ 15%).
2. **Dati leggibili** — contesto (team, gradi, tariffe, margini, overhead, contingency, licenze,
   trasferte, consumi, prezzo), catalogo per gruppo con ore per taglia e conteggi, e le
   **note di riga** in una sezione dedicata.
3. **Blocco JSON finale** — `{ schema: 1, app: "stima", state: {...} }` con tutto il modificabile:
   gruppi, righe (note comprese), overhead e override, gradi, team, margini, prezzo forzato, licenze,
   trasferte, consumi, convenzioni e settimane dello Staffing. È l'unica parte che l'app rilegge.

Regole del giro:

- il modello restituisce solo il blocco JSON; se restituisce l'intero file, l'app prende l'ultimo blocco;
- l'import applica le sezioni presenti e lascia le altre com'erano; gli array (`rows`, `groups`, …)
  sostituiscono il contenuto della sezione;
- prima di applicare compare il **riepilogo**: righe aggiunte/rimosse/modificate, FTE, margini,
  contingency, gruppi;
- i **piazzamenti** dello Staffing non sono nella scheda (settimane, inizio e auto sì): un modello
  non deve poter riscrivere il calendario;
- `schema` diverso da 1 viene rifiutato; un file senza blocco valido non tocca nulla.

Font: **Ubuntu Light** (con fallback di sistema), peso unico, niente grassetto.

Colori: tema chiaro su scala **Radix Slate** (radix-ui.com/colors) con accento **Indigo** e stati
Green/Amber/Red/Cyan; tema scuro grafite caldo. Dati in teal, blu, viola, ambra, ardesia;
niente neon. Il tema si cambia con ◐ e resta memorizzato.

## Rilanciare la misura

```bash
python docs/project/analysis/baseline-estimation/extract.py
```

Opzioni: `--repo <path>` (default: radice del repo), `--db <opencode.db>`,
`--project <parte del path del progetto>`.

Lo script riscrive `stats.json`, i CSV e il blocco dati dentro `index.html`.
Per un'altra applicazione serve che il repo abbia storia git e che le sessioni OpenCode
siano nello stesso database.

## Limiti

- È **tempo di sviluppo assistito**: l'AI scrive, la persona decide e verifica. Non è sforzo umano puro.
- La verifica è **sottorappresentata** nel baseline (6% delle ore attive): il gruppo Test e review
  e la quota 15–35% sono una correzione di progetto, non un dato misurato.
- Non ci sono prove solide che gli agenti accelerino la consegna su codebase già note (METR 2025:
  19% più lenti; il follow-up 2026 non è conclusivo). Per questo il moltiplicatore di maturità
  resta un'assunzione dichiarata, non una promessa.
- Un solo sviluppatore, un solo dominio (identità/OAuth2), un periodo di ~4 mesi tracciati.
- Il lavoro fuori dalle sessioni (lettura, riunioni, pensiero) non è misurato.
- PM, UAT e formazione non esistono in un progetto solo-developer: nel calcolatore sono
  assunzioni modificabili, marcate diversamente dai valori misurati.
- La classificazione è a regole e la fusione in unità è euristica: i valori con pochi campioni
  sono marcati a bassa confidenza.
