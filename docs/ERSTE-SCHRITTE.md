# Erste Schritte mit FYNESTRA

Mit diesen Schritten füllst du deine eigene Installation und findest dich in den Zahlen zurecht.
Starte FYNESTRA wie in der [README](../README.md) beschrieben und öffne die Startseite.
Bei einer leeren App erscheint dort „Starte hier“. Die Haken zeigen, welche Daten bereits vorhanden sind.
Sie bestätigen keine fachliche Prüfung. Fahrten sind optional und zählen nicht zum Fortschritt.

## 1. Firmenprofil anlegen

Öffne **Einstellungen** (`/settings`) und speichere deinen Firmennamen und deine Angaben.
Danach stehen die Firmendaten für Rechnungen bereit. Der erste Haken erscheint, sobald ein Firmenname gespeichert ist.

## 2. Bankumsätze importieren

Öffne **Daten importieren**, Abschnitt **Bankumsätze** (`/import#bankumsaetze`).
Lade dort `bankumsaetze.csv` herunter, um die Spalten zu sehen. Ersetze die erfundenen Daten durch deine eigenen.
Wähle deine Datei, klicke **Prüfen** und kontrolliere die Vorschau. Erst **Übernehmen** speichert die Buchungen.
Danach zeigt das Finanz-Cockpit Ein- und Ausgänge je Monat.
Wenn du eine Google-Drive-Ablage eingerichtet hast, wird die Originaldatei bereits beim Prüfen dort abgelegt.

## 3. Ausgabebelege importieren

Öffne unter **Daten importieren** den Abschnitt **Ausgabebelege** (`/import#ausgabebelege`).
Die Datei `ausgabebelege.csv` zeigt das benötigte Format. Prüfe deine Datei und übernimm anschließend die gültigen Zeilen.
Danach stehen die Belege als Betriebsausgaben bereit; passende deutsche Umsatzsteuer wird als Vorsteuer berücksichtigt.
Bankumsätze allein ersetzen diese Belege nicht.

## 4. Ausgangsrechnungen und Kunden

Unter **Rechnung erstellen** (`/rechnung-erstellen`) legst du eine Ausgangsrechnung an.
Danach findest du die Rechnung mit Nummer und PDF in FYNESTRA.
Für vorhandene Kunden hilft `kunden.csv` unter **Daten importieren**, Abschnitt **Kunden** (`/import#kunden`).
Der Link **Zum Kunden-Import** führt zur Übernahme. Danach stehen die Kunden als Rechnungsempfänger bereit.
Dieser Schritt erhält einen Haken, sobald eine Ausgangsrechnung oder ein Kunde vorhanden ist.

## 5. Fixkosten eintragen

Öffne **Break-even** (`/breakeven`) und erfasse die monatlichen Kosten der Firma und bei Bedarf deine privaten Kosten.
Unter **Daten importieren** findest du `fixkosten.csv` als Vorlage für Firmenkosten.
Danach zeigt dir Break-even die erfassten Kosten und den daraus berechneten Bedarf.

## 6. Fahrten erfassen, wenn du sie brauchst

Bei eingeschaltetem Fahrtenmodul öffnest du **Fahrten** (`/fahrten`).
Die Dateien `fahrten.csv` und `tankbuchungen.csv` unter **Daten importieren** zeigen die Formate.
Prüfe deine Datei vor der Übernahme. Danach siehst du die Fahrten und Tankbuchungen;
betriebliche Fahrten bilden die Grundlage für die Kilometerpauschale.

## 7. Erste Sicherung herunterladen

Folge der [Anleitung zur Datensicherung](DATENSICHERUNG.md) und bewahre die Sicherung getrennt von deiner laufenden Installation auf.
FYNESTRA erkennt diesen Schritt nicht automatisch. Setze danach in „Starte hier“ das Kästchen **erledigt**.
Diese Bestätigung und das Ausblenden werden nur in deinem Browser gespeichert.

## Die Anleitung wiederfinden

Unter **Daten importieren** bleibt **Starte hier: Schritt für Schritt** jederzeit aufklappbar.
Mit **Auf der Startseite wieder anzeigen** aktivierst du die Checkliste erneut, solange Pflichtschritte offen sind.
Nach dem ersten Import bleibt eine begonnene Checkliste sichtbar, bis alle Pflichtschritte erledigt sind oder du sie ausblendest.
Für Importe per Skript beschreibt [API.md](API.md) die Schnittstellen und Dateiformate.
