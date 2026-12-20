# Einstellungen für den Selbstbetrieb

Betreiberdaten werden lokal konfiguriert und gehören nicht ins Repository. Für UVA-Downloads müssen Firmenname, Steuernummer und Bundesland im geladenen Firmenprofil vollständig sein; ohne konfigurierte Drive-Ziele ist die betreffende Integration deaktiviert. Die Backend-Einstellungen lesen Umgebungsvariablen und die lokale `.env` im Projektverzeichnis.

## Umgebungsvariablen

| Name | Zweck |
| --- | --- |
| `APP_ENV` | Getrennte Datenumgebung auswählen |
| `FYNESTRA_DATA_DIR` | Wurzel für Datenbanken, Belege und lokalen Verschlüsselungsschlüssel |
| `DATEV_DATA_ROOT` | DATEV-Importdaten und Fristenquelle |
| `FYNESTRA_DATEV_ARBEITSLISTE_DIR` | Verzeichnis der DATEV-Arbeitsliste |
| `DATEV_MANIFEST_PFAD` | Belegmanifest; sonst aus dem Arbeitslistenverzeichnis abgeleitet |
| `BUCHHALTUNG_DRIVE_ROOT` | Lokale Wurzel der synchronisierten Buchhaltungsablage |
| `STEUERPAKET_ECHTLAUF_ERLAUBT` | Standard `false`: Echtläufe des externen Generators gesperrt. `true` erlaubt sie nur mit exakter Zeitraum-Bestätigung und Git-Hauptcheckout auf Branch `main`. Echtläufe legen in Google Drive ab und aktualisieren das Finanzgedächtnis; kein Mailversand, keine ELSTER-Abgabe. Probeläufe bleiben ohne diese Freigabe möglich. Voraussetzung: `git` im Pfad der API (die Checkout-Prüfung braucht es; ohne Git bleibt der Echtlauf gesperrt). Die Ausgabe des letzten echten Laufs steht in `steuerpaket-echtlauf.log` im Instanzordner. |
| `STEUERPAKET_DRIVE_ROOT` | Vorrangige Wurzel für Steuerpakete und Übertragungsprotokolle |
| `FYNESTRA_INBOX_DIRS` | Lokale Inbox-Verzeichnisse als JSON-Liste oder durch Doppelpunkt getrennte Pfade |
| `FYNESTRA_PAYOUT_CSV_DIR` | Verzeichnis der monatlichen Zahlungskanal-Exporte |
| `FYNESTRA_RULES_FILE` | Private JSON-Datei mit Betreiberregeln |
| `DATEV_AUTHORITY_FILE` | Private JSON-Liste geprüfter Jahresabschlussdaten; ein gesetzter, nicht lesbarer Pfad meldet einen Konfigurationsfehler |
| `DATEV_ANNUAL_YEARS` | Kommagetrennte vierstellige Jahre für den Jahresabschlussfilter; leer = alle Jahre |
| `FYNESTRA_SHIPMENT_REVIEW_FILE` | Private JSON-Datei geprüfter Versandherkunft; als Umgebungsvariable exportieren |
| `FYNESTRA_FRONTEND_ORIGIN` | Rücksprungziel der Integrationsanmeldung |
| `RECHNUNG_PDF_SKRIPT` | Optionales Python-Skript für das Layout eigener Rechnungen (`--daten <json> --out <ordner>`, genau eine PDF). Ohne Angabe erzeugt FYNESTRA eine schlichte eingebaute PDF. In beiden Fällen wird die E-Rechnung (Factur-X EN 16931) eingebettet und die Datei PDF/A-3-tauglich gemacht. |
| `BACKEND_HOST`, `BACKEND_PORT`, `LOG_LEVEL` | Bindung und Protokollierung des Backends |

Die Regeldatei unterstützt `owner_names`, `stopwords`, `own_domains`, `private_bank_markers`, `other_account_markers` und `de_vat_bank_markers` als Listen von Suchtexten. `issuer_aliases` und `card_merchants` enthalten Suchtext-/Namenspaare; `vendor_countries` enthält Suchtext, Land und Begründung. `vendor_categories` enthält `contains`, `category`, `receipt_status`, `note` und `direction`. Ohne Datei gelten keine Betreiberregeln. Generische Privatmarker für Tankstellen, Krankenkassen und Kfz-Steuer bleiben aktiv; diese bestehende Heuristik behandelt Kraftstoff bei Abrechnung über die Kilometerpauschale als privat. Firmenname und Inhaber aus dem Profil ergänzen automatisch die Matcher-Stoppwörter. Eigene Regeln vor dem Echtbetrieb fachlich prüfen.

Für den Jahresendrechner ergänzt `euer_privat_empfaenger` die privaten Empfänger
als Paare `[Regex, Begründung]`. Die Muster werden ohne Beachtung der Großschreibung
nur im Empfängerfeld geprüft, nicht im Verwendungszweck. Ungültige reguläre Ausdrücke
werden übersprungen. `owner_names` und das Profilfeld `inhaber` ergänzen automatisch
Privatentnahmen; die Namen werden als wörtlicher Text mit flexiblem Leerraum behandelt.
Ohne diese Einstellungen gelten keine empfängerbezogenen Privatregeln.

Beispiel mit ausschließlich erfundenen Namen für `FYNESTRA_RULES_FILE`:

```json
{
  "owner_names": ["Erika Muster"],
  "euer_privat_empfaenger": [
    ["Musterkasse Gesundheit", "Private Krankenversicherung"]
  ]
}
```

Für abgeschlossene Monate verwendet der Jahresendrechner optional
`euer_kanzleiwerte` aus derselben Regeldatei. Jeder Eintrag enthält `jahr`
(Ganzzahl), `bis_monat` (Ganzzahl von 1 bis 12), `ergebnis` (endliche Zahl)
und `quelle` (Text). `ergebnis` ist das kumulierte EÜR-Ergebnis von Januar bis
einschließlich `bis_monat` laut Kanzlei-Auswertung. Das optionale Feld
`nicht_abziehbare_gewst` (endliche Zahl, Standard 0) enthält die darin als Ausgabe
enthaltene Gewerbesteuer, die gemäß § 4 Abs. 5b EStG wieder hinzugerechnet wird.
Nur bereits im Ergebnis abgezogene Gewerbesteuer hier eintragen.

Beispiel mit ausschließlich erfundenen Beträgen und einer erfundenen Quelle:

```json
{
  "euer_kanzleiwerte": [
    {
      "jahr": 2030,
      "bis_monat": 9,
      "ergebnis": 12345.67,
      "nicht_abziehbare_gewst": 890.12,
      "quelle": "Beispielauswertung September"
    }
  ]
}
```

Ungültige Einträge werden ignoriert, insbesondere fehlende Pflichtfelder,
nicht endliche Beträge, Zahlen als Text, boolesche Werte statt Zahlen und Monate
außerhalb von 1 bis 12. Pro Jahr gilt der gültige Eintrag mit dem größten
`bis_monat`; bei gleichem Monat bleibt der erste gültige Eintrag maßgeblich.
`gewinnBisher` ergibt sich aus Kanzleiergebnis plus GewSt-Hinzurechnung plus
Kontoauszug-EÜR der späteren Monate, auf zwei Nachkommastellen gerundet.
Das funktioniert auch ohne spätere Bankumsätze. Der Stand bleibt das letzte
Bankdatum wie bisher; ohne Bankdaten ist er leer. Frühere Bankmonate bleiben mit
`zaehlt: false` und ihrer Summe als `kanzlei.bankVergleich` sichtbar, ihre unklaren
Umsätze zählen nicht zur Gesamtzahl `unklarAnzahl`. Die Belegsicht bleibt unverändert.
Ohne gültigen Eintrag gilt weiterhin die reine Kontoauszugberechnung;
`kanzlei` ist dann `null`, alle Bankmonate haben `zaehlt: true`.

`DATEV_AUTHORITY_FILE` enthält je Eintrag `year`, `file`, `label`, `income`, `expenses`, `result` und `notes`. Nur anhand der Originalunterlagen geprüfte Werte eintragen.

`apps/start-dev.sh` startet standardmäßig `APP_ENV=dev` mit `data/` im Repository.
`FYNESTRA_DATA_DIR` kann einen absoluten Pfad, `~/fynestra-daten` oder einen zum
Repository relativen Pfad enthalten. Node wird im `PATH` gesucht; optional lässt
sich `FYNESTRA_NODE_BIN` setzen. Für `APP_ENV=live` müssen Datenbank und Schlüssel
bereits vorhanden sein. Bestehende Dienste auf den gewählten Ports werden nicht beendet.

Die Drive-Ablage verwendet `<konfigurierter Ordner>/<Jahr>/Steuerpaket/<Land>`.
Beispielsweise ergibt die Wurzel `~/fynestra-daten/Buchhaltung` für ein deutsches
Paket den Unterordner `<Jahr>/Steuerpaket/DE`. Die Pfaderkennung für ältere
Paketkopien verwendet dieselbe neutrale Struktur.

## Firmenprofil (`company_profile`)

| Felder | Zweck |
| --- | --- |
| `company_name`, `inhaber`, `legal_form` | Firma, verantwortliche Person und Rechtsform |
| `strasse`, `plz`, `ort`, `land` | Anschrift |
| `email`, `telefon`, `website`, `logo_path` | Kontakt und Rechnungsdarstellung |
| `iban`, `bic`, `bank_name`, `paypal_me_handle` | Zahlungsdaten; `iban` identifiziert auch das Hauptkonto |
| `st_nr_de`, `ust_idnr`, `finanzamt_nr`, `finanzamt_name`, `bundesland` | Deutsche Steueridentifikation |
| `st_nr_at`, `ust_idnr_at` | Österreichische Steueridentifikation und Rechnungsprüfung |
| `oss_kassenzeichen` | Erkennung der eigenen OSS-Zahlungen |
| `steuerberater_de_name`, `steuerberater_de_email`, `steuerberater_de_anrede` | Deutsche Kanzlei für Pakettexte und Mailentwürfe |
| `steuerberater_at_name`, `steuerberater_at_email`, `steuerberater_at_cc`, `steuerberater_at_anrede` | Österreichische Kanzlei für Pakettexte und Mailentwürfe |
| `invoice_mail_subject_template`, `invoice_mail_body_template`, `invoice_mail_signature` | Rechnungsmail-Vorlagen |
| `datev_email_eingangsrechnung`, `datev_email_ausgangsrechnung`, `datev_email_sonstige` | DATEV-Zieladressen |
| `gewst_hebesatz` | Gewerbesteuer-Hebesatz |
| `ust_rhythm`, `dauerfristverlaengerung_aktiv` | Standardrhythmus und Dauerfristverlängerung für UVA-Fristen |
| `ust_fristen` | Optionale Jahresregeln und bestätigte Einzelverlängerungen, editierbar unter Einstellungen |

Weitere bereits vorhandene Steuerfelder werden nicht über das allgemeine Stammdatenformular geändert: `ust_mode`, `kleinunternehmer_19`, `sondervorauszahlung_betrag`, `oss_aktiv`, `threshold_exceeded_previous_year`, `threshold_exceeded_current_year`, `waiver_active_until`, `oss_pflicht_ab`, `oss_registrierung_datum`, `oss_wirksamkeitsquartal`, `bzst_oss_nr`, `gewst_active`, `skr_variant`, `wirtschaftsjahr_start`, `wirtschaftsjahr_ende` und `gobd_stichtag`. Sie steuern Besteuerung, Meldepflichten, Wirtschaftsjahr und Festschreibung und müssen zum Betrieb passen.

`ust_fristen` wird über GET/PUT `/company-profile` als Objekt mit `jahre` und `fristen` übertragen und in Migration 110 als optionale JSON-Spalte gespeichert. Jahresregeln enthalten `jahr`, `ab_monat` (1, 4, 7 oder 10), `ust_rhythm` (`m`, `q`, `n`) und `dauerfristverlaengerung_aktiv` (0/1). Sie gelten nur für das angegebene Jahr ab dem Startmonat bis zur nächsten Regel. Ohne Eintrag gelten die Standardfelder. Einzelverlängerungen enthalten `periode` (JJJJ-MM oder JJJJ-Q1 bis JJJJ-Q4) und `datum` (ISO-Datum). Es werden keine Betreiberwerte vorbelegt. Vorjahresperioden verwenden ihre eigenen Jahresregeln, auch wenn sie erst im Folgejahr fällig sind.

## Integrations-Einstellungen

Drive-Ordner werden über die bestehenden Integrationen gesetzt: `receipt_upload.upload_target_folder_url`, `receipt_upload.receipt_database_folder_url`, `receipt_upload.local_upload_folder_path`, `receipt_upload.local_receipt_database_path`, `google_drive.local_receipt_inbox_path` und `fyrst_csv.drive_folder_url`. Zugangsdaten für Gmail, Google Drive und weitere Dienste verbleiben verschlüsselt in `service_credential`. Der Testimonial-Import liest die lokale Projekt-`.env`; sein Skript akzeptiert zusätzlich `--env-file`.

Migrationen enthalten keine früheren Betreiberdaten mehr. Bereits installierte Datenbanken behalten ihre lokalen Daten. Migration 015 heißt jetzt `015_account_full.sql`. Ein vorhandener Tracking-Eintrag, der mit `015_account_` beginnt und mit `_full.sql` endet, verhindert eine erneute Ausführung. Frische Datenbanken führen die neue Datei aus.


Produkte für Ausgangsrechnungen stammen ausschließlich aus der Tabelle `product`.
Ohne Katalog bleibt die Freitexteingabe verfügbar. Kundenfilter und Produktzahlen
verwenden die bezahlten Bestellungen aus den Datenbank-Snapshots.

Die optionale Produktversionserkennung verwendet ebenfalls `FYNESTRA_RULES_FILE`:
`customer_versioned_product_terms`, `customer_unversioned_product_terms` und
`customer_accessory_product_terms` sind Listen von Suchtexten ohne Beachtung der
Großschreibung. Zubehör hat Vorrang. `customer_product_version_ranges` enthält
Listen `[Version, erster Monat, letzter Monat]`, beispielsweise
`["V1", "2020-01", "2020-12"]`; Monatsgrenzen sind inklusive, `null` ist offen.
Erlaubt sind die bestehenden Versionen V1 bis V5. Bei überlappenden Zeiträumen
gewinnt der letzte passende Eintrag. Ohne Regeln wird keine Produktversion aus
Namen oder Kaufdaten geraten; manuelle Zuordnungen bleiben erhalten. Die API
liefert die erkannten Produkttypen und Bestellversionen an die Oberfläche.
`testimonial_skip_answer_terms` ergänzt die generischen Ausschlusswörter für
Geschenk- und Adressfragen im Feedbackimport.

`verified_ustva_periods` enthält ausdrücklich geprüfte UStVA-Perioden (z. B. `2030-Q1`). Ohne diesen Eintrag markiert der PDF-Import keine Periode automatisch als vom Inhaber geprüft.

`rc_service_vendors` enthält Suchtexte für zusätzliche Dienstleistungsanbieter. Die zugehörigen Länder werden mit `vendor_countries` konfiguriert. Ohne private Regeln gibt es keine lieferantenspezifischen Ergänzungen.


## Betreiber-Skripte

Die Skripte unter `apps/api/scripts/` verwenden folgende zusätzliche Listen aus
`FYNESTRA_RULES_FILE`; ohne Regeldatei sind sie leer:

- `belegnachlauf_zuordnungen`: Objekte mit eindeutiger `beleg_guid`, `import` und
  `grund`. Für Importe zusätzlich `vendor_hint`, `satz`, `vorsteuer` und `privat`.
  Der Konverter `belegfakten_zu_nachlauf.py` erhält das inklusive Zeitfenster über
  `--start` und `--ende` sowie `--input` und `--output`. Nicht aufgeführte GUIDs
  werden übersprungen; ihre Existenz in der Datenbank wird dabei nicht geprüft.
- `belegnachlauf_private_lieferanten`: reguläre Ausdrücke für Lieferanten, die der
  Nachlaufimport bei Neuanlage mit `biz_share=0` führt, beispielsweise
  `["beispiel privatbedarf", "\\bmuster\\b"]`. Der Vergleich ignoriert Großschreibung;
  ein ungültiger Ausdruck bricht den Import mit Fehlermeldung ab.
  Wortgrenzen werden nur über `\\b` im Ausdruck selbst geprüft.
  Ohne diese Liste wird kein neuer Lieferant anhand seines Namens als privat eingestuft.
- `tax_backfill_gesperrte_jahre`: Ganzzahlige Jahre, beispielsweise `[2033, 2034]`.
  Der Backfill sperrt diese Jahre anhand der gespeicherten `year`-Spalte sowohl
  beim Sammeln als auch beim Schreiben. Ungeklärte Versandherkunft bleibt unabhängig
  vom Jahr gesperrt.

Für vollständige Monatszuordnungen verwendet `belegfakten_zu_nachlauf_monat.py`
weiterhin `--zuordnung` und `--belegfakten`. Die lokale Zuordnungsdatei enthält
Fenster, Kurse, erwartete Anzahlen und Belegentscheidungen. `belegabgleich_monat.py`
liest seine Korrekturmatrix über `--matrix`. Diese Eingabedateien gehören außerhalb
des Repositorys. Datenbankpfade kommen aus den Einstellungen oder aus `--db`.
`import_datev_data_root.py` verwendet `DATEV_DATA_ROOT` oder `--root`.

`pytest-serial.sh` akzeptiert `FYNESTRA_PYTEST_LOCK` für den gemeinsamen Lockpfad
und `FYNESTRA_PYTEST_TIMEOUT` für die maximale Laufzeit in Sekunden (Standard 1800,
Werte bis einschließlich 0 deaktivieren das Limit). Ohne Lockpfad wird das temporäre
Verzeichnis aus `TMPDIR` verwendet, ersatzweise das Systemverzeichnis `/tmp`.

## Cockpit und Klassifikation: zusätzliche Betreiberregeln

Die folgenden Schlüssel stehen ebenfalls in der privaten JSON-Datei unter
`FYNESTRA_RULES_FILE`. Ohne Datei oder ohne diese Schlüssel bleibt das bisherige
Verhalten unverändert. Dieses Beispiel enthält ausschließlich erfundene Suchtexte:

```json
{
  "cockpit_umsatz_quellen": ["woocommerce"],
  "privatabfluss_heuristik": false,
  "privatabfluss_regeln": [
    {"gegenpartei": ["Beispiel Versicherung"]},
    {"gegenpartei": ["Beispiel Verein", "Beispiel Verband"], "zweck": ["Beitrag", "Umlage"]},
    {"zweck": ["Wohnkosten"]}
  ],
  "junk_name_hints": ["Beispiel Sammelname"]
}
```

- `cockpit_umsatz_quellen` begrenzt die Einnahmen für sämtliche berechneten
  Umsatz-, Gewinn- und Monatswerte im Cockpit auf die angegebenen Werte von
  `belegtransaktion.source`. Quellen werden exakt verglichen. Ohne Liste zählen
  weiterhin alle Quellen; eine leere Liste zählt keine Einnahmen. Mit
  `["woocommerce"]` gilt die frühere WooCommerce-Umsatzberechnung einschließlich
  ihrer Realisierungs-, Storno- und Mitgliedschaftsfilter. Betriebsausgaben und
  Bankbewegungen bleiben unverändert. Importierte Jahresabschlüsse behalten wie
  bisher Vorrang bei den effektiven Jahresabschlusswerten.
- `privatabfluss_regeln` ersetzt im Cockpit `private_bank_markers` und die Gehaltsprüfung
  mit dem Inhaber, sobald die Liste mindestens einen Eintrag hat. Ein Objekt
  trifft, wenn jede angegebene Feldliste mindestens einen enthaltenen Suchtext
  trifft: UND zwischen `gegenpartei` und `zweck`, ODER innerhalb einer Liste und
  zwischen Objekten. Leere Objekte, leere Listen und leere Suchtexte treffen
  nichts. Es werden nur ASCII-Großbuchstaben A bis Z kleingeschrieben; Umlaute
  bleiben unverändert. Felder und Suchtexte enden beim ersten Nullzeichen.
- `privatabfluss_heuristik` ist standardmäßig `true`. Nur der JSON-Wert `false`
  schaltet die generischen Privatmarker einschließlich Tankstellen für diese
  Cockpit-Prüfung ab. Ohne `privatabfluss_regeln` bleiben `private_bank_markers`,
  `owner_names` und die Gehaltsprüfung mit dem Inhaber aus dem Firmenprofil aktiv.
  Andere Klassifikationsheuristiken außerhalb des Cockpits bleiben unverändert.
- `junk_name_hints` ergänzt `JUNK_NAME_HINTS` bei der Klassifikation. Enthaltene
  Suchtexte werden ohne Beachtung der Großschreibung gesucht; generische
  Junk-Muster bleiben aktiv. Leere Suchtexte werden ignoriert.

## Externer UStVA-Paritätsabgleich

`STEUERPAKET_GENERATOR_DIR` ist optional und bezeichnet den Generatorordner mit
`venv/bin/python3` und `scripts/steuerpaket_de.py`. Der Abgleich übergibt
`DATEV_DATA_ROOT` und immer `--paket-ziel` in einem frischen temporären Ordner,
der danach entfernt wird. Laufzeitgrenze: 900 Sekunden, ein Lauf je API-Prozess.
Bei eingerichtetem oder ungeklärtem Generatorstatus sperrt die UStVA-Seite
die Exporte des eigenen Rechners. Der Abgleich startet ausschließlich per Knopf.
