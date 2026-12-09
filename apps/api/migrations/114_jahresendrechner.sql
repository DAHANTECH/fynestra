CREATE TABLE jahresendrechner_plan (
    jahr INTEGER PRIMARY KEY,
    daten TEXT NOT NULL,
    aktualisiert_am TEXT NOT NULL DEFAULT (datetime('now'))
);
