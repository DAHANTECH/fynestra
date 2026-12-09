# Fynestra - Vollständiger Modulplan

Stand: 2026-05-30 | Verantwortlich: Architektur-Session

---

## Überblick: Was existiert, was fehlt

| # | Modul | Route | Status | Backend-Abhängigkeit |
|---|-------|-------|--------|---------------------|
| 1 | Übersicht | /dashboard | FERTIG | GET /overview (vorhanden) |
| 2 | Lieferanten | /suppliers | FERTIG | GET/POST/PATCH /vendors (vorhanden) |
| 3 | Belege & Matching | /matching | FERTIG | GET/PATCH /transactions (vorhanden) |
| 4 | Kunden | /customers | FEHLT | POST /customers (Migration 008 gestartet) |
| 5 | Belege (Receipts) | /receipts | FEHLT | POST /documents (Migration 008 gestartet) |
| 6 | Kündigen & Sparen | /optimize | FEHLT | Liest /vendors - kein neues Endpoint nötig |
| 7 | Steuern & Abgaben | /taxes | FEHLT | GET /tax-runs (neu) |
| 8 | Steuerrückzahlungen | /refunds | FEHLT | GET /tax-runs (geteilt mit /taxes) |
| 9 | Steuerkalender | /tax-calendar | FEHLT | GET /calendar-events (neu) |
| 10 | Finanzrechner | /calculator | FEHLT | Kein Backend - reine Rechenlogik im Frontend |
| 11 | Steuerpaket | /tax-package | FEHLT | POST /tax-packages (neu) |
| 12 | Jahresabschluss | /year-end | FEHLT | GET /year-end-runs (neu) |

---

## Voraussetzung: Phase 0 - Modul-Registry

**Muss zuerst rein. Blockiert die Parallelisierung.**

Solange `Sidebar.tsx` und `router/index.tsx` hardcodiert sind, müssen alle Agenten dieselben
Dateien anfassen und produzieren Merge-Konflikte.

Nach Phase 0: Ein neues Modul = ein neuer Eintrag in `apps/web/src/app/modules/registry.ts`.
Kein anderer Agent muss `Sidebar.tsx` oder `router/index.tsx` berühren.

Plan bereits vollständig: `docs/ai/phase-0-modul-registry-plan.md`
Geschätzte Zeit: 1-2 Stunden

---

## Modul-Definitionen (was gehört wo rein)

### Modul 1: Übersicht (FERTIG)
**Zweck:** Schnellüberblick - Kosten, KPIs, Systemstatus für das laufende Jahr.

Features (vorhanden):
- Plan-Monatsbetrag (Vendor-basiert, jahresunabhängig)
- Aktive Lieferanten-Anzahl
- IST-Betriebsausgaben aus Buchungen (YTD)
- Offene Buchungen (System-Status)
- Plan-vs-Ist Abweichungs-Kacheln
- Jahresauswahl (oben rechts)

Verbesserungen (nicht in Phase 0):
- KPI-Kacheln als Drilldown-Links zu jeweiligen Modulen

---

### Modul 2: Lieferanten (FERTIG)
**Zweck:** Stammdatenverwaltung aller Ausgabe-Gegenparteien.

Features (vorhanden):
- Tabelle mit Suche + Filter (Name, Kategorie, Status, Rhythmus)
- Plan-Monats-/Jahresbetrag + IST-Jahresbetrag
- Betrieblich/Brutto-Umschalter
- Lieferant anlegen (Formular)
- Inline-Edit Status/Preis
- Vendor-Detail Drawer mit Ausgaben-Liste
- CSV-Export, Drucken
- Tabellen/Diagramm-Ansicht
- Größter Lieferant als Highlight

NICHT hier (Abgrenzung):
- Kündigungs-Workflow gehört in "Kündigen & Sparen"
- Matching-Zuordnung gehört in "Belege & Matching"

---

### Modul 3: Belege & Matching (FERTIG)
**Zweck:** Offene Bankbuchungen Lieferanten zuordnen oder ignorieren.

Features (vorhanden):
- Status-Kacheln (Zugeordnet / Ignoriert / Offen)
- Suchfeld (Gegenpartei, Verwendungszweck)
- Tabellenansicht aller Buchungen mit Zuordnung
- Nachträgliches manuelles Matching (geplant in next-steps P1)

NICHT hier:
- Belegdateien hochladen gehört in "Belege (Receipts)"
- Steuerliche Auswertung der Buchungen gehört in "Steuern & Abgaben"

---

### Modul 4: Kunden
**Zweck:** Kundenstamm und Ausgangsrechnungen verwalten.

Features:
- Kundentabelle mit Suche + Filter (Name, Land, Status, Produkt/Dienstleistung)
- Kundenprofil mit Rechnungshistorie
- Rechnungsstatus (offen / bezahlt / überfällig)
- Umsatz pro Kunde (Jahresansicht)
- Neuen Kunden anlegen
- Rechnung anlegen (manuell)

NICHT hier:
- Steuerliche Auswertung des Umsatzes gehört in "Steuern & Abgaben"
- Matching mit Kontöingang gehört in "Belege & Matching"

Backend-Bedarf: `GET/POST/PATCH /customers`, `GET/POST /invoices`
Migration 008 bereits gestartet.

---

### Modul 5: Belege (Receipts)
**Zweck:** Belegarchiv - Rechnungs-PDFs und Quittungen verwalten.

Features:
- Belegliste mit Suche + Filter (Vendor, Datum, Betrag, Status)
- Beleg hochladen (Upload-Bereich)
- Belegdetail: Vorschau, Metadaten (Rechnungsnummer, Datum, Brutto, MwSt)
- Beleg einem Lieferanten zuordnen
- Belegstatus (erfasst / geprüft / archiviert)
- Export-Liste für Steuerpaket

NICHT hier:
- Matching mit Bankbuchung gehört in "Belege & Matching"
- Eigentliche DATEV-Übergabe gehört in "Steuerpaket"

Backend-Bedarf: `GET/POST/PATCH /documents`
Migration 008 bereits gestartet.

---

### Modul 6: Kündigen & Sparen
**Zweck:** Kostenpotenzial erkennen und Kündigungen verwalten.

Features:
- Einsparpotenzial-Übersicht: Welche Lieferanten kosten zu viel?
- Filter: Kosten über Durchschnitt, Status "aktiv", Rhythmus monatlich
- Spartipps: "Wenn du X kündigst, sparst du Y/Jahr"
- Gesamtersparnispotenzial als KPI-Kachel
- Kündigungsworkflow: Deadline setzen, Erinnerung, Status (geplant / gekündigt)
- Liste ausstehender Kündigungen mit Frist

NICHT hier:
- Vollständige Lieferantenstammdaten gehören in "Lieferanten"
- Steuerliche Auswirkung gehört in "Steuern & Abgaben"

Backend-Bedarf: Liest nur `/vendors` (vorhanden) + `/vendor PATCH` für Kündigungsstatus.
Kein neues Endpoint zwingend nötig - kann als Read-only-Analyse auf Vendor-Daten starten.

---

### Modul 7: Steuern & Abgaben
**Zweck:** Steuerbelastung für das laufende Jahr berechnen und anzeigen.

Features:
- Steuerarten-Übersicht: ESt, GewSt, Soli, KiSt, USt
- Berechnung auf Basis echter Buchungen (IST-Ausgaben, IST-Einnahmen)
- Quartal-Ansicht: Was wurde bisher bezahlt? Was kommt noch?
- USt-Kalkulation: Vorsteuer vs. Umsatzsteuer
- Hinweis: "Berechnung basiert auf verfügbaren Daten" (keine falschen Garantien)
- Jahresauswahl

NICHT hier:
- Steuerfristen/Deadlines gehören in "Steuerkalender"
- Vorauszahlungs-Tracking gehört in "Steuerrückzahlungen"
- Was-Wenn-Szenarien gehören in "Finanzrechner"

Backend-Bedarf: `GET /tax-summary?year=` (neue Berechnung basierend auf Buchungsdaten).
Keine neue Tabelle nötig - Berechnung on-the-fly aus `vendor`, `expense`, `invoice`.

---

### Modul 8: Steuerrückzahlungen
**Zweck:** Vorauszahlungen und erwartete Erstattungen nachverfolgen.

Features:
- Liste der geleisteten Vorauszahlungen (ESt quartalsweise, USt-Voranmeldung monatlich/quartalsweise)
- Datum, Betrag, Steuerart, Status (bezahlt / ausstehend)
- Erwartete Erstattung oder Nachzahlung am Jahresende (Schätzung)
- Jahresübersicht: was wurde insgesamt voraustgezahlt?

Abgrenzung zu "Steuern & Abgaben":
- "Steuern & Abgaben" = Was schulde ich (Berechnung)?
- "Steuerrückzahlungen" = Was habe ich bereits bezahlt / was kommt zurück?

Backend-Bedarf: `GET /tax-payments` (Vorauszahlungs-Tabelle) oder modelliert über `calendar_event` mit Typ `payment`.

---

### Modul 9: Steuerkalender
**Zweck:** Alle Steuerfristen im Überblick.

Features:
- Kalenderansicht oder Listansicht der Fristen
- Fristen-Typen: USt-Voranmeldung, ESt-Vorauszahlung, Jahreserklärungen, GewSt
- Erledigungsstatus (offen / erledigt / verpasst)
- Erinnerungsfunktion (lokale Markierung)
- iCal-Export aller Fristen
- Automatisch befüllte Standardfristen für das ausgewählte Jahr

NICHT hier:
- Zahlungsbeträge gehören in "Steuerrückzahlungen"
- Steuerberechnungen gehören in "Steuern & Abgaben"

Backend-Bedarf: `GET/POST/PATCH /calendar-events` (neue Tabelle `calendar_event`).

---

### Modul 10: Finanzrechner
**Zweck:** Zukunftsplanung und Was-Wenn-Szenarien - KEINE echten Daten.

Features:
- Rücklagenrechner: Wie viel sollte ich monatlich zurücklegen?
  - Eingabe: erwarteter Jahresumsatz, Ausgabenniveau, Steuersatz-Schätzung
  - Ausgabe: Empfohlene monatliche Rücklage
- Steuerziel-Planer: Wie viel spare ich bis zur Steuerzahlung?
  - Eingabe: Vorauszahlungs-Betrag, Monate bis Fälligkeit
  - Ausgabe: monatlicher Sparbedarf
- Budget-Planer: Plan für nächstes Jahr
  - Eingabe: Einnahmen-Ziel, Ausgaben-Kategorien-Budget
  - Ausgabe: monatliche Übersicht

KEIN Backend nötig - reine Berechnungslogik im Frontend.
Kein Schreiben in die Datenbank - dies sind Szenarien, keine Istwerte.

Abgrenzung:
- Kein Anzeigen echter Buchungen (das ist Übersicht / Lieferanten)
- Kein Anzeigen echter Steuerbeträge (das ist Steuern & Abgaben)

---

### Modul 11: Steuerpaket
**Zweck:** Export-Paket für den Steuerberater generieren.

Features:
- Paket-Generator: Zeitraum wählen, Paket bauen
- Inhalt des Pakets: Buchungsliste CSV, Belegliste, Zusammenfassung
- Paket-Status: generiert / heruntergeladen / an Steuerberater übergeben
- Verlauf: alle bisher generierten Pakete
- Google Drive Upload (optional, wenn konfiguriert)
- Download als ZIP

Backend-Bedarf: `POST /tax-packages/generate`, `GET /tax-packages` (Verlauf).
Hintergrundjob: Paket-Generierung als async Task.

---

### Modul 12: Jahresabschluss
**Zweck:** Geführter Workflow zum Abschluss eines Geschäftsjahres.

Features:
- Monatsübersicht-Tabelle: alle 12 Monate mit IST-Ausgaben und IST-Einnahmen
- Vollständigkeits-Check: Sind alle Monate mit Daten belegt?
- Checkliste für den Jahresabschluss (Schritt-für-Schritt):
  - Buchungen vollständig?
  - Alle Belege vorhanden?
  - Steuerpaket generiert?
  - An Steuerberater übergeben?
- Abschluss-Button: Jahr als "abgeschlossen" markieren
- Vergangene Jahresabschlüsse ansehen

Backend-Bedarf: `GET /year-end/summary?year=`, `POST /year-end/close`, `GET /year-end/runs`.

---

## Parallelisierungs-Gruppen

Nach Phase 0 können folgende Gruppen gleichzeitig gebaut werden:

### Gruppe A: Frontend-only (kein neues Backend)
- Modul 6: Kündigen & Sparen (liest /vendors)
- Modul 10: Finanzrechner (reine Rechenlogik)

### Gruppe B: Migration 008 abschließen (bereits gestartet)
- Modul 4: Kunden
- Modul 5: Belege (Receipts)

### Gruppe C: Neue Backend-Endpoints + Frontend
- Modul 9: Steuerkalender (`calendar_event` Tabelle)
- Modul 7: Steuern & Abgaben (Berechnung on-the-fly)
- Modul 8: Steuerrückzahlungen (teilt Tax-Endpoints mit Modul 7)

### Gruppe D: Komplexe Workflows
- Modul 11: Steuerpaket (async Export-Job)
- Modul 12: Jahresabschluss (Workflow + Monatsübersicht)

---

## Geteilte Komponenten (nicht doppelt bauen)

Bereits vorhanden in `apps/web/src/components/`:
- `MetricCard` - KPI-Kacheln
- `DataTable` - Sortierbarer Tabellenkern
- `FilterBar` - Suchfeld + Filter-Chips
- `MonthlyBarChart` - Balkendiagramm

Noch zu bauen (einmal, geteilt):
- `StatusBadge` - Aktiv/Gekündigt/Pausiert/Archiviert
- `EmptyState` - "Noch keine Daten" Zustand
- `UploadDropzone` - Datei-Upload für Belege
- `MonthGrid` - 12-Monats-Rasteransicht (Jahresabschluss + Übersicht)
- `WorkflowChecklist` - Schritt-für-Schritt Checkliste (Jahresabschluss)

---

## Nicht-Redundanz-Regeln

| Problem | Entscheidung |
|---------|-------------|
| Steuerberechnung in Übersicht UND Steuern & Abgaben | Übersicht = nur IST-Ausgaben-Summe. Steuern & Abgaben = volle Steueraufteilung |
| Lieferantenliste in Kündigen & Sparen | Kündigen & Sparen zeigt NUR Lieferanten mit Handlungsbedarf. Vollständige Liste ist immer "Lieferanten" |
| Finanzrechner UND Steuern & Abgaben berechnen Steuern | Finanzrechner = Was-Wenn mit manuellen Eingaben. Steuern = echte Berechnungen auf IST-Daten |
| Belege in "Belege & Matching" UND "Belege (Receipts)" | Matching = Zuordnungs-Workflow für Bankbuchungen. Receipts = Belegdateien hochladen und verwalten |
| Tax-Daten in Steuerrückzahlungen UND Steuern & Abgaben | Abgaben = Was schulde ich (Berechnung). Rückzahlungen = Was habe ich bereits gezahlt (Tracking) |

---

## Ablauf für den Parallelbau

### Schritt 1: Phase 0 umsetzen (einzeln, blockiert alles andere)
```
/plan dann baue Phase 0 Modul-Registry aus docs/ai/phase-0-modul-registry-plan.md
```

### Schritt 2: Modul-Analyse für alle 9 fehlenden Module (parallel, Read-only)
9 Agents gleichzeitig, jeder analysiert eine Sektion aus dem HTML-Monolith
(Prozess: docs/ai/modul-analyse-prozess.md)

### Schritt 3: Parallelbau - je ein Worktree pro Modul
Jeder Agent:
1. Eigener Git-Worktree
2. Backend-Endpoint (falls nötig)
3. Feature-Folder + Page
4. Registrierung via `registry.ts` (ein Eintrag, kein Sidebar-Edit)
5. Self-Check + Commit

### Schritt 4: Codex-Review je Modul nach Fertigstellung
Pflicht laut CLAUDE.md: kein Modul gilt als fertig ohne Codex-Review + Adversarial.
