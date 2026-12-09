"""Anreicherung von Belegprüfung-Fällen mit Geschäftspartner-Name und Betrag
aus `datev_document_export_row` - rein optisch, keine Schreibgrundlage.

FYNESTRA speichert zu einem Prüffall nur die DATEV-Beleg-GUID, keinen Namen
und keinen Betrag (siehe beleg_pruefung_fall-Schema). Ohne diese Anreicherung
können Zeilen mit gleicher Beleganzahl und Periode optisch identisch sein.
Namen und Beträge helfen, die Fälle voneinander zu unterscheiden.

Quelle ist der DATEV-Belegexport aus der bestehenden Importkette. Ein fehlender
Eintrag bedeutet „GUID in diesem Import nicht gefunden“, nicht „Beleg existiert nicht“.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

import aiosqlite

from app.services.beleg_pruefung import normalisiere_guid
from app.services.datev_root_import import BELEGZEILE_VORRANG_SQL

# 8766 benennt Belege ohne Rechnungsdatum über ihren Herkunft-Dateinamen, der
# mit 'JJJJMMTT_' beginnt. Derselbe Notweg wird hier gegangen, damit die
# Monatszuordnung auch ohne explizites Rechnungsdatum möglich bleibt.
_HERKUNFT_DATUM = re.compile(r'^(\d{8})_')

# Dieselben Grenzen, die `bank_transaction.year` als CHECK trägt (Migration 010).
# Ein syntaktisch gültiges, fachlich unmögliches Datum ist sonst ein stiller
# Umleiter: `fall_monat` nimmt das FRÜHESTE Datum der Gruppe, ein einziger
# Sentinel-Wert wie '0001-01-01' risse den Fall damit aus seinem echten Monat und
# liesse ihn unter einem Phantom-Jahr auftauchen.
_FRUEHESTES_JAHR = 2000
_SPAETESTES_JAHR = 2100


@dataclass(frozen=True)
class BelegAnzeige:
    name: str | None
    betrag: float | None
    # ISO-Datum 'JJJJ-MM-TT' des Belegs (Rechnungsdatum, ersatzweise aus dem
    # Herkunft-Dateinamen). None = für diese GUID ist kein Datum bekannt; der
    # Fall landet dann in der Gruppe "ohne Datum" statt in einem geratenen Monat.
    datum: str | None = None


def _iso_datum(wert: str | None) -> str | None:
    """Nur echte ISO-Daten durchlassen.

    `datev_document_export_row.invoice_date` ist schemaseitig freies TEXT ohne
    CHECK. Jeder Importwert muss deshalb validiert werden. Ein nicht parsbarer
    Wert gilt als "kein Datum"
    - der Fall wird ehrlich zu den undatierten gezählt, statt über `[:7]` einen
    Monat aus Zeichensalat zu schneiden.
    """
    text = (wert or '').strip()
    if len(text) < 10:
        return None
    try:
        gelesen = date.fromisoformat(text[:10])
    except (ValueError, TypeError):
        return None
    return gelesen.isoformat() if _FRUEHESTES_JAHR <= gelesen.year <= _SPAETESTES_JAHR else None


def _datum_aus_herkunft(herkunft: str | None) -> str | None:
    """Datum aus einem Herkunft-Dateinamen 'JJJJMMTT_...' ziehen."""
    if not isinstance(herkunft, str):
        return None
    treffer = _HERKUNFT_DATUM.match(herkunft.strip())
    if not treffer:
        return None
    roh = treffer.group(1)
    try:
        gelesen = date(int(roh[:4]), int(roh[4:6]), int(roh[6:8]))
    except ValueError:
        return None  # acht Ziffern sind noch kein Datum ('20259999_')
    return gelesen.isoformat() if _FRUEHESTES_JAHR <= gelesen.year <= _SPAETESTES_JAHR else None


def fall_monat(beleg_ids: list[str], anzeige: dict[str, BelegAnzeige]) -> str | None:
    """Der Monat 'JJJJ-MM' eines Falls: das FRÜHESTE Belegdatum seiner Gruppe.

    Bei Widerspruchsfällen steht kein zu behaltender Beleg fest. Deshalb wird
    der Monat aus dem frühesten bekannten Datum der gesamten Gruppe abgeleitet.

    None = kein einziger Beleg des Falls hat ein bekanntes Datum.
    """
    daten = []
    for guid in beleg_ids:
        gefunden = anzeige.get(normalisiere_guid(guid))
        if gefunden is not None and gefunden.datum:
            daten.append(gefunden.datum)
    return min(daten)[:7] if daten else None


async def lade_beleg_anzeige(db: aiosqlite.Connection) -> dict[str, BelegAnzeige]:
    """Normalisierte GUID -> Name+Betrag, aus der bereits vorhandenen
    DATEV-Backup-Importkette. Kein Caching - die Tabelle liegt in derselben
    DB, ein zusätzlicher SELECT je Anfrage ist kein spürbarer Zusatzkosten.

    Existiert `datev_document_export_row` (Migration 078) in dieser DB nicht -
    z.B. eine Demo-/Test-DB, die nur bis zur Belegprüfung-Migration 097
    reicht - bleibt die Anreicherung leer statt die Route mit 500 abzubrechen;
    andere Datenbankfehler werden NICHT verschluckt."""
    ergebnis: dict[str, BelegAnzeige] = {}
    try:
        # `raw_json` wird NUR für die Zeilen ohne Rechnungsdatum angefasst und
        # auch dort nur der benötigte Schlüssel statt der vollständigen Rohspalte.
        # So bleibt die übertragene Datenmenge bei wiederholten Aufrufen klein.
        # `json_valid` prüft die Rohspalte vor dem Zugriff; `json_extract` würde
        # bei ungültigem JSON sonst die ganze Abfrage
        # abbrechen statt nur dieses eine Datum wegzulassen.
        async with db.execute(
            f"""SELECT r.beleg_id, r.partner_name, r.amount, r.invoice_date,
                      CASE WHEN (r.invoice_date IS NULL OR TRIM(r.invoice_date) = '')
                                AND json_valid(r.raw_json)
                           THEN json_extract(r.raw_json, '$.Herkunft') END AS herkunft
               FROM datev_document_export_row r
               LEFT JOIN datev_import_source s ON s.id = r.source_id
               ORDER BY {BELEGZEILE_VORRANG_SQL}"""
        ) as zeiger:
            async for beleg_id, name, betrag, rechnungsdatum, herkunft in zeiger:
                if not beleg_id:
                    continue
                kennung = normalisiere_guid(beleg_id)
                datum = _iso_datum(rechnungsdatum) or _datum_aus_herkunft(herkunft)
                bisher = ergebnis.get(kennung)
                if bisher is not None and bisher.datum:
                    # Dieselbe GUID kann in mehreren DATEV-Auszügen stehen. Für Name und Betrag gewinnt die
                    # zuletzt gelesene Zeile, und die ORDER BY oben liest die maßgebliche
                    # (BELEGZEILE_VORRANG_SQL: frischester Schnappschuss) zuletzt. Beim Datum
                    # geht das nicht mehr durch: es bestimmt jetzt den Monat des
                    # Falls, und ohne ORDER BY entschiede die Zeilenreihenfolge von
                    # SQLite darüber, unter welchem Monat er erscheint.
                    # Das früheste gewinnt, gleiche Regel wie bei der Fall-Gruppe
                    # (Fachregel D5) und unabhängig von der Lesereihenfolge.
                    datum = min(bisher.datum, datum) if datum else bisher.datum
                ergebnis[kennung] = BelegAnzeige(
                    name=(name or '').strip() or None,
                    betrag=betrag,
                    datum=datum,
                )
    except aiosqlite.OperationalError as fehler:
        if 'no such table' not in str(fehler):
            raise
    return ergebnis
