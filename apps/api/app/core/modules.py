"""Modul-Zustand: welche Module dieser Instanz aktiv sind.

Ergänzt die Frontend-Registry (`apps/web/src/app/modules/registry.ts`) um den
Teil, den sie nicht leisten kann: einen zur Laufzeit umschaltbaren Zustand.

Arbeitsteilung, damit keine zweite Wahrheit entsteht:
- `registry.ts` = WAS es gibt (Label, Icon, Route, Komponente, Reifegrad).
- Diese Datei = OB es an ist, plus die zugehörigen API-Pfade.

Der Zustand liegt bewusst in einer JSON-Datei im Instanzverzeichnis und nicht in
der Datenbank: er muss auch dann lesbar sein, wenn die Datenbank nicht startet -
sonst lässt sich ein Modul, das den Start verhindert, nicht mehr abschalten.
"""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from app.core.config import settings

STATE_VERSION = 1
_lock = Lock()


@dataclass(frozen=True)
class ModulEintrag:
    """Ein schaltbares Modul aus Sicht des Backends.

    api_praefixe: Pfade unter /api, die mit diesem Modul stehen und fallen.
        Leer = die Backend-Zuordnung ist nicht eindeutig belegt; dann schaltet
        das Modul nur die Oberfläche ab und die API bleibt erreichbar. Das wird
        offen ausgewiesen, statt eine Zuordnung zu raten - eine geratene Sperre
        würde fremde Module mitreißen.
    kern: nicht abschaltbar. Ohne diese Module ist die Anwendung nicht mehr
        bedienbar, insbesondere die Einstellungen und diese Schalt-API selbst.
        Ohne diesen Schutz könnte man sich dauerhaft aussperren.
    """

    id: str
    titel: str
    api_praefixe: tuple[str, ...] = ()
    kern: bool = False


# Eine API-Zuordnung bekommt nur, wessen Alleinnutzung BELEGT ist. Erhebung am
# 2026-08-13 über die Konsumenten je `lib/api/*.ts`: fast alle Router werden von
# mehreren Oberflächen gebraucht.
#
#   /reports, /tax-report  -> finanz-cockpit, reports, steuerpaket, tax, uva
#   /budget-items, /budget-setting -> calculator, finanz-cockpit
#   /bookings              -> bookings, documents, receipts
#   /receipts              -> documents, receipts
#   /steuerpaket, /tax-package* -> steuerpaket, uva, tax-package
#   /steuerpaket-generator -> ausschließlich steuerpaket (DE-Karte)
#   /tax-filing            -> tax, tax-calendar
#   /documents             -> documents, finanz-cockpit, steuerpaket
#
# Die Module sind zusätzlich über Komponenten verflochten, nicht nur über APIs:
# `documents` bettet `ClassificationWorkspace` ein, `invoice-create` bindet eine
# Ansicht aus `revenue`, `tax` eine aus `tax-package`. Eine Einbettung allein
# verbietet die Zuordnung aber nicht - sie verlangt nur, dass die einbettende
# Stelle den Schalter respektiert. Für `classification` ist das umgesetzt.
#
# Diese Pfade zu sperren würde beim Abschalten eines Moduls fremde und sogar
# nicht abschaltbare Bereiche (Finanz-Cockpit) mitreissen. Sie bleiben daher
# ohne Zuordnung: das Modul verschwindet aus der Oberfläche, die Schnittstelle
# bleibt offen - offen ausgewiesen über `sperrt_api`.
#
# Eine echte Backend-Kopplung für diese Module setzt eine Neuordnung der
# Router entlang der Modulgrenzen voraus. Das ist ein eigener Slice, kein
# Nebenprodukt dieses hier.
MODUL_KATALOG: tuple[ModulEintrag, ...] = (
    # Kern - immer an. Diese Pfade werden nie gesperrt.
    ModulEintrag('kern', 'Kern und Einstellungen',
                 ('/health', '/overview', '/settings', '/modules',
                  '/company-profile', '/integrations'), kern=True),
    # Belegte Alleinnutzung: hier sperrt das Abschalten auch die API.
    ModulEintrag('breakeven', 'Fixkosten und Break-Even', ('/breakeven',)),
    # Wieder exklusiv, seit der Klärungs-Reiter in `documents` den Schalter
    # respektiert und die Komponente bei abgeschaltetem Modul nicht rendert.
    # Wichtig wegen der schreibenden Endpunkte /classification/vendor und
    # /classification/beleg/{id}/invoice - die bleiben sonst offen.
    ModulEintrag('classification', 'Belegklärung', ('/classification',)),
    # Neu gebaut, deshalb von Anfang an modulrein: /belegpruefung wird von keinem
    # anderen Bereich genutzt, das Abschalten sperrt also auch die Schnittstelle.
    ModulEintrag('belegpruefung', 'Belegprüfung', ('/belegpruefung',)),
    ModulEintrag('fahrten', 'Fahrten und Tankbelege', ('/fahrten',)),
    # Geteilte oder ungeklärte Backend-Nutzung: schalten nur die Oberfläche.
    ModulEintrag('documents', 'Belege'),
    # Umbenannt am 2026-08-13: das Modul erfasst Belege und verknüpft sie mit
    # Buchungen, es prüft nichts. Der frühere Titel 'Belegprüfung' kollidierte mit
    # dem neuen Modul, das die DATEV-Dublettenprüfung übernimmt.
    ModulEintrag('receipts', 'Belegerfassung'),
    ModulEintrag('steuerpaket', 'Steuerpaket', ('/steuerpaket-generator',)),
    ModulEintrag('bookings', 'Bankbewegungen'),
    ModulEintrag('expenses', 'Ausgaben'),
    ModulEintrag('tax', 'Abgeben und Abschluss'),
    ModulEintrag('reports', 'Auswertungen'),
    ModulEintrag('revenue', 'Kunden und Rechnungen'),
    ModulEintrag('invoice-create', 'Rechnung erstellen'),
    # /fristen-quelle liest nur fristen.yaml und wird allein vom Steuerkalender genutzt.
    ModulEintrag('tax-calendar', 'Steuerkalender', ('/fristen-quelle',)),
    ModulEintrag('jahresendrechner', 'Jahresendrechner', ('/jahresendrechner',)),
    ModulEintrag('uva', 'USt-Voranmeldung'),
    ModulEintrag('euer', 'EÜR'),
    ModulEintrag('bwa', 'Betriebswirtschaftliche Auswertung'),
    # Nur Oberfläche: die Seite nutzt die Importwege der Fachmodule.
    ModulEintrag('import', 'Daten importieren'),
    ModulEintrag('quick-access', 'Schnellzugriff'),
    ModulEintrag('calculator', 'Finanzrechner'),
    # Neu gebaut, deshalb von Anfang an modulrein: /einnahmen-klaerung nutzt kein
    # anderer Bereich, das Abschalten sperrt also auch die Schnittstelle. Die Seite
    # liest nur - sie zeigt die offenen Ausgangsumsaetze, ordnet aber nichts ein.
    ModulEintrag('einnahmen-klaerung', 'Einnahmen-Klärung', ('/einnahmen-klaerung',)),
)

_NACH_ID = {m.id: m for m in MODUL_KATALOG}

# Module, deren Router beim Start nicht geladen werden konnte. Bewusst nur eine
# MELDUNG, kein Abschalten: die Automatik hat im August 2026 zwei intakte Module
# dauerhaft stillgelegt, weil ein Hot-Reload-Artefakt wie ein Defekt aussah.
# Seitdem gilt - das System meldet, der Mensch entscheidet. Der Schalter bleibt
# auf 'an', die Oberfläche zeigt die Störung.
_gestoert: dict[str, str] = {}


def melde_stoerung(modul_id: str, grund: str) -> None:
    """Ein Modul als gestört vermerken. Ändert den Schaltzustand NICHT."""
    _gestoert[modul_id] = grund


def gestoerte_module() -> dict[str, str]:
    return dict(_gestoert)


@dataclass
class ModulZustand:
    """Laufzeit-Zustand eines Moduls."""

    aktiv: bool = True


def zustand_datei() -> Path:
    """Pfad der Zustandsdatei im Instanzverzeichnis (je app_env getrennt)."""
    return settings.data_dir / settings.app_env / 'module-state.json'


def _leer() -> dict[str, ModulZustand]:
    return {m.id: ModulZustand(aktiv=True) for m in MODUL_KATALOG}


def lade_zustand() -> dict[str, ModulZustand]:
    """Zustand lesen. Fehlt oder bricht die Datei, gilt 'alles an'.

    Fail-open ist hier richtig: eine unlesbare Zustandsdatei darf die Anwendung
    nicht funktionsunfähig machen. Der umgekehrte Fall würde bei einem simplen
    Dateifehler sämtliche Module abschalten.
    """
    pfad = zustand_datei()
    zustand = _leer()
    try:
        roh = json.loads(pfad.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return zustand
    if not isinstance(roh, dict):
        return zustand
    eintraege = roh.get('module')
    # Muss geprüft werden, nicht nur auf Wahrheitswert: `{"module": "x"}` oder
    # `{"module": [{}]}` ist gültiges JSON, aber `.items()` würde darauf einen
    # AttributeError werfen. Da die Sperr-Middleware diese Funktion bei JEDEM
    # /api-Request aufruft, träfe das nicht nur den Modul-Endpunkt, sondern
    # beantwortete die gesamte API mit 500 - das Gegenteil von fail-open.
    if not isinstance(eintraege, dict):
        return zustand
    for mid, wert in eintraege.items():
        if mid not in _NACH_ID or not isinstance(wert, dict):
            continue  # unbekannte ids ignorieren, der Katalog ist die Wahrheit
        eintrag = _NACH_ID[mid]
        zustand[mid] = ModulZustand(
            aktiv=True if eintrag.kern else bool(wert.get('aktiv', True)),
        )
    return zustand


def speichere_zustand(zustand: dict[str, ModulZustand]) -> None:
    """Atomar schreiben, damit ein Abbruch keine halbe Datei hinterlässt."""
    pfad = zustand_datei()
    pfad.parent.mkdir(parents=True, exist_ok=True)
    inhalt = {
        'version': STATE_VERSION,
        'module': {
            mid: {'aktiv': z.aktiv}
            for mid, z in sorted(zustand.items())
        },
    }
    fd, tmp = tempfile.mkstemp(dir=str(pfad.parent), prefix='.module-state-', suffix='.json')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(inhalt, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, pfad)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    # Nach dem Schreiben muss der Sperr-Cache neu ziehen. Die mtime allein
    # genügt nicht: zwei Schreibvorgänge innerhalb derselben Zeitauflösung
    # hinterlassen denselben Zeitstempel und der Cache bliebe veraltet.
    _cache_verwerfen()


def setze_aktiv(modul_id: str, aktiv: bool) -> dict[str, ModulZustand]:
    """Ein Modul schalten. Kern-Module lassen sich nicht abschalten.

    Serialisiert über ein Lock, damit zwei gleichzeitige Schaltvorgänge sich
    nicht gegenseitig überschreiben (Lost Update auf der Zustandsdatei).
    """
    eintrag = _NACH_ID.get(modul_id)
    if eintrag is None:
        raise KeyError(modul_id)
    if eintrag.kern and not aktiv:
        raise ValueError('Kern-Module lassen sich nicht abschalten')
    with _lock:
        zustand = lade_zustand()
        zustand[modul_id] = ModulZustand(aktiv=aktiv)
        speichere_zustand(zustand)
        return zustand


# Der Sperr-Check läuft bei jedem Request. Ohne Cache wäre das ein Dateizugriff
# pro Aufruf. Der Cache wird beim eigenen Schreiben verworfen und zusätzlich über
# die mtime geprüft, damit auch eine von aussen geänderte Datei greift.
#
# Zeitstempel und Wert stehen bewusst in EINEM Tupel: bei zwei getrennten
# Variablen könnte ein Leser zwischen den beiden Zuweisungen den neuen
# Zeitstempel neben dem alten Wert sehen und den veralteten Wert für gültig
# halten. Eine einzelne Zuweisung ist unter dem GIL atomar, dieses Fenster
# existiert damit nicht.
_cache: tuple[float, tuple[str, ...]] | None = None


def _cache_verwerfen() -> None:
    global _cache
    _cache = None


def inaktive_praefixe() -> tuple[str, ...]:
    """API-Pfade aller abgeschalteten Module - Grundlage der Request-Sperre."""
    global _cache
    try:
        stand = zustand_datei().stat().st_mtime
    except OSError:
        stand = 0.0  # keine Datei = nichts gesperrt, aber Cache trotzdem nutzen

    gemerkt = _cache
    if gemerkt is not None and gemerkt[0] == stand:
        return gemerkt[1]

    zustand = lade_zustand()
    gesperrt: list[str] = []
    for eintrag in MODUL_KATALOG:
        if eintrag.kern:
            continue
        if not zustand.get(eintrag.id, ModulZustand()).aktiv:
            gesperrt.extend(eintrag.api_praefixe)
    wert = tuple(gesperrt)
    _cache = (stand, wert)
    return wert
