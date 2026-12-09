"""Kanonisches Naming + Klassifikation fuer den Gmail-Beleg-Scan (Option C).

Deterministischer Kern - KEINE IMAP-/PDF-IO hier (das sind eigene Slices). Dieses Modul
ist die EINE Wahrheit fuer:
  - Klassifikation in Eingangsrechnung (EK) / Ausgangsrechnung (AR) / Eigenbeleg (EB) /
    sonstige (SO),
  - das Ziel-Dateinamensschema,
  - das DATEV-Tab-Routing (Rechnungseingang / Rechnungsausgang / Sonstige).

Referenz: bestehende Python-Beleg-Pipeline (
belege_renamer.py / inbox_sync.py / migrate_steuerpaket_struktur.py). Die Bestandstools
sind historisch uneinheitlich (teils Praefix 'ER', verschiedene Betragsformate); hier wird
EINE kanonische Form festgelegt: TYP-Codes EK/AR/EB (konsistent mit dem DATEV-Tab-Routing
_EK_->Rechnungseingang, _AR_->Rechnungsausgang) und Betrag im deutschen Format 1.234,56.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from typing import Optional, Union


class BelegTyp(str, Enum):
    EK = 'EK'   # Eingangsrechnung (unsere Ausgabe, Vorsteuer)
    AR = 'AR'   # Ausgangsrechnung (unsere Einnahme)
    EB = 'EB'   # Eigenbeleg
    SO = 'SO'   # sonstige / unentscheidbar -> Manuell-Queue, kein Auto-Routing


# DATEV-Unternehmen-Online-Tab je Typ (Tab = Unterordnername im Steuerpaket).
# EK + EB -> Rechnungseingang (Vorsteuerseite), AR -> Rechnungsausgang, SO -> Sonstige.
_DATEV_TAB = {
    BelegTyp.EK: 'Rechnungseingang',
    BelegTyp.EB: 'Rechnungseingang',
    BelegTyp.AR: 'Rechnungsausgang',
    BelegTyp.SO: 'Sonstige',
}


def datev_tab(typ: BelegTyp) -> str:
    """DATEV-Tab / Steuerpaket-Unterordner fuer einen Beleg-Typ."""
    return _DATEV_TAB[typ]


def klassifiziere(
    *,
    eigene_ausgangsrechnung: bool,
    eigenbeleg: bool = False,
    ist_beleg: bool = True,
) -> BelegTyp:
    """Klassifikation an der Leistungsrichtung, NICHT an der Mail-Absenderrichtung.

    - ``eigenbeleg``: vom Nutzer erstellter Ersatzbeleg -> EB.
    - ``eigene_ausgangsrechnung``: Unternehmen ist der Rechnungssteller (eigene USt-IdNr./Identitaet
      als Leistender, z.B. WooCommerce-/Self-Billing-Ausgangsrechnung) -> AR.
    - sonst echter Lieferantenbeleg -> EK.
    - ``ist_beleg=False`` (kein steuerlicher Beleg, z.B. AGB/Werbung/durchlaufend) -> SO.

    Unentscheidbare Faelle werden vom Aufrufer als ``eigene_ausgangsrechnung=None``-Aequivalent
    nicht hierher gegeben, sondern direkt als SO behandelt (Faktentreue: nicht raten).
    """
    if not ist_beleg:
        return BelegTyp.SO
    if eigenbeleg:
        return BelegTyp.EB
    if eigene_ausgangsrechnung:
        return BelegTyp.AR
    return BelegTyp.EK


def _slug(value: str) -> str:
    """Anbieter-/Belegnummer-Slug: Umlaute bleiben, Leerzeichen->Bindestrich, sonst nur
    A-Z a-z 0-9 . - zulassen (kein '_' im Slug, weil '_' der Feldtrenner ist)."""
    cleaned = re.sub(r'[^A-Za-zäöüÄÖÜß0-9.\-]+', '-', (value or '').strip())
    cleaned = re.sub(r'-{2,}', '-', cleaned).strip('-.')
    return cleaned or 'unbekannt'


def format_betrag(betrag: Union[float, int, str, Decimal]) -> str:
    """Kanonisches deutsches Betragsformat ohne Waehrung: 1234.5 -> '1.234,50'.

    Kaufmaennisch gerundet via Decimal/ROUND_HALF_UP (NICHT binaeres Float-Runden): der Betrag
    wird Teil des deterministischen Dateinamens, da darf 2,675 nicht zu '2,67' werden.
    Float-Eingaben gehen ueber str(), um die Binaerrepraesentation zu umgehen.
    """
    dec = Decimal(str(betrag)) if not isinstance(betrag, Decimal) else betrag
    dec = abs(dec).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    s = f'{dec:,.2f}'                    # '1,234.50' (en-Gruppierung)
    return s.replace(',', '#').replace('.', ',').replace('#', '.')  # -> '1.234,50'


def ziel_dateiname(
    *,
    datum: date,
    typ: BelegTyp,
    anbieter: str,
    betrag: Optional[float] = None,
    beleg_nr: Optional[str] = None,
    idx: Optional[int] = None,
) -> str:
    """Kanonischer Ziel-Dateiname:

        YYYYMMDD_{TYP}_{Anbieter}[_{BelegNr}][_{Betrag}EUR][_{idx}].pdf

    - TYP ist EK/AR/EB (SO bekommt KEINEN Auto-Dateinamen -> ValueError; SO laeuft ueber die
      Manuell-Queue).
    - Betrag optional (deutsches Format), idx optional fuer mehrere Anhaenge derselben Mail.
    """
    if typ is BelegTyp.SO:
        raise ValueError('SO (sonstige/unentscheidbar) bekommt keinen Auto-Dateinamen - Manuell-Queue.')
    teile = [datum.strftime('%Y%m%d'), typ.value, _slug(anbieter)]
    if beleg_nr:
        teile.append(_slug(beleg_nr))
    if betrag is not None:
        teile.append(f'{format_betrag(betrag)}EUR')
    if idx is not None and idx > 1:
        teile.append(str(idx))
    return '_'.join(teile) + '.pdf'
