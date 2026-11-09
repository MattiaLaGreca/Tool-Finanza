# Finanza Tool 🦔📊

Tool per la gestione finanziaria e contabile, integrato come modulo Python in CecioClaw (`finanza`, alias `finance_tracker`).

## Architettura

- **CSV è la fonte di verità**: Tutti i calcoli avvengono al volo da `transactions.csv`.
- **Nessuna sincronizzazione incrementale**: I comandi leggono sempre il CSV aggiornato, garantendo zero staleness.
- **state.json**: Contiene SOLO dati esterni non derivabili dal CSV, come i valori di mercato degli investimenti (da aggiornare via comando `/update-portfolio`) e l'offset base iniziale.

## Comandi Disponibili

I comandi vengono esposti all'agente CecioClaw tramite la docstring in `tool.py`. I comandi principali supportati sono:
- `balance`: Dashboard rapida (saldo cash, investimenti totali, emergency fund).
- `report`: Analisi completa del portafoglio (P&L, spese per categoria, trend storici).
- `add`: Aggiunge una transazione (`income`, `expense`, `expected`, `invested`).
- `categories`: Mostra le categorie.
- `add-category`: Aggiunge una nuova categoria.
- `confirm`: Conferma una transazione `expected`, con possibilità di sovrascrivere data, importo e descrizione.
- `last`: Mostra le ultime transazioni.
- `remove`: Rimuove una transazione.
- `update-portfolio`: Aggiorna il valore di mercato di un investimento.

---

## 📋 Formato state.json

Lo schema deve essere esattamente questo:

```json
{
  "offset": {
    "base": 0,
    "moneyfarm": 4150
  },
  "resoconti": {
    "saldo_bitpanda_attuale": [
      {"date": "2026-03-01", "value": 1200},
      {"date": "2026-04-01", "value": 1350}
    ]
  }
}
```

### Campi Base:

| Campo | Tipo | Significato | Obbligatorio? |
|-------|------|-------------|---------------|
| offset.base | numero | Liquidità cartacea iniziale (prima del tracking spese). Usata come base per il calcolo del saldo cash. | No, default 0 |
| offset.moneyfarm | numero | Cost basis iniziale di MoneyFarm (investimenti fatti PRIMA di iniziare a tracciare con finance_tracker). Viene **sommato** ai depositi CSV. | No, default 0 |

### Valori di mercato degli investimenti:

Il campo `resoconti.saldo_<piattaforma>_attuale` contiene un array di oggetti `{date, value}`. Il sistema legge l'**ultima voce** dell'array come valore corrente (market value) della piattaforma.

- **Chiave JSON**: `saldo_` + nome_piattaforma_in_minuscolo + `_attuale`
- **Esempio**: `saldo_bitpanda_attuale`, `saldo_moneyfarm_attuale`
- L'array è opzionale: se vuoto o assente, la piattaforma non appare nel Profit & Loss (P&L).
