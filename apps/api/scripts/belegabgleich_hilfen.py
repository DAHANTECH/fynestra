"""Allgemeine Hilfen für lokale Belegabgleiche."""
from __future__ import annotations

import csv
import sqlite3
from pathlib import Path


_BELEG_SPALTEN = ("id, vendor_id, date, invoice_number, brutto, netto, ust_amount, "
                  "ust_rate, currency, tax_rate_id, source, external_id, needs_review, notes, "
                  "COALESCE(is_cancelled, 0) AS is_cancelled, type")


def _zeile_nach_suffix(con: sqlite3.Connection, suffix: str) -> sqlite3.Row:
    treffer = con.execute(
        f"SELECT {_BELEG_SPALTEN} FROM belegtransaktion WHERE substr(id, -8) = ?",
        (suffix,)).fetchall()
    if len(treffer) != 1:
        raise SystemExit(f"FEHLER: id-Suffix {suffix!r} trifft {len(treffer)} Zeilen, erwartet 1")
    return treffer[0]


def _zeile_nach_guid(con: sqlite3.Connection, guid_start: str) -> sqlite3.Row:
    treffer = con.execute(
        f"SELECT {_BELEG_SPALTEN} FROM belegtransaktion "
        "WHERE source = 'datev_import' AND external_id LIKE ?", (guid_start + "%",)).fetchall()
    if len(treffer) != 1:
        raise SystemExit(f"FEHLER: GUID-Präfix {guid_start!r} trifft {len(treffer)} Zeilen, "
                         "erwartet 1")
    return treffer[0]


def _vendor(con: sqlite3.Connection, vendor_id: str) -> sqlite3.Row | None:
    return con.execute(
        "SELECT id, name, biz_share, COALESCE(land, '') AS land, external_id "
        "FROM vendor WHERE id = ?", (vendor_id,)).fetchone()


class Plan:
    """Änderungsplan: Audit-Zeilen, SQL-Schritte in Reihenfolge, Berichtszeilen."""

    def __init__(self) -> None:
        self.korrekturen: list[dict] = []
        self.schritte: list[tuple[str, tuple]] = []
        self.bericht: list[dict] = []
        self.notizen: dict[str, str | None] = {}

    def feld(self, aktion: str, tabelle: str, row_id: str, feld: str, alt, neu) -> bool:
        if alt == neu:
            return False
        self.korrekturen.append({"aktion": aktion, "id": row_id,
                                 "feld": f"{tabelle}.{feld}", "alt": alt, "neu": neu})
        self.schritte.append((f"UPDATE {tabelle} SET {feld} = ? WHERE id = ?", (neu, row_id)))
        return True

    def notiz(self, aktion: str, row: sqlite3.Row, text: str) -> bool:
        """Notiz anhängen. Hängen mehrere Schritte an dieselbe Zeile an, baut jeder auf
        dem projizierten Stand auf - sonst überschriebe der zweite den ersten."""
        stand = self.notizen.get(row["id"], row["notes"])
        bestand = stand or ""
        if text in bestand:
            return False
        neu = (bestand + "\n" + text) if bestand else text
        self.notizen[row["id"]] = neu
        return self.feld(aktion, "belegtransaktion", row["id"], "notes", stand, neu)


def _audit_schreiben(korrekturen: list[dict], pfad: Path) -> None:
    pfad.parent.mkdir(parents=True, exist_ok=True)
    with open(pfad, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["aktion", "id", "feld", "alt", "neu"])
        for a in korrekturen:
            w.writerow([a["aktion"], a["id"], a["feld"], a["alt"], a["neu"]])
