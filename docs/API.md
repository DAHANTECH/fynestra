# FYNESTRA per API befüllen

FYNESTRA ist eine lokale App. Alles, was die Oberfläche anzeigt, kommt aus derselben
REST-API, die auch ein Skript oder ein KI-Agent aufrufen kann. Diese Seite beschreibt
die Wege, auf denen eigene Daten hineinkommen.

## API-Beschreibung öffnen

| Betrieb | Interaktive Beschreibung | Maschinenlesbar (OpenAPI) |
|---|---|---|
| Docker (`docker compose up`) | <http://127.0.0.1:8080/api/docs> | <http://127.0.0.1:8080/api/openapi.json> |
| Entwicklung (`uvicorn` auf 8001) | <http://127.0.0.1:8001/api/docs> | <http://127.0.0.1:8001/api/openapi.json> |

Mit `APP_ENV=live` ist die Beschreibung abgeschaltet; die Endpunkte selbst bleiben erreichbar.

**Sicherheit:** Die API hat keine Anmeldung. Sie ist nur für den eigenen Rechner gedacht
(`127.0.0.1`). Den Port nie ins Internet oder ins offene Netz freigeben. Ein Agent, der die
API nutzt, läuft auf demselben Rechner.

## Was wohin gehört

| Daten | Weg | Wirkung im Cockpit |
|---|---|---|
| Bankumsätze | CSV-Import mit Vorschau (unten) | Kontostand, Ein- und Ausgänge je Monat |
| Ausgangsrechnungen | `POST /api/invoices` oder Seite „Rechnungen“ | Umsatz (zählt wie in UStVA und EÜR) |
| Kunden | `POST /api/customers`, `POST /api/customers/import-csv` | Kundenliste, Rechnungsempfänger |
| Fixkosten (Firma, privat) | `POST /api/breakeven/firm-costs/import/preview` und `/commit`, ebenso `priv-costs` | Fixkosten, Break-even |
| Fahrten und Tankbuchungen | `POST /api/fahrten/import/{fahrten|tankbuchungen}/vorschau`, dann ohne `/vorschau` | Fahrtenbuch, Kilometerpauschale |
| Ausgabebelege | noch kein allgemeiner Import | – |

Die Seite **Daten importieren** in der App (`/import`) zeigt dieselben Formate mit
Beispieldateien zum Herunterladen.

## Bankumsätze

Zwei Schritte: erst ein Entwurf mit Prüfung, dann die Übernahme. Dubletten (gleiches Datum,
Betrag, Richtung, Gegenpartei, Verwendungszweck) werden erkannt und übersprungen.

```bash
curl -s -F "file=@bankumsaetze.csv" "http://127.0.0.1:8080/api/documents/fyrst-csv/drafts?year=2026"
# Antwort: draft.id, importable_count, duplicate_count, error_count, preview_rows
curl -s -H "Content-Type: application/json" -d '{"confirmed": true}' \
  "http://127.0.0.1:8080/api/documents/fyrst-csv/drafts/<draft.id>/commit"
```

Allgemeines Format (Trennzeichen `;`, `,` oder Tabulator, UTF-8):

```csv
Datum;Betrag;Gegenpartei;Verwendungszweck
02.01.2026;1.250,00;Muster GmbH;Rechnung 2026-001
05.01.2026;-49,90;Beispiel Software AG;Abo Januar
```

- Datum: `TT.MM.JJJJ`, `TT.MM.JJ` oder `JJJJ-MM-TT`.
- Betrag mit Vorzeichen: positiv ist ein Eingang, negativ ein Ausgang. Deutsche (`1.234,56`)
  und englische (`1,234.56`) Schreibweise werden erkannt. Statt einer Betragsspalte gehen
  auch zwei Spalten `Eingang` und `Ausgang` (oder `Haben`/`Soll`, `Credit`/`Debit`), statt
  Vorzeichen eine Kennzeichenspalte `Soll/Haben` (`S`/`H`).
- Abgelehnt statt geraten: Fremdwährungen, mehrdeutige Beträge wie `1,234`, falsch gruppierte
  Zahlen und Dateien mit Kategorie-Spalte, aber ohne einen einzigen Ausgang (Beträge ohne
  Vorzeichen).
- Exporte vieler Banken passen direkt, weil gängige Spaltennamen erkannt werden
  (`Buchungstag`, `Buchungsdatum`, `Betrag (€)`, `Auftraggeber/Empfänger`,
  `Begünstigter/Zahlungspflichtiger`, `Buchungstext`, `Amount`, `Payee`, ...).
- Ein `year` in der Abfrage markiert Zeilen außerhalb dieses Jahres; ohne `year` wird nichts
  ausgeschlossen.

## Ausgangsrechnung anlegen

```bash
curl -s -H "Content-Type: application/json" -d '{
  "customer_id": "<id aus GET /api/customers>",
  "date": "2026-01-15",
  "description": "Webdesign Januar",
  "positions": [{"description": "Webdesign", "quantity": 1, "unit_price_netto": 1500, "ust_rate": 0.19}]
}' http://127.0.0.1:8080/api/invoices
```

`ust_rate` ist ein Anteil (`0.19`, `0.07`, `0`). Die nächste freie Rechnungsnummer liefert
`GET /api/invoices/next-number?year=2026`; sie gehört in `invoice_number`.

## Kunden

```csv
name;email;strasse;plz;ort;land
Muster GmbH;info@example.com;Musterweg 1;10115;Berlin;DE
```

`POST /api/customers/import-csv` (Feld `file`, UTF-8). Gleiche E-Mail aktualisiert einen
vorhandenen Kunden; ohne E-Mail entsteht bei jedem Import ein neuer Eintrag.

## Fixkosten

```csv
Name;Kategorie;Betrag;Vorsteuer;Einmalig
Büromiete;Raum;450,00;nein;nein
Buchhaltungssoftware;Software;29,90;ja;nein
```

Betrag je Monat in Euro. Firma: `preview` (Felder `file`, `target_year` als `24`, `25` oder
`26`) liefert die geprüften Zeilen, `commit` übernimmt sie als JSON (`rows`). Privat: dieselben
Pfade mit `priv-costs`, Spalten `Name;Betrag`.

## Fahrten

```csv
Datum;Start;Ziel;Zweck;km;betrieblich
06.01.2026;Büro;Kunde Muster GmbH;Termin;42,5;ja
```

Erst `.../vorschau` (schreibt nichts), dann derselbe Pfad ohne `/vorschau`. Tankbuchungen:
`Datum;Betrag;Anbieter;Ort`.

## Lesen

| Frage | Endpunkt |
|---|---|
| Kennzahlen eines Jahres | `GET /api/finance-cockpit/summary?year=2026` |
| Rechnungen | `GET /api/invoices?year=2026` |
| Kunden | `GET /api/customers` |

Eine Schnittstelle für KI-Agenten über MCP gibt es noch nicht; ein Agent kann die REST-API
direkt nutzen und sich die Endpunkte aus `openapi.json` holen.
