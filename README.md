# Trading Intelligence — soli dati pubblici filtrati

Questo repository contiene snapshot di ricerca già pubblici e un semplice trasporto amministrativo. Il motore di acquisizione resta nel repository privato. Non sono presenti portafogli, posizioni, credenziali, risposte integrali dei provider o istruzioni per inviare ordini.

URL destinati al lettore web, dopo la pubblicazione effettiva:

L'indice HTML senza JavaScript di GitHub Pages è previsto a `https://erarium-tech.github.io/trading-intelligence-feed/`, con i quattro file JSON allo stesso percorso. La disponibilità deve essere verificata dopo un deploy effettivo.

- [Europa](https://raw.githubusercontent.com/erarium-tech/trading-intelligence-feed/main/europe.json)
- [USA](https://raw.githubusercontent.com/erarium-tech/trading-intelligence-feed/main/usa.json)
- [Quantitativo](https://raw.githubusercontent.com/erarium-tech/trading-intelligence-feed/main/quant.json)
- [Ultima fascia](https://raw.githubusercontent.com/erarium-tech/trading-intelligence-feed/main/latest.json)

`latest.json` contiene soltanto la fascia con `generated_at` più recente: non sostituisce una diversa fascia richiesta dallo scanner.

## Fonte e limiti

Il trasporto legge anonimamente soltanto `europe.json`, `usa.json` e `quant.json` dal sito pubblico Trading Intelligence. Accetta lo schema 1.0 con elenco chiuso di campi, dati `live`, `research_only`, `orders_allowed: false`; rigetta campi extra, date future, modalità dimostrative e valori non finiti. `independently_validated` rimane zero. Gli indicatori con anomalie richiedono riscontro indipendente; le opzioni restano `provider_only_not_executable`.

`generated_at`, `as_of`, `updated_at` e identificativo del run fonte sono conservati. `served_at` e `freshness` del sito sono rimossi, poiché diventerebbero falsi metadati dinamici in un file statico. Il lettore deve ricalcolare l'età dalla vera data di generazione: **oltre 30 minuti il report serve soltanto come contesto storico**, mai come fonte aggiornata della fascia. `data_mode: live` descrive un'acquisizione reale e non una quotazione in tempo reale. Le barre restano giornaliere con precisione `session_date`.

Ogni endpoint riceve un solo tentativo per esecuzione. Un modulo fallito conserva lo snapshot precedente senza bloccare gli altri; il log dichiara il risultato parziale. Nessun timestamp viene rinnovato per mascherare dati vecchi e nessuno snapshot dimostrativo viene pubblicato come reale. I quattro JSON sono inclusi nello stesso commit quando cambiano.

Il workflow pubblico usa esclusivamente il proprio `GITHUB_TOKEN` temporaneo e non richiede PAT, nuove chiavi o accesso al repository privato. La sua pianificazione trasporta dati nelle finestre attorno alle tre fasce; **non è un secondo scanner**. Gli orari dello scanner e del produttore restano invariati. GitHub può ritardare le esecuzioni: la contemporaneità produttore/scanner rimane un limite, e lo scanner deve applicare il fallback v1.4 quando lo snapshot non è ancora aggiornato. In un repository pubblico GitHub può disabilitare le esecuzioni pianificate dopo 60 giorni di inattività.

GitHub Pages viene pubblicato nello stesso workflow, attraverso un job separato con i soli permessi `pages: write` e `id-token: write`. Non si presume che un commit effettuato dal `GITHUB_TOKEN` avvii un altro workflow. Il pacchetto `.pages/`, escluso dal repository, contiene soltanto `europe.json`, `usa.json`, `quant.json`, `latest.json` e `index.html`; nessun sorgente, test o risposta privata viene incluso nel sito.

Una lettura HTTP manuale o un run del mirror non certificano la lettura autonoma nello scanner programmato. Il collaudo autonomo richiede contenuto effettivamente letto e analizzato in quella esecuzione. Nessuna regola v1.4, soglia 85/100 o eccezione SOXL viene modificata.

Il mirror non verifica i diritti di redistribuzione concessi dai provider: trasporta solo l'esportazione pubblica approvata. Non aggiungere serie storiche complete o altri dati senza verificarne le condizioni.

## Collaudo locale

`python -m unittest discover -s tests -v` verifica il filtro con fixture esplicitamente sintetiche. `python mirror.py` legge le tre fonti pubbliche e scrive soltanto i JSON filtrati; non modifica servizi remoti. Per una prova da GitHub usare l'unica azione manuale del workflow `Mirror dei soli JSON pubblici`.

