-- 097 - Modul Belegprüfung, Teil 1 (S4): genau EIN Speicherort je Entscheidung.
--
-- Laufbezogene Gruppen-IDs sind nicht über mehrere Importe hinweg stabil.
-- Derselbe Belegsatz kann unterschiedliche oder widersprüchliche Entscheidungen
-- enthalten. Ein Fingerabdruck über die sortierte Beleg-GUID-Menge identifiziert
-- deshalb den Prüffall unabhängig vom Importlauf.
--
-- Die drei Tabellen haben bewusst verschiedene Rollen und sind keine drei
-- Wahrheiten für denselben Zustand:
--   beleg_pruefung_fall          = die Warteschlange (was ist zu prüfen)
--   beleg_pruefung_entscheidung  = die GELTENDE Entscheidung, PRIMARY KEY auf
--                                  fall_id. Mehr als eine ist strukturell
--                                  unmöglich - das ist der "eine Speicherort".
--   beleg_pruefung_quelle        = Herkunftsprotokoll der einmaligen Übernahme,
--                                  append-only. Es sagt, WOHER ein Stand kam und
--                                  welche Stände einander widersprachen. Es ist
--                                  nie Grundlage einer Ausführung.

CREATE TABLE IF NOT EXISTS beleg_pruefung_fall (
    -- Fingerabdruck über die sortierte Beleg-GUID-Menge (bzw. den fachlichen
    -- Fallschlüssel). Über Läufe und Werkzeuge hinweg stabil.
    id              TEXT PRIMARY KEY,

    -- 'dublette'  = Gruppe mutmasslich gleicher Belege, das Ergebnis steuert ein
    --               Entfernen in DATEV.
    -- 'fachlich'  = inhaltlicher Fall ohne Bezug zu einem Entfernen. Die
    --               Fähigkeit hat heute nur 8766 (Schalter --prüffälle); sie
    --               liegt hier in DERSELBEN Warteschlange, damit nicht wieder
    --               zwei Listen entstehen.
    art             TEXT NOT NULL CHECK (art IN ('dublette', 'fachlich')),

    -- Sortierte JSON-Liste der DATEV-Beleg-GUIDs. Bei 'fachlich' in aller Regel
    -- leer: die Prüffälle aus prüffälle_<monat>.json benennen Belege über
    -- DATEINAMEN, nicht über GUIDs. Das ist kein Mangel dieses Schemas, sondern
    -- der Stand der Quelle, und wird deshalb offen abgebildet statt geraten.
    beleg_ids_json  TEXT NOT NULL,

    -- Dateinamen der zum Fall gehörenden Belege. Einzige Belegreferenz der
    -- fachlichen Fälle, bei Dubletten zusätzlich zur GUID-Liste möglich.
    dateien_json    TEXT NOT NULL DEFAULT '[]',

    -- Frage zum Prüffall. Bei 'fachlich' die passende steuerliche Rückfrage,
    -- bei 'dublette' die Standardfrage. Beide Arten liegen damit in DERSELBEN
    -- Warteschlange und lassen sich gleich bedienen - das ist der Zweck.
    frage           TEXT NOT NULL DEFAULT '',

    -- Die zur Wahl stehenden Antworten in Reihenfolge. Bei fachlichen Fällen je
    -- Fall verschieden (deshalb kann das Ergebnis kein festes Enum sein), bei
    -- Dubletten die vier Standardausgänge. S5 belegt daraus die Tasten 1 bis 5.
    optionen_json   TEXT NOT NULL DEFAULT '[]',

    -- Ein Prüffall kann einen Zeitraum statt eines einzelnen Monats betreffen. Ein einzelner Monatstext könnte das
    -- nicht abbilden, ohne den Bereich in eine Zeichenkette zu quetschen.
    -- Bei Einzelmonat sind beide Werte gleich.
    periode_von     TEXT NOT NULL,
    periode_bis     TEXT NOT NULL,

    -- Warteschlangen-Status. 'konflikt' ist ein eigener Zustand und nicht bloss
    -- 'offen': er sagt, dass hier schon zweimal GEGENSÄTZLICH entschieden wurde
    -- und die Wiedervorlage deshalb Vorrang hat.
    -- 'vertagt' ist ebenfalls eigenständig, damit "weiss ich nicht" nicht als
    -- Falschentscheidung im Bestand landet oder die Schlange blockiert.
    status          TEXT NOT NULL DEFAULT 'offen'
                    CHECK (status IN ('offen', 'entschieden', 'konflikt', 'vertagt')),

    -- 0 = die Belege sind in FYNESTRA nicht (mehr) bekannt, die Entscheidung ist
    -- dokumentiert, aber nicht vollziehbar. Bewusst getrennt vom Status: das ist
    -- eine Aussage über den Datenbestand, nicht über den Entscheidungsstand.
    -- Beide in einen Status zu quetschen würde die eine Dimension verdecken.
    vollziehbar     INTEGER NOT NULL DEFAULT 1 CHECK (vollziehbar IN (0, 1)),

    -- Hat hier schon einmal ein Mensch entschieden? Bleibt 1, auch wenn die
    -- Entscheidung später zurückgenommen wird - deshalb steht der Grabstein hier
    -- und nicht in beleg_pruefung_entscheidung: dort verschwände er genau in dem
    -- Moment, in dem er gebraucht wird, nämlich beim Zurücknehmen.
    --
    -- Ohne ihn könnte ein erneuter Übernahmelauf eine zurückgezogene Entscheidung
    -- wiederbeleben: nach der Rücknahme gäbe es keine Zeile mit
    -- herkunft='fynestra' mehr, der Lauf sähe einen unberührten Fall und schriebe
    -- den alten Stand aus der Quelle zurück - womöglich einen Auftrag zum
    -- Entfernen, den der Mensch gerade verworfen hat.
    von_mensch      INTEGER NOT NULL DEFAULT 0 CHECK (von_mensch IN (0, 1)),

    -- 0 = von dieser Gruppe sind nur die Löschkandidaten bekannt, nicht ihre
    -- vollständige Mitgliedschaft (die älteste Quelldatei führt kein Keeper-Feld).
    -- Ohne dieses Merkmal sähe der Fall später wie eine normale Gruppe aus und
    -- ein Auftrag zum Entfernen gegen die blosse Teilmenge wäre möglich - der
    -- unbekannte Keeper bliebe stehen, obwohl über ihn nie entschieden wurde.
    -- Destruktive Ergebnisse sind auf solchen Fällen deshalb gesperrt.
    gruppe_vollstaendig INTEGER NOT NULL DEFAULT 1
                        CHECK (gruppe_vollstaendig IN (0, 1)),

    -- Warum der Fall im Status 'konflikt' steht. Zwei Ursachen, die sich
    -- unterschiedlich auflösen und deshalb unterschiedlich benannt werden müssen:
    --   'quellen'      = zwei Prüfläufe DESSELBEN Falls widersprechen einander.
    --   'rollenstreit' = ein Beleg bleibt in diesem Fall und soll in einem
    --                    ANDEREN weg; die Auflösung braucht beide Fälle.
    -- Ohne die Unterscheidung stünde in der Oberfläche eine Begründung, die für
    -- die halben Fälle sachlich falsch ist.
    konflikt_grund  TEXT NOT NULL DEFAULT ''
                    CHECK (konflikt_grund IN ('', 'quellen', 'rollenstreit')),

    hinweis         TEXT NOT NULL DEFAULT '',
    erstellt_am     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_beleg_pruefung_fall_status
    ON beleg_pruefung_fall (status, art);

CREATE INDEX IF NOT EXISTS idx_beleg_pruefung_fall_periode
    ON beleg_pruefung_fall (periode_von, periode_bis);


-- Die geltende Entscheidung. PRIMARY KEY auf fall_id ist der Kern dieser
-- Migration: pro Fall kann es höchstens eine Zeile geben. Ein Widerspruch ist
-- damit kein möglicher Datenzustand mehr, sondern muss vorher aufgelöst werden.
CREATE TABLE IF NOT EXISTS beleg_pruefung_entscheidung (
    fall_id             TEXT PRIMARY KEY
                        REFERENCES beleg_pruefung_fall (id) ON DELETE CASCADE,

    -- Die Ergebnisse von 8766, übersetzt in stabile Schlüssel.
    -- 'vertagt' ist neu und im PRD als Ergänzung gegenüber 8766 geführt.
    -- 'sonstiges' fängt die fallspezifischen Antworten der fachlichen Prüffälle
    -- ('Bahnticket - 7%', 'Privat - raus aus der Buchhaltung', ...) sowie den
    -- Ausgang 'Anderer Fall - siehe Nachricht' bei Dubletten. Diese Antworten in
    -- eines der festen Ergebnisse zu pressen würde Steuersemantik raten; der
    -- Klartext steht daneben in antwort_text.
    ergebnis            TEXT NOT NULL
                        CHECK (ergebnis IN ('entfernen', 'alle_behalten',
                                            'komplett_entfernen', 'vertagt',
                                            'sonstiges')),

    -- Die gewählte Option im Wortlaut. Bei 'sonstiges' die einzige Trägerin der
    -- Bedeutung, sonst die Beschriftung, unter der entschieden wurde.
    antwort_text        TEXT NOT NULL DEFAULT '',

    -- Welcher Beleg bleibt. Bei 'entfernen' Pflicht, bei 'sonstiges' möglich
    -- (etwa wenn nur ein Teil der Belege einer Gruppe Dubletten sind).
    behalten_id         TEXT,

    -- Welche Belege sollen weg. JSON-Liste, bei 'alle_behalten' leer.
    -- WICHTIG: das ist ein Vorschlag an DATEV, keine ausgeführte Entfernung.
    -- Diese Tabelle entfernt nichts; die Ausführung ist ein eigener Schritt.
    entfernen_ids_json  TEXT NOT NULL DEFAULT '[]',

    notiz               TEXT NOT NULL DEFAULT '',

    -- Woher die geltende Entscheidung stammt: 'import' (einmalige Übernahme aus
    -- den Ergebnis-JSONs) oder 'fynestra' (hier entschieden).
    herkunft            TEXT NOT NULL DEFAULT 'fynestra'
                        CHECK (herkunft IN ('import', 'fynestra')),

    entschieden_am      TEXT NOT NULL DEFAULT (datetime('now')),

    -- Ohne diesen CHECK könnte ein 'alle_behalten' mit gesetztem behalten_id
    -- entstehen und später als Auftrag zum Entfernen fehlgelesen werden.
    -- 'entfernen' verlangt einen Keeper, 'alle_behalten', 'komplett_entfernen'
    -- und 'vertagt' verbieten ihn, 'sonstiges' lässt beides zu.
    CHECK ((ergebnis = 'entfernen' AND behalten_id IS NOT NULL)
           OR (ergebnis = 'sonstiges')
           OR (ergebnis NOT IN ('entfernen', 'sonstiges') AND behalten_id IS NULL)),

    -- 'sonstiges' ohne Klartext wäre eine leere Entscheidung: das Ergebnis sagt
    -- dann nichts aus und die Bedeutung wäre unwiederbringlich verloren.
    CHECK (ergebnis <> 'sonstiges' OR antwort_text <> ''),

    -- Die Zielmenge muss zum Ergebnis passen, und zwar HIER, nicht nur in der
    -- Route. Der Übernahmelauf schreibt direkt in diese Tabelle und läuft damit
    -- an der Prüfung des Repositories vorbei; ohne die folgenden Regeln könnte er
    -- eine Zeile ablegen, die gültig aussieht und beim späteren Vollzug den
    -- falschen Beleg entfernt.
    --
    -- 'entfernen' braucht mindestens ein Ziel - eine leere Liste wäre ein Auftrag
    -- ohne Wirkung, den der Vollzug als Fehler oder als "nichts tun" deuten müsste.
    CHECK (ergebnis <> 'entfernen' OR json_array_length(entfernen_ids_json) > 0),

    -- 'alle_behalten' und 'vertagt' dürfen keine Ziele tragen. Genau das liefert
    -- die Quelle aber: `löschkandidaten` steht dort auch bei 'Alle behalten' in
    -- der Datei, weil es die Rollenverteilung der Gruppe ist und nicht die
    -- getroffene Entscheidung.
    CHECK (ergebnis NOT IN ('alle_behalten', 'vertagt')
           OR json_array_length(entfernen_ids_json) = 0),

    -- Der bleibende Beleg darf nicht zugleich in der Zielmenge stehen - sonst
    -- wäre er beides und der Vollzug würde ihn entfernen.
    --
    -- Geprüft wird über den JSON-Text statt über json_each: SQLite verbietet
    -- Unterabfragen in einem CHECK. Der Vergleich ist trotzdem exakt, weil die
    -- Liste ausschliesslich DATEV-Beleg-GUIDs enthält (nur A-F, Ziffern und
    -- Bindestriche) - sie können weder ein Anführungszeichen enthalten noch
    -- Teilzeichenkette einer anderen GUID zwischen zwei Anführungszeichen sein.
    CHECK (behalten_id IS NULL
           OR instr(entfernen_ids_json, '"' || behalten_id || '"') = 0)
);


-- Herkunftsprotokoll der einmaligen Übernahme. Append-only, nie Grundlage einer
-- Ausführung. Es beantwortet zwei Fragen, die die Entscheidungstabelle bewusst
-- nicht beantwortet: aus welcher Datei kam ein Stand, und welche Stände standen
-- einander entgegen. Ohne das wäre nach der Übernahme nicht mehr nachvollziehbar,
-- warum ein Fall im Status 'konflikt' steht.
CREATE TABLE IF NOT EXISTS beleg_pruefung_quelle (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    fall_id             TEXT NOT NULL
                        REFERENCES beleg_pruefung_fall (id) ON DELETE CASCADE,

    -- Dateiname der Ergebnis-JSON plus die dort verwendete, lauf-relative
    -- Gruppen-ID. Beides zusammen macht den Stand in der Quelle wiederauffindbar.
    quelldatei          TEXT NOT NULL,
    quell_gruppen_id    TEXT NOT NULL,

    -- Roher Antworttext aus der Quelle, damit die Übersetzung in 'ergebnis'
    -- nachprüfbar bleibt und nicht als stille Annahme verschwindet.
    quell_antwort       TEXT NOT NULL,

    -- Der vollständige Antwortsatz der Quelle. Die Ergebnis-JSONs führen neben
    -- 'antwort' noch 'notiz', 'aktion_erledigt' und 'tausch'. Diese Felder gehen
    -- nicht ins Kernmodell ein, dürfen aber nicht verloren gehen - sonst wäre die
    -- Übernahme nicht mehr gegen die Quelle prüfbar.
    quell_rohdaten_json TEXT NOT NULL DEFAULT '{}',

    ergebnis            TEXT NOT NULL,
    behalten_id         TEXT,
    entfernen_ids_json  TEXT NOT NULL DEFAULT '[]',
    erfasst_am          TEXT NOT NULL DEFAULT (datetime('now')),

    -- Derselbe Stand aus derselben Datei darf nicht zweimal protokolliert
    -- werden; macht den Übernahmelauf wiederholbar, ohne zu verdoppeln.
    UNIQUE (fall_id, quelldatei, quell_gruppen_id)
);

CREATE INDEX IF NOT EXISTS idx_beleg_pruefung_quelle_fall
    ON beleg_pruefung_quelle (fall_id);
