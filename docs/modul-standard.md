# Fynestra Modul-Standard - Module als parallel baubare Einheiten

> Entscheidungs-/Standard-Artefakt. Ziel: mehrere Agenten koennen gleichzeitig an verschiedenen
> Menuepunkten bauen, und Module lassen sich hinzufuegen/entfernen (an-/abschalten), ohne dass sie
> sich gegenseitig blockieren. Gilt fuer NEUE Module; bestehende werden nicht zwangsmigriert.
> Nach `context/ssot.md` zu lesen.

## 1. Warum das geht - Fynestras Ausgangslage (Audit 2026-06-02)

Der haeufigste Blocker fuer parallele Builds ist ein **globaler CSS-Monolith** (eine `components.css`,
in die jedes Modul schreibt -> staendige Merge-Konflikte). **Fynestra hat dieses Problem nicht:**
- Styling laeuft ueber **Tokens** (`apps/web/src/styles/tokens.css`, `theme.css`) + **Inline-/Utility-
  Styles pro Komponente** (`style={{ ... var(--color-*) }}`). Es gibt keine projekteigene geteilte
  CSS-Klassen-Datei, an der zwei Agenten kollidieren.
- Jedes Frontend-Modul ist ein eigener Ordner `apps/web/src/pages/<modul>/` + **eine Zeile** in
  `apps/web/src/app/modules/registry.ts`.
- Backend ist pro Thema getrennt: `apps/api/app/api/routes/<thema>.py` (+ `repositories/`, `services/`).

Damit ist Fynestra fuer parallele Modul-Builds bereits gut aufgestellt. Dieser Standard kodifiziert das,
statt schweres Plugin-Tooling aufzuzwingen.

## 2. Was ein Fynestra-Modul ausmacht

**Frontend:**
```
apps/web/src/pages/<modul>/
  index.tsx          # Default-Export = die Seite (Registry verweist per lazy-import hierauf)
  components/        # modul-interne Komponenten (optional)
apps/web/src/lib/api/<modul>.ts   # React-Query-Hooks + Typen fuer dieses Modul (optional)
```
+ **ein** Registry-Eintrag in `registry.ts` (Route, Label, Icon, navSection, requiredTier, `enabled`, `status`).

**Backend (nur wenn das Modul eigene Endpunkte/Daten braucht):**
```
apps/api/app/api/routes/<modul>.py        # Router (oeffentliche API-Schnittstelle)
apps/api/app/repositories/<modul>_repo.py # read-/write-Logik (optional)
```
+ **eine** Zeile Router-Einbindung in `apps/api/app/main.py`.
+ Schema additiv: neue Migration `apps/api/migrations/NNN_*.sql` (nie bestehende aendern).

**Styling-Regel (Kern fuer Konfliktfreiheit):** ausschliesslich Tokens (`var(--color-*)`) + Inline-/
Utility-Styles im Modul. **Keine** neue geteilte CSS-Klassen-Datei. So schreibt jedes Modul nur in
seine eigenen Dateien.

## 3. Geteilte Schreibflaechen (die einzigen Koordinationspunkte)

| Datei | Konflikt-Risiko | Regel |
|---|---|---|
| `apps/web/src/app/modules/registry.ts` | NIEDRIG | 1 additive Zeile pro Modul, ans Ende der Liste |
| `apps/api/app/main.py` | NIEDRIG | 1 additive `include_router`-Zeile pro Backend-Modul |
| `apps/api/migrations/NNN_*.sql` | KEINER | neue Datei mit fortlaufender Nummer, nie bestehende editieren |
| `context/ssot.md` Modulkarte | NIEDRIG | 1 Tabellenzeile pro Modul |
| geteilte `repositories/`/`services/` | MITTEL | nur anfassen, wenn das Modul es wirklich teilt - sonst eigenes `<modul>_repo.py` |

Alles andere (`pages/<modul>/`, `lib/api/<modul>.ts`, `routes/<modul>.py`) gehoert genau einem Modul -
kein Konflikt.

## 4. Parallel-Build-Protokoll (mehrere Agenten gleichzeitig)

1. Pro Modul/Agent ein eigener Branch: `feature/<modul>-<kurz>` (oder eigener Worktree).
2. Jeder Agent baut NUR in seinen Modul-Dateien + fuegt seine EINE Zeile zu den geteilten additiven
   Dateien (`registry.ts`, `main.py`, Modulkarte) hinzu.
3. Migrations-Nummern vorher kurz abstimmen (oder nach Merge fortlaufend vergeben), damit zwei Module
   nicht dieselbe `NNN` belegen.
4. Merge-Reihenfolge ist beliebig (keine geteilte CSS-Datei). Nach allen Merges: einmal `npm run build`
   (tsc) + `npx vitest run` gemeinsam.
5. Jeder Slice durchlaeuft den `/fynestra-slice`-Loop (Branch -> Build -> Self-Check -> Codex -> Merge).

## 5. Modul an-/abschalten (Plugin-Verhalten)

- **Aktiv/inaktiv:** `enabled: true|false` im Registry-Eintrag (deaktiviert = nicht in Nav, nicht im Routing).
- **Reifegrad:** `status: 'ready'|'stub'|'planned'`. `stub` zeigt `StubPlaceholder` (ehrlicher Hinweis,
  taeuscht keine Reife vor) statt einer Schein-Seite.
- **Entfernen:** Registry-Zeile raus + Modul-Ordner loeschen + ggf. Router-Zeile in `main.py` raus. Da
  alles modul-lokal ist, bleiben keine verwaisten geteilten Stile zurueck.

## 6. Was dieser Standard bewusst NICHT macht

- **Kein `plugin.yaml`-Manifest, kein Plugin-Repository, kein App-uebergreifendes Portieren.** Das ist
  App-Fundament-Vision fuer NEUE Apps - Fynestra ist eine gewachsene Einzel-App; der Overhead lohnt hier
  (noch) nicht. Wenn ein Fynestra-Modul spaeter wirklich in eine andere App soll, kann das Manifest
  nachgezogen werden.
- **Kein Runtime-Plugin-Loading** (Module sind Build-Time-Einheiten via `lazy`-import).
- **Kein Zwangsumbau bestehender Module.** Dieser Standard gilt fuer Neues; Bestehendes bleibt, bis ein
  Slice es ohnehin anfasst.
