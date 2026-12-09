# FYNESTRA: Projektregeln

FYNESTRA ist eine lokal betriebene Finanzanwendung mit FastAPI, SQLite und React.

- Private Finanzdaten, Zugangsdaten und Exporte gehören nicht ins Repository.
- Installationsdaten werden über Umgebungsvariablen und das Unternehmensprofil konfiguriert.
- Migrationen sind die verbindliche Schemaquelle. Bestehende Namen erhalten, neue Felder additiv ergänzen.
- Fachliche Berechnungen müssen auf nachvollziehbaren Daten beruhen; fehlende Werte offen kennzeichnen.
- Änderungen auf den Auftrag begrenzen und vorhandene Schnittstellen erhalten.
- Mit getrennten Testdaten prüfen. Produktive Schreibzugriffe und Versand brauchen ausdrückliche Autorisierung.
- Relevante Tests und Prüfungen ausführen; Ergebnisse und offene Punkte ehrlich dokumentieren.
