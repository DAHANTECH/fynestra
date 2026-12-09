# Statische FYNESTRA-Demo

Vom Repository-Stamm aus die Beispieldaten aufnehmen:

```bash
apps/api/.venv/bin/python -B scripts/demo-aufnahme.py
```

Das Skript verwendet ausschließlich Migrationen und `data/demo/seed_v2.sql`.
Es legt eine frische temporäre Datenbank an, setzt `APP_ENV=demo`, deaktiviert
lokale `.env`- und ReportLab-Benutzerkonfigurationen und ruft FastAPI über den
TestClient ohne Port auf. Externe Verbindungen, Unterprozesse und fremde
Datenbanken sind gesperrt. Die temporären Daten werden anschließend entfernt.

Die GET-Aufrufstellen werden aus dem Frontend mit dem vorhandenen
TypeScript-Parser ermittelt. Aufgenommen werden die Jahre 2025 und 2026,
Monate, Quartale sowie die üblichen Filter und Detail-IDs aus dem Seed.
`public/demo-daten/aufnahme.json` dokumentiert erfasste Routen, Fehlerantworten
und Pfade ohne Seed-Datensatz. Es werden keine fehlenden Geschäftsdaten ergänzt.

`index.json` ordnet `GET /pfad?alphabetisch=sortierte&query=parameter` einem
Dateinamen zu. JSON-Dateien enthalten `{ "status": ..., "body": ... }`, damit
auch Backend-Fehler erhalten bleiben. PDFs und XMLs sind direkte Downloads.
Die zwei PDFs stammen aus den synthetischen Seed-Rechnungen; ihre Texte wurden
geprüft und nur diese beiden Dateipfade in `.leak-allow` freigegeben.

## Bauen und prüfen

```bash
cd apps/web
npx vitest run
npm run build
npm run build:demo
```

`build:demo` setzt `VITE_DEMO=1`. Der fertige Ordner `apps/web/dist` kann auf
Cloudflare Pages als statische Seite bereitgestellt werden. `_redirects`
enthält die SPA-Regel. Ein Backend oder Pages Functions werden nicht benötigt.
Nach einer neuen Aufnahme erneut bauen, damit auch die Datei-Links aktuell sind.

Im Demo-Modus werden Schreibaufrufe und Uploads vor jedem Netzwerkzugriff mit
„Demo: nichts gespeichert“ abgewiesen. OAuth ist deaktiviert. Fehlende
GET-Aufnahmen liefern eine klare Meldung, ohne Rückfall auf `/api`.
Anzeigeeinstellungen bleiben nur im Arbeitsspeicher; die Demo liest und
schreibt keinen Local Storage. Das Startjahr ist passend zum Seed 2026.

Ohne Demo-Schalter bleiben API-Aufrufe, Datei-URLs und Browser-Speicherung im
Normalbetrieb. Der Vite-Cache liegt im jeweiligen Worktree, damit gemeinsam
verwendete `node_modules` keine fremden Cache-Schreibzugriffe verursachen.

## Prüfstand

- 89 Testdateien mit 1.279 Tests erfolgreich, einschließlich Demo-Sperren,
  Standardabfragen, Datei-Links, Speicherung und Verhalten im Normalbetrieb.
- 841 aufgezeichnete Antworten, davon 50 Fehlerantworten für im Seed nicht
  verfügbare Ansichten. Neun Routen ohne passende Datensätze beziehungsweise
  mit externem Zugriff sind ausdrücklich nicht aufgezeichnet.
- `npm run build` und `npm run build:demo` erfolgreich.
- Leak-Prüfer für das gesamte Repository mit privater Wortliste: 0 Treffer.
- Fehlender Seed als Fehlerfall geprüft: Abbruch vor Aufnahme, vorhandener Index unverändert.
- Visuelle Browserprüfung nicht möglich: Die Sandbox verweigert das Öffnen
  eines lokalen Vorschau-Ports.
- Keine Veröffentlichung und kein Commit. Die Änderungen bleiben zur Prüfung
  im Arbeitsbaum.

Der Abschluss-Check wurde ausgeführt. Seine offenen Git-Punkte betreffen die
ausdrücklich nicht zu committierenden Änderungen und den vorbestehenden
Branch-Abstand zu `origin/main`. Der externe CI-Status war nicht abrufbar.
Diese Punkte wurden weder durch Commit noch durch Merge verändert.
