# Mitmachen

Danke für dein Interesse an FYNESTRA.

## Ablauf

1. Issue eröffnen oder ein vorhandenes kommentieren, bevor du Größeres baust.
2. Fork, Feature-Branch, kleine und fachlich abgegrenzte Änderung.
3. Tests ausführen (siehe README) und `git config core.hooksPath .githooks` setzen.
4. Pull Request öffnen. Beim ersten Pull Request bittet dich ein Bot, das
   [Contributor License Agreement](CLA.md) per Kommentar zu bestätigen.

## Warum ein CLA?

FYNESTRA steht unter der AGPL-3.0 und bleibt Open Source. Das CLA erlaubt dem Projekt, Lizenzfragen
zu klären und das Projekt rechtlich zu vertreten, ohne jeden Beitragenden einzeln fragen zu müssen.
Deine Beiträge bleiben unter der AGPL-3.0 verfügbar.

## Regeln

- **Nie echte Daten** in Code, Tests, Issues oder Screenshots: keine echten Namen, IBANs,
  Steuernummern, Belege oder Kontoauszüge. Nutze erfundene Werte (`Beispiel GmbH`, `@example.com`,
  `DE89370400440532013000`).
- Datenwahrheit vor Optik: keine geschätzten oder erfundenen Zahlen in der Anwendung, Unsicheres
  sichtbar kennzeichnen.
- Deutsche Oberfläche mit korrekten Umlauten.
- Kleinste funktionierende Lösung, keine neuen Abhängigkeiten ohne Begründung.
- Datenbankänderungen nur als neue, additive Migration; vorhandene Migrationen nie ändern.

Sicherheitslücken bitte nicht öffentlich melden, siehe [SECURITY.md](SECURITY.md).
