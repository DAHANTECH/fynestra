from __future__ import annotations

from copy import copy
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Optional
import calendar
import csv
import io
import os
import re
import zipfile

import aiosqlite

from app.core.config import settings
from app.core.operator_rules import generic_private_marker, rule_strings
from app.repositories.company_profile_repo import fetch_company_profile
from app.repositories.credential_repo import get_credentials
from app.services.safe_local_read import SafeLocalReadNotRegular, open_nofollow_fd, regular_reader
from app.repositories.tax_package_repo import _COUNTRY_BY_TYPE, validate_package_period
from app.repositories.tax_package_klaerung_repo import sperrende_klärungen
from app.repositories.ustva_authority_repo import UstvaAuthority, build_authority_output_overlay, fetch_ustva_authority
from app.repositories.tax_report_repo import (
    PeriodError,
    fetch_ausgang_luecke,
    fetch_ausgang_luecke_belege,
    fetch_at_ledger_berichtigungen,
    fetch_at_uva_kennzahlen,
    fetch_at_rechnungsliste,
    fetch_at_sendungs_prueffaelle,
    fetch_belegliste,
    fetch_period_beleg_files,
    fetch_tax_classification,
    fetch_ustva_kennzahlen,
    fetch_vat_ledger_view,
    fetch_unklassifizierte_ausgangsumsaetze,
    fetch_vorsteuer_belegliste,
    fetch_vorsteuer_kz66,
    income_realisierungs_filter,
    period_window,
)
from app.services import payout_csv_source
from app.services.at_nachweise import (
    EXPORT_SUFFIX as _AT_EXPORT_SUFFIX, OnlineLinks, lies_belegordner,
    lies_online_links, prüfe_rechnungen,
)
from app.services.steuerpaket_native.rechner import build_live_steuer_zusammenfassung
from app.services.tax_package_receipt_coverage import tax_package_receipt_coverage
from app.services.tax_package_receipt_linker import link_tax_package_receipts


# --- Klassifizierte Beleg-Ablage (F1): PDFs nach beleg_classification in die Datev-Upload-Ordner ---
_BELEG_KLASS_FOLDER = {
    'rechnungseingang': '06_Datev-Upload/01_Rechnungseingang',
    'rechnungsausgang': '06_Datev-Upload/02_Rechnungsausgang',
    'sonstige': '06_Datev-Upload/03_Sonstige',
}
_BELEG_KLASS_LABEL = {
    'rechnungseingang': 'Rechnungseingang',
    'rechnungsausgang': 'Rechnungsausgang',
    'sonstige': 'Sonstige',
}
# DATEV-Belegtyp je Klassifikation - fuer den Master-Manifest-Index der eingebetteten Belege (P3 #2),
# konsistent mit dem datev_type-Vokabular der uebrigen BundleFiles (eingangs-/ausgangsrechnung/sonstiges).
_BELEG_KLASS_DATEV = {
    'rechnungseingang': 'eingangsrechnung',
    'rechnungsausgang': 'ausgangsrechnung',
    'sonstige': 'sonstiges',
}
# Nur echte Beleg-Dateitypen einbetten. Die Allowlist ist die SICHERHEITSGRENZE: sie verhindert,
# dass ein fehlerhafter/manipulierter beleg_path eine sensible Datei (secret.key/.env/.db/.sql)
# ins Bundle zieht. beleg_path ist DB-Datenbestand, kein API-Eingabewert - trotzdem read-haertend.
_BELEG_ALLOWED_EXT = {'.pdf', '.jpg', '.jpeg', '.png', '.tif', '.tiff', '.webp', '.heic', '.gif'}
_BELEG_MAX_FILE_BYTES = 30 * 1024 * 1024     # 30 MB pro Datei
_BELEG_MAX_TOTAL_BYTES = 500 * 1024 * 1024   # 500 MB pro Bundle (Speicher-/Groessen-Cap)


@dataclass(frozen=True)
class SperrGrund:
    """Ein Grund der Sperre. `art` ist ein fester Schlüssel, an dem die Oberfläche die
    Arbeitsseite zur Behebung festmacht, nie am Text. `periode` ('JJJJ-MM') tragen nur
    Klärungspunkte: ihr Monat kann in einem Quartalsfenster ein anderer sein.
    `in_einnahmen_klaerung` tragen nur Ausgangsgründe: ob die Einnahmen-Klärung genau diese
    Umsätze für dasselbe Fenster listet (nur dann führt ein Knopf dorthin)."""
    art: str
    text: str
    periode: str | None = None
    in_einnahmen_klaerung: bool | None = None


@dataclass(frozen=True)
class Sperrbefund:
    """Offene Punkte einer Periode, die einer Auslieferung entgegenstehen.

    ⛔ Der Befund wird AUSSCHLIESSLICH aus dem Datenbestand berechnet, der vor dem
    Paketbau schon dasteht. Er darf nie einen Zustand prüfen, den erst der Paketbau
    erzeugt (fehlende Belegdateien, Manifest-Zeilen, Zip-Inhalt) - sonst prüft das Gate
    das Ergebnis der Aktion, die es freigeben soll, und geht immer auf.

    Drei Zustände je Position, kein stilles "geklärt":
      belegt        - Betrag steht, Quelle steht, Behandlung steht. Zählt hier nicht.
      offen         - erkannter Klärungsfall (z.B. ausländische USt auf einer Rechnung).
      nicht bestimmt - Angabe fehlt und wird nicht geraten (z.B. Lieferantenland leer,
                      Ausgangsumsatz ohne steuerliche Klassifizierung).
      prüfvorbehalt  - Beleg ist da, Behandlung steht unter Vorbehalt (z.B. Zwecknachweis
                      offen oder Betrag streitig, needs_review=1). Zählt zu offen.
    """
    offen: int
    nicht_bestimmt: int
    gruende: tuple[SperrGrund, ...]

    @property
    def zeilen(self) -> tuple[str, ...]:
        """Die Gründe als Sätze - aus `gruende` abgeleitet, keine zweite Liste."""
        return tuple(g.text for g in self.gruende)

    @property
    def summe(self) -> int:
        return self.offen + self.nicht_bestimmt

    @property
    def gesperrt(self) -> bool:
        return self.summe > 0


def _profilwert(profile: dict | None, key: str, fallback: str = 'nicht hinterlegt') -> str:
    return str((profile or {}).get(key) or fallback)


def _ausgang_sperrtext(teilmenge: str, anzahl: int, netto: float) -> str:
    """Satz der Sperre für nicht klassifizierte Ausgangsumsätze einer Teilmenge."""
    if teilmenge == 'mit_ust':
        return (f'{anzahl} Ausgangsumsatz/Ausgangsumsätze mit ausgewiesener Umsatzsteuer ohne '
                'steuerliche Klassifizierung - die Bemessungsgrundlage dieser Umsätze fehlt in '
                'der Meldung.')
    if teilmenge == 'eu_ohne_ust':
        return (f'{anzahl} Ausgangsumsatz/Ausgangsumsätze in ein anderes EU-Land ohne Umsatzsteuer '
                f'({_betrag_de(netto)} EUR netto) ohne steuerliche Klassifizierung - ob steuerfreie '
                'innergemeinschaftliche Lieferung (KZ 41) oder OSS-Umsatz, ist nicht entschieden.')
    if teilmenge == 'at_ohne_meldung':
        return (f'{anzahl} Ausgangsumsatz/Ausgangsumsätze mit Warenherkunft Österreich '
                f'({_betrag_de(netto)} EUR netto) ohne Meldungsweg: der AT-Ledger führt sie nicht '
                '(etwa ab Österreich ins Drittland oder ohne Zielland), die deutsche Meldung '
                'schliesst sie aus - ohne Klärung fehlen sie in beiden Meldungen.')
    if teilmenge == 'zielland_abweichung':
        return (f'{anzahl} Ausgangsumsatz/Ausgangsumsätze, deren gespeichertes Zielland vom '
                f'Lieferland der Bestellung im Shop abweicht ({_betrag_de(netto)} EUR netto) - '
                'die Steuerbehandlung beruht auf einem anderen Zielland.')
    return (f'{anzahl} Ausgangsumsatz/Ausgangsumsätze ins Drittland oder ohne Rechnungsland '
            f'({_betrag_de(netto)} EUR netto): Drittland ohne Klassifizierung, Bemessung für '
            'KZ 43 fehlt in der Meldung (ohne Rechnungsland ist auch die Kennzahl selbst offen).')


async def prüfe_offene_punkte(db: aiosqlite.Connection,
                               window: tuple[str, str]) -> Sperrbefund:
    """Zählt die offenen und nicht bestimmten Positionen einer Periode.

    Gemessen wird genau das, was eine Meldung verfälschen kann:
      1. Eingangsrechnungen mit gebuchter ausländischer USt - kein deutscher
         Vorsteuerabzug, aber ein Klärungsfall (offen).
      2. Eingangsrechnungen, die in die Vorsteuer laufen, deren Lieferantenland aber
         nicht belegt ist (nicht bestimmt).
      3. Ausgangsumsätze mit ausgewiesener USt ohne steuerliche Klassifizierung
         (nicht bestimmt). Ebenso Umsätze ins Drittland oder ohne Rechnungsland mit Netto
         ungleich 0 ohne Klassifizierung - ihre Bemessung fehlt in KZ 43 (nicht bestimmt).
         Ebenso realisierte Umsätze mit Warenherkunft Österreich ohne Zeile im AT-Ledger (fielen
         sonst aus beiden Meldungen) und WooCommerce-Umsätze ab 2026, deren gespeichertes
         Zielland vom Lieferland im Shop abweicht, auch wenn klassifiziert (nicht bestimmt).
      4. Vorsteuer-Belege mit needs_review=1 und gesetztem Inland (Land = DE) - Behandlung
         steht unter Prüfvorbehalt (offen). Leeres Land zählt bereits als land_unbekannt
         (nicht bestimmt), Ausland bereits als auslands_ust (offen) - nie beides zugleich.
      5. § 13b-Zeilen mit needs_review=1 (nicht storniert, auch bei biz_share 0) - sie tragen
         KZ 46/47 bzw. 84/85 und KZ 67, stehen also mit Meldungswirkung unter Vorbehalt
         (offen). Disjunkt zu 4., das § 13b-Zeilen ausschliesst.
      6. Owner-Klärungspunkte (tax_package_klaerung, Migration 102) mit Status OFFEN und
         Versandhindernis, deren Monat im Fenster liegt (offen). OFFEN ohne Versandhindernis
         sperrt nicht - das hat der Inhaber so entschieden.
    """
    db.row_factory = aiosqlite.Row

    vorsteuer = await fetch_vorsteuer_kz66(db, window)
    auslands_ust = int(vorsteuer['review_auslands_ust']['count'])
    land_unbekannt = int(vorsteuer['land_unbekannt']['count'])
    fremdquelle = int(vorsteuer['fremdquelle_ust']['count'])
    dubletten = int(vorsteuer['quellen_dublette']['count'])
    prüfvorbehalt = int(vorsteuer['prüfvorbehalt']['count'])
    prüfvorbehalt_13b = int(vorsteuer['prüfvorbehalt_13b']['count'])

    # Dieselbe Definition wie die OSS-Sektion - "nicht bestimmt" darf nicht an zwei Stellen
    # verschieden beantwortet werden. Umsätze mit österreichischer Warenherkunft bleiben
    # aussen vor, solange der AT-Ledger sie führt; ohne Ledgerzeile zählen sie mit.
    unklassifiziert = await fetch_unklassifizierte_ausgangsumsaetze(db, window)
    umsatz_unklassifiziert = int(unklassifiziert['count'])
    # Ein Knopf zur Einnahmen-Klärung passt nur für Umsätze, die sie für dasselbe Fenster auch
    # listet. Sie zählt die Ausgangslücke nach Kundenstamm und ohne Realisierungsfilter und
    # nimmt EU-Privatkunden ohne USt aus - gemessen wird an ihrer eigenen Liste, keine kopierte
    # Bedingung. Die Zählung der Sperre bleibt davon unberührt.
    gelistet: set[str] = set()
    if unklassifiziert['belege']:
        gelistet = {b['id'] for b in await fetch_ausgang_luecke_belege(db, window)}

    gruende: list[SperrGrund] = []
    if auslands_ust:
        gruende.append(SperrGrund('auslands_ust',
            f'{auslands_ust} Eingangsrechnung(en) mit ausländischer Umsatzsteuer '
            f'({_betrag_de(float(vorsteuer["review_auslands_ust"]["ust_sum"]))} EUR) - '
            'kein deutscher Vorsteuerabzug, Behandlung offen.'
        ))
    if land_unbekannt:
        gruende.append(SperrGrund('land_unbekannt',
            f'{land_unbekannt} Eingangsrechnung(en) mit '
            f'{_betrag_de(float(vorsteuer["land_unbekannt"]["vst_sum"]))} EUR Vorsteuer, '
            'deren Lieferantenland nicht belegt ist - nicht bestimmt.'
        ))
    # Je Teilmenge (disjunkt, zusammen umsatz_unklassifiziert) ein Grund für die Umsätze, die die
    # Einnahmen-Klärung listet, und einer für die übrigen.
    for teilmenge, art in (('mit_ust', 'ausgang_mit_ust'), ('eu_ohne_ust', 'ausgang_eu_ohne_ust'),
                           ('drittland', 'ausgang_drittland'),
                           ('at_ohne_meldung', 'ausgang_at_ohne_meldung'),
                           ('zielland_abweichung', 'ausgang_zielland_abweichung')):
        belege = [b for b in unklassifiziert['belege'] if b['teilmenge'] == teilmenge]
        for in_liste in (True, False):
            teil = [b for b in belege if (b['id'] in gelistet) is in_liste]
            if teil:
                gruende.append(SperrGrund(
                    art,
                    _ausgang_sperrtext(teilmenge, len(teil), round(sum(b['netto'] for b in teil), 2))
                    + ('' if in_liste else ' Die Einnahmen-Klärung listet diese Umsätze nicht.'),
                    in_einnahmen_klaerung=in_liste,
                ))
    if fremdquelle:
        gruende.append(SperrGrund('fremdquelle',
            f'{fremdquelle} Ausgabe(n) mit '
            f'{_betrag_de(float(vorsteuer["fremdquelle_ust"]["ust_sum"]))} EUR Umsatzsteuer '
            'stammen aus keiner Belegquelle mit Belegautorität und gehen deshalb nicht in '
            'die Vorsteuer ein - nicht bestimmt, nicht geklärt.'
        ))
    if dubletten:
        gruende.append(SperrGrund('dublette',
            f'{dubletten} Paar(e) von Eingangsrechnungen in zwei Belegquellen mit gleichem '
            'Betrag und gleicher Rechnungsnummer oder gleichem Lieferanten binnen weniger '
            'Tage - Verdacht auf doppelten Vorsteuerabzug.'
        ))
    if prüfvorbehalt:
        gruende.append(SperrGrund('prüfvorbehalt',
            f'Prüfvorbehalt: {prüfvorbehalt} Vorsteuer-Beleg(e) mit needs_review=1 '
            f'({_betrag_de(float(vorsteuer["prüfvorbehalt"]["ust_sum"]))} EUR) - Behandlung '
            'steht unter Vorbehalt, Klärung offen.'
        ))
    if prüfvorbehalt_13b:
        gruende.append(SperrGrund('prüfvorbehalt_13b',
            f'Prüfvorbehalt § 13b: {prüfvorbehalt_13b} Beleg(e) mit needs_review=1 (Bemessung '
            f'{_betrag_de(float(vorsteuer["prüfvorbehalt_13b"]["bemessung"]))} EUR, Steuerschuld '
            f'{_betrag_de(float(vorsteuer["prüfvorbehalt_13b"]["steuer"]))} EUR, abziehbare Vorsteuer '
            f'KZ 67 {_betrag_de(float(vorsteuer["prüfvorbehalt_13b"]["vst_sum"]))} EUR) - die '
            'Kennzahlen 46/47, 84/85 und 67 stehen unter Vorbehalt, Klärung offen.'
        ))
    klärungen = await sperrende_klärungen(db, window)
    for k in klärungen:
        gruende.append(SperrGrund('klärungspunkt',
            f'Klärungspunkt {k["period_index"]:02d}/{k["period_year"]} offen mit '
            f'Versandhindernis: {k["punkt"]}.',
            periode=f'{k["period_year"]:04d}-{k["period_index"]:02d}',
        ))
    return Sperrbefund(
        offen=auslands_ust + dubletten + prüfvorbehalt + prüfvorbehalt_13b + len(klärungen),
        nicht_bestimmt=land_unbekannt + umsatz_unklassifiziert + fremdquelle,
        gruende=tuple(gruende),
    )


class TaxPackageGesperrt(ValueError):
    """Die Periode hat offene oder nicht bestimmte Positionen und wird nicht ausgeliefert."""

    def __init__(self, befund: Sperrbefund) -> None:
        self.befund = befund
        super().__init__(
            f'Auslieferung gesperrt: {befund.summe} Position(en) offen oder nicht bestimmt. '
            + ' '.join(befund.zeilen)
            + ' Erst klären, dann ausliefern. Bewusstes Übergehen nur mit sperre_uebergehen=true; '
              'der Mailentwurf trägt dann eine Warnung im Kopf.'
        )


def _sperr_warnblock(befund: Sperrbefund) -> list[str]:
    """Unübersehbare Warnung für den KOPF des Mailentwurfs.

    Der Owner liest die Mail, nicht das letzte Tabellenblatt. Steht hier nichts, hat die
    Warnung praktisch nicht stattgefunden.
    """
    if not befund.gesperrt:
        return []
    lines = [
        '=' * 78,
        '⛔ NICHT VERSENDEN - DIESE PERIODE IST NICHT ABGESCHLOSSEN',
        '=' * 78,
        '',
        f'{befund.summe} Position(en) sind offen oder nicht bestimmt. Die Zahlen unten',
        'sind damit unvollständig und nicht zur Abgabe geeignet:',
        '',
    ]
    lines.extend(f'  - {zeile}' for zeile in befund.zeilen)
    lines.extend([
        '',
        'Erst klären, dann versenden. Dieser Entwurf ist eine Arbeitsfassung.',
        '=' * 78,
        '',
    ])
    return lines


@dataclass(frozen=True)
class TaxPackageBundleResult:
    zip_bytes: bytes
    filename: str
    folder_name: str
    file_count: int
    included_count: int
    missing_count: int
    warning_count: int
    receipt_coverage_status: str = 'vollstaendig'
    missing_receipt_count: int = 0
    coverage_manifest_path: Optional[str] = None


@dataclass(frozen=True)
class BundleFile:
    arcname: str
    content: str
    kind: str
    datev_type: str
    status: str
    note: str
    # Binaerinhalt (z.B. XLSX): wenn gesetzt, schreibt der ZIP-Writer diese Bytes roh,
    # statt content als BOM+UTF-8-Text. content bleibt dann leer.
    data: Optional[bytes] = None


def _sanitize_formula(value: object | None) -> str:
    text = '' if value is None else str(value)
    candidate = text.lstrip(' \t\r\n\ufeff')
    if re.fullmatch(r'-?\d+([,.]\d+)?', candidate):
        return text
    return "'" + text if candidate.startswith(('=', '+', '-', '@')) else text


def _xlsx_cell_value(value: object) -> object:
    return _sanitize_formula(value) if isinstance(value, str) else value


def _csv_text(rows: list[list[object]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=';', lineterminator='\r\n', quoting=csv.QUOTE_MINIMAL)
    for row in rows:
        writer.writerow([_sanitize_formula(value) for value in row])
    return buffer.getvalue()


def _period_args(period_year: int, period_kind: str, period_index: int) -> tuple[Optional[int], Optional[int]]:
    if period_kind == 'monat':
        return None, period_index
    if period_kind == 'quartal':
        return period_index, None
    return None, None


def _period_dict(period_year: int, period_kind: str, period_index: int, window: tuple[str, str] | None) -> dict:
    quarter, month = _period_args(period_year, period_kind, period_index)
    return {
        'scoped': window is not None,
        'year': period_year,
        'quarter': quarter,
        'month': month,
        'von': window[0] if window else None,
        'bis': window[1] if window else None,
    }


def _period_prefix(period_year: int, period_kind: str, period_index: int) -> str:
    if period_kind == 'monat':
        return f'{period_year}-{period_index:02d}'
    if period_kind == 'quartal':
        return f'{period_year}-Q{period_index}'
    return str(period_year)


def _period_label(period_year: int, period_kind: str, period_index: int) -> str:
    if period_kind == 'monat':
        return f'{period_index:02d}/{period_year}'
    if period_kind == 'quartal':
        return f'Q{period_index}/{period_year}'
    return f'Jahr {period_year}'


def _package_country(package_type: str) -> str:
    # Fail-closed statt eigener Kopie: nutzt dieselbe Quelle wie tax_package_repo.upsert_
    # package_run (_COUNTRY_BY_TYPE). Ein unbekannter package_type wirft KeyError statt
    # (früher) leise 'DE' zurückzugeben - eine zweite, abweichende Zuordnung wäre sonst
    # möglich (z.B. ein neuer Pakettyp landet unbemerkt im DE-Drive-Ordner).
    return _COUNTRY_BY_TYPE[package_type]


_MONATSNAMEN_DE = (
    'Januar', 'Februar', 'März', 'April', 'Mai', 'Juni',
    'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember',
)


def _folder_name(
    package_type: str, period_year: int, period_kind: str, period_index: int,
    suffix: Optional[str] = None,
) -> str:
    # Basis-Name folgt der bestehenden Drive-Konvention (vom Monolith angelegt): Monats-Ordner
    # tragen den Monatsnamen (z.B. '2026-01_Januar_Steuerpaket_DE'), Quartal/Jahr nicht
    # (z.B. '2026-Q2_Steuerpaket_AT').
    # OPTIONALER Provenienz-Suffix (z.B. 'FYNESTRA_20260626'): haengt einen Erzeuger-/Datums-
    # Marker an, damit ein von DIESER App gebautes Paket NICHT den vom Monolith angelegten
    # Ordner ueberschreibt (Parallel-Testing). Ohne Suffix bleibt das Verhalten unveraendert.
    country = _package_country(package_type)
    if period_kind == 'monat' and 1 <= period_index <= 12:
        base = f'{period_year}-{period_index:02d}_{_MONATSNAMEN_DE[period_index - 1]}_Steuerpaket_{country}'
    else:
        base = f'{_period_prefix(period_year, period_kind, period_index)}_Steuerpaket_{country}'
    suffix = (suffix or '').strip().strip('_')
    return f'{base}_{suffix}' if suffix else base


def tax_package_bundle_folder_name(
    package_type: str, period_year: int, period_kind: str, period_index: int,
    suffix: Optional[str] = None,
) -> str:
    validate_package_period(package_type, period_kind, period_index)
    return _folder_name(package_type, period_year, period_kind, period_index, suffix)


def _safe_zip_part(value: str) -> str:
    # Deutsche Umlaute/ß bleiben erhalten (UTF-8-ZIP ist valide) - sonst wuerde z.B. der
    # Maerz-Ordner '2026-03_März_...' im ZIP zu '2026-03_M_rz_...' und passt nicht mehr
    # zum Drive-Ordnernamen. Konsistent mit der Umlaut-Regel (nie ae/oe/ue).
    cleaned = re.sub(r'[^A-Za-z0-9äöüÄÖÜß\u0300-\u036f._,/ -]+', '_', value.strip())
    cleaned = cleaned.replace('\\', '/')
    parts = [part.strip(' .') for part in cleaned.split('/') if part.strip(' .')]
    return '/'.join(parts) or 'datei'


def _safe_zip_dir(value: str) -> str:
    return f'{_safe_zip_part(value)}/'


def _zip_write_text(archive: zipfile.ZipFile, arcname: str, text: str) -> None:
    archive.writestr(_safe_zip_part(arcname), ('\ufeff' + text).encode('utf-8'))


def _csv_file(folder: str, subfolder: str, filename: str, rows: list[list[object]], *, kind: str, datev_type: str, note: str) -> BundleFile:
    return BundleFile(
        arcname=f'{folder}/{subfolder}/{filename}',
        content=_csv_text(rows),
        kind=kind,
        datev_type=datev_type,
        status='enthalten',
        note=note,
    )


def _text_file(folder: str, subfolder: str, filename: str, lines: list[str], *, kind: str, datev_type: str, note: str) -> BundleFile:
    return BundleFile(
        arcname=f'{folder}/{subfolder}/{filename}',
        content='\r\n'.join(lines),
        kind=kind,
        datev_type=datev_type,
        status='enthalten',
        note=note,
    )


def _xlsx_file(folder: str, subfolder: str, filename: str, data: bytes, *, kind: str, datev_type: str, note: str) -> BundleFile:
    return BundleFile(
        arcname=f'{folder}/{subfolder}/{filename}',
        content='',
        kind=kind,
        datev_type=datev_type,
        status='enthalten',
        note=note,
        data=data,
    )


def _root_file(folder: str, filename: str, *, content: str = '', data: Optional[bytes] = None,
               kind: str, datev_type: str, note: str) -> BundleFile:
    return BundleFile(
        arcname=f'{folder}/{filename}',
        content=content,
        kind=kind,
        datev_type=datev_type,
        status='enthalten',
        note=note,
        data=data,
    )


def _xlsx_workbook_bytes(sheets: dict[str, list[list[object]]]) -> bytes:
    import openpyxl  # lokaler Import: Dependency nur fuer den xlsx-Pfad geladen

    wb = openpyxl.Workbook()
    first = True
    for title, rows in sheets.items():
        ws = wb.active if first else wb.create_sheet()
        first = False
        ws.title = title
        for row in rows:
            ws.append([_xlsx_cell_value(value) for value in row])
        for col in range(1, min(ws.max_column, 12) + 1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(col)].width = 18 if col > 1 else 34
        for row in ws.iter_rows():
            for cell in row:
                if isinstance(cell.value, (int, float)):
                    cell.number_format = '#,##0.00'
        # Titelzeile (erste Zeile) dunkelblau wie die AT-Excels - aber nur, wenn sie genau eine
        # nicht-leere String-Zelle trägt (Titelkonvention). So bleiben Sheets, die direkt mit einer
        # mehrspaltigen Kopfzeile starten (z.B. Betriebsausgaben/-einnahmen), unangetastet.
        title_cells = [value for value in (rows[0] if rows else []) if value not in (None, '')]
        if len(title_cells) == 1 and isinstance(title_cells[0], str):
            _apply_xlsx_row_style(ws, 1, 'titel', ws.max_column)

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


# Feste Zeilen-Stile (Titel/Kopfzeile/Hinweis) für die AT-Excel-Builder, angelehnt an das
# Golden-Master-Layout der Steuerberatung. Bewusst klein gehalten - kein Theming-System, nur
# drei Fälle als Konstanten.
_AT_XLSX_STYLE_TITEL = ('1F3864', 'FFFFFF', 14)
_AT_XLSX_STYLE_KOPFZEILE = ('1F3864', 'FFFFFF', 11)
_AT_XLSX_STYLE_KOPFZEILE_ALT = ('D6E4F0', '000000', 11)


def _apply_xlsx_row_style(ws, row_idx: int, kind: str, max_col: int) -> None:
    from openpyxl.styles import Font, PatternFill

    if kind == 'hinweis':
        font, fill = Font(color='808080'), None
    else:
        fill_color, font_color, size = {
            'titel': _AT_XLSX_STYLE_TITEL,
            'kopfzeile': _AT_XLSX_STYLE_KOPFZEILE,
            'kopfzeile_alt': _AT_XLSX_STYLE_KOPFZEILE_ALT,
        }[kind]
        font = Font(color=font_color, bold=True, size=size)
        fill = PatternFill(fill_type='solid', fgColor=fill_color)
    for col in range(1, max_col + 1):
        cell = ws.cell(row=row_idx, column=col)
        cell.font = font
        if fill is not None:
            cell.fill = fill


def _monolith_xlsx_with_reference_layout(generated: bytes, reference_path: Optional[Path]) -> bytes:
    if reference_path is None or not reference_path.is_file():
        return generated
    try:
        import openpyxl
        reference = openpyxl.load_workbook(reference_path, data_only=False)
        values = openpyxl.load_workbook(io.BytesIO(generated), data_only=False)
    except Exception:
        return generated
    try:
        def source_has_non_anchor_values(source_sheet: Any, cell_range: Any) -> bool:
            for row_idx in range(cell_range.min_row, min(cell_range.max_row, source_sheet.max_row) + 1):
                for col_idx in range(cell_range.min_col, min(cell_range.max_col, source_sheet.max_column) + 1):
                    if row_idx == cell_range.min_row and col_idx == cell_range.min_col:
                        continue
                    if source_sheet.cell(row_idx, col_idx).value not in (None, ''):
                        return True
            return False

        def copy_row_style(sheet: Any, template_row: int, target_row: int) -> None:
            sheet.row_dimensions[target_row].height = sheet.row_dimensions[template_row].height
            max_col = max(sheet.max_column, 1)
            for col_idx in range(1, max_col + 1):
                src = sheet.cell(template_row, col_idx)
                dst = sheet.cell(target_row, col_idx)
                if src.has_style:
                    dst._style = copy(src._style)
                dst.number_format = src.number_format
                dst.font = copy(src.font)
                dst.fill = copy(src.fill)
                dst.border = copy(src.border)
                dst.alignment = copy(src.alignment)
                dst.protection = copy(src.protection)

        def grow_sheet_to_source_rows(target_sheet: Any, source_sheet: Any) -> None:
            if source_sheet.max_row <= target_sheet.max_row:
                return
            def row_is_merged(row_idx: int) -> bool:
                return any(rng.min_row <= row_idx <= rng.max_row for rng in target_sheet.merged_cells.ranges)

            def row_has_value(row_idx: int) -> bool:
                return any(
                    target_sheet.cell(row_idx, col_idx).value not in (None, '')
                    for col_idx in range(1, max(target_sheet.max_column, 1) + 1)
                )

            extra_rows = source_sheet.max_row - target_sheet.max_row
            bottom_merges = [
                cell_range for cell_range in target_sheet.merged_cells.ranges
                if cell_range.min_row == cell_range.max_row == target_sheet.max_row
            ]
            insert_at = min((rng.min_row for rng in bottom_merges), default=target_sheet.max_row + 1)
            if bottom_merges:
                extra_rows = source_sheet.max_row - (insert_at - 1)
            footer_merges = [
                (rng.min_row, rng.min_col, rng.max_row, rng.max_col)
                for rng in bottom_merges
            ]
            for rng in bottom_merges:
                target_sheet.unmerge_cells(str(rng))
            template_row = max(1, insert_at - 1 if insert_at <= target_sheet.max_row else target_sheet.max_row)
            while template_row > 1 and (row_is_merged(template_row) or not row_has_value(template_row)):
                template_row -= 1
            target_sheet.insert_rows(insert_at, extra_rows)
            for min_row, min_col, max_row, max_col in footer_merges:
                target_sheet.merge_cells(
                    start_row=min_row + extra_rows,
                    start_column=min_col,
                    end_row=max_row + extra_rows,
                    end_column=max_col,
                )
            for row_idx in range(insert_at, insert_at + extra_rows):
                copy_row_style(target_sheet, template_row, row_idx)

        def clear_stale_tail_values(target_sheet: Any, source_sheet: Any) -> None:
            if source_sheet.max_row >= target_sheet.max_row:
                return
            preserved_merged_rows = {
                row_idx
                for rng in target_sheet.merged_cells.ranges
                if rng.min_row > source_sheet.max_row and rng.max_row == target_sheet.max_row
                for row_idx in range(rng.min_row, rng.max_row + 1)
            }
            for row_idx in range(source_sheet.max_row + 1, target_sheet.max_row + 1):
                if row_idx in preserved_merged_rows:
                    continue
                for col_idx in range(1, target_sheet.max_column + 1):
                    target_cell = target_sheet.cell(row_idx, col_idx)
                    if isinstance(target_cell, openpyxl.cell.cell.MergedCell):
                        continue
                    target_cell.value = ''

        for sheet_name in values.sheetnames:
            if sheet_name not in reference.sheetnames:
                continue
            target = reference[sheet_name]
            source = values[sheet_name]
            grow_sheet_to_source_rows(target, source)
            clear_stale_tail_values(target, source)
            for cell_range in list(target.merged_cells.ranges):
                if source_has_non_anchor_values(source, cell_range):
                    target.unmerge_cells(str(cell_range))
            for row in source.iter_rows():
                for cell in row:
                    target_cell = target[cell.coordinate]
                    if isinstance(target_cell, openpyxl.cell.cell.MergedCell):
                        continue
                    target_cell.value = _xlsx_cell_value(cell.value) if isinstance(cell.value, str) else cell.value
        buffer = io.BytesIO()
        reference.save(buffer)
        return buffer.getvalue()
    finally:
        reference.close()
        values.close()


def _monolith_text_from_reference(reference_path: Optional[Path], fallback: str, output: dict,
                                  bank_rows: list[dict], private_outflow: float, profile: dict | None = None) -> str:
    if reference_path is None or not reference_path.is_file():
        return fallback
    try:
        fd = open_nofollow_fd(str(reference_path))
        fh, st = regular_reader(fd)
        with fh:
            if st.st_size > 512 * 1024:
                return fallback
            text = fh.read(512 * 1024 + 1).decode('utf-8-sig', errors='replace')
    except (OSError, ValueError, UnicodeDecodeError, SafeLocalReadNotRegular):
        return fallback

    business_outflow = _money_sum(bank_rows, lambda row: _business_bank_outflow(row, profile=profile))
    ust_fa_outflow = _money_sum(bank_rows, lambda row: _ust_finanzamt_outflow(row, profile=profile))
    ust_fa_inflow = _money_sum(bank_rows, lambda row: _ust_finanzamt_inflow(row, profile=profile))
    total_outflow = round(business_outflow + ust_fa_outflow + float(private_outflow or 0.0), 2)
    profit = _euer_profit(float(output.get('einnahmen_netto', 0.0) or 0.0),
                          business_outflow, ust_fa_outflow, ust_fa_inflow)
    replacements = [
        ('Gewinn (netto ./. Betriebsausgaben', profit),
        ('Einnahmen netto', float(output.get('einnahmen_netto', 0.0) or 0.0)),
        ('Einnahmen (netto)', float(output.get('einnahmen_netto', 0.0) or 0.0)),
        ('Einnahmen (netto 19%)', float(output.get('einnahmen_netto', 0.0) or 0.0)),
        ('Ausgangs-USt', float(output.get('ausgangs_ust', 0.0) or 0.0)),
        ('Vorsteuer (Kz. 66)', float(output.get('vorsteuer_kz66', 0.0) or 0.0)),
        ('USt-Zahllast', float(output.get('ust_zahllast', 0.0) or 0.0)),
        ('USt-Zahlungen Finanzamt', ust_fa_outflow),
        ('USt-Erstattung Finanzamt', ust_fa_inflow),
        ('Betriebsausgaben', business_outflow),
        ('Privatausgaben', float(private_outflow or 0.0)),
        ('Ausgaben gesamt', total_outflow),
    ]

    def replace_money_field(line: str, value: float) -> str:
        match = re.search(r'(?P<amount>-?[\d,]+\.\d{2})(?P<suffix>\s+EUR.*)$', line)
        if not match:
            return line
        amount = f'{value:,.2f}'
        return f'{line[:match.start("amount")]}{amount.rjust(len(match.group("amount")))}{match.group("suffix")}'

    lines = []
    for line in text.replace('\r\n', '\n').split('\n'):
        replaced = line
        for label, value in replacements:
            if label in line and 'EUR' in line:
                replaced = replace_money_field(line, value)
                break
        lines.append(replaced)
    return '\r\n'.join(lines)


def _money_text(value: float) -> str:
    return f'{round(float(value or 0.0), 2):,.2f}'


def _betrag_de(value: float) -> str:
    """Betrag im deutschen Format mit Dezimalkomma für die Sperrtexte. Die Monolith-Zeilen bleiben bei
    `_money_text`: `_monolith_text_from_reference` liest die Referenzdatei im englischen Format."""
    return _money_text(value).replace(',', '_').replace('.', ',').replace('_', '.')


def _monolith_money_line(label: str, value: float, *, amount_end_col: int = 39, suffix: str = '') -> str:
    amount = _money_text(value)
    spaces = ' ' * max(1, amount_end_col - len(amount) - 2 - len(label))
    return f'  {label}{spaces}{amount} EUR{suffix}'


def _period_month_range_label(period_year: int, period_index: int) -> tuple[str, str, str]:
    start = f'01.{period_index:02d}.{period_year}'
    end = f'{calendar.monthrange(period_year, period_index)[1]:02d}.{period_index:02d}.{period_year}'
    month_name = _MONATSNAMEN_DE[period_index - 1] if 1 <= period_index <= 12 else f'{period_index:02d}'
    return month_name, start, end


def _monolith_monthly_receipt_counts(beleg_rows: list[dict]) -> tuple[int, int]:
    ausgang = sum(1 for row in beleg_rows if row.get('beleg_classification') == 'rechnungsausgang')
    eingang = sum(1 for row in beleg_rows if row.get('beleg_classification') == 'rechnungseingang')
    return ausgang, eingang


def _included_monolith_beleg_rows(beleg_rows: list[dict], beleg_embeds: list[_BelegEmbed]) -> list[dict]:
    included_ids = {embed.source_id for embed in beleg_embeds if embed.source_id}
    return [row for row in beleg_rows if str(row.get('id') or '') in included_ids]


def _monolith_yes_no(value: bool) -> str:
    return 'Ja' if value else 'Nein'


def _contains_driversnote_marker(text: str) -> bool:
    lowered = text.lower()
    return any(token in lowered for token in ('driversnote', 'drivers note', 'fahrtenbericht'))


def _monolith_monthly_special_flags(output: dict, belegliste: dict, bank_rows: list[dict],
                                    included_beleg_rows: list[dict] | None = None) -> dict[str, bool]:
    oss = output.get('oss') or {}
    oss_count = int(oss.get('count') or 0)
    oss_netto = float(oss.get('gesamt_netto', 0.0) or 0.0)
    belege = belegliste.get('belege', []) if isinstance(belegliste, dict) else []
    has_oss = oss_count > 0 or abs(oss_netto) > 0.000001 or any(
        item.get('status') == 'oss' for item in belege
    )
    has_at = any(
        item.get('status') == 'at_ledger'
        or str(item.get('customer_land') or '').upper() == 'AT'
        for item in belege
    )
    has_driversnote = any(
        _contains_driversnote_marker(f"{row.get('counterparty') or ''} {row.get('purpose') or ''}")
        for row in bank_rows
    ) or any(
        _contains_driversnote_marker(
            f"{row.get('beleg_path') or ''} {row.get('invoice_number') or ''} "
            f"{row.get('partner_name') or ''} {row.get('description') or ''}"
        )
        for row in (included_beleg_rows or [])
    )
    return {'oss': has_oss, 'at': has_at, 'driversnote': has_driversnote}


def _monolith_monthly_email_text(period_year: int, period_index: int, output: dict,
                                 bank_rows: list[dict], private_outflow: float,
                                 beleg_rows: list[dict], kontoauszug_labels: list[str],
                                 special_flags: dict[str, bool] | None = None,
                                 sperrbefund: Sperrbefund | None = None, profile: dict | None = None) -> str:
    month_name, period_start, period_end = _period_month_range_label(period_year, period_index)
    ausgang_count, eingang_count = _monolith_monthly_receipt_counts(beleg_rows)
    business_outflow = _money_sum(bank_rows, lambda row: _business_bank_outflow(row, profile=profile))
    ust_fa_outflow = _money_sum(bank_rows, lambda row: _ust_finanzamt_outflow(row, profile=profile))
    ust_fa_inflow = _money_sum(bank_rows, lambda row: _ust_finanzamt_inflow(row, profile=profile))
    total_outflow = round(business_outflow + ust_fa_outflow + float(private_outflow or 0.0), 2)
    profit = _euer_profit(float(output.get('einnahmen_netto', 0.0) or 0.0),
                          business_outflow, ust_fa_outflow, ust_fa_inflow)
    kontoauszuege = ', '.join(kontoauszug_labels) if kontoauszug_labels else 'FYRST, Stripe'
    created = date.today().strftime('%d.%m.%Y')
    # Die Warnung steht VOR der Anrede, nicht am Ende und nicht auf einem Tabellenblatt.
    lines = _sperr_warnblock(sperrbefund) if sperrbefund is not None else []
    lines += [
        f"An: {_profilwert(profile, 'steuerberater_de_email', '(Steuerberatung DE, Adresse beim Versand eintragen)')}",
        f'Betreff: Steuerpaket DE - {month_name} {period_year} ({period_start}-{period_end})',
        '',
        _profilwert(profile, 'steuerberater_de_anrede', 'Sehr geehrte Damen und Herren,'),
        '',
        f'anbei erhalten Sie das Steuerpaket fuer den Monat {month_name} {period_year}',
        f'(Zeitraum {period_start} bis {period_end}).',
        '',
        'ENTHALTENE UNTERLAGEN',
        '----------------------------------------',
        f'  - {ausgang_count} Ausgangsrechnungen (WooCommerce/FYNESTRA, Ausgangsbelege/)',
        f'  - {eingang_count} Eingangsbelege (Gmail-/Drive-PDFs, Eingangsbelege/)',
        f'  - Kontoauszuege: {kontoauszuege} (Kontoauszüge/)',
        '  - 3 Excel-Tabellen: STEUER_ZUSAMMENFASSUNG, BELEGE_MAPPING, BELEG_ARBEITSBASIS',
        "    (BELEG_ARBEITSBASIS: jede Buchung gegen DATEV abgeglichen - Status + DATEV-Beleg-ID;",
        "     bitte Rückfragen in Spalte 'Notiz Kanzlei' eintragen, ich antworte in 'Unternehmenskorrektur')",
        '',
        'FINANZKENNZAHLEN',
        '----------------------------------------',
        _monolith_money_line('Einnahmen netto (19 %):', float(output.get('einnahmen_netto', 0.0) or 0.0)),
        _monolith_money_line('Ausgangs-USt:', float(output.get('ausgangs_ust', 0.0) or 0.0)),
        _monolith_money_line('Vorsteuer (Kz. 66):', float(output.get('vorsteuer_kz66', 0.0) or 0.0)),
        _monolith_money_line('USt-Zahllast:', float(output.get('ust_zahllast', 0.0) or 0.0)),
        '',
        'FINANZÜBERSICHT',
        '----------------------------------------',
        _monolith_money_line('Einnahmen (netto):', float(output.get('einnahmen_netto', 0.0) or 0.0)),
        _monolith_money_line('USt-Erstattung Finanzamt:', ust_fa_inflow, suffix='  (Betriebseinnahme EÜR, §11 EStG Zuflussprinzip)'),
        _monolith_money_line('Betriebsausgaben:', business_outflow),
        _monolith_money_line('USt-Zahlungen Finanzamt:', ust_fa_outflow, suffix='  (Betriebsausgabe EÜR, §11 EStG Abflussprinzip)'),
        _monolith_money_line('Privatausgaben:', float(private_outflow or 0.0), suffix='  (kein Betriebsaufwand, nicht EÜR-wirksam)'),
        _monolith_money_line('Ausgaben gesamt:', total_outflow),
        f"  Gewinn (netto ./. Betriebsausgaben ./. USt-Zahlungen):  {_money_text(profit)} EUR",
        '',
        'BESONDERHEITEN',
        '----------------------------------------',
        f"  OSS-Rechnungen (EU-Ausland):    {_monolith_yes_no(bool((special_flags or {}).get('oss')))}",
        f"  Verkauefe Oesterreich (AT):     {_monolith_yes_no(bool((special_flags or {}).get('at')))}",
        f"  DriversNote-Fahrtenbericht:     {_monolith_yes_no(bool((special_flags or {}).get('driversnote')))}",
        '',
        'Bei Rueckfragen stehe ich gerne zur Verfuegung.',
        '',
        'Mit freundlichen Gruessen',
        _profilwert(profile, 'inhaber'),
        _profilwert(profile, 'company_name'),
        ' '.join(filter(None, ((profile or {}).get(k) for k in ('strasse', 'plz', 'ort')))),
        f"USt-ID: {_profilwert(profile, 'ust_idnr')}",
        f"Steuernr. {_profilwert(profile, 'st_nr_de')}",
        '',
        f'(Erstellt am {created})',
    ]
    return '\r\n'.join(lines)


def _monolith_monthly_description_text(prefix: str, period_year: int, period_index: int, output: dict,
                                       bank_rows: list[dict], private_outflow: float,
                                       beleg_rows: list[dict], kontoauszug_labels: list[str],
                                       special_flags: dict[str, bool] | None = None, profile: dict | None = None) -> str:
    _month_name, period_start, period_end = _period_month_range_label(period_year, period_index)
    ausgang_count, eingang_count = _monolith_monthly_receipt_counts(beleg_rows)
    business_outflow = _money_sum(bank_rows, lambda row: _business_bank_outflow(row, profile=profile))
    ust_fa_outflow = _money_sum(bank_rows, lambda row: _ust_finanzamt_outflow(row, profile=profile))
    ust_fa_inflow = _money_sum(bank_rows, lambda row: _ust_finanzamt_inflow(row, profile=profile))
    total_outflow = round(business_outflow + ust_fa_outflow + float(private_outflow or 0.0), 2)
    profit = _euer_profit(float(output.get('einnahmen_netto', 0.0) or 0.0),
                          business_outflow, ust_fa_outflow, ust_fa_inflow)
    created = date.today().strftime('%d.%m.%Y')
    konto_lines = [
        '  Kontoauszüge/DE_FYRST_{}_Girokonto_Kontoauszug.csv'.format(prefix),
        '                                        Girokonto FYRST Deutsche Skatbank',
        '  Kontoauszüge/DE_Stripe_{}_Zahlungseingang.csv'.format(prefix),
        '                                        Stripe Online-Zahlungseingaenge',
    ]
    if 'PayPal' in kontoauszug_labels:
        konto_lines.extend([
            '  Kontoauszüge/DE_PayPal_{}_Zahlungseingang.csv'.format(prefix),
            '                                        PayPal Online-Zahlungseingaenge',
        ])
    lines = [
        '============================================================',
        f'  STEUERPAKET DEUTSCHLAND - {prefix}',
        '============================================================',
        f'  Erstellt:         {created}',
        f"  Land:             Deutschland (USt-ID {_profilwert(profile, 'ust_idnr')}, Finanzamt {_profilwert(profile, 'finanzamt_name')})",
        f"  Steuerberater-DE: {_profilwert(profile, 'steuerberater_de_name')}, Steuernr. {_profilwert(profile, 'st_nr_de')}",
        f'  Zeitraum:         {period_start} bis {period_end}',
        '',
        'FINANZUEBERSICHT',
        '----------------------------------------',
        _monolith_money_line('Einnahmen (netto 19%):', float(output.get('einnahmen_netto', 0.0) or 0.0)),
        _monolith_money_line('Ausgangs-USt:', float(output.get('ausgangs_ust', 0.0) or 0.0)),
        _monolith_money_line('Vorsteuer (Kz. 66):', float(output.get('vorsteuer_kz66', 0.0) or 0.0)),
        _monolith_money_line('USt-Zahllast:', float(output.get('ust_zahllast', 0.0) or 0.0)),
        _monolith_money_line('USt-Erstattung Finanzamt:', ust_fa_inflow, suffix='  (Betriebseinnahme EÜR, §11 EStG Zuflussprinzip)'),
        _monolith_money_line('Betriebsausgaben:', business_outflow),
        _monolith_money_line('USt-Zahlungen Finanzamt:', ust_fa_outflow, suffix='  (Betriebsausgabe EÜR, §11 EStG Abflussprinzip)'),
        _monolith_money_line('Privatausgaben:', float(private_outflow or 0.0), suffix='  (kein Betriebsaufwand, nicht EÜR-wirksam)'),
        _monolith_money_line('Ausgaben gesamt:', total_outflow),
        f"  Gewinn (netto ./. Betriebsausgaben ./. USt-Zahlungen):  {_money_text(profit)} EUR",
        '',
        'ENTHALTENE BELEGE',
        '----------------------------------------',
        f'  Ausgangsbelege/                       {ausgang_count} Ausgangsrechnungen (WooCommerce/FYNESTRA)',
        f'  Eingangsbelege/                       {eingang_count} Eingangsbelege (Gmail-/Drive-PDFs)',
        *konto_lines,
        '',
        'WEITERE INFORMATIONEN',
        '----------------------------------------',
        f"  OSS-Rechnungen (EU-Ausland):    {_monolith_yes_no(bool((special_flags or {}).get('oss')))}",
        f"  Verkäufe Österreich (AT):       {_monolith_yes_no(bool((special_flags or {}).get('at')))}",
        f"  DriversNote-Fahrtenbelege:      {_monolith_yes_no(bool((special_flags or {}).get('driversnote')))}",
        '',
        f'Erstellt am {created}',
    ]
    return '\r\n'.join(lines)


def _date_de(value: object) -> str:
    text = '' if value is None else str(value)
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', text):
        return f'{text[8:10]}.{text[5:7]}.{text[0:4]}'
    return text


async def _table_exists(db: aiosqlite.Connection, table: str) -> bool:
    row = await (await db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table,),
    )).fetchone()
    return row is not None


async def _table_columns(db: aiosqlite.Connection, table: str) -> set[str]:
    rows = await (await db.execute(f'PRAGMA table_info({table})')).fetchall()
    return {str(row['name']) for row in rows}


async def _fetch_bank_transactions(db: aiosqlite.Connection, period_year: int, period_month: int) -> list[dict]:
    if not await _table_exists(db, 'bank_transaction'):
        return []
    db.row_factory = aiosqlite.Row
    rows = await (await db.execute(
        """
        SELECT b.date, b.counterparty, b.purpose, b.amount, b.direction, b.status, b.expense_id,
               COALESCE(v.name, '') AS vendor_name,
               COALESCE(c.name, '') AS category_name,
               COALESCE(c.cost_type, '') AS cost_type
        FROM bank_transaction b
        LEFT JOIN vendor v ON v.id = b.vendor_id
        LEFT JOIN category c ON c.id = v.category_id
        WHERE b.year = ? AND b.month = ?
          AND COALESCE(b.status, '') <> 'ignored'
        ORDER BY b.date, b.id
        """,
        (period_year, period_month),
    )).fetchall()
    return [dict(row) for row in rows]


async def _fetch_monolith_income_values(db: aiosqlite.Connection, window: tuple[str, str]) -> dict[str, float | int]:
    """Realisierte Monats-Ausgangsumsaetze fuer das DE-Monolith-Paket.

    Anders als die UStVA-Zahllast-Sicht duerfen Reverse-Charge-/i.g.-Erwerb-Zeilen
    nicht in "Einnahmen" rutschen. WooCommerce zaehlt nur completed+paid; manuelle
    Rechnungen nur, wenn sie als bezahlt markiert sind. Andere Importquellen behalten die
    bestehende FYNESTRA-Realisierungslogik und werden nicht ueber payment_status gefiltert.
    """
    db.row_factory = aiosqlite.Row
    has_orders = await _table_exists(db, 'customer_order_snapshot')
    has_positions = await _table_exists(db, 'belegtransaktion_position')
    beleg_columns = await _table_columns(db, 'belegtransaktion')
    has_payment_status = 'payment_status' in beleg_columns
    paid_condition = "COALESCE(b.payment_status, '') = 'paid'" if has_payment_status else '1 = 1'
    realisiert = income_realisierungs_filter(has_orders, has_positions=has_positions)
    fallback_wc_paid = (
        ''
        if has_orders
        else f"AND (COALESCE(b.source, '') <> 'woocommerce' OR {paid_condition})"
    )
    row = await (await db.execute(
        f"""
        SELECT
          COUNT(*) AS count,
          COALESCE(SUM(COALESCE(b.brutto, 0)), 0) AS brutto,
          COALESCE(SUM(COALESCE(b.netto, 0)), 0) AS netto,
          COALESCE(SUM(COALESCE(b.ust_amount, 0)), 0) AS ust
        FROM belegtransaktion b
        JOIN tax_rate t ON t.id = b.tax_rate_id
        LEFT JOIN customer c ON c.id = b.customer_id
        WHERE b.type = 'income'
          AND COALESCE(b.is_cancelled, 0) = 0
          AND b.date >= ?
          AND b.date < ?
          AND t.treatment IN ('inland_regelsatz', 'inland_ermaessigt')
          AND UPPER(TRIM(COALESCE(c.land, 'DE'))) = 'DE'
          {realisiert}
          {fallback_wc_paid}
          AND (COALESCE(b.source, '') <> 'manual' OR {paid_condition})
        """,
        window,
    )).fetchone()
    return {
        'count': int(row['count'] or 0),
        'brutto': round(float(row['brutto'] or 0.0), 2),
        'netto': round(float(row['netto'] or 0.0), 2),
        'ust': round(float(row['ust'] or 0.0), 2),
    }


def _monolith_output_values(live_summary: dict, income: dict[str, float | int]) -> dict:
    output = dict(live_summary['output'])
    summen = live_summary.get('tax_report', {}).get('summen', {})
    output['einnahmen_brutto'] = round(float(income.get('brutto') or 0.0), 2)
    output['einnahmen_netto'] = round(float(income.get('netto') or 0.0), 2)
    output['ausgangs_ust'] = round(float(income.get('ust') or 0.0), 2)
    if summen:
        output['vorsteuer'] = round(float(summen.get('vorsteuer_total', output.get('vorsteuer', 0.0)) or 0.0), 2)
        output['vorsteuer_kz66'] = round(float(summen.get('vorsteuer_kz66', output.get('vorsteuer_kz66', 0.0)) or 0.0), 2)
        kz61 = summen.get(
            'igerwerb_vorsteuer_kz61',
            output.get('vorsteuer_kz61', output.get('vorsteuer_kz62', 0.0)),
        )
        output['vorsteuer_kz61'] = round(float(kz61 or 0.0), 2)
        output['ust_zahllast'] = round(float(summen.get('zahllast', output.get('ust_zahllast', 0.0)) or 0.0), 2)
        output['ust_noch_offen'] = round(output['ust_zahllast'] - float(output.get('ust_bereits_bezahlt', 0.0) or 0.0), 2)
    return output


def _monolith_authority_revenue_overlay(output: dict, authority: UstvaAuthority) -> dict:
    if authority.kz81_base is None:
        return output
    authority_output = dict(output)
    authority_output['einnahmen_netto'] = round(float(authority.kz81_base), 2)
    revenue_tax = authority.kz81_tax if authority.kz81_tax is not None else authority.kz37_summe_ust
    authority_output['einnahmen_brutto'] = round(
        float(authority.kz81_base) + float(revenue_tax or 0.0),
        2,
    )
    return authority_output


def _is_private_bank_transaction(row: dict, profile: dict | None = None) -> bool:
    text = f"{row.get('counterparty') or ''} {row.get('purpose') or ''}".casefold()
    inhaber = str((profile or {}).get('inhaber') or '').strip().casefold()
    namen = [inhaber, *(str(name).casefold() for name in rule_strings('owner_names'))]
    if 'gehalt' in text and any(name and name in text for name in namen):
        return True
    return generic_private_marker(text) or any(
        token.casefold() in text for token in rule_strings('private_bank_markers')
    )


def _is_tax_or_internal_bank_transaction(row: dict) -> bool:
    text = f"{row.get('counterparty') or ''} {row.get('purpose') or ''}".lower()
    return any(token in text for token in (
        'finanzamt', 'steuerkasse', 'kontofuehrung', 'kontoentgelt',
        'girocard', 'umbuchung', 'eigenuebertrag', 'rückerstattung doppelt bezahlter',
    ))


# USt-Zahlungen ans Finanzamt sind bei EÜR Betriebsausgabe im Abflussmonat (§11 EStG
# Abflussprinzip), USt-Erstattungen Betriebseinnahme im
# Zuflussmonat. ESt/Soli sind privat, GewSt ist nach §4 Abs. 5b EStG nicht abziehbar - beide
# bleiben aus der EÜR draußen. Die Marker decken die realen FYRST-Verwendungszwecke ab:
# "UVA 05/26" (enthält das Wort "Umsatzsteuer" nicht), "USt-Vorauszahlung IV/2025",
# "Umsatzsteuer-Sondervorauszahlung ... 1/11", "ERSTATT... UMS.ST" (ASCII ohne Punkt-Trennung),
# OSS-Zahlungen werden zusätzlich anhand der konfigurierten Unternehmenskennungen erkannt.
# \bust\b matcht "USt-Vorauszahlung"/"USt 2024", aber nicht "August" oder "Verlust".
_UST_FA_RE = re.compile(
    r'umsatzst|mehrwertst|um\.steuer|ums\.st|\bust\b|\bustva\b|\buva\b|\bmwst\b',
    re.IGNORECASE)
# ESt/Soli/GewSt-Marker erkennen gemischte FA-Sammelzahlungen ("ESt 2024 und USt 2024
# Sammelzahlung"). Die dürfen NICHT pauschal als USt-Betriebsausgabe laufen - konservativ
# draußen lassen und manuell aufteilen.
_NICHT_UST_STEUER_RE = re.compile(
    r'einkommensteuer|eink\.?\s?steuer|gewerbesteuer|gew\.?\s?steuer|\bgewst\b|\best\b'
    r'|solidarit|kirchensteuer',
    re.IGNORECASE)
_AT_FINANZAMT_RE = re.compile(r'finanzamt\s+\S*sterreich', re.IGNORECASE)
# Zahlstelle des Fiskus. Der FYRST-Export liefert Umlaute teils zerschossen
# ("Berliner FinanzCumter" statt "Finanzämter"), daher \w*mter statt fester Umlautvariante.
_FA_ZAHLSTELLE_RE = re.compile(r'finanzamt|finanz\w*mter|bundeskasse|steuerkasse', re.IGNORECASE)


def _is_ust_finanzamt_transaction(row: dict, profile: dict | None = None) -> bool:
    """True für reine USt-Geldflüsse mit dem Fiskus (DE-UVA/USt-VZ/Sondervorauszahlung/
    OSS/AT-USt). Gemischte Zahlungen mit zusätzlichem ESt-/GewSt-/Soli-Marker liefern False."""
    text = f"{row.get('counterparty') or ''} {row.get('purpose') or ''}"
    kennungen = [str((profile or {}).get(key) or '').strip().casefold()
                 for key in ('oss_kassenzeichen', 'ust_idnr')]
    eigene_kennung = any(kennung and kennung in text.casefold() for kennung in kennungen)
    if not (_UST_FA_RE.search(text) or _AT_FINANZAMT_RE.search(text) or eigene_kennung):
        return False
    return not _NICHT_UST_STEUER_RE.search(text)


def _ust_finanzamt_outflow(row: dict, profile: dict | None = None) -> bool:
    """Privatabflüsse bleiben privat, auch wenn "MwSt" im Text steht - sonst zählte derselbe
    Betrag zugleich als Privatentnahme und als EÜR-Betriebsausgabe (Codex-P1 10.08.2026)."""
    return (
        row.get('direction') == 'outflow'
        and not _is_private_bank_transaction(row, profile=profile)
        and _is_ust_finanzamt_transaction(row, profile=profile)
    )


def _ust_finanzamt_inflow(row: dict, profile: dict | None = None) -> bool:
    """Eingänge zusätzlich gegen die Zahlstelle prüfen: ein Kundeneingang mit "inkl.
    Umsatzsteuer" im Verwendungszweck wäre sonst eine erfundene Betriebseinnahme. Bei
    Ausgängen ist der Marker allein ausreichend - dort verschiebt ein Fehltreffer nur die
    Zeile zwischen zwei EÜR-Ausgabentöpfen, nicht den Gewinn."""
    return (
        row.get('direction') == 'inflow'
        and _is_ust_finanzamt_transaction(row, profile=profile)
        and bool(_FA_ZAHLSTELLE_RE.search(f"{row.get('counterparty') or ''} {row.get('purpose') or ''}"))
    )


def _unklarer_fiskus_inflow(row: dict, profile: dict | None = None) -> bool:
    """Eingang von einer Fiskus-Zahlstelle ohne erkennbare Steuerart.
    Nur USt-Erstattungen sind Betriebseinnahme - solche Eingänge bleiben bis zur Klärung
    ausserhalb der EÜR, statt still als Betriebseinnahme mitzulaufen."""
    return (
        row.get('direction') == 'inflow'
        and bool(_FA_ZAHLSTELLE_RE.search(f"{row.get('counterparty') or ''} {row.get('purpose') or ''}"))
        and not _is_ust_finanzamt_transaction(row, profile=profile)
    )


def _business_bank_outflow(row: dict, profile: dict | None = None) -> bool:
    return (
        row.get('direction') == 'outflow'
        and not _is_private_bank_transaction(row, profile=profile)
        and not _is_tax_or_internal_bank_transaction(row)
        and not _ust_finanzamt_outflow(row, profile=profile)
    )


def _money_sum(rows: list[dict], predicate) -> float:
    return round(sum(float(row.get('amount') or 0.0) for row in rows if predicate(row)), 2)


def _euer_profit(einnahmen: float, business_outflow: float, ust_fa_outflow: float,
                 ust_fa_inflow: float) -> float:
    """EÜR-Gewinn nach §11 EStG: gezahlte USt mindert, erstattete USt erhöht den Gewinn."""
    return round(float(einnahmen or 0.0) + ust_fa_inflow - business_outflow - ust_fa_outflow, 2)


def _apply_ust_fa_to_euer(output: dict, bank_rows: list[dict], profile: dict | None = None) -> dict:
    """USt-Zahlungen ans Finanzamt in output['gewinn_euer']/['est_schaetzung'] nachziehen (§11
    EStG Abflussprinzip). output['gewinn_euer']/['betriebsausgaben'] stammen aus
    steuerpaket_native.rechner._period_profit_inputs, die ausschließlich belegtransaktion liest
    (type='expense', netto*biz_share) - USt-Vorauszahlungen erzeugen dort nie eine Zeile und
    fehlen deshalb strukturell (derselbe Fehler, den der 08-11-Fix in _euer_profit für den
    separaten bank-basierten Pfad bereits behoben hat - hier der Beleg-basierte Pfad, den zwei
    XLSX-Ausgaben direkt aus output lesen). Ohne Delta unverändert zurückgeben (keine Kopie nötig)."""
    delta = round(_money_sum(bank_rows, lambda row: _ust_finanzamt_outflow(row, profile=profile)) - _money_sum(bank_rows, lambda row: _ust_finanzamt_inflow(row, profile=profile)), 2)
    if not delta:
        return output
    out = dict(output)
    out['betriebsausgaben'] = round(float(out.get('betriebsausgaben') or 0.0) + delta, 2)
    out['gewinn_euer'] = round(float(out.get('gewinn_euer') or 0.0) - delta, 2)
    # Gleiche Formel wie berechne_est_schaetzung (rechner.py) - Clamp bei 0, kein negativer ESt-Ausweis.
    out['est_schaetzung'] = max(0.0, round(out['gewinn_euer'] * float(out.get('est_satz') or 0.0), 2))
    out['est_noch_offen'] = round(out['est_schaetzung'] - float(out.get('est_bereits_bezahlt') or 0.0), 2)
    return out


async def _fetch_bank_rows_for_period(db: aiosqlite.Connection, period_year: int, period_kind: str,
                                      period_index: int) -> list[dict]:
    """Bank-Zeilen für Monat oder Quartal (3 Monate summiert) - Pattern wie
    _fetch_private_outflow_months (finance_cockpit_repo.py)."""
    months = range((period_index - 1) * 3 + 1, period_index * 3 + 1) if period_kind == 'quartal' else [period_index]
    rows: list[dict] = []
    for month in months:
        rows.extend(await _fetch_bank_transactions(db, period_year, month))
    return rows


def _monolith_kz66_bank_supplement(bank_rows: list[dict], profile: dict | None = None) -> float:
    """Bruecke fuer bekannte DE-Belegfaelle, die im Monolith aus FYRST/Entscheidungsliste
    vorsteuerwirksam waren, in FYNESTRA aber noch nicht als LexOffice-Beleg mit ust_amount
    vorliegen. Bewusst eng gehalten: keine pauschale 19/119-Logik ueber alle Bankausgaben.
    """
    total = 0.0
    for row in bank_rows:
        if row.get('expense_id') or row.get('status') == 'matched':
            continue
        if not _business_bank_outflow(row, profile=profile):
            continue
        text = f"{row.get('counterparty') or ''} {row.get('purpose') or ''}".lower()
        if any(token.casefold() in text for token in rule_strings('de_vat_bank_markers')):
            amount = float(row.get('amount') or 0.0)
            total += amount / 1.19 * 0.19
    return round(total, 2)


def _monolith_summary_private_outflow(bank_rows: list[dict], profile: dict | None = None) -> float:
    return _money_sum(
        bank_rows,
        lambda row: row.get('direction') == 'outflow' and _is_private_bank_transaction(row, profile=profile),
    )


def _steuer_zusammenfassung_xlsx_bytes(prefix: str, period_label: str, output: dict, coverage: dict, profile: dict | None = None) -> bytes:
    """Baut DE_00_STEUER_ZUSAMMENFASSUNG.xlsx im Monolith-Layout aus den FYNESTRA-eigenen
    Kennzahlen (build_live_steuer_zusammenfassung = dieselbe Wahrheit wie die UI-Vorschau).
    Nur real abgeleitete Werte; Sektionen ohne Live-Datenbasis (Betriebsausgaben-Kategorien,
    Privatentnahmen-Details) bleiben bewusst weg, statt Zahlen zu erfinden."""
    import openpyxl  # lokaler Import: Dependency nur fuer den xlsx-Pfad geladen

    oss = output.get('oss', {}) or {}
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Uebersicht'
    ws.column_dimensions['A'].width = 42
    ws.column_dimensions['B'].width = 16
    ws.column_dimensions['C'].width = 60

    num_fmt = '#,##0.00'

    def row(label: str = '', value: object = None, note: str = '') -> None:
        ws.append([label, value, note])
        if isinstance(value, (int, float)):
            ws.cell(row=ws.max_row, column=2).number_format = num_fmt

    def num(key: str) -> float:
        return round(float(output.get(key, 0.0) or 0.0), 2)

    row(f'Uebersicht STEUERPAKET {prefix} - {_profilwert(profile, "company_name")} | Steuerberater-DE')
    row('Quelle', None, 'FYNESTRA-eigene Betraege (build_live_steuer_zusammenfassung) - read-only Vorschau, bitte durch Steuerberaterin validieren')
    row()
    row('EINNAHMEN')
    row('Einnahmen (brutto)', num('einnahmen_brutto'))
    row('davon Ausgangs-USt', num('ausgangs_ust'))
    row('Nettoumsatz', num('einnahmen_netto'))
    row()
    row('UMSATZSTEUER')
    row('Ausgangs-USt', num('ausgangs_ust'))
    row('Vorsteuer (Kz66)', num('vorsteuer_kz66'))
    # output['vorsteuer_kz62'] traegt die Vorsteuer aus innergem. Erwerb (rechner mappt
    # summen['igerwerb_vorsteuer_kz61'] dorthin) - daher als Kz61 labeln, nicht als Einfuhr-USt Kz62.
    row('Innergem. Erwerb Vorsteuer (Kz61)', num('vorsteuer_kz62'))
    row('USt-Zahllast', num('ust_zahllast'))
    row('Bereits bezahlt', num('ust_bereits_bezahlt'))
    row('Noch offen', num('ust_noch_offen'))
    row()
    row('OSS (EU B2C excl. DE+AT)')
    row('OSS Nettoumsatz gesamt', round(float(oss.get('gesamt_netto', 0.0) or 0.0), 2))
    row('OSS USt gesamt', round(float(oss.get('gesamt_ust', 0.0) or 0.0), 2))
    # Je Bestimmungsland UND Satz - so wird die OSS-Meldung abgegeben, nicht als Summe.
    for eintrag in (oss.get('nach_land') or []):
        if not isinstance(eintrag, dict):
            continue
        land = eintrag.get('land') or 'unbekannt'
        satz = round(float(eintrag.get('satz') or 0.0) * 100, 2)
        row(f'  {land} ({satz} %)', round(float(eintrag.get('bemessung', 0.0) or 0.0), 2),
            f"USt {round(float(eintrag.get('ust', 0.0) or 0.0), 2)}")
    # ⛔ Nicht bestimmte EU-Umsätze gehören sichtbar in dieselbe Sektion, sonst sieht
    # eine unvollständige OSS-Meldung vollständig aus.
    offen = oss.get('nicht_bestimmt') or {}
    if int(offen.get('count', 0) or 0) > 0:
        row('  NICHT BESTIMMT', round(float(offen.get('brutto', 0.0) or 0.0), 2),
            f"{int(offen.get('count', 0))} EU-Umsatz/Umsätze ohne steuerliche "
            'Klassifizierung - NICHT in den Summen oben enthalten')
    row()
    row('EINKOMMENSTEUER (SCHAETZUNG)')
    row('Betriebsausgaben', num('betriebsausgaben'))
    row('Gewinn (EUeR)', num('gewinn_euer'))
    est_satz = round(float(output.get('est_satz', 0.0) or 0.0) * 100, 1)
    row('ESt-Schaetzung', num('est_schaetzung'), f'Schaetzsatz {est_satz}% inkl. Soli - nicht verbindlich')
    row('Bereits bezahlt (VZ)', num('est_bereits_bezahlt'))
    row('Noch offen (Schaetzg.)', num('est_noch_offen'))
    row()
    row('DATENQUALITAET (ABGLEICH-STATUS)')
    row('Periode', None, period_label)
    row('Records gesamt', int(coverage.get('record_count', 0) or 0))
    row('Klassifiziert', int(coverage.get('classified_records', 0) or 0))
    row('Unklassifiziert', int(coverage.get('unclassified_records', 0) or 0))
    row('Storniert (ausgeschlossen)', int(coverage.get('cancelled_records', 0) or 0))
    row('Abdeckung', None, f"{round(float(coverage.get('coverage_pct', 0.0) or 0.0), 1)}% ({coverage.get('status', '?')}/{coverage.get('confidence', '?')})")

    # Titelzeile (erste Zeile ist der Titel-String) dunkelblau wie die AT-Excels.
    _apply_xlsx_row_style(ws, 1, 'titel', ws.max_column)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _belege_mapping_xlsx_bytes(prefix: str, period_label: str, output: dict, private_outflow: float, einnahmen_euer: float) -> bytes:
    """Baut DE_00_BELEGE_MAPPING.xlsx (EUeR-/Monats-Kennzahlen) aus FYNESTRA-Daten.
    EUeR-Basis (Einnahmen/Betriebsausgaben/Gewinn) + USt-Zahllast = echte Werte aus dem
    rechner; Privatentnahmen aus dem Cockpit-Pfad; ESt = klar gekennzeichnete Schaetzung.
    Betriebsausgaben-Fein-Kategorien bleiben weg (FYNESTRA hat nur eine Sammelkategorie -
    keine erfundene Aufschluesselung). GewSt wird nicht geschaetzt (kein Hebesatz-Modell)."""
    import openpyxl  # lokaler Import: Dependency nur fuer den xlsx-Pfad geladen

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Kennzahlen'
    ws.column_dimensions['A'].width = 44
    ws.column_dimensions['B'].width = 16
    ws.column_dimensions['C'].width = 62
    num_fmt = '#,##0.00'

    def row(label: str = '', value: object = None, note: str = '') -> None:
        ws.append([label, value, note])
        if isinstance(value, (int, float)):
            ws.cell(row=ws.max_row, column=2).number_format = num_fmt

    def num(key: str) -> float:
        return round(float(output.get(key, 0.0) or 0.0), 2)

    row(f'Uebersicht MONATS-KENNZAHLEN - {period_label} (FYNESTRA)')
    row('Quelle', None, 'FYNESTRA-eigene Daten (EUeR-Basis); Steuerruecklage = Schaetzung, nicht verbindlich')
    row()
    row('EUeR (§4 Abs. 3 EStG)')
    # EUeR-Einnahmenbasis = die Profit-Basis hinter gewinn_euer (realisierte Gesamteinnahmen
    # inkl. OSS/AT/steuerfrei), NICHT output['einnahmen_netto'] (= nur Kz81-USt-Bemessung).
    # So rechnet Einnahmen - Betriebsausgaben = Gewinn konsistent auf.
    row('Einnahmen netto (realisiert)', round(float(einnahmen_euer or 0.0), 2))
    row('Betriebsausgaben (biz_share-gewichtet)', num('betriebsausgaben'),
        'Fein-Kategorisierung in FYNESTRA nicht verfuegbar (eine Sammelkategorie)')
    row('Gewinn vor Steuern (EUeR)', num('gewinn_euer'))
    row()
    row('PRIVATENTNAHMEN / PRIVATE ABFLUESSE')
    row('Privatentnahmen gesamt', round(float(private_outflow or 0.0), 2),
        'Kein Betriebsaufwand - nicht in EUeR')
    row()
    row('UMSATZSTEUER')
    row('USt-Zahllast', num('ust_zahllast'))
    row('Noch offen', num('ust_noch_offen'))
    row()
    row('STEUERRUECKLAGE (SCHAETZUNG - nicht verbindlich)')
    est_satz = round(float(output.get('est_satz', 0.0) or 0.0) * 100, 1)
    row('ESt-Schaetzung (inkl. Soli)', num('est_schaetzung'),
        f'Schaetzsatz {est_satz}% auf Gewinn EUeR - nur Ruecklage, verbindlich nur Steuerbescheid')
    row('Noch offen (Schaetzung)', num('est_noch_offen'))
    row()
    row('Hinweis', None,
        'GewSt-Ruecklage in FYNESTRA nicht berechnet (kein Hebesatz-/Bescheid-Modell); '
        'Cashflow-/Bankeingang-Sicht separat im Kontoauszug.')

    # Titelzeile (erste Zeile ist der Titel-String) dunkelblau wie die AT-Excels.
    _apply_xlsx_row_style(ws, 1, 'titel', ws.max_column)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


@dataclass(frozen=True)
class _BelegEmbed:
    arcname: str
    data: bytes
    datev_type: str   # DATEV-Belegtyp fuer den Master-Manifest-Index (eingangsrechnung/...)
    note: str         # Hinweis-Spalte im Master-Manifest
    source_id: str = ''


def _safe_beleg_basename(path: str) -> str:
    base = os.path.basename(path.replace('\\', '/').rstrip('/'))
    safe = _safe_zip_part(base).split('/')[-1]
    return safe or 'beleg'


def _resolve_beleg_real(path: str, resolve_roots: tuple[str, ...]) -> Optional[str]:
    """Loest einen beleg_path zu einem realen Dateipfad auf. Absolute Pfade direkt
    (GoogleDrive-Mount). Relative Pfade gegen die konfigurierten Basen (Belegdatenbank +
    DB-Ordner) - dabei TRAVERSAL-confined: der aufgeloeste Pfad muss UNTER der jeweiligen Basis
    bleiben (sonst koennte '../../etc/...' ausbrechen). NUL-Byte o.ae. -> None (best effort)."""
    try:
        if os.path.isabs(path):
            return os.path.realpath(path)
        for root in resolve_roots:
            real_root = os.path.realpath(root)
            cand = os.path.realpath(os.path.join(root, path))
            if (cand == real_root or cand.startswith(real_root + os.sep)) and os.path.exists(cand):
                return cand
        return None
    except ValueError:
        return None


# Zusatz im Manifest, wenn ein Beleg auf eine Datei zeigt, die schon für einen anderen Beleg im Paket
# liegt (Teilbelege einer Rechnung, Migration 104). `_monolith_receipt_embeds` erkennt ihn wieder.
_GLEICHE_DATEI = ' (dieselbe Datei wie ein anderer Beleg)'


def _belege_enthalten(manifest_rows: list[list[object]]) -> int:
    """Belege, die das Paket enthält, gezählt an den Manifest-Einträgen und nicht an den
    eingebetteten Dateien: Teilbelege einer Rechnung teilen sich eine Datei (Migration 104). Die
    Zahl der Dateien zählte den zweiten Teil als fehlend (adversarischer Review Teilbelege, P2)."""
    return sum(1 for zeile in manifest_rows[1:] if zeile[6] == 'enthalten')


def _prepare_beleg_embeds(folder: str, beleg_rows: list[dict],
                          resolve_roots: tuple[str, ...] = ()) -> tuple[list[list[object]], list[_BelegEmbed]]:
    """Validiert + liest die Beleg-Dateien des Periodenscopes fuer die klassifizierte Ablage.
    Liefert (Manifest-Zeilen, Embeds). Jede Datei wird pfad-sicher behandelt: Endungs-Allowlist
    (Sicherheitsgrenze gegen secret.key/.env/.db), realpath + regulaere Datei (kein Verzeichnis/
    FIFO/Symlink-Ziel-Ordner), Pro-Datei- und Gesamt-Groessen-Cap. Jeder Fehler wird zu einer
    Manifest-Zeile - das Bundle bricht NIE ab (best effort), und die Unvollstaendigkeit ist
    transparent statt verschwiegen."""
    manifest_rows: list[list[object]] = [[
        'Klassifikation', 'Datum', 'Beleg-Nr', 'Partner', 'Brutto', 'Quelldatei',
        'Status', 'Ziel im Paket / Grund',
    ]]
    embeds: list[_BelegEmbed] = []
    used_arcnames: set[str] = set()
    # Aufgelöster Pfad -> Ziel im Paket. Teilbelege einer Rechnung (Migration 104) tragen dieselbe
    # PDF; sie gehört einmal ins Paket, sonst stünde dieselbe Rechnung doppelt in DATEV.
    eingebettet: dict[str, str] = {}
    total_bytes = 0

    for row in beleg_rows:
        klass = row['beleg_classification']
        sub = _BELEG_KLASS_FOLDER.get(klass)
        label = _BELEG_KLASS_LABEL.get(klass, str(klass))
        path = row.get('beleg_path')
        basename = os.path.basename(str(path).replace('\\', '/').rstrip('/')) if path else ''

        def _row(status: str, detail: str) -> list[object]:
            return [
                label, row.get('date') or '', row.get('invoice_number') or '',
                row.get('partner_name') or '',
                row['brutto'] if row.get('brutto') is not None else '',
                basename, status, detail,
            ]

        if sub is None:
            manifest_rows.append(_row('uebersprungen', f'Unbekannte Klassifikation: {klass}'))
            continue
        if not path:
            manifest_rows.append(_row('fehlt', 'Kein Beleg-Pfad hinterlegt'))
            continue
        ext = os.path.splitext(str(path))[1].lower()
        if ext not in _BELEG_ALLOWED_EXT:
            manifest_rows.append(_row('uebersprungen', f'Dateityp nicht zugelassen ({ext or "ohne Endung"})'))
            continue
        real = _resolve_beleg_real(str(path), resolve_roots)
        if real is None:
            manifest_rows.append(_row('nicht_gefunden', 'Datei am hinterlegten Pfad nicht gefunden'))
            continue
        # Symlink-Bypass schliessen: auch die Endung des AUFGELOESTEN Pfades muss zugelassen
        # sein (sonst zoege ein Symlink 'x.pdf' -> '/etc/passwd' eine Geheimdatei ins Bundle).
        if os.path.splitext(real)[1].lower() not in _BELEG_ALLOWED_EXT:
            manifest_rows.append(_row('uebersprungen', 'Aufgeloester Pfad ist kein zugelassener Belegtyp'))
            continue
        if real in eingebettet:
            manifest_rows.append(_row('enthalten', eingebettet[real] + _GLEICHE_DATEI))
            continue
        # TOCTOU-/Symlink-/FIFO-sicheres Oeffnen ueber den geteilten Helfer (O_NOFOLLOW + fstat-on-fd).
        # Die Per-Datei- und Gesamt-Cap-Politik + die ehrlichen Manifest-Zeilen bleiben hier (fachlich
        # bundle-spezifisch); der Helfer liefert nur das offene File + fstat zurueck.
        # Residual (akzeptiert, dokumentiert): ein Hardlink mit erlaubter Endung ist per Datei-Op
        # nicht von einer regulaeren Datei unterscheidbar - relevant nur bei lokalem Schreibzugriff
        # auf den eigenen Beleg-Ordner; beleg_path ist DB-Datenbestand, kein API-Eingabewert.
        try:
            fd = open_nofollow_fd(real)
            fh, st = regular_reader(fd)
            with fh:   # uebernimmt den fd, schliesst sicher (auch bei continue)
                if st.st_size > _BELEG_MAX_FILE_BYTES:
                    manifest_rows.append(_row('uebersprungen', f'Datei zu gross ({st.st_size // (1024 * 1024)} MB > 30 MB)'))
                    continue
                if total_bytes + st.st_size > _BELEG_MAX_TOTAL_BYTES:
                    manifest_rows.append(_row('uebersprungen', 'Gesamt-Groessenlimit des Bundles erreicht'))
                    continue
                data = fh.read(_BELEG_MAX_FILE_BYTES + 1)   # read() fuellt trotz Short-Reads
            if len(data) > _BELEG_MAX_FILE_BYTES:
                manifest_rows.append(_row('uebersprungen', 'Datei waehrend des Lesens zu gross geworden'))
                continue
        except SafeLocalReadNotRegular:
            manifest_rows.append(_row('nicht_gefunden', 'Kein regulaeres File'))
            continue
        except (OSError, ValueError) as exc:
            manifest_rows.append(_row('nicht_gefunden', f'Lesefehler: {exc.__class__.__name__}'))
            continue

        # Kollisionsfreier Ziel-Dateiname (gleicher Basename in derselben Klasse -> Suffix).
        safe = _safe_beleg_basename(str(path))
        arc = f'{folder}/{sub}/{safe}'
        if arc in used_arcnames:
            stem, dot, suffix = safe.rpartition('.')
            i = 2
            while arc in used_arcnames:
                cand = f'{stem}_{i}{dot}{suffix}' if dot else f'{safe}_{i}'
                arc = f'{folder}/{sub}/{cand}'
                i += 1
        used_arcnames.add(arc)
        total_bytes += len(data)
        embeds.append(_BelegEmbed(
            arcname=arc, data=data,
            datev_type=_BELEG_KLASS_DATEV.get(klass, 'sonstiges'),
            note=f'Eingebetteter Beleg ({label}).',
            source_id=str(row.get('id') or ''),
        ))
        eingebettet[real] = f'{sub}/{os.path.basename(arc)}'
        manifest_rows.append(_row('enthalten', eingebettet[real]))

    return manifest_rows, embeds


def _ustva_status(data: dict, period_kind: str) -> tuple[str, list[str]]:
    if period_kind == 'jahr':
        return 'nicht_periodisch', ['Jahreszeitraum ist keine UStVA-Voranmeldung.']
    if data['total'] == 0:
        return 'leer', ['Keine Paketdaten im Zeitraum.']
    issues: list[str] = []
    luecke = data['ausgang_luecke']['aktuell']
    review = data['vorsteuer']['review_auslands_ust']
    if int(luecke['count']) > 0:
        issues.append(f"{luecke['count']} offene Ausgangsumsätze, Netto {float(luecke['netto']):.2f} EUR")
    if int(review['count']) > 0:
        issues.append(f"{review['count']} Vorsteuer-Belege mit ungeklärter ausländischer USt")
    return ('einreichbar' if not issues else 'klaeren', issues)


def _ustva_rows(data: dict, status: str, issues: list[str], period_label: str) -> list[list[object]]:
    rows: list[list[object]] = [
        ['UStVA-Zusammenfassung', period_label],
        ['Status', status],
        ['Hinweis', 'Aus bestehenden tax_report-Werten erzeugt. Keine Steuer-KZ oder Belege werden neu erzeugt.'],
        [],
        ['Kennziffer', 'Label', 'Gruppe', 'Bemessung_EUR', 'Steuer_EUR', 'In_Zahllast', 'Nachrichtlich'],
    ]
    for item in data['ustva']['ausgang']:
        kz = item['kz_base']
        if item.get('kz_tax') and item['kz_tax'] != item['kz_base']:
            kz = f"{item['kz_base']}/{item['kz_tax']}"
        rows.append([
            kz,
            item['label'],
            item['kategorie'],
            f"{float(item['bemessung']):.2f}",
            '' if item['kategorie'] == 'steuerfrei' else f"{float(item['steuer']):.2f}",
            'ja' if item['in_zahllast'] else 'nein',
            'nein',
        ])
    oss = data['ustva']['oss']
    if int(oss['count']) > 0:
        rows.append([oss['kz'], 'OSS EU-B2C nachrichtlich', 'oss', f"{float(oss['bemessung']):.2f}", f"{float(oss['ust_bestimmungsland']):.2f}", 'nein', 'ja'])
    summen = data['ustva']['summen']
    rows.append(['66', 'Abziehbare Vorsteuer (Rechnungen)', 'vorsteuer', '', f"{-float(summen['vorsteuer_kz66']):.2f}", 'ja', 'nein'])
    if abs(float(summen.get('vorsteuer_kz67', 0.0))) > 0:
        rows.append(['67', 'Vorsteuer aus § 13b-Leistungen', 'vorsteuer', '', f"{-float(summen['vorsteuer_kz67']):.2f}", 'ja', 'nein'])
    rows.extend([
        ['83', 'Zahllast / Erstattung', 'ergebnis', '', f"{float(summen['zahllast']):.2f}", 'ja', 'nein'],
        [],
        ['Offene Punkte'],
        *[[issue] for issue in (issues or ['Keine offenen Punkte aus der UStVA-Bereitschaft.'])],
    ])
    return rows


def _authority_ustva_rows(
    authority: UstvaAuthority,
    period_label: str,
    live_status: str,
    live_issues: list[str],
) -> list[list[object]]:
    rows: list[list[object]] = [
        ['UStVA-Zusammenfassung', period_label],
        ['Status', 'eingereicht/final'],
        ['Quelle', authority.source_file],
        ['Hinweis', 'Eingereichte UStVA aus ustva_authority. Diese Werte schlagen die laufende Arbeitsberechnung.'],
        [],
        ['Kennziffer', 'Label', 'Gruppe', 'Bemessung_EUR', 'Steuer_EUR', 'In_Zahllast', 'Nachrichtlich'],
    ]

    def add(kz: str, label: str, group: str, base: float | None, tax: float | None, in_zahllast: bool, nachrichtlich: bool = False) -> None:
        if base is None and tax is None:
            return
        rows.append([
            kz,
            label,
            group,
            '' if base is None else f'{float(base):.2f}',
            '' if tax is None else f'{float(tax):.2f}',
            'ja' if in_zahllast else 'nein',
            'ja' if nachrichtlich else 'nein',
        ])

    add('81', 'Steuerpflichtige Inlandsumsätze 19 %', 'steuerpflichtig', authority.kz81_base, authority.kz81_tax, True)
    add('37', 'Summe der Umsatzsteuer laut eingereichter UStVA', 'summe_ust', None, authority.kz37_summe_ust, True)
    add('89', 'Innergemeinschaftlicher Erwerb', 'igerwerb', authority.kz89_base, authority.kz89_tax, True)
    add('84', 'Leistungen nach § 13b', 'reverse_charge', authority.kz84_base, authority.kz84_tax, True)
    add('43', 'Steuerfreie Umsätze ohne Vorsteuerabzug', 'steuerfrei', authority.kz43_base, None, False)
    add('45', 'OSS / EU-B2C nachrichtlich', 'oss', authority.kz45_base, None, False, True)
    add('60', 'Weitere nicht steuerbare Umsätze', 'steuerfrei', authority.kz60_base, None, False, True)
    add('66', 'Vorsteuer - mindert die Zahlung', 'vorsteuer', None, -float(authority.kz66_vorsteuer) if authority.kz66_vorsteuer is not None else None, True)
    add('61', 'Vorsteuer aus innergemeinschaftlichem Erwerb', 'vorsteuer', None, -float(authority.kz61) if authority.kz61 is not None else None, True)
    add('67', 'Vorsteuer aus § 13b', 'vorsteuer', None, -float(authority.kz67) if authority.kz67 is not None else None, True)
    add('62', 'Weitere abziehbare Vorsteuer', 'vorsteuer', None, -float(authority.kz62_vorsteuer) if authority.kz62_vorsteuer is not None else None, True)
    add('83', 'Zahllast / Erstattung', 'ergebnis', None, authority.kz83_zahllast, True)

    rows.extend([
        [],
        ['Live-Arbeitsberechnung'],
        ['Status', live_status],
        *[[issue] for issue in (live_issues or ['Keine offenen Punkte aus der UStVA-Bereitschaft.'])],
    ])
    return rows


def _ausgang_rows(belegliste: dict, period_label: str) -> list[list[object]]:
    rows: list[list[object]] = [
        ['Ausgangsrechnungen / Einnahmen', period_label],
        ['Hinweis', 'DATEV-taugliche Arbeitsliste. Kein DATEV-EXTF-Buchungsstapel und keine neue Kontierung.'],
        [],
        [
            'Datum', 'Belegart', 'Klassifizierung', 'Belegnummer', 'Kunde', 'Land',
            'Netto_EUR', 'USt_EUR', 'Brutto_EUR', 'KZ', 'DATEV_Konto', 'DATEV_Gegenkonto',
            'BU_Schluessel', 'Belegpfad', 'Quelle', 'Externe_ID', 'Beschreibung',
        ],
    ]
    for item in belegliste['belege']:
        rows.append([
            item['date'],
            'Ausgangsrechnung',
            item['status_label'],
            item['invoice_number'],
            item['customer_name'],
            item['customer_land'],
            '' if item['netto'] is None else f"{float(item['netto']):.2f}",
            '' if item['ust_amount'] is None else f"{float(item['ust_amount']):.2f}",
            '' if item['brutto'] is None else f"{float(item['brutto']):.2f}",
            item['kz'],
            item['datev_konto'],
            item['datev_gegenkonto'],
            item['datev_bu_schluessel'],
            item['beleg_path'],
            item['source'],
            item['external_id'],
            item['description'],
        ])
    return rows


def _vorsteuer_rows(vorsteuer: dict, period_label: str) -> list[list[object]]:
    rows: list[list[object]] = [
        ['Eingangsrechnungen / Vorsteuer', period_label],
        ['Hinweis', 'DATEV-taugliche Arbeitsliste aus bestehender Vorsteuer-Belegliste. Keine neuen Steuer-KZ.'],
        [],
        [
            'Datum', 'Belegart', 'Klassifizierung', 'Belegnummer', 'Lieferant', 'Land',
            'Kategorie', 'Kostenart', 'Netto_EUR', 'USt_EUR', 'Brutto_EUR',
            'Vorsteuer_gewichtet_EUR', 'KZ', 'DATEV_Konto', 'DATEV_Kontoname',
            'DATEV_Gegenkonto', 'BU_Schluessel', 'Kontierungsstatus', 'Belegpfad',
            'Quelle', 'Externe_ID', 'Beschreibung',
        ],
    ]
    for item in vorsteuer['belege']:
        rows.append([
            item['date'],
            'Eingangsrechnung',
            item['status_label'],
            item['invoice_number'],
            item['vendor_name'],
            item['vendor_land'],
            item['category_name'],
            item['cost_type'],
            '' if item['netto'] is None else f"{float(item['netto']):.2f}",
            '' if item['ust_amount'] is None else f"{float(item['ust_amount']):.2f}",
            '' if item['brutto'] is None else f"{float(item['brutto']):.2f}",
            f"{float(item['vorsteuer_gewichtet']):.2f}",
            item['kz'],
            item['datev_konto'],
            item['datev_konto_name'],
            item['datev_gegenkonto'],
            item['datev_bu_schluessel'],
            item['datev_kontierungsstatus'],
            item['beleg_path'],
            item['source'],
            item['external_id'],
            item['description'],
        ])
    return rows


def _oss_rows(data: dict, belegliste: dict, period_label: str) -> list[list[object]]:
    rows: list[list[object]] = [
        ['OSS-Arbeitsliste', period_label],
        ['Hinweis', 'Nicht amtliche BOP-CSV. Separate BZSt/OSS-Meldung bleibt Folgeprozess.'],
        ['OSS_Belege', data['ustva']['oss']['count']],
        ['Bemessung_EUR', f"{float(data['ustva']['oss']['bemessung']):.2f}"],
        ['USt_Bestimmungsland_EUR', f"{float(data['ustva']['oss']['ust_bestimmungsland']):.2f}"],
        [],
        ['Datum', 'Belegart', 'Klassifizierung', 'Belegnummer', 'Kunde', 'Land', 'Netto_EUR', 'USt_EUR', 'Brutto_EUR', 'Quelle', 'Externe_ID'],
    ]
    for item in belegliste['belege']:
        if item['status'] != 'oss':
            continue
        rows.append([
            item['date'], 'Ausgangsrechnung', item['status_label'], item['invoice_number'],
            item['customer_name'], item['customer_land'],
            '' if item['netto'] is None else f"{float(item['netto']):.2f}",
            '' if item['ust_amount'] is None else f"{float(item['ust_amount']):.2f}",
            '' if item['brutto'] is None else f"{float(item['brutto']):.2f}",
            item['source'], item['external_id'],
        ])
    return rows


def _at_rows(vat_ledger: dict, belegliste: dict, period_label: str) -> list[list[object]]:
    rows: list[list[object]] = [
        ['AT-UVA-Arbeitsliste', period_label],
        ['Hinweis', vat_ledger.get('hinweis', '')],
        [],
        ['Jurisdiktion', 'Belege', 'Bemessung_EUR', 'Steuer_EUR', 'Einreichbar'],
    ]
    for item in vat_ledger.get('jurisdictions', []):
        if item.get('jurisdiction') == 'AT':
            rows.append([item['jurisdiction'], item['count'], f"{float(item['bemessung']):.2f}", f"{float(item['steuer']):.2f}", 'ja' if item.get('einreichbar') else 'nein'])
    rows.extend([
        [],
        ['Datum', 'Belegart', 'Klassifizierung', 'Belegnummer', 'Kunde', 'Land', 'Netto_EUR', 'USt_EUR', 'Ledger', 'Quelle', 'Externe_ID'],
    ])
    for item in belegliste['belege']:
        if item['status'] != 'at_ledger':
            continue
        rows.append([
            item['date'], 'Ausgangsrechnung', item['status_label'], item['invoice_number'],
            item['customer_name'], item['customer_land'],
            '' if item['netto'] is None else f"{float(item['netto']):.2f}",
            '' if item['ust_amount'] is None else f"{float(item['ust_amount']):.2f}",
            item['ledger_jurisdiction'], item['source'], item['external_id'],
        ])
    return rows


def _kontierung_rows(vorsteuer: dict, period_label: str) -> list[list[object]]:
    open_items = [item for item in vorsteuer['belege'] if not (item.get('datev_konto') or '').strip()]
    rows: list[list[object]] = [
        ['Kontierungsbedarf Vorsteuer', period_label],
        ['Hinweis', 'Arbeitsliste ohne Kontovorschlag, ohne Kategorie-Aenderung und ohne BU-Schluessel-Ableitung.'],
        ['Offene_Eingangsrechnungen', len(open_items)],
        [],
        ['Datum', 'Belegart', 'Klassifizierung', 'Lieferant', 'Land', 'Belegnummer', 'Netto_EUR', 'USt_EUR', 'Kategorie', 'Kostenart', 'Mapping_Diagnose', 'Beschreibung'],
    ]
    for item in open_items:
        rows.append([
            item['date'], 'Eingangsrechnung', item['status_label'], item['vendor_name'], item['vendor_land'],
            item['invoice_number'],
            '' if item['netto'] is None else f"{float(item['netto']):.2f}",
            '' if item['ust_amount'] is None else f"{float(item['ust_amount']):.2f}",
            item['category_name'], item['cost_type'], item['mapping_status'], item['description'],
        ])
    return rows


def _manifest_rows(
    *,
    folder: str,
    period_label: str,
    package_type: str,
    status: str,
    issues: list[str],
    files: list[BundleFile],
    drive_folder_ref: Optional[str],
    embeds: list[_BelegEmbed] = (),
) -> list[list[object]]:
    rows: list[list[object]] = [
        ['Steuerberater-Uebergabe Manifest'],
        ['Paket', folder],
        ['Pakettyp', package_type],
        ['Zeitraum', period_label],
        ['Bereitschaft', status],
        ['Drive_Ziel', drive_folder_ref or 'nicht geschrieben - ZIP ist Drive-ready'],
        ['Schreibmodus', 'ZIP-Inhalt wird aus bestehenden Daten erzeugt; Drive-Ablage nur ueber separat bestaetigten Upload'],
        ['Grenze', 'Kein DATEV-EXTF-Buchungsstapel, keine Steuer-KZ-Erzeugung, keine Beleg-PDF-Erzeugung'],
        [],
        ['Sortierung', 'Ordner', 'Dateiname', 'Dokumentart', 'DATEV_Belegtyp', 'Status', 'Hinweis'],
    ]
    for index, file in enumerate(files, start=1):
        parts = file.arcname.split('/')
        rows.append([
            f'{index:02d}',
            '/'.join(parts[:-1]),
            parts[-1],
            file.kind,
            file.datev_type,
            file.status,
            file.note,
        ])
    # Eingebettete Beleg-PDFs (F1) gehoeren in den Master-ZIP-Index, nicht nur ins separate
    # 06_Belegablage_Manifest.csv (P3 #2: 'Master-Manifest = vollstaendiger ZIP-Index'). Index laeuft
    # nach den BundleFiles weiter; eingebettet heisst immer 'enthalten' (nur dann existiert ein Embed).
    for offset, embed in enumerate(embeds, start=len(files) + 1):
        parts = embed.arcname.split('/')
        rows.append([
            f'{offset:02d}',
            '/'.join(parts[:-1]),
            parts[-1],
            'beleg',
            embed.datev_type,
            'enthalten',
            embed.note,
        ])
    rows.extend([
        [],
        ['Offene Punkte'],
        *[[issue] for issue in (issues or ['Keine offenen Punkte aus der UStVA-Bereitschaft.'])],
    ])
    return rows


def _bundle_plan_rows(folder: str, period_label: str, files: list[BundleFile], drive_folder_ref: Optional[str]) -> list[list[object]]:
    rows: list[list[object]] = [
        ['Steuerpaket Bundle-Plan'],
        ['Zielpaket', folder],
        ['Zeitraum', period_label],
        ['Drive_Ziel', drive_folder_ref or 'ZIP lokal herunterladen und in Drive ablegen'],
        ['Schreibmodus', 'ZIP erzeugt; Cloud-Ablage nur ueber separat bestaetigten Drive-Upload'],
        [],
        ['Sortierung', 'Zielordner', 'Artefakt', 'DATEV_Belegtyp', 'Dateiname', 'Pflicht', 'Status', 'Quelle', 'Hinweis'],
    ]
    for index, file in enumerate(files, start=1):
        parts = file.arcname.split('/')
        rows.append([
            f'{index:02d}',
            '/'.join(parts[:-1]),
            file.kind,
            file.datev_type,
            parts[-1],
            'muss' if file.kind in {'manifest', 'paketbeschreibung', 'berater_email', 'ustva', 'ausgangsrechnung', 'eingangsrechnung'} else 'optional',
            file.status,
            'FYNESTRA tax-package',
            file.note,
        ])
    return rows


def _description_lines(folder: str, period_label: str, status: str, issues: list[str], files: list[BundleFile]) -> list[str]:
    return [
        'FYNESTRA Steuerpaket - Paketbeschreibung',
        '',
        f'Zielpaket: {folder}',
        f'Zeitraum: {period_label}',
        f'Bereitschaft: {status}',
        'Schreibmodus: ZIP-Download oder separat bestaetigter Drive-Upload; keine Belegkopien und keine Steuer-KZ-Erzeugung.',
        '',
        'Enthaltene Unterlagen:',
        *[f'- {file.arcname}: {file.kind} ({file.status})' for file in files],
        '',
        'Offene Punkte:',
        *[f'- {issue}' for issue in (issues or ['Keine offenen Punkte aus der UStVA-Bereitschaft.'])],
        '',
        'Grenzen:',
        '- Kein DATEV-EXTF-Buchungsstapel.',
        '- Keine neuen Steuer-Kennziffern.',
        '- Keine Belege oder Eigenbelege werden erzeugt.',
        '- Google Drive wird nur ueber den separaten bestaetigten Drive-Upload beschrieben.',
    ]


def _email_lines(folder: str, period_label: str, status: str, issues: list[str],
                 files: list[BundleFile], sperrbefund: 'Sperrbefund | None' = None) -> list[str]:
    # Der Warnblock steht auch hier VOR der Anrede. Die Ausnahme-Meldung der Sperre sagt zu,
    # dass ein übergangenes Paket eine Warnung im Kopf trägt - diese Zusage gilt für jeden
    # deutschen Pakettyp, nicht nur fuer das Monatspaket.
    return [
        *(_sperr_warnblock(sperrbefund) if sperrbefund is not None else []),
        f'Betreff: Steuerpaket {folder}',
        '',
        'Hallo,',
        '',
        f'anbei das FYNESTRA-Steuerpaket fuer {period_label}.',
        f'Status laut FYNESTRA: {status}.',
        '',
        'Enthaltene Unterlagen:',
        *[f'- {file.arcname.split("/")[-1]} ({file.kind})' for file in files],
        '',
        'Offene Punkte / Hinweise:',
        *[f'- {issue}' for issue in (issues or ['Keine offenen Punkte aus der UStVA-Bereitschaft.'])],
        '',
        'Wichtige Grenzen:',
        '- Google Drive wird nur ueber den separaten bestaetigten Drive-Upload beschrieben.',
        '- Die CSVs sind Arbeitslisten/Übergabeunterlagen, kein DATEV-EXTF-Buchungsstapel.',
        '- OSS/BOP und AT-UVA bleiben separate Folgeprozesse, soweit im Paket markiert.',
        '',
        'Viele Gruesse',
    ]


def _monolith_summary_xlsx_bytes(prefix: str, bank_rows: list[dict], output: dict, private_outflow: float, profile: dict | None = None) -> bytes:
    business_outflow = _money_sum(bank_rows, lambda row: _business_bank_outflow(row, profile=profile))
    ust_fa_outflow = _money_sum(bank_rows, lambda row: _ust_finanzamt_outflow(row, profile=profile))
    ust_fa_inflow = _money_sum(bank_rows, lambda row: _ust_finanzamt_inflow(row, profile=profile))
    package_outflow = round(business_outflow + ust_fa_outflow + float(private_outflow or 0.0), 2)

    def num(key: str) -> float:
        return round(float(output.get(key, 0.0) or 0.0), 2)

    kz61 = output.get('vorsteuer_kz61', output.get('vorsteuer_kz62'))
    rows = [
        [f'STEUERPAKET {prefix} - {_profilwert(profile, "company_name")} | Steuerberater-DE'],
        [],
        ['EINNAHMEN'],
        ['Einnahmen (brutto)', num('einnahmen_brutto')],
        ['davon Ausgangs-USt', num('ausgangs_ust')],
        ['Nettoumsatz', num('einnahmen_netto')],
        ['USt-Erstattung Finanzamt (Betriebseinnahme EÜR, §11 EStG)', ust_fa_inflow],
        [],
        ['AUSGABEN GESAMT'],
        ['Betriebliche Ausgaben (Kontoauszug)', business_outflow],
        ['USt-Zahlungen Finanzamt (Betriebsausgabe EÜR, §11 EStG)', ust_fa_outflow],
        ['Privatentnahmen / Private Abflüsse', private_outflow],
        ['Ausgaben gesamt (aus Geschäftskonto)', package_outflow],
        ['Betriebsausgaben gesamt', round(business_outflow + ust_fa_outflow, 2)],
        [],
        ['UMSATZSTEUER'],
        ['Vorsteuer (Kz66)', num('vorsteuer_kz66')],
        ['Innergem. Erwerb Vorsteuer (Kz61)', round(float(kz61 or 0.0), 2)],
        ['USt-Zahllast', num('ust_zahllast')],
        ['Bereits bezahlt', num('ust_bereits_bezahlt')],
        ['Noch offen', num('ust_noch_offen')],
        [],
        ['ERTRAGSTEUER / RUECKLAGE'],
        ['ESt-Schätzung', num('est_schaetzung')],
        ['Bereits bezahlt (VZ)', num('est_bereits_bezahlt')],
        ['Noch offen (Schätzung)', num('est_noch_offen')],
        [],
        ['HINWEIS'],
        ['Quelle', 'FYNESTRA Live-Daten, monatlicher Monolith-kompatibler Export'],
    ]
    return _xlsx_workbook_bytes({'Uebersicht': rows})


def _bank_rows_for_mapping(prefix: str, bank_rows: list[dict], profile: dict | None = None) -> tuple[list[list[object]], list[list[object]], list[list[object]]]:
    ausgaben = [[
        'Datum', 'Empfänger / Lieferant', 'Betrag (EUR)', 'Kategorie', 'Beleg-Status',
        'Anmerkung / Aktion', 'EÜR-wirksam', 'USt-Satz', 'Vorsteuer (EUR)',
    ], []]
    einnahmen = [['Datum', 'Auftraggeber / Quelle', 'Betrag (EUR)', 'Rechnungsnummer', 'Rechnung-Status', 'Anmerkung']]
    alle = [
        [f'{prefix} - Alle Buchungen | {_profilwert(profile, "company_name")} | Steuerberater-DE'],
        ['Datum', 'Empfänger / Auftraggeber', 'Betrag (EUR)', 'E/A', 'Kategorie', 'Privat/Betrieb', 'Beleg-Status', 'Beleg-Datei / Verweis', 'Anmerkung / Aktion', 'DATEV Tab'],
    ]

    for row in bank_rows:
        direction = row.get('direction')
        amount = round(float(row.get('amount') or 0.0), 2)
        partner = row.get('counterparty') or row.get('vendor_name') or ''
        purpose = row.get('purpose') or ''
        if direction == 'inflow':
            if _ust_finanzamt_inflow(row, profile=profile):
                einnahme_status = 'USt-Erstattung Finanzamt (Betriebseinnahme EÜR)'
            elif _unklarer_fiskus_inflow(row, profile=profile):
                einnahme_status = 'Steuerart klären - nicht als Betriebseinnahme angesetzt'
            else:
                einnahme_status = '- Kein Beleg nötig'
            einnahmen.append([_date_de(row.get('date')), partner, amount, '-', einnahme_status, purpose])
            alle.append([_date_de(row.get('date')), partner, amount, '↑ EIN', 'Einnahme', 'Betrieb', '- NICHT NÖTIG', 'Kontoauszug', purpose, 'Ausgangsrechnung'])
        elif direction == 'outflow':
            private = _is_private_bank_transaction(row, profile=profile)
            ust_fa = _ust_finanzamt_outflow(row, profile=profile)
            internal = _is_tax_or_internal_bank_transaction(row)
            category = ('Privatentnahme' if private
                        else 'USt-Zahlung Finanzamt' if ust_fa
                        else 'Bank/Steuer/Intern' if internal
                        else (row.get('category_name') or 'Betriebsausgabe'))
            euer = 'Ja' if ust_fa else ('Nein' if private or internal else 'Ja')
            beleg_status = 'kein Beleg nötig' if ust_fa else ('zu prüfen' if row.get('status') == 'unmatched' else 'vorhanden')
            ausgaben.append([_date_de(row.get('date')), partner, amount, category, beleg_status, purpose, euer, 0, 0])
            alle.append([_date_de(row.get('date')), partner, amount, '↓ AUS', category, 'Privat' if private else 'Betrieb' if ust_fa else 'Bank/Intern' if internal else 'Betrieb', '- NICHT NÖTIG' if ust_fa else 'zu prüfen', 'Kontoauszug' if ust_fa else 'FYNESTRA/Belegpfad falls vorhanden', purpose, '-' if private or ust_fa else 'Rechnungseingang'])

    if len(einnahmen) == 1:
        einnahmen.append(['  Keine Bankeingänge in dieser Periode', None, 0, None, None, None])
    else:
        einnahmen.append([None, 'SUMME Bankeingänge', _money_sum(bank_rows, lambda row: row.get('direction') == 'inflow'), None, None, 'inkl. Fiskus-Erstattungen - EÜR-Ansatz siehe Tab Übersicht'])
    return ausgaben, einnahmen, alle


def _monolith_mapping_xlsx_bytes(prefix: str, period_label: str, bank_rows: list[dict], output: dict,
                                 belegliste: dict, private_outflow: float, einnahmen_euer: float, profile: dict | None = None) -> bytes:
    business_outflow = _money_sum(bank_rows, lambda row: _business_bank_outflow(row, profile=profile))
    ust_fa_outflow = _money_sum(bank_rows, lambda row: _ust_finanzamt_outflow(row, profile=profile))
    ust_fa_inflow = _money_sum(bank_rows, lambda row: _ust_finanzamt_inflow(row, profile=profile))
    unklarer_fiskus_inflow = _money_sum(bank_rows, lambda row: _unklarer_fiskus_inflow(row, profile=profile))
    inflow = _money_sum(bank_rows, lambda row: row.get('direction') == 'inflow')
    ausgaben_rows, einnahmen_rows, alle_rows = _bank_rows_for_mapping(prefix, bank_rows, profile=profile)
    klaerung = [['Datum', 'Empfänger', 'Betrag (EUR)', 'Kategorie', 'Recherche-Ergebnis', 'Aktion / Offene Frage', 'Entscheidung']]
    open_bank = [row for row in bank_rows if row.get('status') == 'unmatched']
    if open_bank:
        for row in open_bank:
            klaerung.append([_date_de(row.get('date')), row.get('counterparty'), row.get('amount'), row.get('direction'), 'FYNESTRA Bankimport unmatched', row.get('purpose'), 'prüfen'])
    else:
        klaerung.append(['  Alle Buchungen entschieden - keine offenen Posten', None, None, None, None, None, None])

    oss_rows = [
        [f'OSS-MELDUNG {prefix} - {_profilwert(profile, "company_name")}'],
        ['Lieferland (EU)', 'ISO', 'Nettoumsatz EUR', 'USt-Satz', 'USt-Betrag EUR', 'Anzahl Best.', 'Hinweis / Klärung'],
    ]
    oss_items = [item for item in belegliste.get('belege', []) if item.get('status') == 'oss']
    if not oss_items:
        oss_rows.append(['GESAMT OSS ' + prefix, None, 0, None, 0, 0, 'Keine OSS-Belege in FYNESTRA fuer diese Periode.'])
    else:
        for item in oss_items:
            oss_rows.append([item.get('customer_land'), item.get('customer_land'), item.get('netto'), item.get('ust_rate'), item.get('ust_amount'), 1, item.get('invoice_number')])

    overview = [
        [f'MONATS-KENNZAHLEN - {period_label.upper()}'],
        ['Bankeingang gesamt (Kontoauszug)', inflow, 'tatsächlich eingegangen laut Kontoauszug'],
        ['  davon USt-Erstattung Finanzamt', ust_fa_inflow, 'Betriebseinnahme EÜR, §11 EStG Zuflussprinzip'],
        ['./. Fiskus-Erstattung ohne geklärte Steuerart', -unklarer_fiskus_inflow, 'nicht als Betriebseinnahme angesetzt - Steuerart klären (USt = Einnahme, ESt/GewSt = privat)'],
        ['./. Betriebsausgaben (EÜR)', -business_outflow, 'ohne USt-Zahlungen, ESt/GewSt und Privatentnahmen'],
        ['./. USt-Zahlungen ans Finanzamt (EÜR)', -ust_fa_outflow, 'UVA/USt-VZ/Sondervorauszahlung/OSS/AT-USt, §11 EStG Abflussprinzip'],
        [' = Monatsgewinn vor Steuern', round(inflow - unklarer_fiskus_inflow - business_outflow - ust_fa_outflow, 2), 'EÜR-Basis §4 Abs. 3, Bank-Sicht'],
        ['  ./. USt-Zahllast (= echte Zahlungspflicht, keine Rücklage)', -round(float(output.get('ust_zahllast', 0.0) or 0.0), 2), 'aus FYNESTRA Steuerlogik'],
        ['  ./. ESt + Soli (konservative Monats-Schätzung, nicht verbindlich)', -round(float(output.get('est_schaetzung', 0.0) or 0.0), 2), 'FYNESTRA Schaetzung'],
        ['DIESEN MONAT ZURÜCKLEGEN', round(max(float(output.get('ust_zahllast', 0.0) or 0.0), 0.0) + max(float(output.get('est_schaetzung', 0.0) or 0.0), 0.0), 2), 'USt + ESt/Soli Schaetzung'],
        [],
        ['FYNESTRA EUeR-Basis netto', round(float(einnahmen_euer or 0.0), 2), 'Rechner-Input gewinn_einnahmen_netto'],
        ['Privatentnahmen / Private Abflüsse', private_outflow, 'Kontoauszug-Heuristik'],
    ]
    kosten = [
        [f'KOSTENSTRUKTUR {prefix} - {_profilwert(profile, "company_name")}'],
        ['Kategorie / Position', None, 'Betrag EUR', 'Anz.', 'Hinweis'],
        ['  EINNAHMEN', None, inflow, sum(1 for row in bank_rows if row.get('direction') == 'inflow'), 'Bankeingänge'],
        ['  BETRIEBLICHE AUSGABEN', None, business_outflow, sum(1 for row in bank_rows if _business_bank_outflow(row, profile=profile)), 'Bankausgänge ohne Privat/Steuer/Internal'],
        ['  USt-ZAHLUNGEN FINANZAMT', None, ust_fa_outflow, sum(1 for row in bank_rows if _ust_finanzamt_outflow(row, profile=profile)), 'Betriebsausgabe EÜR §11 EStG (UVA/USt-VZ/OSS/AT-USt)'],
        ['  PRIVAT / NICHT EÜR', None, private_outflow, sum(1 for row in bank_rows if _is_private_bank_transaction(row, profile=profile)), 'Nicht als Betriebsaufwand gezählt'],
    ]
    checks = [
        [f'BALANCE CHECKS - {prefix} | {_profilwert(profile, "company_name")}'],
        ['Prüfung', 'Ist-Wert', 'Soll / Erwartung', 'Status', 'Hinweis'],
        ['Bankeingang ' + prefix, inflow, 'FYRST Kontoauszug', 'INFO', 'Quelle: bank_transaction'],
        ['Betriebsausgaben Kontoauszug', business_outflow, 'FYRST Kontoauszug', 'INFO', 'Konservative FYNESTRA-Heuristik'],
        ['USt-Zahllast', round(float(output.get('ust_zahllast', 0.0) or 0.0), 2), 'FYNESTRA Steuerlogik', 'INFO', 'Keine neue Steuerquelle im Export'],
        ['Offene Bankbuchungen', len(open_bank), '0 fuer finalen Versand', 'PRUEFEN' if open_bank else 'OK', 'status=unmatched'],
    ]
    kfz = [
        [f'KFZ-Kosten & Kilometerpauschale {prefix}'],
        ['Monat', 'KFZ', 'Strecke (km)', 'Km-Satz', 'Pauschale (EUR)', 'Beleg / Status'],
        [period_label, '', '0', '0,30 EUR', '0,00', 'Keine FYNESTRA-Fahrtenbuchquelle angebunden.'],
    ]
    return _xlsx_workbook_bytes({
        'Übersicht': overview,
        f'Betriebsausgaben {prefix}': ausgaben_rows,
        f'Betriebseinnahmen {prefix}': einnahmen_rows,
        'Klärungsbedarf': klaerung,
        'KFZ & Fahrten': kfz,
        f'Kostenstruktur {prefix}': kosten,
        f'Alle Buchungen {prefix}': alle_rows,
        f'OSS {prefix}': oss_rows,
        'Checks': checks,
    })


def _monolith_arbeitsbasis_xlsx_bytes(prefix: str, bank_rows: list[dict], profile: dict | None = None) -> bytes:
    rows = [
        [f'Beleg-Arbeitsbasis DATEV Unternehmen Online - {_profilwert(profile, "company_name")} - {prefix}'],
        [f'{len(bank_rows)} Buchungen des Monats {prefix}, aus FYNESTRA bank_transaction exportiert.'],
        [],
        ['Liste', 'Position', 'RE-/WC-Nr.', 'Betrag (EUR)', 'Klassifikation', 'Status', 'Beleg in DATEV (Dateiname)', 'DATEV Beleg-ID', 'Nachweis über', 'Kommentar'],
    ]
    for row in bank_rows:
        direction = row.get('direction')
        ust_fa = _ust_finanzamt_outflow(row, profile=profile)
        klass = ('Debitor/Ausgangsrechnung' if direction == 'inflow'
                 else 'Kreditor' if _business_bank_outflow(row, profile=profile)
                 else 'USt-Zahlung Finanzamt (EÜR)' if ust_fa
                 else 'Nicht EÜR / intern')
        status = 'kein Beleg nötig' if direction == 'inflow' or ust_fa or _is_tax_or_internal_bank_transaction(row) or _is_private_bank_transaction(row, profile=profile) else 'Belegzuordnung prüfen'
        rows.append([
            'Offene Kundenforderungen' if direction == 'inflow' else 'Offene Verbindlichkeiten',
            row.get('counterparty'),
            None,
            row.get('amount'),
            klass,
            status,
            None,
            None,
            'Kontoauszug' if status == 'kein Beleg nötig' else 'FYNESTRA Beleg-/DATEV-Abgleich erforderlich',
            row.get('purpose'),
        ])
    return _xlsx_workbook_bytes({'Belegnachweis': rows})


def _monolith_payment_rows(bank_rows: list[dict], needle: str) -> list[dict]:
    needle = needle.lower()
    return [
        row for row in bank_rows
        if needle in f"{row.get('counterparty') or ''} {row.get('purpose') or ''}".lower()
    ]


def _monolith_payment_csv_rows(rows: list[dict]) -> list[list[object]]:
    return [['Datum', 'Partner', 'Verwendungszweck', 'Betrag', 'Richtung', 'Status']] + [
        [row.get('date'), row.get('counterparty'), row.get('purpose'), row.get('amount'), row.get('direction'), row.get('status')]
        for row in rows
    ]


def _monolith_payment_workbook_bytes(prefix: str, provider: str, rows: list[dict], gross: float = 0.0,
                                     include_refunds: bool = False) -> bytes:
    provider_upper = provider.upper()
    title = 'PayPal' if provider == 'paypal' else provider.capitalize()
    inflow = _money_sum(rows, lambda row: row.get('direction') == 'inflow')
    outflow = _money_sum(rows, lambda row: row.get('direction') == 'outflow')
    fee = round(inflow - gross, 2) if provider == 'stripe' and inflow and gross else 0.0
    overview = [
        [f'{provider_upper} ZAHLUNGSBERICHT {prefix}'],
        [],
        ['Einnahmen / Zahlungseingänge'],
        ['  Brutto', gross if provider == 'stripe' and gross else inflow],
        ['  Gebühren / Differenz', fee],
        ['  Netto / Bankbewegungen', inflow],
        [],
        ['Auszahlungen / Abbuchungen', outflow],
    ]
    einnahmen = [[f'{provider_upper} EINNAHMEN - Zahlungseingänge'], [], ['Datum', 'Beschreibung', 'Brutto EUR', 'Gebühr EUR', 'Netto EUR', 'Währung', 'Status', f'{title}-ID']]
    auszahlungen = [[f'{provider_upper} AUSZAHLUNGEN - Transfers/Abbuchungen'], [], ['Datum', 'Beschreibung', 'Brutto EUR', 'Gebühr EUR', 'Netto EUR', 'Währung', 'Status', f'{title}-ID']]
    refund_rows = [[f'{provider_upper} RÜCKERSTATTUNGEN'], [], ['Datum', 'Beschreibung', 'Betrag EUR', 'Währung', 'Status', f'{title}-ID']]
    for row in rows:
        amount = row.get('amount')
        description = row.get('purpose') or row.get('counterparty')
        is_refund = 'rück' in f'{description}'.lower() or 'refund' in f'{description}'.lower()
        if row.get('direction') == 'outflow':
            if include_refunds and is_refund:
                refund_rows.append([row.get('date'), description, amount, 'EUR', row.get('status'), None])
            else:
                auszahlungen.append([row.get('date'), description, amount, 0, amount, 'EUR', row.get('status'), None])
        else:
            einnahmen.append([row.get('date'), description, amount, 0, amount, 'EUR', row.get('status'), None])
    einnahmen.append(['SUMME', None, _money_sum(rows, lambda row: row.get('direction') == 'inflow'), fee, inflow, None, None, None])
    auszahlungen.append(['SUMME', None, outflow, 0, outflow, None, None, None])
    sheets = {
        f'{title} Übersicht': overview,
        'Einnahmen': einnahmen,
        'Auszahlungen': auszahlungen,
    }
    if include_refunds:
        refund_total = _money_sum(rows, lambda row: row.get('direction') == 'outflow' and ('rück' in f"{row.get('purpose') or row.get('counterparty') or ''}".lower() or 'refund' in f"{row.get('purpose') or row.get('counterparty') or ''}".lower()))
        refund_rows.append(['SUMME', None, refund_total, None, None, None])
        sheets['Rückerstattungen'] = refund_rows
    return _xlsx_workbook_bytes(sheets)


def _monolith_stripe_xlsx_bytes(prefix: str, bank_rows: list[dict], output: dict, *, include_refunds: bool = False) -> bytes:
    stripe_rows = _monolith_payment_rows(bank_rows, 'stripe')
    gross = round(float(output.get('einnahmen_brutto', 0.0) or 0.0), 2)
    return _monolith_payment_workbook_bytes(prefix, 'stripe', stripe_rows, gross, include_refunds=include_refunds)


def _monolith_paypal_xlsx_bytes(prefix: str, bank_rows: list[dict]) -> bytes:
    return _monolith_payment_workbook_bytes(
        prefix,
        'paypal',
        _monolith_payment_rows(bank_rows, 'paypal'),
        include_refunds=True,
    )


def _monolith_receipt_embeds(folder: str, beleg_rows: list[dict], resolve_roots: tuple[str, ...]) -> tuple[list[list[object]], list[_BelegEmbed]]:
    target_by_class = {
        'rechnungseingang': 'Eingangsbelege',
        'rechnungsausgang': 'Ausgangsbelege',
        'sonstige': 'Sonstige',
    }
    manifest_rows, embeds = _prepare_beleg_embeds(folder, beleg_rows, resolve_roots)
    rows_by_id = {str(row.get('id') or ''): row for row in beleg_rows if row.get('id') is not None}
    moved: list[_BelegEmbed] = []
    # Alter Paketpfad (ohne Ordner) -> neuer Pfad. Die Verweise im Manifest folgen der Datei, nicht
    # der Buchung: zeigen zwei Teilbelege auf eine eingebettete Datei, ziehen beide mit (Codex-Review
    # Teilbelege 11.09.2026, P2). Ein Paketpfad ist eindeutig (`used_arcnames`).
    ziel_je_paketpfad: dict[str, str] = {}
    for embed in embeds:
        row = rows_by_id.get(embed.source_id) or {}
        target = target_by_class.get(row.get('beleg_classification'), 'Sonstige')
        basename = os.path.basename(embed.arcname)
        ziel_je_paketpfad[embed.arcname[len(folder) + 1:]] = f'{target}/{basename}'
        moved.append(_BelegEmbed(
            arcname=f'{folder}/{target}/{basename}',
            data=embed.data,
            datev_type=embed.datev_type,
            note=embed.note,
            source_id=embed.source_id,
        ))
    adjusted_manifest = [manifest_rows[0]]
    for manifest_row in manifest_rows[1:]:
        detail = str(manifest_row[7])
        verweis = detail.endswith(_GLEICHE_DATEI)
        paketpfad = detail[:-len(_GLEICHE_DATEI)] if verweis else detail
        if manifest_row[6] == 'enthalten' and paketpfad in ziel_je_paketpfad:
            manifest_row = [*manifest_row]
            manifest_row[7] = ziel_je_paketpfad[paketpfad] + (_GLEICHE_DATEI if verweis else '')
        adjusted_manifest.append(manifest_row)
    return adjusted_manifest, moved


_PAYOUT_CSV_KANAELE: tuple[tuple[payout_csv_source.Kanal, str], ...] = (
    ('stripe', 'Stripe'), ('paypal', 'PayPal'),
)


def _payout_csv_embeds_and_manifest(
    folder: str, subfolder: str, country_prefix: str, months: list[tuple[int, int]],
) -> tuple[list[_BelegEmbed], list[list[object]]]:
    """Löst die Stripe-/PayPal-Rohdaten-CSV je (Jahr, Monat) auf und embedded sie ROH
    (byte-identisch, keine Formel-Sanitisierung/BOM wie bei FYNESTRA-generierten CSVs) unter
    ``<folder>/<subfolder>/``. Liefert zusätzlich Manifest-Zeilen für JEDEN erwarteten
    Kanal/Monat - fehlende Dateien werden NIE stillschweigend übersprungen (Steuerpaket-
    Roadmap Slice 4): Paketbau bricht dabei nie ab (best effort, analog Beleg-Ablage)."""
    embeds: list[_BelegEmbed] = []
    manifest_rows: list[list[object]] = [['Kanal', 'Monat', 'Erwartete Datei', 'Status', 'Hinweis']]
    for kanal, label in _PAYOUT_CSV_KANAELE:
        for jahr, monat in months:
            result = payout_csv_source.resolve_csv(kanal, jahr, monat)
            period = f'{jahr}-{monat:02d}'
            if result.status == 'gefunden' and result.data is not None:
                embeds.append(_BelegEmbed(
                    arcname=f'{folder}/{subfolder}/{country_prefix}_{label}_{period}_Kontobewegungen.csv',
                    data=result.data,
                    datev_type='sonstiges',
                    note=f'{label}-Rohdaten-CSV ({result.filename}), roh eingebettet.',
                ))
                manifest_rows.append([label, period, result.filename, 'enthalten', ''])
            elif result.status == 'fehlt':
                manifest_rows.append([label, period, result.filename, 'fehlt',
                    f'{label}-CSV für {period} fehlt - prüfen: Kanal bewegungslos oder Export vergessen.'])
            else:
                # 'nicht_pruefbar' (Symlink/Permission/I-O-Fehler/kaputter oder fehlender Mount) -
                # eigener Status statt als 'fehlt' maskiert, Reader-Grund wörtlich übernommen.
                manifest_rows.append([label, period, result.filename, 'nicht_pruefbar',
                    f'{label}-CSV für {period} nicht prüfbar: {result.reason}'])
    return embeds, manifest_rows


async def _build_monolith_monthly_de_bundle(
    db: aiosqlite.Connection,
    *,
    period_year: int,
    period_index: int,
    confirmed: bool,
    drive_folder_ref: Optional[str],
    folder_suffix: Optional[str],
    sperre_uebergehen: bool = False,
    profile: dict | None = None,
) -> TaxPackageBundleResult:
    if not confirmed:
        raise ValueError('Bundle-Build muss explizit bestaetigt werden.')
    window = period_window(period_year, None, period_index)
    if window is None:
        raise ValueError('Monatsfenster konnte nicht berechnet werden.')
    # Auslieferungssperre vor dem Bau: Offene Punkte müssen den Export anhalten.
    # Gesperrt wird bereits im Dispatcher (build_tax_package_bundle). Hier wird der Befund
    # nur noch geholt, damit der Mailentwurf die Warnung tragen kann - EINE Auswertung,
    # EINE Regel, kein zweiter Wahrheitspfad.
    sperrbefund = await prüfe_offene_punkte(db, window)
    period_label = _period_label(period_year, 'monat', period_index)
    prefix = _period_prefix(period_year, 'monat', period_index)
    folder = _folder_name('de_paket', period_year, 'monat', period_index, folder_suffix)
    await link_tax_package_receipts(db, window=window)

    summary = await build_live_steuer_zusammenfassung(db, prefix)
    belegliste = await fetch_belegliste(db, window)
    bank_rows = await _fetch_bank_transactions(db, period_year, period_index)
    income_values = await _fetch_monolith_income_values(db, window)
    output = _monolith_output_values(summary, income_values)
    output = _apply_ust_fa_to_euer(output, bank_rows, profile=profile)
    kz66_supplement = _monolith_kz66_bank_supplement(bank_rows, profile=profile)
    if kz66_supplement:
        output = dict(output)
        output['vorsteuer_kz66'] = round(float(output.get('vorsteuer_kz66', 0.0) or 0.0) + kz66_supplement, 2)
        output['vorsteuer'] = round(float(output.get('vorsteuer', 0.0) or 0.0) + kz66_supplement, 2)
        output['ust_zahllast'] = round(float(output.get('ust_zahllast', 0.0) or 0.0) - kz66_supplement, 2)
        output['ust_noch_offen'] = round(output['ust_zahllast'] - float(output.get('ust_bereits_bezahlt', 0.0) or 0.0), 2)
    authority = await fetch_ustva_authority(db, prefix)
    if authority is not None and authority.kz37_summe_ust is None:
        # Nur die Zahllast ist bekannt (Formular fehlt): das Paket bleibt bei der Live-Rechnung,
        # statt Umsatzsteuer und Vorsteuer als 0,00 "final" auszuweisen.
        authority = None
    if authority is not None:
        output, _authority_comparison = build_authority_output_overlay(output, authority)
        output = _monolith_authority_revenue_overlay(output, authority)
    private_outflow = _monolith_summary_private_outflow(bank_rows, profile=profile)
    _euer_basis = summary.get('input', {}).get('gewinn_einnahmen_netto')
    if _euer_basis is None:
        _euer_basis = output.get('einnahmen_netto')
    cred = await get_credentials(db, 'receipt_upload') or {}
    base = (cred.get('local_receipt_database_path') or '').strip()
    resolve_roots = tuple(r for r in (base, str(settings.db_path.parent)) if r)
    beleg_rows = await fetch_period_beleg_files(db, window)
    beleg_manifest_rows, beleg_embeds = _monolith_receipt_embeds(folder, beleg_rows, resolve_roots)
    included_beleg_rows = _included_monolith_beleg_rows(beleg_rows, beleg_embeds)
    special_flags = _monolith_monthly_special_flags(output, belegliste, bank_rows, included_beleg_rows)

    summary_name = f'DE_00_STEUER_ZUSAMMENFASSUNG_{prefix}.xlsx'
    mapping_name = f'DE_00_BELEGE_MAPPING_Steuerberater-DE_{prefix}.xlsx'
    arbeitsbasis_name = f'DE_00_BELEG_ARBEITSBASIS_{prefix}.xlsx'

    summary_file = _root_file(
        folder,
        summary_name,
        data=_monolith_xlsx_with_reference_layout(
            _monolith_summary_xlsx_bytes(prefix, bank_rows, output, private_outflow, profile=profile),
            None,
        ),
        kind='steuer_zusammenfassung',
        datev_type='sonstiges',
        note='Monolith-kompatible Steuer-Zusammenfassung mit FYNESTRA-Daten.',
    )
    mapping_file = _root_file(
        folder,
        mapping_name,
        data=_monolith_xlsx_with_reference_layout(
            _monolith_mapping_xlsx_bytes(prefix, period_label, bank_rows, output, belegliste, private_outflow, float(_euer_basis or 0.0), profile=profile),
            None,
        ),
        kind='belege_mapping',
        datev_type='sonstiges',
        note='Monolith-kompatible Belege-Mapping-Arbeitsmappe mit neun Tabs.',
    )
    arbeitsbasis_file = _root_file(
        folder,
        arbeitsbasis_name,
        data=_monolith_xlsx_with_reference_layout(
            _monolith_arbeitsbasis_xlsx_bytes(prefix, bank_rows, profile=profile),
            None,
        ),
        kind='beleg_arbeitsbasis',
        datev_type='sonstiges',
        note='Monolith-kompatible DATEV-Beleg-Arbeitsbasis.',
    )
    stripe_rows = _monolith_payment_rows(bank_rows, 'stripe')
    paypal_rows = _monolith_payment_rows(bank_rows, 'paypal')
    stripe_refunds = False
    stripe_xlsx = _xlsx_file(
        folder,
        'Kontoauszüge',
        f'DE_Stripe_{prefix}_Uebersicht.xlsx',
        _monolith_xlsx_with_reference_layout(
            _monolith_stripe_xlsx_bytes(prefix, bank_rows, output, include_refunds=stripe_refunds),
            None,
        ),
        kind='stripe_uebersicht',
        datev_type='sonstiges',
        note='Stripe-Übersicht aus FYNESTRA Bank-/Steuerdaten.',
    )
    fyrst_csv = _csv_file(
        folder,
        'Kontoauszüge',
        f'DE_FYRST_{prefix}_Girokonto_Kontoauszug.csv',
        [['Datum', 'Partner', 'Verwendungszweck', 'Betrag', 'Richtung', 'Status']] + [
            [row.get('date'), row.get('counterparty'), row.get('purpose'), row.get('amount'), row.get('direction'), row.get('status')]
            for row in bank_rows
        ],
        kind='kontoauszug',
        datev_type='sonstiges',
        note='FYRST-Kontoauszug aus bank_transaction.',
    )
    stripe_csv = _csv_file(
        folder,
        'Kontoauszüge',
        f'DE_Stripe_{prefix}_Zahlungseingang.csv',
        _monolith_payment_csv_rows(stripe_rows),
        kind='stripe_zahlungseingang',
        datev_type='sonstiges',
        note='Stripe-Zahlungseingaenge aus bank_transaction.',
    )

    data_files = [summary_file, mapping_file, arbeitsbasis_file, fyrst_csv, stripe_csv, stripe_xlsx]
    kontoauszug_labels = ['FYRST', 'Stripe']
    if paypal_rows:
        kontoauszug_labels.append('PayPal')
        data_files.extend([
            _csv_file(
                folder,
                'Kontoauszüge',
                f'DE_PayPal_{prefix}_Zahlungseingang.csv',
                _monolith_payment_csv_rows(paypal_rows),
                kind='paypal_zahlungseingang',
                datev_type='sonstiges',
                note='PayPal-Zahlungseingaenge aus bank_transaction.',
            ),
            _xlsx_file(
                folder,
                'Kontoauszüge',
                f'DE_PayPal_{prefix}_Uebersicht.xlsx',
                _monolith_xlsx_with_reference_layout(
                    _monolith_paypal_xlsx_bytes(prefix, bank_rows),
                    None,
                ),
                kind='paypal_uebersicht',
                datev_type='sonstiges',
                note='PayPal-Übersicht aus FYNESTRA Bank-/Steuerdaten.',
            ),
        ])
    payout_csv_embeds, payout_csv_manifest_rows = _payout_csv_embeds_and_manifest(
        folder, 'Kontoauszüge', 'DE', [(period_year, period_index)],
    )
    kontoauszug_supplements: list[_BelegEmbed] = [*payout_csv_embeds]
    description = _root_file(
        folder,
        '00_PAKET_BESCHREIBUNG.txt',
        content=_monolith_monthly_description_text(
            prefix, period_year, period_index, output, bank_rows, private_outflow,
            included_beleg_rows, kontoauszug_labels, special_flags,
            profile=profile,
        ),
        kind='paketbeschreibung',
        datev_type='sonstiges',
        note='Paketbeschreibung im Root wie im Monolith-Paket.',
    )
    email = _root_file(
        folder,
        '00_EMAIL_AN_STEUERBERATERIN.txt',
        content=_monolith_monthly_email_text(
            period_year, period_index, output, bank_rows, private_outflow,
            included_beleg_rows, kontoauszug_labels, special_flags, sperrbefund,
            profile=profile,
        ),
        kind='berater_email',
        datev_type='sonstiges',
        note='Mailentwurf im Root wie im Monolith-Paket.',
    )
    coverage_manifest_path = f'Sonstige/{prefix}_FYNESTRA_Belegablage_Manifest.csv'
    coverage = tax_package_receipt_coverage(
        manifest_rows=beleg_manifest_rows,
        manifest_path=coverage_manifest_path,
    )
    manifest = _csv_file(
        folder,
        'Sonstige',
        f'{prefix}_FYNESTRA_Belegablage_Manifest.csv',
        beleg_manifest_rows,
        kind='belegablage_manifest',
        datev_type='manifest',
        note='FYNESTRA-Nachweis der eingebetteten und fehlenden Belegdateien.',
    )
    payout_csv_manifest = _csv_file(
        folder,
        'Sonstige',
        f'{prefix}_FYNESTRA_Zahlungskanal_CSV_Manifest.csv',
        payout_csv_manifest_rows,
        kind='zahlungskanal_csv_manifest',
        datev_type='manifest',
        note='FYNESTRA-Nachweis der eingebetteten und fehlenden Stripe-/PayPal-Rohdaten-CSV.',
    )
    all_files = [email, description, *data_files, manifest, payout_csv_manifest]

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, mode='w', compression=zipfile.ZIP_DEFLATED) as archive:
        for dirname in ('Ausgangsbelege', 'Eingangsbelege', 'Kontoauszüge', 'OSS', 'Privat', 'Sonstige'):
            archive.writestr(_safe_zip_dir(f'{folder}/{dirname}/'), b'')
        for file in all_files:
            if file.data is not None:
                archive.writestr(_safe_zip_part(file.arcname), file.data)
            else:
                _zip_write_text(archive, file.arcname, file.content)
        for embed in beleg_embeds:
            archive.writestr(_safe_zip_part(embed.arcname), embed.data)
        for embed in kontoauszug_supplements:
            archive.writestr(_safe_zip_part(embed.arcname), embed.data)

    return TaxPackageBundleResult(
        zip_bytes=zip_buffer.getvalue(),
        filename=f'{folder}.zip',
        folder_name=folder,
        file_count=len(all_files) + coverage.expected_count + len(kontoauszug_supplements),
        included_count=len(all_files) + _belege_enthalten(beleg_manifest_rows) + len(kontoauszug_supplements),
        missing_count=coverage.missing_count,
        warning_count=coverage.warning_count,
        receipt_coverage_status=coverage.status,
        missing_receipt_count=coverage.missing_count,
        coverage_manifest_path=coverage.manifest_path,
    )


# Kz ohne aktuellen Klassifikationspfad (vat_ledger.classify_vat_fall ordnet AT-Belege nur
# Kz.022/Fall 2 zu) - eine formatierte 0,00-Zelle/Zeile würde eine geprüfte Null vortäuschen,
# daher in Excel wie im Text explizit 'offen' statt einer Zahl (analog Kz.060). Von
# _at_monolith_summary_xlsx_bytes UND _at_monolith_kennzahl_lines genutzt - eine Quelle.
_AT_KENNZAHL_KEIN_KLASSIFIKATIONSPFAD = {'017', '011'}


def _at_zahllast(kennzahlen: list[dict], at_belege: list[dict]) -> dict | None:
    """Zahllast der AT-UVA aus den Kennzahlen, aufgeteilt nach § 27 Abs. 4 UStG.

    Variante (a): Kz 022 mit Soll-USt; die USt der Berichtigungsfälle (Rechnung ohne USt an einen
    österreichischen Unternehmer) behält der Kunde ein und führt sie ab, der Rest ist der eigene
    Anteil. Variante (b), nur bei Berichtigungsfällen: der fakturierte Betrag gilt als Brutto, die
    USt (20 %, Kz 022) wird herausgerechnet, falls die Steuer nicht nachgefordert werden kann.
    Ohne Soll-USt (Altweg vor dem Sendungsbezug) oder ohne Kz 060 bleibt die Zahllast offen (None).
    """
    from decimal import ROUND_HALF_UP, Decimal
    from app.services.vat_ledger import AT_BERICHTIGUNGSHINWEIS

    kz = {k['kennzahl']: k for k in kennzahlen}
    if '060' not in kz or 'steuer_soll' not in kz.get('022', {}):
        return None
    d = lambda v: Decimal(str(v or 0))  # noqa: E731
    cent = Decimal('0.01')
    vorsteuer = d(kz['060']['steuer'])
    soll = d(kz['022']['steuer_soll'])
    faelle = [b for b in at_belege if b.get('pruefhinweis') == AT_BERICHTIGUNGSHINWEIS]
    kunde_a = sum((d(b['steuer_soll']) - d(b['ust_amount']) for b in faelle), Decimal(0))
    # Nur der unbesteuerte Teil (fehlende_ust_netto_cent) gilt in Variante (b) als Brutto; bereits
    # fakturierte Positionen bleiben unverändert (Codex-Review 04.11.2026). Fehlt die Angabe, ist
    # die ganze Rechnung unbesteuert.
    def unbesteuert(b: dict) -> Decimal:
        cents = b.get('fehlende_ust_netto_cent')
        return d(b['netto']) if cents is None else Decimal(int(cents)) / 100

    netto_faelle = sum((unbesteuert(b) for b in faelle), Decimal(0))
    soll_faelle = sum((d(b['steuer_soll']) - d(b['ust_amount']) for b in faelle), Decimal(0))
    netto_b = Decimal(0)
    ust_b = Decimal(0)
    for b in faelle:
        brutto = unbesteuert(b)
        netto = (brutto / Decimal('1.2')).quantize(cent, rounding=ROUND_HALF_UP)
        netto_b += netto
        ust_b += brutto - netto
    kunde_b = ust_b
    zahllast_a = soll - vorsteuer
    soll_b = soll - soll_faelle + ust_b
    zahllast_b = soll_b - vorsteuer
    return {
        'vorsteuer': float(vorsteuer),
        'faelle': faelle,
        'a': {'kz000': float(d(kz['000']['bemessung'])), 'kz022': float(d(kz['022']['bemessung'])),
              'ust': float(soll), 'zahllast': float(zahllast_a),
              'kunde': float(kunde_a), 'eigen': float(zahllast_a - kunde_a)},
        # § 27 Abs. 4 setzt einen Unternehmer voraus: belegt nur durch eine AT-UID beim Kunden.
        'kunde_bestaetigt': all(str(b.get('customer_uid') or '').upper().startswith('ATU') for b in faelle),
        'b': None if not faelle else {
            'kz000': float(d(kz['000']['bemessung']) - netto_faelle + netto_b),
            'kz022': float(d(kz['022']['bemessung']) - netto_faelle + netto_b),
            'ust': float(soll_b), 'zahllast': float(zahllast_b),
            'kunde': float(kunde_b), 'eigen': float(zahllast_b - kunde_b)},
    }


def _at_berichtigungsfaelle(at_belege: list[dict]) -> list[dict]:
    """Rechnungen ohne USt, die nach § 27 Abs. 4 berichtigt werden müssen, EINE Zeile je Rechnung
    (die Rechnungsliste führt eine Zeile je Warenbewegung; Beträge summiert). Unabhängig von der
    Zahllast: eine offene Sendung hält die Zahllast offen, nicht die Berichtigungspflicht."""
    from decimal import Decimal
    from app.services.vat_ledger import AT_BERICHTIGUNGSHINWEIS
    nummern = {str(b.get('invoice_number')) for b in at_belege if b.get('pruefhinweis') == AT_BERICHTIGUNGSHINWEIS}
    je_nr: dict[str, dict] = {}
    for b in at_belege:
        nr = str(b.get('invoice_number'))
        if nr not in nummern:
            continue
        g = je_nr.setdefault(nr, dict(b, netto=0.0, ust_amount=0.0, steuer_soll=0.0))
        for k in ('netto', 'ust_amount', 'steuer_soll'):
            g[k] = float(Decimal(str(g[k])) + Decimal(str(b.get(k) or 0)))
    return list(je_nr.values())


def _at_berichtigung_belege(p) -> str:
    """Nur die tatsächlich gefundenen Berichtigungsbelege benennen (Codex-Review 04.11.2026)."""
    neu = len([1 for art, pfad, _ in getattr(p, 'pflicht', []) if art == 'neue Rechnung' and pfad]) or (
        1 if p.berichtigung_neu else 0)
    teile = [name for name, da in (('Storno', p.berichtigung_storno),
                                   ('neue Rechnung' if neu == 1 else f'{neu} neue Rechnungen', neu)) if da]
    return ' und '.join(teile)


def _at_nachweis_text(p) -> str:
    """Kurztext je Rechnung für die Spalte 'Nachweise' und die Paketbeschreibung. Was fehlt,
    kommt nur aus `p.fehlt` (eine Quelle für Manifest, Mail und Tabellen)."""
    teile = ['Rechnung liegt bei'] if p.rechnung_pdf else []
    if p.austritt:
        teile.append(f"Austrittsbestätigung liegt bei{f' (MRN {p.mrn})' if p.mrn else ''}")
    belege = _at_berichtigung_belege(p) if p.berichtigung_noetig else ''
    if belege:
        teile.append(f"Berichtigung: {belege} im Ordner {p.berichtigung_ordner}"
                     + (' (Entwurf, nicht ausgestellt)' if 'ENTWURF' in p.berichtigung_ordner.upper() else ''))
    teile.extend(f'fehlt: {f}' for f in p.fehlt)
    if p.uid_frage:
        teile.append(p.uid_frage)
    teile.extend(p.hinweise)
    return '; '.join(teile)


def _at_monolith_summary_xlsx_bytes(prefix: str, period_label: str, kennzahlen: list[dict],
                                    zahllast: dict | None = None,
                                    prüfungen: list | None = None, profile: dict | None = None) -> bytes:
    """Baut AT_00_STEUER_ZUSAMMENFASSUNG.xlsx im Golden-Master-Kz-Layout. Kz.022 aus vat_entry
    (echter Wert, auch 0.00 - das ist dann ein echter Nullumsatz, kein fehlender Klassifikations-
    pfad). Kz.017/011 zeigen im Altweg 'offen' statt einer 0,00-Scheinzahl (s.
    _AT_KENNZAHL_KEIN_KLASSIFIKATIONSPFAD). Die Zahllast steht nur, wenn `_at_zahllast` sie aus
    Soll-USt und erfasster Vorsteuer bilden kann, mit Aufteilung nach § 27 Abs. 4 und Variante (b);
    sonst bleibt sie 'offen'. Darunter die Prüfergebnisse je Rechnung (Nachweise, UID)."""
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Übersicht'
    for col, width in zip('ABCDEF', (34, 40, 16, 16, 9, 16)):
        ws.column_dimensions[col].width = width

    ws.append([f'STEUERPAKET {prefix} - {_profilwert(profile, "company_name")} | Steuerberater-AT'])
    _apply_xlsx_row_style(ws, ws.max_row, 'titel', 5)
    ws.append([])
    neu = any('steuer_soll' in k for k in kennzahlen)
    ws.append(['Kennzahl', 'Label', 'Bemessung_EUR', 'USt_EUR', 'Belege']
              + (['USt_Soll_EUR'] if neu else []))
    _apply_xlsx_row_style(ws, ws.max_row, 'kopfzeile', 5)
    for item in kennzahlen:
        if item['kennzahl'] in _AT_KENNZAHL_KEIN_KLASSIFIKATIONSPFAD and not (
                item['kennzahl'] == '011' and 'steuer_soll' in item):
            ws.append([f"Kz.{item['kennzahl']}", item['label'], 'offen (kein Klassifikationspfad)', 'offen (kein Klassifikationspfad)', '-'])
            continue
        ws.append([f"Kz.{item['kennzahl']}", item['label'], item['bemessung'], item['steuer'], item['count']]
                  + ([item['steuer_soll']] if neu else []))
        row = ws.max_row
        ws.cell(row=row, column=3).number_format = '#,##0.00'
        ws.cell(row=row, column=4).number_format = '#,##0.00'
    if not neu:
        ws.append(['Kz.060', 'Vorsteuer', 'offen', 'offen', '-'])
    if zahllast is None:
        ws.append(['', 'USt-Zahllast', '', 'offen', ''])
        ws.append([])
        ws.append(['Hinweis', 'AT-Vorsteuer wird durch das Golden-Master-Skript bzw. die Steuerberatung ergänzt (FYNESTRA Stufe 2).'])
        _apply_xlsx_row_style(ws, ws.max_row, 'hinweis', 5)
    else:
        for name, titel in (('a', 'VARIANTE (a): Steuer auf den Nettobetrag, Rechnung wird berichtigt'),
                            ('b', 'VARIANTE (b): Steuer aus dem Betrag herausgerechnet, falls nicht nachforderbar')):
            v = zahllast[name]
            if v is None:
                continue
            ws.append([])
            ws.append([titel if zahllast['b'] else 'ZAHLLAST'])
            _apply_xlsx_row_style(ws, ws.max_row, 'kopfzeile_alt', 5)
            ws.append([f'Variante ({name}) Kz.000', 'Gesamtumsatz netto', v['kz000']])
            ws.append([f'Variante ({name}) Kz.022', 'Bemessung 20 % / USt', v['kz022'], v['ust']])
            ws.append([f'Variante ({name}) Kz.060', 'Vorsteuer (erfasster Bestand)', '', zahllast['vorsteuer']])
            ws.append([f'Variante ({name}) Zahllast', 'Zahllast laut UVA (Kz.022 - Kz.060)', '', v['zahllast']])
            if zahllast['faelle']:
                ws.append([f'Variante ({name}) davon Kunde', 'vom Kunden nach § 27 Abs. 4 UStG einbehalten'
                           + ('' if zahllast['kunde_bestaetigt'] else ' (nur wenn Unternehmer; UID nicht hinterlegt)'),
                           '', v['kunde']])
                ws.append([f'Variante ({name}) davon eigen', 'eigener Anteil', '', v['eigen']])
            for r in range(ws.max_row - 5, ws.max_row + 1):
                for c in (3, 4):
                    ws.cell(row=r, column=c).number_format = '#,##0.00'
        ws.append([])
        ws.append(['Hinweis', 'Kz.060 zeigt die in FYNESTRA erfasste Vorsteuer mit österreichischer USt; '
                              'Eingangsrechnungen außerhalb FYNESTRA vor der Meldung prüfen.'])
        _apply_xlsx_row_style(ws, ws.max_row, 'hinweis', 5)
    if prüfungen:
        ws.append([])
        ws.append(['PRÜFUNG JE RECHNUNG'])
        _apply_xlsx_row_style(ws, ws.max_row, 'kopfzeile_alt', 5)
        for p in prüfungen:
            ws.append([p.invoice_number, p.kunde, _at_nachweis_text(p)])
    ws.append(['Periode', period_label])

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _at_monolith_invoice_list_xlsx_bytes(prefix: str, at_belege: list[dict], berichtigungen: list[dict],
                                          prueffaelle: list[dict] | None = None,
                                          prüfungen: list | None = None, profile: dict | None = None) -> bytes:
    """Baut AT_01_RECHNUNGSLISTE.xlsx - Ausgangsseite aus dem AT-Ledger (belegliste, gefiltert
    auf status='at_ledger') plus eine eigene, gekennzeichnete Berichtigungs-Sektion: stornierte
    AT-Belege und Rechnungen, die noch berichtigt werden müssen (§ 27 Abs. 4), statt stiller
    Saldierung."""
    import openpyxl
    from app.services.vat_ledger import AT_BERICHTIGUNGSHINWEIS

    # Spaltenkopf: die Spalte zeigt das Transaktionsland dieser Order
    # (s. fetch_belegliste COALESCE(billing_land, c.land)), nicht das Kundenstamm-Land.
    # Seit dem Versandherkunft-Slice speist sich billing_land aus der Lieferadresse und
    # faellt nur ohne Lieferadresse auf die Rechnungsadresse zurueck - der Kopf sagt
    # deshalb "Lieferung" statt "Rechnungsadresse" (Codex-Review 21.08.2026, P2).
    header = ['Datum', 'Belegart', 'Belegnummer', 'Kunde', 'Land (Lieferung)', 'Netto_EUR', 'USt_EUR', 'Quelle', 'Externe_ID']

    neu = any('date_sent' in b for b in at_belege)
    if neu:
        header += ['Versanddatum', 'Sendung', 'Kennzahl', 'USt_Soll_EUR', 'Prüfhinweis', 'Bestellpositionen']
    nachweise = {p.invoice_number: _at_nachweis_text(p) for p in (prüfungen or [])}
    if nachweise:
        header += ['Nachweise']

    def _append_row(ws, item: dict, belegart: str) -> None:
        ws.append([
            item.get('date'), belegart, item.get('invoice_number'), item.get('customer_name'),
            item.get('customer_land'),
            round(float(item['netto']), 2) if item.get('netto') is not None else None,
            round(float(item['ust_amount']), 2) if item.get('ust_amount') is not None else None,
            item.get('source'), item.get('external_id'),
        ] + ([item.get('date_sent'), item.get('sendung_id'), item.get('kennzahl'),
              item.get('steuer_soll'), item.get('pruefhinweis'), item.get('item_ids')] if neu else [])
          + ([nachweise.get(str(item.get('invoice_number')), '')] if nachweise else []))
        row = ws.max_row
        ws.cell(row=row, column=6).number_format = '#,##0.00'
        ws.cell(row=row, column=7).number_format = '#,##0.00'

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Rechnungsliste'
    for col, width in zip('ABCDEFGHI', (12, 20, 16, 26, 8, 14, 14, 14, 14)):
        ws.column_dimensions[col].width = width

    ws.append([f'AT-RECHNUNGSLISTE {prefix} - {_profilwert(profile, "company_name")} | Steuerberater-AT'])
    _apply_xlsx_row_style(ws, ws.max_row, 'titel', len(header))
    ws.append([])
    ws.append(header)
    _apply_xlsx_row_style(ws, ws.max_row, 'kopfzeile', len(header))
    for item in at_belege:
        _append_row(ws, item, 'Ausgangsrechnung')
    ws.append([])
    ws.append(['BERICHTIGUNGEN'])
    _apply_xlsx_row_style(ws, ws.max_row, 'kopfzeile_alt', len(header))
    offen = [b for b in at_belege if b.get('pruefhinweis') == AT_BERICHTIGUNGSHINWEIS]
    if berichtigungen:
        ws.append(header)
        _apply_xlsx_row_style(ws, ws.max_row, 'kopfzeile_alt', len(header))
        for item in berichtigungen:
            _append_row(ws, item, 'Ausgangsrechnung (storniert)')
    for item in offen:
        _append_row(ws, item, 'Berichtigung erforderlich (§ 27 Abs. 4)')
    if not berichtigungen and not offen:
        ws.append(['Berichtigungen: keine im Zeitraum'])
        _apply_xlsx_row_style(ws, ws.max_row, 'hinweis', len(header))

    if prueffaelle:
        ws.append([])
        ws.append(['OFFENE SENDUNGEN: nicht in den Kennzahlen enthalten'])
        ws.append(['Belegnummer', 'Sendung', 'Bestellpositionen', 'Prüfhinweis'])
        for fall in prueffaelle:
            ws.append([fall['invoice_number'], fall['sendung_id'], fall['item_ids'], fall['pruefhinweis']])

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _at_monolith_kennzahl_lines(kennzahlen: list[dict], zahllast: dict | None = None) -> list[str]:
    lines = []
    for item in kennzahlen:
        if item['kennzahl'] in _AT_KENNZAHL_KEIN_KLASSIFIKATIONSPFAD and not (
                item['kennzahl'] == '011' and 'steuer_soll' in item):
            lines.append(f"  Kz.{item['kennzahl']} {item['label']}: offen (kein Klassifikationspfad)")
            continue
        lines.append(
            f"  Kz.{item['kennzahl']} {item['label']}: {_betrag_de(item['bemessung'])} EUR"
            f" / USt fakturiert {_betrag_de(item['steuer'])} EUR ({item['count']} Belege)"
            + (f" / USt Soll {_betrag_de(item['steuer_soll'])} EUR" if 'steuer_soll' in item else '')
        )
    if not any(k['kennzahl'] == '060' for k in kennzahlen):
        lines.append('  Kz.060 Vorsteuer: offen (Golden-Master-Skript bzw. Steuerberatung ergänzt, FYNESTRA Stufe 2)')
    else:
        lines.append('  AT-Vorsteuer: in FYNESTRA erfasster Bestand; Eingangsrechnungen außerhalb FYNESTRA prüfen.')
    if zahllast is None:
        lines.append('  USt-Zahllast: offen')
    else:
        for name in ('a', 'b'):
            v = zahllast[name]
            if v is None:
                continue
            lines.append(f"  Zahllast Variante ({name}): {_betrag_de(v['zahllast'])} EUR"
                         + (f" (davon Kunde nach § 27 Abs. 4 {_betrag_de(v['kunde'])} EUR,"
                            f" eigener Anteil {_betrag_de(v['eigen'])} EUR)" if zahllast['faelle'] else ''))
    return lines


def _at_uva_monate(period_label: str, period_year: int | None = None, period_index: int | None = None) -> str:
    if period_year and period_index:
        return f'{(period_index - 1) * 3 + 1:02d}-{period_index * 3:02d}/{period_year}'
    return period_label


def _at_monolith_email_text(period_label: str, kennzahlen: list[dict],
                            at_belege: list[dict], berichtigungen: list[dict],
                            *, zahllast: dict | None = None, prüfungen: list | None = None,
                            ordner=None, zip_name: str = '', period_year: int | None = None,
                            period_index: int | None = None, prueffaelle: list[dict] | None = None,
                            online: OnlineLinks | None = None, profile: dict | None = None) -> str:
    """Mailentwurf an die österreichische Steuerberatung. Ich-Form, deutsches Zahlenformat,
    Empfänger und Anrede aus dem Unternehmensprofil. Fragen entstehen aus den Daten:
    Zahlbetrag bei § 27 Abs. 4-Fällen, UID auf der Rechnung. Fehlende Nachweise stehen
    vor der Anrede, damit sie vor dem Versand auffallen. Online-Links nur, wenn
    alle drei IDs vorliegen; sonst ein Vorab-Hinweis, nie ein erfundener Link."""
    created = date.today().strftime('%d.%m.%Y')
    monate = _at_uva_monate(period_label, period_year, period_index)
    kz = {k['kennzahl']: k for k in kennzahlen}
    prüfungen = prüfungen or []
    je_nr = {p.invoice_number: p for p in prüfungen}

    def _einzeln(kennzahl: str) -> str:
        teile = []
        for b in at_belege:
            if str(b.get('kennzahl') or '022') != kennzahl:
                continue
            text = f"{b.get('customer_name') or ''} {b.get('invoice_number') or ''}: {_betrag_de(b.get('netto') or 0)} EUR".strip()
            p = je_nr.get(str(b.get('invoice_number')))
            if kennzahl == '011' and p is not None and p.austritt:
                text += f", Austrittsbestätigung{f' MRN {p.mrn}' if p.mrn else ''} liegt bei"
            teile.append(text)
        return f" ({'; '.join(teile)})" if teile else ''

    vorab: list[str] = []
    if ordner is not None and ordner.status != 'gefunden':
        vorab.append(f'- Nachweisordner auf Drive: {ordner.grund or ordner.status}')
    if online is not None and not online.vollständig:
        vorab.append(f'- Online-Links (Paketordner, Zusammenfassung, Rechnungsliste) fehlen: '
                     f'{online.grund or "keine Google-ID"}')
    for p in prüfungen:
        vorab.extend(f'- {p.invoice_number} {p.kunde}: {f} fehlt' for f in p.fehlt)
        vorab.extend(f'- {p.invoice_number} {p.kunde}: {h}' for h in p.hinweise)
    if ordner is not None:
        vorab.extend(f'- {pfad}: nicht ins Paket übernommen ({grund})' for pfad, grund in ordner.übersprungen)
    if '017' in kz and 'steuer_soll' in kz['017']:
        vorab.append('- Kz 017 (innergemeinschaftliche Lieferungen ab Österreich) bestimmt FYNESTRA nicht: '
                     'prüfen und bei Bedarf in der Mail ergänzen')
    if zahllast is not None and zahllast['faelle'] and not zahllast['kunde_bestaetigt']:
        vorab.append('- § 27 Abs. 4: beim Kunden ist keine AT-UID hinterlegt, die Aufteilung Kunde/eigener '
                     'Anteil ist deshalb nur bedingt; UID in FYNESTRA nachtragen oder Frage so stehen lassen')
    if zahllast is None and not prueffaelle:
        vorab.append('- Zahllast offen: Kz 060 oder Soll-USt für diesen Zeitraum nicht erfasst')
    for f in prueffaelle or []:
        ohne_betrag = bool(f.get('ohne_betrag'))
        vorab.append(f"- Sendung offen{', ohne Betrag (keine Wirkung auf die Zahllast)' if ohne_betrag else ', nicht in den Kennzahlen, Zahllast deshalb offen'}"
                     f": {f['invoice_number']} ({f['pruefhinweis']})")
    lines: list[str] = []
    if vorab:
        lines += ['VOR DEM VERSAND ERGÄNZEN (Zeilen danach löschen):', *vorab, '']
    lines += [
        f"An: {_profilwert(profile, 'steuerberater_at_email', '(Steuerberatung AT, Adresse beim Versand eintragen)')}",
        *([f"CC: {profile['steuerberater_at_cc']}"] if (profile or {}).get('steuerberater_at_cc') else []),
        f"Betreff: {_profilwert(profile, 'company_name')} ({_profilwert(profile, 'ust_idnr_at')}): Unterlagen für die UVA {monate}",
        *([f'Anhang: {zip_name}'] if zip_name else []),
        'Versand: über HubSpot, ZIP von Hand anhängen',
        '',
        _profilwert(profile, 'steuerberater_at_anrede', 'Sehr geehrte Damen und Herren,'),
        '',
        f'anbei sende ich Ihnen die Unterlagen für die UVA {monate}. Die Kennzahlen:',
        '',
    ]
    if '000' in kz:
        lines.append(f"- Kz 000: {_betrag_de(kz['000']['bemessung'])} EUR")
    for nr in ('011', '017'):
        if nr in kz and 'steuer_soll' not in kz[nr]:
            lines.append(f'- Kz {nr}: offen (für diesen Zeitraum in FYNESTRA nicht bestimmbar)')
        elif nr == '017' and nr in kz:
            pass   # ab Q3/2026: Prüfauftrag an den Inhaber im Vorab-Block, nicht an die Kanzlei
        elif nr in kz and kz[nr]['bemessung']:
            lines.append(f"- Kz {nr}: {_betrag_de(kz[nr]['bemessung'])} EUR{_einzeln(nr)}")
    if '022' in kz:
        ust = kz['022'].get('steuer_soll', kz['022']['steuer'])
        lines.append(f"- Kz 022: {_betrag_de(kz['022']['bemessung'])} EUR, USt {_betrag_de(ust)} EUR{_einzeln('022')}")
    if '060' in kz:
        lines.append(f"- Kz 060: {_betrag_de(kz['060']['steuer'])} EUR")
    else:
        lines.append('- Kz 060: offen (österreichische Vorsteuer für diesen Zeitraum nicht erfasst)')
    lines.append('')
    if online is not None and online.vollständig:
        lines += [
            'Das Paket finden Sie auch online:',
            f'- Paketordner: {online.ordner}',
            f'- Zusammenfassung: {online.zusammenfassung}',
            f'- Rechnungsliste: {online.rechnungsliste}',
            'Die Links öffnen sich nur nach einer Freigabe. Haben Sie ein Google-Konto (zum Beispiel '
            'eine Gmail-Adresse)? Dann nennen Sie es mir bitte, ich gebe Ihnen den Ordner frei und '
            'Sie sehen alle Unterlagen auch online. Andernfalls finden Sie alle Dateien im ZIP-Anhang.',
            '',
        ]

    for b in _at_berichtigungsfaelle(at_belege):
        p = je_nr.get(str(b.get('invoice_number')))
        steuer = _betrag_de(float(b['steuer_soll']) - float(b.get('ust_amount') or 0))
        teilweise = abs(float(b.get('ust_amount') or 0)) >= 0.005
        satz = (f"Die Rechnung {b.get('invoice_number')} ({b.get('customer_name') or ''}) ist "
                f"{'teilweise ' if teilweise else ''}ohne USt ausgestellt "
                f'und muss berichtigt werden: Inlandslieferung in Österreich an einen Unternehmer, der Kunde '
                f'behält die USt von {steuer} EUR nach § 27 Abs. 4 UStG ein und führt sie ab.')
        belege = _at_berichtigung_belege(p) if p is not None else ''
        if belege:
            mehrere = ' und ' in belege
            satz += (f" {belege} {'liegen' if mehrere else 'liegt'}"
                     + (' als Entwurf' if 'ENTWURF' in p.berichtigung_ordner.upper() else '')
                     + f' im Ordner {p.berichtigung_ordner} bei'
                     + (f", ausgestellt {'sind sie' if mehrere else 'ist sie'} noch nicht."
                        if 'ENTWURF' in p.berichtigung_ordner.upper() else '.'))
        lines += [satz, '']

    fragen: list[str] = []
    if zahllast is not None and zahllast['faelle']:
        a, b = zahllast['a'], zahllast['b']
        fragen.append(
            ('' if zahllast['kunde_bestaetigt'] else
             'Die UID des Kunden liegt mir nicht bestätigt vor; § 27 Abs. 4 gilt nur, wenn er Unternehmer ist. ')
            + f"Solange der Kunde die {_betrag_de(a['kunde'])} EUR nicht abgeführt hat: Soll ich nur meinen Anteil "
            f"von {_betrag_de(a['eigen'])} EUR überweisen oder den vollen Betrag von {_betrag_de(a['zahllast'])} EUR? "
            'Und wie wird die Lieferung gemeldet, falls der Kunde die Steuer nicht trägt? Für diesen Fall steht '
            f"in der Zusammenfassung die Variante mit herausgerechneter Steuer (Kz 022 {_betrag_de(b['kz022'])} EUR, "
            f"USt {_betrag_de(b['ust'])} EUR).")
    elif zahllast is not None:
        lines += [f"Die Zahllast beträgt {_betrag_de(zahllast['a']['zahllast'])} EUR.", '']
    for p in prüfungen:
        if p.uid_frage:
            fragen.append(f'{p.kunde} {p.invoice_number}: {p.uid_frage} Muss ich sie berichtigen?')
    if fragen:
        lines.append('Dazu ' + ('eine Frage:' if len(fragen) == 1 else f'{len(fragen)} Fragen:'))
        lines += [f'{i}. {f}' for i, f in enumerate(fragen, 1)]
        lines.append('')
    if berichtigungen:
        lines += [f'Stornierte Rechnungen im Zeitraum: {len(berichtigungen)} (siehe Rechnungsliste).', '']
    lines += [
        'Bitte richten Sie Rückfragen direkt an mich.',
        '',
        'Mit besten Grüßen',
        _profilwert(profile, 'inhaber'),
        _profilwert(profile, 'company_name'),
        '',
        f'(Entwurf erstellt am {created})',
    ]
    return '\r\n'.join(lines)


def _at_monolith_description_text(prefix: str, period_label: str, kennzahlen: list[dict],
                                  at_belege: list[dict], berichtigungen: list[dict],
                                  *, zahllast: dict | None = None, prüfungen: list | None = None,
                                  ordner=None, profile: dict | None = None) -> str:
    created = date.today().strftime('%d.%m.%Y')
    prüfungen = prüfungen or []
    offen = _at_berichtigungsfaelle(at_belege)
    lines = [
        '============================================================',
        f'  STEUERPAKET ÖSTERREICH - {prefix}',
        '============================================================',
        f'  Erstellt:          {created}',
        f"  Land:              Österreich (AT-Steuernummer {_profilwert(profile, 'st_nr_at')}, UID {_profilwert(profile, 'ust_idnr_at')})",
        f"  Steuerberatung-AT: {_profilwert(profile, 'steuerberater_at_name')}",
        f'  Zeitraum:          {period_label}',
        '',
        'KENNZAHLEN',
        '----------------------------------------',
        *_at_monolith_kennzahl_lines(kennzahlen, zahllast),
        '',
        'ENTHALTENE UNTERLAGEN',
        '----------------------------------------',
        '  AT_00_STEUER_ZUSAMMENFASSUNG.xlsx      Kennzahlen, Zahllast, Prüfung je Rechnung',
        '  AT_01_RECHNUNGSLISTE.xlsx              Rechnungsliste mit Berichtigungs-Sektion',
    ]
    if ordner is None:
        lines.append(f'  Ausgangsbelege/                        {len(at_belege)} Ausgangsrechnungen (AT-Ledger)')
    elif ordner.status == 'gefunden':
        lines.append(f'  Nachweise aus Drive ({ordner.name}): {len(ordner.dateien)} Dateien')
        ordnerzahl: dict[str, int] = {}
        for datei in ordner.dateien:
            oben = datei.pfad.split('/')[0]
            ordnerzahl[oben] = ordnerzahl.get(oben, 0) + 1
        lines += [f'    {name}/  {anzahl} Dateien' for name, anzahl in sorted(ordnerzahl.items())]
        lines += [f'    nicht übernommen: {pfad} ({grund})' for pfad, grund in ordner.übersprungen]
    else:
        lines.append(f'  Nachweise aus Drive: {ordner.status} ({ordner.grund})')
    if prüfungen:
        lines += ['', 'PRÜFUNG JE RECHNUNG', '----------------------------------------']
        lines += [f'  {p.invoice_number} {p.kunde}: {_at_nachweis_text(p)}' for p in prüfungen]
    lines += [
        '',
        'BERICHTIGUNGEN',
        '----------------------------------------',
    ]
    if berichtigungen:
        lines.append(f'  {len(berichtigungen)} stornierte/korrigierte AT-Belege im Zeitraum')
    lines += [f"  {b.get('invoice_number')}: Berichtigung erforderlich (§ 27 Abs. 4 UStG)" for b in offen]
    if not berichtigungen and not offen:
        lines.append('  Keine im Zeitraum')
    lines += ['', f'Erstellt am {created}']
    return '\r\n'.join(lines)


async def _build_monolith_quarterly_at_bundle(
    db: aiosqlite.Connection,
    *,
    period_year: int,
    period_index: int,
    confirmed: bool,
    drive_folder_ref: Optional[str],
    folder_suffix: Optional[str],
    online_links: bool = True,
    profile: dict | None = None,
) -> TaxPackageBundleResult:
    if not confirmed:
        raise ValueError('Bundle-Build muss explizit bestaetigt werden.')
    window = period_window(period_year, period_index, None)
    if window is None:
        raise ValueError('Quartalsfenster konnte nicht berechnet werden.')
    prefix = _period_prefix(period_year, 'quartal', period_index)
    period_label = _period_label(period_year, 'quartal', period_index)
    folder = _folder_name('at_uva', period_year, 'quartal', period_index, folder_suffix)

    kennzahlen = (await fetch_at_uva_kennzahlen(db, window))['kennzahlen']
    at_belege = await fetch_at_rechnungsliste(db, window)
    prueffaelle = await fetch_at_sendungs_prueffaelle(db, window)
    berichtigungen = await fetch_at_ledger_berichtigungen(db, window)
    # Offene Sendungen zählen in keiner Kennzahl: dann ist jede Zahllast unvollständig und bleibt
    # offen; die Mail nennt den Grund vor der Anrede (Codex-Review 04.11.2026, P1).
    # Eine offene Bestellung ohne Betrag (z. B. 0-EUR-Ersatzlieferung) ändert keine Kennzahl.
    offen_mit_betrag = [f for f in prueffaelle if not f.get('ohne_betrag')]
    zahllast = None if offen_mit_betrag else _at_zahllast(kennzahlen, at_belege)
    # Nachweise (Rechnungs-PDF, Ausfuhrnachweis, Berichtigung, Honorarnoten) aus dem
    # Drive-Quartalsordner; FYNESTRA prüft je Rechnung, was fehlt (s. app.services.at_nachweise).
    ordner = lies_belegordner(period_year, period_index)
    # Rechnungen, die schon über beleg_path eingebettet werden, zählen als Rechnungs-PDF, falls der
    # Drive-Ordner keine eigene Kopie hat (Codex-Review 04.11.2026: sonst 'enthalten' und 'fehlt').
    at_beleg_ids = {str(item['id']) for item in at_belege}
    cred = await get_credentials(db, 'receipt_upload') or {}
    base = (cred.get('local_receipt_database_path') or '').strip()
    resolve_roots = tuple(r for r in (base, str(settings.db_path.parent)) if r)
    period_beleg_rows = await fetch_period_beleg_files(db, window)
    at_beleg_rows = [row for row in period_beleg_rows if str(row.get('id') or '') in at_beleg_ids]
    beleg_manifest_rows, beleg_embeds = _monolith_receipt_embeds(folder, at_beleg_rows, resolve_roots)
    nr_je_id = {str(item['id']): str(item.get('invoice_number') or item['id']) for item in at_belege}
    eingebettet = {nr_je_id[e.source_id]: (e.arcname[len(folder) + 1:], e.data)
                   for e in beleg_embeds if e.source_id in nr_je_id}
    prüfungen = prüfe_rechnungen(at_belege, ordner, eingebettet, ust_idnr_at=(profile or {}).get('ust_idnr_at'))

    summary_file = _root_file(
        folder, f'AT_00_STEUER_ZUSAMMENFASSUNG_{prefix}.xlsx',
        data=_at_monolith_summary_xlsx_bytes(prefix, period_label, kennzahlen, zahllast, prüfungen, profile=profile),
        kind='steuer_zusammenfassung', datev_type='sonstiges',
        note='AT-Steuer-Zusammenfassung (Golden-Master-Kz-Layout) mit Zahllast und Prüfung je Rechnung.',
    )
    invoice_list_file = _root_file(
        folder, f'AT_01_RECHNUNGSLISTE_{prefix}.xlsx',
        data=_at_monolith_invoice_list_xlsx_bytes(prefix, at_belege, berichtigungen, prueffaelle, prüfungen, profile=profile),
        kind='ausgangsrechnung', datev_type='ausgangsrechnung',
        note='AT-Rechnungsliste (Ausgangsseite, AT-Ledger) mit Berichtigungs-Sektion.',
    )

    # Beleg-Ablage: nur AT-Ledger-zuordenbare Belege (Ausgangsbelege). Eingangsbelege bleiben
    # leer - die AT-Vorsteuerseite (und damit eine belastbare AT-Zuordnung von Eingangsbelegen)
    # ist noch nicht automatisiert (Stufe 2, s. docs/ai/steuer-datenquellen-ssot.md).
    # Kollisionsfreie Paketpfade für die Drive-Nachweise: `_safe_zip_part` kann zwei Namen auf
    # denselben Pfad abbilden ('(1)' und '[1]'); das Manifest nennt den tatsächlichen Paketpfad.
    belegt = {e.arcname for e in beleg_embeds} | {
        f'{folder}/Sonstige/{prefix}_FYNESTRA_Belegablage_Manifest.csv',
        f'{folder}/Sonstige/{prefix}_FYNESTRA_Zahlungskanal_CSV_Manifest.csv'}
    vorbehalten = ('Kontoauszüge/',)   # dort schreibt der Zahlungskanal-Teil eigene Dateien
    ziel: dict[str, str] = {}
    for datei in ordner.dateien:
        arc = _safe_zip_part(f'{folder}/{datei.pfad}')
        if datei.pfad.startswith(vorbehalten):
            arc = _safe_zip_part(f'{folder}/Drive_{datei.pfad}')
        stamm, punkt, endung = arc.rpartition('.')
        i = 2
        while arc in belegt:
            arc = f'{stamm}_{i}{punkt}{endung}' if punkt else f'{arc}_{i}'
            i += 1
        belegt.add(arc)
        ziel[datei.pfad] = arc[len(folder) + 1:]
    # Die Pflichtprüfung ersetzt die Belegzeilen der geprüften Rechnungen (sonst stünde dieselbe
    # Rechnung zweimal im Manifest); eingebettete Dateien bleiben im ZIP.
    # Eine weiter eingebettete beleg_path-Datei, die nicht der Pflichtnachweis ist (Drive-Kopie
    # bevorzugt), behält ihre Zeile: Manifest und ZIP nennen dieselben Dateien.
    je_nr_prüfung = {p.invoice_number: p for p in prüfungen}

    def _ersetzt(row: list) -> bool:
        p = je_nr_prüfung.get(str(row[2]))
        if p is None:
            return False
        return row[6] != 'enthalten' or (not p.rechnung_aus_drive and str(row[7]) == p.rechnung_pdf)
    beleg_manifest_rows = [beleg_manifest_rows[0]] + [
        row for row in beleg_manifest_rows[1:] if not _ersetzt(row)]
    for p in prüfungen:
        for art, pfad, lücke in p.pflicht:   # dieselbe Quelle wie p.fehlt (at_nachweise._genau_einer)
            if art == 'Berichtigungsordner' and pfad:
                continue   # der Ordner ist kein Dokument; seine Belege haben eigene Zeilen
            aus_drive = not (art == 'Rechnungs-PDF' and not p.rechnung_aus_drive)
            beleg_manifest_rows.append([
                f'Pflichtnachweis: {art}', '', p.invoice_number, p.kunde, '', pfad or '',
                'enthalten' if pfad else 'fehlt',
                (ziel[pfad] if aus_drive else pfad) if pfad else f'{lücke} ({ordner.name or ordner.grund})'])
    # Jede eingebettete Datei genau einmal im Manifest: was eine Pflichtzeile schon nennt, fehlt hier.
    genannt = {str(row[7]) for row in beleg_manifest_rows[1:] if row[6] == 'enthalten'}
    beleg_manifest_rows += [['Nachweis (Drive)', '', '', '', '', datei.pfad, 'enthalten', ziel[datei.pfad]]
                            for datei in ordner.dateien if ziel[datei.pfad] not in genannt]
    # Ein fehlender oder nicht prüfbarer Nachweisordner ist selbst eine Lücke (Honorarnoten,
    # Ausfuhrnachweise), auch wenn alle Rechnungen über beleg_path vorliegen.
    if ordner.status != 'gefunden':
        beleg_manifest_rows.append(['Nachweisordner (Drive)', '', '', '', '', '', ordner.status, ordner.grund])
    # Nicht übernommene Dateien zählen als Lücke (Status 'unvollstaendig'), statt still zu fehlen.
    beleg_manifest_rows += [['Nachweis (Drive)', '', '', '', '', pfad, 'uebersprungen', grund]
                            for pfad, grund in ordner.übersprungen]

    # Alle drei Quartalsmonate (nicht nur der Bemessungszeitraum-Start) - Fachregel Slice 4:
    # Stripe/PayPal-Rohdaten je Monat, auch bei Teilverfuegbarkeit (fehlender Monat -> eigener
    # Manifest-Hinweis statt stillem Skip). Kontoauszuege/ entsteht dabei NUR, wenn wirklich
    # mindestens eine CSV eingebettet wird (kein leerer Ordner, wenn der Mount fehlt).
    quarter_start_month = (period_index - 1) * 3 + 1
    quarter_months = [(period_year, m) for m in (quarter_start_month, quarter_start_month + 1, quarter_start_month + 2)]
    payout_csv_embeds, payout_csv_manifest_rows = _payout_csv_embeds_and_manifest(
        folder, 'Kontoauszüge', 'AT', quarter_months,
    )

    # Online-Links zeigen auf den Drive-Export dieses Pakets (Route drive-sync-export, Ordner mit
    # Suffix FYNESTRA unter 'Fynestra final'). Der Export selbst baut ohne Links: sein Mailentwurf
    # entsteht vor dem Schreiben und darf nicht auf den Ordner zeigen, den er gleich archiviert.
    if online_links:
        online = lies_online_links(
            period_year, _folder_name('at_uva', period_year, 'quartal', period_index, _AT_EXPORT_SUFFIX),
            [(Path(summary_file.arcname).name, summary_file.data),
             (Path(invoice_list_file.arcname).name, invoice_list_file.data)])
    else:
        online = OnlineLinks(grund='Entwurf aus dem Drive-Export, vor dem Schreiben erzeugt; '
                                   'für die Links nach der Synchronisierung das ZIP neu erzeugen')
    description = _root_file(
        folder, '00_PAKET_BESCHREIBUNG.txt',
        content=_at_monolith_description_text(prefix, period_label, kennzahlen, at_belege, berichtigungen,
                                              zahllast=zahllast, prüfungen=prüfungen, ordner=ordner, profile=profile),
        kind='paketbeschreibung', datev_type='sonstiges',
        note='Paketbeschreibung im Root wie im Monolith-Paket.',
    )
    email = _root_file(
        folder, '00_EMAIL_AN_STEUERBERATERIN.txt',
        content=_at_monolith_email_text(period_label, kennzahlen, at_belege, berichtigungen,
                                        zahllast=zahllast, prüfungen=prüfungen, ordner=ordner,
                                        zip_name=f'{folder}.zip', period_year=period_year,
                                        period_index=period_index, prueffaelle=prueffaelle,
                                        online=online, profile=profile),
        kind='berater_email', datev_type='sonstiges',
        note='Mailentwurf im Root wie im Monolith-Paket.',
    )
    coverage_manifest_path = f'Sonstige/{prefix}_FYNESTRA_Belegablage_Manifest.csv'
    coverage = tax_package_receipt_coverage(
        manifest_rows=beleg_manifest_rows,
        manifest_path=coverage_manifest_path,
    )
    manifest = _csv_file(
        folder, 'Sonstige', f'{prefix}_FYNESTRA_Belegablage_Manifest.csv', beleg_manifest_rows,
        kind='belegablage_manifest', datev_type='manifest',
        note='FYNESTRA-Nachweis der eingebetteten und fehlenden AT-Belegdateien.',
    )
    payout_csv_manifest = _csv_file(
        folder, 'Sonstige', f'{prefix}_FYNESTRA_Zahlungskanal_CSV_Manifest.csv', payout_csv_manifest_rows,
        kind='zahlungskanal_csv_manifest', datev_type='manifest',
        note='FYNESTRA-Nachweis der eingebetteten und fehlenden Stripe-/PayPal-Rohdaten-CSV (alle 3 Quartalsmonate).',
    )
    all_files = [email, description, summary_file, invoice_list_file, manifest, payout_csv_manifest]

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, mode='w', compression=zipfile.ZIP_DEFLATED) as archive:
        for dirname in ('Ausgangsbelege', 'Eingangsbelege', 'Sonstige'):
            archive.writestr(_safe_zip_dir(f'{folder}/{dirname}/'), b'')
        for file in all_files:
            if file.data is not None:
                archive.writestr(_safe_zip_part(file.arcname), file.data)
            else:
                _zip_write_text(archive, file.arcname, file.content)
        for embed in beleg_embeds:
            archive.writestr(_safe_zip_part(embed.arcname), embed.data)
        for embed in payout_csv_embeds:
            archive.writestr(_safe_zip_part(embed.arcname), embed.data)
        for datei in ordner.dateien:
            archive.writestr(f'{folder}/{ziel[datei.pfad]}', datei.data)

    return TaxPackageBundleResult(
        zip_bytes=zip_buffer.getvalue(),
        filename=f'{folder}.zip',
        folder_name=folder,
        file_count=len(all_files) + coverage.expected_count + len(payout_csv_embeds),
        included_count=len(all_files) + _belege_enthalten(beleg_manifest_rows) + len(payout_csv_embeds),
        missing_count=coverage.missing_count,
        warning_count=coverage.warning_count,
        receipt_coverage_status=coverage.status,
        missing_receipt_count=coverage.missing_count,
        coverage_manifest_path=coverage.manifest_path,
    )


async def build_tax_package_bundle(
    db: aiosqlite.Connection,
    *,
    package_type: str,
    period_year: int,
    period_kind: str,
    period_index: int,
    confirmed: bool,
    drive_folder_ref: Optional[str] = None,
    folder_suffix: Optional[str] = None,
    sperre_uebergehen: bool = False,
    online_links: bool = True,
) -> TaxPackageBundleResult:
    if not confirmed:
        raise ValueError('Bundle-Build muss explizit bestaetigt werden.')
    validate_package_period(package_type, period_kind, period_index)
    profile = await fetch_company_profile(db) or {}
    # ⛔ Auslieferungssperre für ALLE deutschen Pakete, nicht nur das Monatspaket.
    # Der Vorfall lag beim Monatspaket, die Quartals- und Jahrespakete gehen aber an
    # dieselbe Adresse und tragen dieselben Zahlen. Der AT-Pfad bleibt aussen vor: dort
    # gilt oesterreichisches Recht, und prüfe_offene_punkte zählt deutsche Sachverhalte.
    sperrbefund: Sperrbefund | None = None
    if _package_country(package_type) == 'DE':
        _quarter, _month = _period_args(period_year, period_kind, period_index)
        try:
            _window = period_window(period_year, _quarter, _month)
        except PeriodError as exc:
            raise ValueError(str(exc)) from exc
        if _window is not None:
            sperrbefund = await prüfe_offene_punkte(db, _window)
            if sperrbefund.gesperrt and not sperre_uebergehen:
                raise TaxPackageGesperrt(sperrbefund)
    if package_type == 'de_paket' and period_kind == 'monat':
        return await _build_monolith_monthly_de_bundle(
            db,
            period_year=period_year,
            period_index=period_index,
            confirmed=confirmed,
            drive_folder_ref=drive_folder_ref,
            folder_suffix=folder_suffix,
            sperre_uebergehen=sperre_uebergehen,
            profile=profile,
        )
    if package_type == 'at_uva' and period_kind == 'quartal':
        return await _build_monolith_quarterly_at_bundle(
            db,
            period_year=period_year,
            period_index=period_index,
            confirmed=confirmed,
            drive_folder_ref=drive_folder_ref,
            folder_suffix=folder_suffix,
            online_links=online_links,
            profile=profile,
        )
    quarter, month = _period_args(period_year, period_kind, period_index)
    try:
        window = period_window(period_year, quarter, month)
    except PeriodError as exc:
        raise ValueError(str(exc)) from exc

    period = _period_dict(period_year, period_kind, period_index, window)
    period_label = _period_label(period_year, period_kind, period_index)
    prefix = _period_prefix(period_year, period_kind, period_index)
    folder = _folder_name(package_type, period_year, period_kind, period_index, folder_suffix)
    if package_type in {'de_paket', 'jahresabschluss'}:
        await link_tax_package_receipts(db, window=window)

    data = await fetch_tax_classification(db, window)
    vorsteuer_summary = await fetch_vorsteuer_kz66(db, window)
    data['vorsteuer'] = vorsteuer_summary
    data['ustva'] = await fetch_ustva_kennzahlen(
        db, vorsteuer_summary['kz66_total'], window,
        kz67_total=vorsteuer_summary.get('kz67_total', 0.0))
    data['ausgang_luecke'] = await fetch_ausgang_luecke(db, window)
    data['period'] = period
    belegliste = await fetch_belegliste(db, window)
    belegliste['period'] = period
    vorsteuer = await fetch_vorsteuer_belegliste(db, window)
    vorsteuer['period'] = period
    vat_ledger = await fetch_vat_ledger_view(db, window)

    live_readiness, live_issues = _ustva_status(data, period_kind)
    authority = await fetch_ustva_authority(db, prefix)
    if authority is not None and authority.kz37_summe_ust is None:
        # Nur die Zahllast ist bekannt (Formular fehlt): das Paket bleibt bei der Live-Rechnung,
        # statt Umsatzsteuer und Vorsteuer als 0,00 "final" auszuweisen.
        authority = None
    if authority is not None:
        readiness = 'eingereicht/final'
        issues = ['Eingereichte UStVA ist finale Meldewahrheit; Live-Berechnung bleibt nur Quercheck.']
        if live_issues:
            issues.append('Live-Arbeitsberechnung offene Punkte: ' + '; '.join(live_issues))
        ustva_rows = _authority_ustva_rows(authority, period_label, live_readiness, live_issues)
        ustva_note = 'UStVA-KZ-Zusammenfassung aus ustva_authority (eingereicht/final).'
    else:
        readiness = live_readiness
        issues = live_issues
        ustva_rows = _ustva_rows(data, readiness, issues, period_label)
        ustva_note = 'UStVA-KZ-Zusammenfassung aus tax_report.'
    files: list[BundleFile] = []

    if package_type in {'de_paket', 'de_ustva', 'jahresabschluss'}:
        files.append(_csv_file(folder, '03_Steuerdaten', f'{prefix}_03_UStVA-Zusammenfassung.csv', ustva_rows, kind='ustva', datev_type='sonstiges', note=ustva_note))
        # Monolith-aequivalente Steuer-Zusammenfassung als XLSX mit FYNESTRA-eigenen Betraegen.
        # Quelle = build_live_steuer_zusammenfassung (dieselbe Wahrheit wie die UI-Vorschau).
        # Nur Monat/Quartal: der Live-Rechner ist auf diese Perioden ausgelegt (Jahr nicht).
        if period_kind in {'monat', 'quartal'}:
            summary = await build_live_steuer_zusammenfassung(db, prefix)
            # USt-Zahlungen ans Finanzamt nachziehen (§11 EStG) - summary['output']['gewinn_euer']
            # kommt beleg-basiert aus rechner.py und kennt reine Bankvorgänge nicht (s. Docstring
            # _apply_ust_fa_to_euer). Betrifft beide XLSX unten, einmal korrigieren statt zweimal.
            bank_rows_euer = await _fetch_bank_rows_for_period(db, period_year, period_kind, period_index)
            corrected_output = _apply_ust_fa_to_euer(summary['output'], bank_rows_euer, profile=profile)
            xlsx_bytes = _steuer_zusammenfassung_xlsx_bytes(
                prefix, period_label, corrected_output, summary['coverage'], profile=profile)
            files.append(_xlsx_file(
                folder, '03_Steuerdaten', f'DE_00_STEUER_ZUSAMMENFASSUNG_{prefix}.xlsx', xlsx_bytes,
                kind='steuer_zusammenfassung', datev_type='sonstiges',
                note='Steuer-Zusammenfassung (XLSX, Monolith-Layout) mit FYNESTRA-eigenen Betraegen.'))
            # BELEGE_MAPPING.xlsx (EUeR-/Monats-Kennzahlen): Privatentnahmen aus dem Cockpit-Pfad
            # (monatsweise; Quartal = Summe der 3 Monate), Rest aus dem rechner-output.
            from app.repositories.finance_cockpit_repo import _fetch_private_outflow_months
            po_months = await _fetch_private_outflow_months(db, period_year)
            if period_kind == 'monat':
                private_outflow = po_months.get(period_index, 0.0)
            else:
                private_outflow = sum(po_months.get(m, 0.0) for m in range((period_index - 1) * 3 + 1, period_index * 3 + 1))
            # None-Check statt `or`: eine legitime EUeR-Basis von 0.0 (Periode ohne realisierte
            # Umsaetze) darf NICHT auf die Kz81-Bemessung zurueckfallen (rechner setzt den Key immer).
            _euer_basis = summary.get('input', {}).get('gewinn_einnahmen_netto')
            if _euer_basis is None:
                _euer_basis = corrected_output.get('einnahmen_netto')
            einnahmen_euer = float(_euer_basis or 0.0)
            mapping_bytes = _belege_mapping_xlsx_bytes(prefix, period_label, corrected_output, private_outflow, einnahmen_euer)
            files.append(_xlsx_file(
                folder, '03_Steuerdaten', f'DE_00_BELEGE_MAPPING_{prefix}.xlsx', mapping_bytes,
                kind='belege_mapping', datev_type='sonstiges',
                note='EUeR-/Monats-Kennzahlen (XLSX) mit FYNESTRA-Daten; Steuerruecklage = Schaetzung.'))
    if package_type in {'de_paket', 'jahresabschluss', 'oss', 'at_uva'}:
        files.append(_csv_file(folder, '01_Ausgangsrechnungen', f'{prefix}_01_Ausgangsrechnungen_Belegliste.csv', _ausgang_rows(belegliste, period_label), kind='ausgangsrechnung', datev_type='ausgangsrechnung', note='Ausgangsrechnungen-Arbeitsliste mit Belegpfaden, keine PDF-Kopie.'))
    if package_type in {'de_paket', 'jahresabschluss'}:
        files.append(_csv_file(folder, '02_Eingangsrechnungen', f'{prefix}_02_Eingangsrechnungen_Vorsteuer.csv', _vorsteuer_rows(vorsteuer, period_label), kind='eingangsrechnung', datev_type='eingangsrechnung', note='Vorsteuer-Arbeitsliste mit vorhandenen SKR04-Feldern.'))
        if any(not (item.get('datev_konto') or '').strip() for item in vorsteuer['belege']):
            files.append(_csv_file(folder, '05_Klaerung', f'{prefix}_05_Kontierungsbedarf_Vorsteuer.csv', _kontierung_rows(vorsteuer, period_label), kind='klaerung', datev_type='sonstiges', note='Offene Vorsteuer-Kontierung ohne automatische Ableitung.'))
    if package_type in {'de_paket', 'oss'} and int(data['ustva']['oss']['count']) > 0:
        files.append(_csv_file(folder, '04_OSS_AT', f'OSS-Arbeitsliste_{prefix}.csv', _oss_rows(data, belegliste, period_label), kind='oss_arbeitsliste', datev_type='sonstiges', note='Nicht amtliche OSS/BOP-Arbeitsliste.'))
    if package_type in {'de_paket', 'at_uva'}:
        has_at = any(item.get('jurisdiction') == 'AT' and int(item.get('count') or 0) > 0 for item in vat_ledger.get('jurisdictions', []))
        if has_at or package_type == 'at_uva':
            files.append(_csv_file(folder, '04_OSS_AT', f'AT-UVA-Arbeitsliste_{prefix}.csv', _at_rows(vat_ledger, belegliste, period_label), kind='at_arbeitsliste', datev_type='sonstiges', note='AT-Ausgangsseite aus VAT-Ledger, nicht FinanzOnline-Upload.'))

    # Klassifizierte Beleg-Ablage (F1): nur fuer die vollstaendigen Uebergabe-Pakete. Die PDFs
    # werden weiter unten beim ZIP-Schreiben in 06_Datev-Upload/0X eingebettet; das Manifest
    # listet JEDEN belegpflichtigen Beleg der Periode (enthalten/fehlt/nicht_gefunden) und macht
    # die unvermeidbare Unvollstaendigkeit (nicht jeder Beleg hat einen beleg_path) transparent.
    beleg_embeds: list[_BelegEmbed] = []
    beleg_total = 0
    beleg_enthalten = 0
    beleg_coverage = None
    if package_type in {'de_paket', 'jahresabschluss'}:
        # Aufloesungs-Basen fuer relative beleg_path: konfigurierte Belegdatenbank + DB-Ordner.
        cred = await get_credentials(db, 'receipt_upload') or {}
        base = (cred.get('local_receipt_database_path') or '').strip()
        resolve_roots = tuple(r for r in (base, str(settings.db_path.parent)) if r)
        beleg_rows = await fetch_period_beleg_files(db, window)
        beleg_total = len(beleg_rows)
        beleg_manifest_rows, beleg_embeds = _prepare_beleg_embeds(folder, beleg_rows, resolve_roots)
        beleg_enthalten = _belege_enthalten(beleg_manifest_rows)
        beleg_coverage = tax_package_receipt_coverage(
            manifest_rows=beleg_manifest_rows,
            manifest_path=f'06_Datev-Upload/{prefix}_06_Belegablage_Manifest.csv',
        )
        files.append(_csv_file(
            folder, '06_Datev-Upload', f'{prefix}_06_Belegablage_Manifest.csv', beleg_manifest_rows,
            kind='belegablage_manifest', datev_type='manifest',
            note=f'Klassifizierte Beleg-Ablage: {beleg_enthalten} von {beleg_total} Belegen der Periode enthalten.',
        ))

    text_files = [
        _text_file(folder, '00_Manifest', '00_PAKET_BESCHREIBUNG.txt', _description_lines(folder, period_label, readiness, issues, files), kind='paketbeschreibung', datev_type='sonstiges', note='Paketbeschreibung fuer Steuerberater-Uebergabe.'),
        _text_file(folder, '00_Manifest', '00_EMAIL_AN_STEUERBERATERIN.txt', _email_lines(folder, period_label, readiness, issues, files, sperrbefund), kind='berater_email', datev_type='sonstiges', note='Mailentwurf, kein Mailversand.'),
    ]
    plan = _csv_file(folder, '00_Manifest', f'{prefix}_00_Steuerpaket-Bundle-Plan.csv', _bundle_plan_rows(folder, period_label, [*text_files, *files], drive_folder_ref), kind='bundle_plan', datev_type='sonstiges', note='Drive-taugliche Zielstruktur im ZIP.')
    manifest = _csv_file(folder, '00_Manifest', f'{prefix}_00_Steuerberater-Uebergabe_Manifest.csv', _manifest_rows(folder=folder, period_label=period_label, package_type=package_type, status=readiness, issues=issues, files=[*text_files, plan, *files], drive_folder_ref=drive_folder_ref, embeds=beleg_embeds), kind='manifest', datev_type='manifest', note='Manifest des ZIP-Bundles.')
    all_files = [manifest, plan, *text_files, *files]

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, mode='w', compression=zipfile.ZIP_DEFLATED) as archive:
        for dirname in [
            '00_Manifest',
            '01_Ausgangsrechnungen',
            '02_Eingangsrechnungen',
            '03_Steuerdaten',
            '04_OSS_AT',
            '05_Klaerung',
            '06_Datev-Upload/01_Rechnungseingang',
            '06_Datev-Upload/02_Rechnungsausgang',
            '06_Datev-Upload/03_Sonstige',
        ]:
            archive.writestr(_safe_zip_dir(f'{folder}/{dirname}/'), b'')
        for file in all_files:
            if file.data is not None:
                archive.writestr(_safe_zip_part(file.arcname), file.data)
            else:
                _zip_write_text(archive, file.arcname, file.content)
        # Klassifizierte Beleg-PDFs (F1) - Roh-Bytes, kein BOM/keine Text-Kodierung.
        for embed in beleg_embeds:
            archive.writestr(_safe_zip_part(embed.arcname), embed.data)

    # Counts ehrlich: jeder belegpflichtige Beleg der Periode zaehlt als Bundle-Eintrag;
    # die NICHT eingebetteten (kein Pfad / nicht gefunden / uebersprungen) zaehlen als missing,
    # damit included_count nicht faelschlich Vollstaendigkeit behauptet (Detail im Manifest).
    text_missing = len([file for file in all_files if file.status != 'enthalten'])
    beleg_missing = beleg_total - beleg_enthalten
    return TaxPackageBundleResult(
        zip_bytes=zip_buffer.getvalue(),
        filename=f'{folder}.zip',
        folder_name=folder,
        file_count=len(all_files) + beleg_total,
        included_count=(len(all_files) - text_missing) + beleg_enthalten,
        missing_count=text_missing + beleg_missing,
        warning_count=len(issues),
        receipt_coverage_status=beleg_coverage.status if beleg_coverage else 'vollstaendig',
        missing_receipt_count=beleg_coverage.missing_count if beleg_coverage else 0,
        coverage_manifest_path=beleg_coverage.manifest_path if beleg_coverage else None,
    )
