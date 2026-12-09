# Domain Model

Abgeleitet aus dem HTML-Monolithen (Analyse: 2026-05-28).
Nur Code-Struktur analysiert, keine Finanzdaten.

---

## Kernmodule (aus Navigation und Funktionsnamen)

| Modul | Priorität | Beschreibung |
|-------|-----------|-------------|
| `overview` | Phase 3 | Übersicht, KPIs, Charts |
| `lieferanten` | **Phase 3 - Slice 1** | Vendors, laufende Kosten, Filter, Overrides |
| `steuern` | Phase 4 | ESt, GewSt, Soli, KiSt, USt-Kalkulation |
| `belege` | Phase 4 | Belegverwaltung, Bekannt/Unbekannt, Download |
| `matching` | Phase 4 | Bankabgleich, Zuordnung |
| `kunden` | Phase 4 | Kundenstamm, Rechnungen, Land/Produkt |
| `kalender` | Phase 5 | Steuerfristen, Deadlines |
| `optimize` | Phase 5 | Kündigen & Sparen |
| `ruecklagen` | Phase 5 | Rücklagenrechner |
| `steuerpaket` | Phase 5 | Steuerpaket-Server-Integration |
| `jahresabschluss` | Phase 6 | Jahresabschluss-Workflow |

---

## Entity-Modell (Slice 1: Lieferanten)

### Vendor

```
id          TEXT PRIMARY KEY   -- uuid
name        TEXT NOT NULL      -- Original-Name aus Import
display_name TEXT              -- Optionaler manueller Wert
url         TEXT
category_id TEXT               -- FK -> Category
rhythm      TEXT               -- monatlich | jährlich | einmalig | half
price_netto REAL               -- Netto-Preis lt. Import
price_override REAL            -- Optionaler manueller Wert
rhythm_override TEXT           -- Optionaler manueller Wert
status      TEXT DEFAULT 'active' -- active | cancelled | paused
is_manual   INTEGER DEFAULT 0  -- 1 = manuell angelegt
biz_share   REAL DEFAULT 1.0   -- Anteil Betriebsausgabe (0.0–1.0)
notes       TEXT
created_at  TEXT
updated_at  TEXT
```

### Category

```
id          TEXT PRIMARY KEY
name        TEXT NOT NULL      -- Betriebsausgabe | Privatausgabe | Gemischt | ...
cost_type   TEXT               -- BETRIEBSAUSG | PRIVATAUSG | GEMISCHT
tax_relevant INTEGER DEFAULT 1
sort_order  INTEGER DEFAULT 0
```

### Expense

```
id          TEXT PRIMARY KEY
vendor_id   TEXT               -- FK -> Vendor
amount_netto REAL NOT NULL
amount_brutto REAL
vat_rate    REAL DEFAULT 0.19
date        TEXT NOT NULL      -- ISO 8601
month       INTEGER            -- 1-12
year        INTEGER
category_id TEXT               -- FK -> Category (kann von Vendor abweichen)
is_override INTEGER DEFAULT 0  -- 1 = manuell überschrieben
source      TEXT               -- import | manual
notes       TEXT
created_at  TEXT
```

### Overrides (Hilfstabelle für manuelle Korrekturen)

Statt separate Overrides in localStorage: als Spalten direkt auf Vendor.
Siehe: `price_override`, `rhythm_override`, `display_name`, `status` auf Vendor-Entity.

---

## Vollständiges Entity-Modell (spätere Phasen)

### Receipt / Beleg (Phase 4)

```
id             TEXT PRIMARY KEY
vendor_id      TEXT               -- FK -> Vendor (optional)
expense_id     TEXT               -- FK -> Expense (optional)
filename       TEXT NOT NULL
file_path      TEXT               -- lokaler Pfad, nie in DB gespeichert
bekannt        INTEGER DEFAULT 0  -- ob zugeordnet
confidence     REAL               -- Auto-Match-Konfidenz
date           TEXT
amount         REAL
category_id    TEXT
created_at     TEXT
```

### BankTransaction / Matching (Phase 4)

```
id             TEXT PRIMARY KEY
date           TEXT NOT NULL
description    TEXT
amount         REAL NOT NULL
vendor_id      TEXT               -- FK -> Vendor (nach Matching)
expense_id     TEXT               -- FK -> Expense (nach Matching)
status         TEXT DEFAULT 'unmatched'  -- unmatched | matched | ignored
source         TEXT               -- import-dateiname
created_at     TEXT
```

### Customer / Kunde (Phase 4)

```
id             TEXT PRIMARY KEY
name           TEXT NOT NULL
country        TEXT
product        TEXT
status         TEXT DEFAULT 'active'
sha_gen        TEXT               -- Anonymisierungsgrad für Demo
created_at     TEXT
```

### TaxDeadline / Kalender (Phase 5)

```
id             TEXT PRIMARY KEY
label          TEXT NOT NULL
frist_month    INTEGER
frist_year     INTEGER
frist_date     TEXT
status         TEXT DEFAULT 'open'
notes          TEXT
```

---

## Override-Strategie

Alle Overrides werden als Felder direkt auf der jeweiligen Entity gespeichert.
Kein separates Override-System nötig - einfacher, klarer, weniger Joins.


---

## Payment Cycle / Rhythm Mapping

| Monolith-Wert | Normalisiert | Monatlicher Faktor |
|---------------|-------------|-------------------|
| `monatlich` / `monthly` | `monthly` | 1 |
| `jährlich` / `yearly` / `annual` | `yearly` | 1/12 |
| `half` | `biannual` | 1/6 |
| `einmalig` | `onetime` | 0 |

---

## Slice 1 - Scope (Lieferanten + Übersicht)

**In Scope:**
- Vendor CRUD (inkl. Overrides als Felder)
- Category CRUD (Seed-Kategorien vordefiniert)
- Expense-Liste pro Vendor
- Filter: Jahr, Kategorie, Status, Suchfeld
- Monatliche Kostenberechnung mit Rhythm-Faktor
- Jahressumme und Monatsdurchschnitt (KPIs)

**Explizit nicht in Scope für Slice 1:**
- Belege / Receipts
- Bankabgleich / Matching
- Steuerkalkulation
- CSV-Import
- Kunden
