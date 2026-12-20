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
| Ausgangsrechnungen | `POST /api/invoices` oder Seite „Rechnungen“ | Umsatz; EÜR erst bei Zahlung |
| Kunden | `POST /api/customers`, `POST /api/customers/import-csv` | Kundenliste, Rechnungsempfänger |
| Fixkosten (Firma, privat) | `POST /api/breakeven/firm-costs/import/preview` und `/commit`, ebenso `priv-costs` | Fixkosten, Break-even |
| Fahrten und Tankbuchungen | `POST /api/fahrten/import/{fahrten|tankbuchungen}/vorschau`, dann ohne `/vorschau` | Fahrtenbuch, Kilometerpauschale |
| Ausgabebelege | `POST /api/expenses/import`, Feld `file`; CSV bis 5 MB; `?commit=false` Vorschau, `?commit=true` Übernahme | Übernommene Zeilen werden Belegtransaktionen mit Quelle `beleg_import` und zählen in Vorsteuer (Kz66), EÜR und Cockpit-Monatsausgaben. Im Cockpit zählen nicht stornierte Ausgaben der Kategorie `BETRIEBSAUSG` (auch bei fehlender Kategorie), netto nach betrieblichem Lieferantenanteil. Sobald solche Belegtransaktionen in einem gültigen Monat des Jahres vorliegen, ersetzt `belegtransaktion` die alte Ausgabentabelle `expense` als Quelle für das ganze Jahr, auch in Monaten ohne Belege; kein Filter auf `beleg_import`. Keine Änderung der Fixkostenplanung |

Die Seite **Daten importieren** in der App (`/import`) zeigt dieselben Formate mit
Beispieldateien zum Herunterladen.

## Ausgangsrechnungen

Mit `PATCH /api/invoices/{invoice_id}/payment-status` und
`{"status": "paid", "paid_on": "2026-01-05"}` wird eine Rechnung mit Zahlungsdatum
als bezahlt markiert. `paid_on` ist optional (Standard: heute), muss JJJJ-MM-TT
entsprechen und darf nicht in der Zukunft liegen. Jeder andere Zahlstatus leert
das Zahlungsdatum. In der EÜR zählen manuelle Rechnungen erst bei Zahlung und im
Zeitraum des Zahlungsdatums. Die UStVA bleibt beim Rechnungsdatum.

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
- Abgelehnt statt geraten: Fremdwährungen, mehrdeutige Beträge wie `1,234` oder `1.234`, falsch gruppierte
  Zahlen und Dateien mit Kategorie-Spalte, aber ohne einen einzigen Ausgang (Beträge ohne
  Vorzeichen).
- Exporte vieler Banken passen direkt, weil gängige Spaltennamen erkannt werden
  (`Buchungstag`, `Buchungsdatum`, `Betrag (€)`, `Auftraggeber/Empfänger`,
  `Begünstigter/Zahlungspflichtiger`, `Buchungstext`, `Amount`, `Payee`, ...).
- Ein `year` in der Abfrage markiert Zeilen außerhalb dieses Jahres; ohne `year` wird nichts
  ausgeschlossen.

## Eigene Rechnungen (Nummernkreis FYR)

Eigene Rechnungen entstehen als Entwurf ohne Nummer und zählen erst nach dem Finalisieren:

| Schritt | Aufruf |
| --- | --- |
| Steuerfälle mit Sperrhinweis | `GET /api/eigene-rechnungen/steuerfaelle` |
| Entwurf anlegen, ändern, löschen | `POST /api/eigene-rechnungen/entwuerfe`, `PUT` bzw. `DELETE .../entwuerfe/{id}` |
| Finalisieren (vergibt `FYR-JJJJ-NNNN`, je Jahr lückenlos) | `POST /api/eigene-rechnungen/entwuerfe/{id}/finalisieren` |
| Liste und Einzelrechnung | `GET /api/eigene-rechnungen`, `GET /api/eigene-rechnungen/{id}` |
| Storno als Gegenbeleg im selben Nummernkreis | `POST /api/eigene-rechnungen/{id}/storno` |
| PDF mit eingebetteter E-Rechnung, XML | `GET .../{id}/pdf`, `GET .../{id}/zugferd.xml` |
| Versand als `.eml`-Entwurf (kein Versand) | `GET .../{id}/versand-vorgaben`, `POST .../{id}/versand-entwurf.eml`, Protokoll `GET .../{id}/versand` |

Steuerfälle: `inland` (je Position 19 % oder 7 %), `igl` (EU-Unternehmen mit USt-IdNr.),
`ausfuhr` (Drittland), `reverse_charge` (im Echtbetrieb gesperrt). EU-Privatkunden (OSS)
sind kein Steuerfall eigener Rechnungen. Einzelpreise haben bis zu vier Nachkommastellen;
jede Zeile wird auf Cent gerundet, die Umsatzsteuer je Satz auf die Gruppensumme.
Im Echtbetrieb (`APP_ENV=live` mit Steuerpaket-Generator) schreibt FYNESTRA jede Änderung nach
`<DATEV_DATA_ROOT>/fynestra/eigene_rechnungen.json`; der Generator bucht daraus Kz 81/86/41/43.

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

### Werbeeinwilligung und Empfängerliste

```csv
email;status;quelle;datum
info@example.com;einwilligung;Anmeldeformular mit Bestätigung;2026-03-01
```

`POST /api/kundenansicht/nachweise/import-csv` (Feld `file`, UTF-8). `status` ist
`einwilligung` oder `widerspruch`; ohne Quelle und Datum wird eine Zeile abgelehnt. Je Adresse
gilt der neueste Nachweis, am selben Tag der Widerspruch. FYNESTRA nimmt keine Einwilligung an:
`GET /api/kundenansicht/brevo-export.csv` enthält nur Adressen mit Einwilligung (die
Bestandskundenausnahme nach § 7 Abs. 3 UWG ist aus Kundendaten nicht belegbar). Der Export wird
nur lokal heruntergeladen, nicht zu Brevo hochgeladen.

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
| Kundenansicht (Land, B2B, PLZ-Umkreis, Produkt, Empfänger) | `GET /api/kundenansicht?land=DE&produkt=...&zentrum_plz=10115&radius_km=50` |

Eine Schnittstelle für KI-Agenten über MCP gibt es noch nicht; ein Agent kann die REST-API
direkt nutzen und sich die Endpunkte aus `openapi.json` holen.

## Ausgabebelege importieren

`POST /api/expenses/import` liest Eingangsrechnungen als Multipart-Datei `file`.
Standardmäßig wird nur geprüft. Mit `?commit=true` werden neue gültige Belege und nötige
Lieferanten gemeinsam in einer Transaktion gespeichert. Fehlerhafte Zeilen blockieren die
übrigen nicht; vorhandene Lieferantenstammdaten bleiben unverändert.

Die CSV darf höchstens 5 MB groß sein (sonst HTTP 413). Unterstützt werden Semikolon,
Komma oder Tabulator und UTF-8 mit/ohne BOM, ersatzweise Windows-1252.

| Spalte | Inhalt |
| --- | --- |
| Datum | Pflicht, TT.MM.JJJJ, TT.MM.JJ oder JJJJ-MM-TT, Jahr 2000 bis 2100 |
| Lieferant | Pflicht; Abgleich ohne Groß-/Kleinschreibung und mit vereinheitlichten Leerzeichen |
| Rechnungsnummer | Pflicht |
| Brutto | Pflicht, positiver Euro-Betrag, höchstens zwei Nachkommastellen |
| USt-Satz | Pflicht, nur 0, 7 oder 19; auch `19%` oder `19,0` |
| Netto | Optional, höchstens 1 Cent Abweichung vom aus Brutto berechneten Netto |
| Beschreibung | Optional |
| Land | Optional, zweistelliger Ländercode; leeres Feld bedeutet DE |
| Währung | Optional, nur EUR oder €; Fremdwährung wird abgelehnt |

Aliasse wie Belegdatum, Rechnungsdatum, Kreditor, Belegnummer, Betrag brutto und
Steuersatz werden erkannt. Beträge wie `1.234,56` oder `1,234.56` sind zulässig;
mehrdeutige Beträge wie `1,234` oder `1.234` werden abgelehnt.

Fehlt die Land-Spalte, gilt das Land des vorhandenen Lieferanten, sonst DE für einen
neuen Lieferanten. Ein leerer Länderwert im Lieferantenstamm gilt als DE. Bei abweichendem
CSV-Land ist die Zeile fehlerhaft: `Land weicht vom Lieferanten ab (CSV X, Lieferant Y)`.

Vorsteuer (Kz66) zählt nur bei deutschem Lieferantenland und deutschem Satz 7 oder 19 Prozent,
unter den bestehenden Regeln für betrieblichen Anteil und Kategorie. Ausland und Satz 0
führen zu keiner deutschen Vorsteuer. Die EÜR berücksichtigt wie bisher Netto multipliziert
mit dem betrieblichen Anteil des Lieferanten. Neue Lieferanten haben den Anteil 1, sind
manuell, einmalig und mit Planpreis 0 angelegt; die Fixkostenplanung bleibt unverändert.

```bash
# Prüfen, ohne Daten zu speichern
curl -F 'file=@ausgabebelege.csv' 'http://localhost:8000/api/expenses/import'

# Neue gültige Zeilen übernehmen; dieselbe Datei wird erneut geprüft
curl -F 'file=@ausgabebelege.csv' 'http://localhost:8000/api/expenses/import?commit=true'
```

Die Antwort enthält `rows` mit `row_no`, `status` (`neu`, `schon vorhanden`, `fehlerhaft`)
und `reason`, dazu `row_count`, `new_count`, `duplicate_count`, `error_count`,
`inserted_count` und `totals` (Netto, Brutto, gebuchte USt der neuen gültigen Zeilen).
`ust_amount` enthält auch ausgewiesene ausländische USt und ist deshalb keine Kz66-Summe.
Dubletten werden über normalisierten Lieferantennamen, Rechnungsnummer, Datum und Brutto
innerhalb der Datei und gegen vorhandene `imp-`-Schlüssel erkannt. Nach der Übernahme bleibt
`status` für die gerade importierten Zeilen `neu`; `inserted_count` bestätigt die Speicherung.


## Jahresendrechner

- `GET /api/jahresendrechner/{jahr}` liefert den gespeicherten Plan oder `null`.
- `PUT /api/jahresendrechner/{jahr}` ersetzt den Plan. Der JSON-Body enthält die Eingaben
  des Rechenkerns, optional `materialAktiv` und `vergleich` (ein Eingabestand desselben
  Jahres ohne weitere verschachtelte Vergleiche). Die Oberfläche speichert nach 800 ms
  ohne weitere Änderung. Die serverlose Demo blockiert Schreibzugriffe.
- `GET /api/jahresendrechner/{jahr}/ist` liest vorhandene Grundlagen ohne Änderungen an
  den Quellen. Jedes Feld enthält `wert`, `quelle` und `stand`; nicht ermittelbare Werte
  sind `null`. Die Oberfläche erlaubt eigene Werte und die erneute Übernahme der Quelle.

Zulässige Jahre: 2000 bis 2100. Rechenstand im Frontend: Tarifjahr 2026 für beide Jahre.

## Datensicherung

Die Backend-API ermöglicht passwortgeschützte Downloads und eine geprüfte
Wiederherstellung beim nächsten App-Start. Die Oberfläche muss diese Endpunkte noch
anbinden. Passwörter haben beim Export mindestens 12 Zeichen und werden nicht gespeichert.
Ohne Passwort ist die Sicherung wertlos; Version 1 mit Ablageschlüssel bleibt über die CLI nutzbar.

| Endpunkt | Eingabe und Ergebnis |
| --- | --- |
| `POST /api/datensicherung/export` | JSON `{"passwort": "…"}`; `.fbk`-Download als `application/octet-stream` mit `Content-Disposition: attachment` |
| `POST /api/datensicherung/einspielen` | Multipart-Felder `datei`, `passwort`; Prüfbericht mit `ok`, Abweichungen, Hinweisen, Umgebung, Commit, Schema, Datei-, Tabellen- und Zeilenzahlen |
| `GET /api/datensicherung/status` | `zustand`: `keiner`, `geprueft`, `vorgemerkt` oder `fehlgeschlagen`; Bericht, gegebenenfalls Fehler und `fruehere_staende` |
| `POST /api/datensicherung/vormerken` | JSON `{"bestaetigen": true, "andere_umgebung_erlauben": false, "neueres_schema_erlauben": false}`; erfolgreicher unveränderter Prüfstand erforderlich; ersetzt beim nächsten Start |
| `POST /api/datensicherung/verwerfen` | JSON `{}`; entfernt den Prüfbereich einschließlich Vormerkung und Fehlerstatus |

Jede Route verweigert einen vorhandenen fremden `Origin` mit 403. Zugelassen sind die
konfigurierten lokalen Ursprünge sowie HTTP-/HTTPS-Ursprünge mit `localhost`,
`127.0.0.1` oder `::1` auf beliebigen gültigen Ports. Lokale API-Clients können
ohne `Origin` zugreifen. Die API hat keine Anmeldung; jeder lokale Prozess kann
eine Wiederherstellung vormerken. Deshalb nur auf dem eigenen Rechner betreiben. Schreibende Routen außer dem Multipart-Upload verlangen
`Content-Type: application/json`, sonst 415. Eine gleichzeitig laufende Sicherungsoperation
führt bei schreibenden Routen zu 409; `GET /status` bleibt verfügbar. Ungültige Eingaben und falsche Passwörter führen zu 422; ein zu großer Upload
zu 413 (Standard 4096 MiB, Einstellung `FYNESTRA_BACKUP_UPLOAD_MAX_MB`). Prüfabweichungen
liefern dagegen 200 mit `ok: false` und erlauben keine Vormerkung.

Der Start prüft den vorgemerkten Stand erneut vor der Datenbankinitialisierung. Alte
Daten bleiben unter `.vor-wiederherstellung-*` im Datenordner. Einzelheiten und CLI-Modus:
[Datensicherung](DATENSICHERUNG.md).

## UStVA-Parität

- `GET /api/ustva-paritaet/status`: `generator_eingerichtet` meldet, ob der über
  `STEUERPAKET_GENERATOR_DIR` konfigurierte Generator vollständig vorhanden ist.
- `GET /api/ustva-paritaet/{monat}` (`YYYY-MM`): startet den externen Generator
  und vergleicht ausschließlich `__UVA_GENERATOR__:` mit `übermittelt.kennzahlen`
  des Monats in `fristen.yaml`. Antwort: `monat`, `ergebnis`, `soll_quelle`
  (Stand/Ticket oder null), `kennzahlen` mit `kz`, `soll`, `ist`, `differenz`, `status`.
  `paket_gate_rot` ist true, wenn der Generator mit Exit 2 endet (Prüf-Gate des Pakets rot);
  die Kennzahlen gelten dann trotzdem als gerechnet, andere Exit-Codes ergeben 502.
  Beträge sind Strings oder null. Fehlende Soll-Kennzahlen gelten als 0; nicht
  vom Generator gerechnete Kennzahlen bleiben `nicht_geprueft`. Ohne Sollblock
  lautet das Ergebnis `kein_soll`. Keine FYNESTRA-Steuerberechnung.
  Fehler: 422 ungültiger Monat, 503 nicht eingerichtet, 502 Generator-/Quellfehler,
  504 Zeitgrenze (900 Sekunden). Generatorausgaben erscheinen nie in Fehlerantworten.

Zusätzlich wird die optionale Generatorzeile `__STEUERFAELLE__:` für denselben Monat
angezeigt, ohne eigene Steuerberechnung. `steuerfaelle` enthält eine Liste mit
`bestellung`, `monat`, `kz`, `netto`, `ust`, `brutto`, `land`, `zahltag`,
`zahltag_korrigiert`, `quelle`, `teilsendung` und `nachweis`. Beträge sind exakte
Dezimaltexte oder null; `land`, `zahltag` und `nachweis` sind Texte oder null.
`zahltag_korrigiert` und `teilsendung` sind boolesch; bei `quelle: "pruefstand"`
darf `zahltag_korrigiert` fehlen. Die andere Quelle ist `"automatik"`.
Erlaubte Kennzahlarten: `81`, `86`, `41`, `43`, `AT`, `OSS`, `unklar`, `ohne_satz`,
`unbekannt`. Eine gültige leere Liste bleibt `[]`.
`steuerfaelle_hinweis` ist bei gültigen Fällen null. Fehlt die Zusatzzeile,
lautet der Hinweis `Generator liefert keine Steuerfälle`; bei ungültiger oder
doppelter Zeile `Steuerfälle unlesbar`. In beiden Fällen ist `steuerfaelle` null;
Ergebnis, Kennzahlen und HTTP-Status des Abgleichs bleiben davon unberührt.

## Externer Steuerpaket-Generator

Diese Endpunkte gehören ausschließlich zum Modul `steuerpaket`. Bei abgeschaltetem
Modul ist auch `/api/steuerpaket-generator` gesperrt.

| Methode und Pfad | Wirkung |
| --- | --- |
| `GET /api/steuerpaket-generator/status` | Einrichtung, technische Freigabe und Git-Checkout prüfen |
| `POST /api/steuerpaket-generator/{zeitraum}/probelauf` | Generator mit `--paket-ziel` in einem temporären Ordner ausführen; keine Drive-Ablage, Ordner danach entfernen |
| `POST /api/steuerpaket-generator/{zeitraum}/echtlauf` | Generator ohne `--paket-ziel` starten: Drive-Ablage und Aktualisierung des Finanzgedächtnisses; kein Mailversand, keine ELSTER-Abgabe |

`zeitraum` hat das Format `YYYY-MM` oder `YYYY-QN` (Monat 01 bis 12,
Quartal 1 bis 4). Der Echtlauf verlangt den JSON-Body
`{"bestaetigung": "<zeitraum>"}` mit exakt demselben Zeitraum sowie
`STEUERPAKET_ECHTLAUF_ERLAUBT=true`. Der Generator muss im Git-Hauptcheckout auf
Branch `main` liegen. Verknüpfte Worktrees sind gesperrt. Alle Prüfungen werden
innerhalb der gemeinsamen Sperre unmittelbar vor dem Start wiederholt.

Der Status enthält `generator_eingerichtet`, `echtlauf_erlaubt`,
`generator_branch` (Text oder null), `hauptcheckout`, `echtlauf_moeglich`,
`grund` (Sperrgrund oder null), `lauf_aktiv` (irgendein Generatorlauf hält die
Sperre) und `echtlauf_aktiv`.

Ein echter Lauf läuft zu Ende, auch wenn die Anfrage abbricht (Seite verlassen);
sonst bliebe die Drive-Ablage halb geschrieben. Solange er läuft, wird ein
zweiter echter Lauf mit 409 abgewiesen statt eingereiht.

Läufe liefern `zeitraum`, `art` (`probelauf` oder `echtlauf`), `exit_code`,
`ergebnis` (`ok`, `gate_rot`, `fehler`), `kennzahlen` (Kennzahl auf Dezimaltext
oder null), `ausgabe` (letzte 60 Zeilen mit höchstens 500 Zeichen je Zeile) und
`dauer_s`. Die optionale Maschinenzeile wird ohne Rundung gelesen. Fehlt sie
oder ist sie ungültig, sind die Kennzahlen null.
Exit 2 bedeutet `gate_rot`, auch bei frühem Abbruch ohne Maschinenzeile:
Das Paket ist nicht versandfertig oder der Zeitraum gesperrt.
Andere Exit-Codes ungleich 0 bedeuten `fehler`. Beide Ergebnisse kommen mit
HTTP 200 und Ausgabe, damit der Abbruchgrund sichtbar bleibt.

HTTP-Fehler: 503 bei fehlendem Generator oder ungeeignetem temporären Ziel,
403 bei fehlender technischer Freigabe, 422 bei ungültigem Zeitraum oder falscher
Bestätigung, 409 bei ungeeignetem oder nicht prüfbarem Git-Checkout,
502 bei Startfehler oder unlesbarer Ausgabe, 504 bei überschrittener Zeitgrenze.
Läufe und UStVA-Paritätsabgleiche teilen eine Sperre. Die Zeitgrenze beträgt
900 Sekunden ab Generatorstart, beim echten Lauf 3600 Sekunden. Beim Probelauf wird
auch bei Request-Abbruch die Prozessgruppe beendet, der echte Lauf läuft zu Ende.
Der echte Lauf hält zusätzlich eine Dateisperre im Instanzordner, die der Generator
erbt: Auch nach einem Neustart der API startet kein zweiter echter Lauf, solange er läuft.
Der echte Lauf schreibt seine Ausgabe in `steuerpaket-echtlauf.log` im Instanzordner statt in
eine Pipe; endet die API, läuft er zu Ende, statt mitten in der Drive-Ablage abzubrechen.
Solange diese Sperre belegt ist, antworten Probelauf und UStVA-Paritätsabgleich mit 409.
Bekannte Grenze: Der echte Lauf trägt keinen Drive-Verweis in den Paketverlauf ein; der
Knopf „Drive“ der Karte bleibt deshalb ohne früheren Verweis inaktiv.
