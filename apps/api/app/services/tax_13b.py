"""§13b-Ableitung (Reverse-Charge fuer Eingangsrechnungen) - gemeinsame Logik fuer das
Klassifikations-Skript und die Klaerungs-Route.

Fachlich: Hat ein auslaendischer Lieferant einer deutschen B2B-Leistung keine deutsche
USt berechnet (netto gebucht, ust_rate>0 aber ust_amount=0), schuldet der Empfaenger
(Unternehmen) die Steuer selbst (§13b UStG). Welche UStVA-Kennziffer gilt, haengt am Land:
- EU-Lieferant      -> tr-de-13b-eu  (KZ 46/47)
- Drittland-Lieferant -> tr-de-13b-sonst (KZ 84/85)
Inland (DE) ist KEIN §13b. Unbekanntes/leeres Land -> nicht ableitbar (offen lassen).

Die §13b-Behandlung ist orthogonal zu Storno (is_cancelled) - stornierte Belege werden
hier ohnehin nie betrachtet (Aufrufer filtern is_cancelled=0).
"""
from __future__ import annotations

from app.core.operator_rules import rule_strings

EU27 = frozenset({
    'AT', 'BE', 'BG', 'HR', 'CY', 'CZ', 'DK', 'EE', 'FI', 'FR', 'GR', 'HU',
    'IE', 'IT', 'LV', 'LT', 'LU', 'MT', 'NL', 'PL', 'PT', 'RO', 'SK', 'SI',
    'ES', 'SE',
})

TR_13B_EU = 'tr-de-13b-eu'      # §13b Abs.1 EU-Leistung, KZ 46/47
TR_13B_SONST = 'tr-de-13b-sonst'  # §13b Abs.2 Drittland, KZ 84/85

# Nicht identifizierbare 'Junk'-/Sammelposten-Lieferantennamen (Kartenabrechnungen,
# generische Bestellungen, Fragment-Namen, bekannte DE-Datenfehler). Solche Belege lassen
# sich nicht eindeutig einem ausländischen Lieferanten zuordnen. Die Klärungsansicht
# warnt deshalb vor einer automatischen Zuordnung zu § 13b.
JUNK_NAME_HINTS: tuple[str, ...] = (
    'abrechnung karte', 'zahlung in fremdw', 'manage subscriptions', 'bestellung', 'zweck',

)


def is_junk_name(name: str | None) -> bool:
    """True, wenn der Lieferantenname ein nicht identifizierbarer Sammelposten/Junk ist
    (matcht JUNK_NAME_HINTS). Dann nie automatisch §13b - in der UI als 'eher Unklar'
    markieren, damit nicht versehentlich Reverse-Charge geklickt wird."""
    nl = (name or '').lower()
    return any(x in nl for x in JUNK_NAME_HINTS) or any(
        hint.lower() in nl for hint in rule_strings('junk_name_hints')
    )


def normalize_land(land: str | None) -> str | None:
    """Laendercode normalisieren (UPPER/TRIM). Leeres/None -> None."""
    if not land:
        return None
    v = land.strip().upper()
    return v or None


def region_of(land: str | None) -> str:
    """'DE' | 'EU' | 'Drittland' | 'unbekannt' aus einem Laendercode."""
    v = normalize_land(land)
    if v is None:
        return 'unbekannt'
    if v == 'DE':
        return 'DE'
    if v in EU27:
        return 'EU'
    return 'Drittland'


def treatment_for_land(land: str | None) -> str | None:
    """tax_rate_id fuer §13b aus dem Lieferantenland, oder None wenn nicht ableitbar
    (DE = kein §13b; unbekanntes Land = offen lassen)."""
    region = region_of(land)
    if region == 'EU':
        return TR_13B_EU
    if region == 'Drittland':
        return TR_13B_SONST
    return None  # DE oder unbekannt -> kein §13b ableitbar
