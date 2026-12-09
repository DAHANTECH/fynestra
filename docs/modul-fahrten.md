# Fahrten und Tankbelege

Das Modul `fahrten` importiert Fahrtenberichte und Tankbuchungen als CSV, übernimmt erkannte
Tankabbuchungen aus vorhandenen Bankbewegungen und prüft deren zeitliche und örtliche
Plausibilität. Die Oberfläche zeigt zunächst ungeklärte Tankungen und standardmäßig den Vormonat.

## Fachregeln

**Tankkosten privat:** Tankkosten erzeugen weder Betriebsausgaben noch Vorsteuer. Auch der
Schalter „Betrieblich“ bezeichnet ausschließlich den Bezug zu einer betrieblichen Fahrt.
Bankbewegungen werden nur gelesen. Das Modul schreibt ausschließlich seine eigenen Tabellen
und das Änderungsprotokoll. Es verändert keine bestehende steuerliche Zuordnung einer Bankbewegung.

Die Kilometerpauschale beträgt laut Modulauftrag 0,30 EUR/km. Gezählt werden betriebliche
Fahrten am Abfahrtstag. Die Summe wird je Monat mit `Decimal` und `ROUND_HALF_UP` einmal auf
Cent gerundet. Ohne Fahrten bleiben Kilometer und Pauschale `null`. Die Zulässigkeit der
Pauschalmethode für das konkrete Fahrzeug entscheidet das Modul nicht.

Das Zeitfenster reicht von Abfahrt minus 60 Minuten bis Ankunft plus 60 Minuten.
Nachtfahrten und Vortagsfahrten an Monatsgrenzen zählen mit. Ohne nachgewiesene Zeit und
Strecke gibt es kein OK. Ein vollständiges Ortstoken ab vier Buchstaben oder eine fünfstellige
PLZ muss im Start oder Ziel vorkommen; alternativ kann eine passende Fahrt bestätigt werden.
Eine Bestätigung ersetzt kein fehlendes oder unpassendes Zeitfenster. Sie speichert zusätzlich
den `updated_at`-Stand der Fahrt. Änderungen an der Fahrt entziehen die Bestätigung per Trigger;
beim Löschen setzt das Repository zuvor „erledigt“ zurück, damit die CHECK-Bedingung erhalten bleibt.

Ungeklärt ist jeder Status außer OK sowie eine betriebliche, unerledigte Tankung ohne bestätigte
Fahrt. Eine fehlende Monatsgrundlage ist OFFEN, eine belegte Monatsgrundlage ohne Fahrt am
Kartendatum WIDERSPRUCH. Kilometer seit letzter Tankung zählen vollständige Fahrtenzeilen zwischen
zwei verschiedenen zugeordneten Fahrten, ohne anteilige Strecken zu behaupten. Bei derselben
Fahrt oder fehlender Zuordnung/Zeit bleibt der Wert `null`.

## CSV-Formate

UTF-8 mit oder ohne BOM, Semikolon oder Komma, Kopfzeile erforderlich, höchstens 5 MB.
Groß- und Kleinschreibung der Spaltennamen ist unerheblich. Bei Komma als Trennzeichen müssen
Dezimalkommas in Anführungszeichen stehen. Datumsformat: `TT.MM.JJJJ` oder `JJJJ-MM-TT`.
Uhrzeiten: `H:MM` oder `HH:MM`. Zahlen: Dezimalpunkt oder Dezimalkomma; Tausenderpunkte zusammen
mit Dezimalkomma sind erlaubt, etwa `2.085,75`. Fehlende Angaben werden nicht ergänzt.

Fahrten: Pflichtspalten `datum`, `km`, `betrieblich`; optional `abfahrt`, `ankunft`, `start`, `ziel`,
`zweck`. Kilometer müssen mindestens 0 und kleiner als 5000 sein. `betrieblich` akzeptiert
`ja/nein`, `1/0`, `true/false`, `geschäftlich/betrieblich/privat`.
Aliasse: `Von`, `Nach/Ziel`, `Strecke/Strecke (km)`, `Typ`, `Stopp/Stop/Ende`.
`Start` wird zusammen mit `Von` oder `Stopp/Stop` als Abfahrtszeit erkannt, sonst als Ausgangsort.
Eine Zeile mit `Gesamt` im Datumsfeld wird mit den gültigen Einzelzeilen verglichen;
mehr als 0,05 km Abweichung erzeugen eine Warnung. Sie ersetzt nicht die Monatsberechnung.

**Annahme:** Ein originales Driver’s-Note-CSV-Format ist nicht belegt. Die Aliasse orientieren
sich am beschriebenen XLSX-Export. PDF und XLSX werden in diesem Modulstand nicht eingelesen.

Tankbuchungen: Pflichtspalten `datum`, `betrag`; optional `uhrzeit`, `ort`, `anbieter`, `plz`,
`buchungstag`, `waehrung` (Standard EUR). Positive und negative Beträge werden als positiver
Abfluss gespeichert. Fehlender Ort oder fehlende Uhrzeit verhindern eine unbelegte OK-Aussage.

Bank-CSV: FYRST-Spalten `Buchungsdatum`, `Empfängername/Auftraggeber`, `Verwendungszweck`,
`Betrag in EUR`; oder DATEV-nahe Spalten `Datum/Buchungstag`, `Empfaenger_Auftraggeber`,
`Verwendungszweck`, `Betrag` beziehungsweise `Soll` und `Haben`.
**Annahme für diese CSV-Varianten:** Ein vorzeichenbehafteter Betrag ist bei Abflüssen negativ;
bei getrennten Spalten ist Soll der Abfluss und Haben der Zufluss. Nicht erkannte Tankungen
und Zuflüsse werden als nicht importierbare Zeilen ausgewiesen. Andere Bankformate brauchen
zunächst eine nachgewiesene Spaltenzuordnung. Eine SEPA-Kopfzeile vor `SVWZ+` wird entfernt.
Das Kartendatum mit Uhrzeit aus `DD-MM-YYYYTHH:MM[:SS]` hat Vorrang vor dem Buchungstag.
Das Ortsmuster lautet `Händler//Ort/CC`. Kurze Markennamen allein lösen keine Erkennung aus.

Die Übernahme aus `bank_transaction` verwendet den bestehenden Richtungswert `outflow`
oder den laut Entwurf zulässigen Altwert NULL. Zuflüsse werden ausgeschlossen. Der Monatsfilter
bezieht sich auf das Kartendatum, auch bei späterer Bankbuchung. Höchstens 500 IDs pro Übernahme.

Synthetische Muster: [Fahrten](../apps/api/tests/fixtures/fahrten/fahrten_beispiel.csv) und
[Tankbuchungen](../apps/api/tests/fixtures/fahrten/tankbuchungen_beispiel.csv). Die Oberfläche bietet
dieselben Dateien zum Herunterladen an. Es werden keine Kennzeichen oder Deckblattdaten benötigt.

## Import und Schnittstelle

Alle Endpunkte liegen unter `/api/fahrten`; Abschalten des Moduls sperrt auch Schreibzugriffe.
`POST /import/{fahrten|tankbuchungen}/vorschau` liest nur. Der entsprechende Pfad ohne
`/vorschau` prüft erneut und übernimmt gültige neue Zeilen atomar samt Audit-Einträgen.
Fehlerhafte Zeilen bleiben draußen. Normalisierte Inhalte und die Laufnummer identischer Zeilen
bilden den Importschlüssel: Wiederholungen sind idempotent, doppelte Zeilen bleiben unterscheidbar.
Dateinamen werden nicht als fachliche Daten übernommen; Fehlerantworten enthalten keine Rohwerte.

Weitere Endpunkte: `GET /fahrten`, `/tankbuchungen`, `/abgleich`, `/bank-kandidaten` mit `monat=JJJJ-MM`,
`GET /pauschale?jahr=JJJJ`, `POST /bank-import`, `PATCH /tankbuchungen/{id}` sowie
`DELETE /fahrten/{id}` und `/tankbuchungen/{id}`. Betrieblicher Abschluss erfordert eine
bestätigte Fahrt vom Kartendatum oder Vortag. Unbekannte Patch-Felder werden abgelehnt.
Migration: `109_fahrten_tankbuchungen.sql`; die Nummer 108 war bereits belegt.

## Prüfstand

Die Tests verwenden ausschließlich synthetische Daten und isolierte Datenbanken. Server und
Browser werden gemäß Auftrag nicht gestartet. Eine visuelle Browserprüfung ist daher nicht erfolgt.
Die vor der Umsetzung ausgeführte Leak-Prüfung über `apps docs` meldete bereits 918 Treffer
im bestehenden Bestand. Diese Bereinigung liegt außerhalb der für diesen Auftrag erlaubten Pfade.

Ausgeführte Prüfungen:

- `bash apps/api/scripts/pytest-serial.sh --import-mode=importlib tests/test_fahrten_csv.py tests/test_fahrten_bank.py tests/test_fahrten_abgleich.py tests/test_fahrten_pauschale.py tests/test_fahrten_route.py tests/test_migration_109_fahrten.py tests/test_modul_registry.py -q`: 97 bestanden (76 neue Tests, 21 bestehende Registry-Tests).
- In `apps/web`: `npx vitest run src/pages/fahrten --no-cache`: 6 bestanden.
  Der ausdrücklich verlangte Aufruf ohne Zusatz wurde ebenfalls ausgeführt: alle sechs Tests
  bestanden, anschließend verweigerte die Sandbox den Cache-Schreibzugriff im verknüpften
  `node_modules`. Der Wiederholungslauf ohne Cache endete erfolgreich.
- `npm run build`: TypeScript und Vite erfolgreich; bestehender Hinweis auf veraltete Browserslist-Daten.
- Erweiterte Prüfung von `modulgrenzen.test.ts`, `runtime.test.ts`, `tier.test.ts` und
  `derive.test.ts`: 45 bestanden, 3 fehlgeschlagen. Die drei Fehler in `derive.test.ts`
  erwarten weiterhin exakt 22 Routen, 17 Navigationseinträge und die bisherige Modulliste.
  Mit `fahrten` sind es 23 Routen und 18 Navigationseinträge. Diese Testdatei liegt außerhalb
  des erlaubten Änderungsumfangs und blieb unverändert. Die Gesamtsuite ist damit nicht grün.
- Leak-Prüfer mit der vorgegebenen privaten Wortliste über `apps docs`: 918 Treffer, Exit 1,
  identisch zur Ausgangsmessung. Alle 21 neuen Moduldateien, einschließlich der zwei vom
  Git-Dateifilter ausgeschlossenen CSVs, separat mit demselben Prüfer: 0 Treffer.
- `git diff --check`: erfolgreich. Keine Commits, kein Server, kein Browser, keine produktive Datenbank.

Offen für die Integration: Die vorhandene globale `*.csv`-Regel ignoriert beide Musterdateien.
Sie liegen vollständig im Arbeitsverzeichnis, müssen später aber gezielt mit `git add -f`
aufgenommen werden. `.gitignore` wurde entsprechend der Pfadgrenze nicht geändert.
Die Alt-Leaks und die drei festen Registry-Erwartungen blockieren eine vollständige Abnahme.

Abschluss-Check ausgeführt: Der offene Arbeitsbaum ist durch „nicht committen“ beabsichtigt.
Die gemeldete Abweichung zu `origin/main` (2484 ausgehende, 1389 eingehende Commits) gehört
zum bereits vorhandenen Branchstand; es wurde weder gemergt noch gepusht. Der entfernte
CI-Status war nicht abrufbar. Die lokale Regelprüfung bestand. Diese Meldungen ändern nicht
die oben genannten Testergebnisse und sind kein Nachweis einer vollständigen Abnahme.
