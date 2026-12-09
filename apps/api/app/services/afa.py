"""AfA-Berechnung (Absetzung fuer Abnutzung) - reine Logik, ohne DB.

v1: LINEARE AfA mit Monats-Zwoelftelung im Anschaffungsjahr (§ 7 Abs. 1 Satz 4 EStG)
und GWG-Sofortabschreibung (§ 6 Abs. 2 EStG, Netto-Grenze 800 EUR). Degressive AfA und
Sammelposten-Pool (§ 6 Abs. 2a) sind dokumentierte Forward-Extensions (Unternehmen braucht
v1 nur linear: Smartphone 5 J., Laptop 1 J.). Quellen/Nutzungsdauern: siehe
docs/ai/steuer-referenzdaten.md.

Die Funktion materialisiert die AfA-Reihe (Jahr -> Betrag -> Restbuchwert), die in
fixed_asset_afa festgeschrieben wird - NICHT bei jedem Aufruf neu gerechnet (GoBD).
"""
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

GWG_GRENZE_NETTO = 800.0  # § 6 Abs. 2 EStG (Stand 2025/2026)
_CENT = Decimal('0.01')


def _q(betrag: Decimal) -> Decimal:
    """Kaufmaennisches Runden auf 2 Nachkommastellen (half-up) - NICHT Python round()
    (banker's rounding), da AfA-Betraege festgeschrieben/persistiert werden."""
    return betrag.quantize(_CENT, rounding=ROUND_HALF_UP)


@dataclass
class AfaJahr:
    jahr: int
    afa_betrag: float
    restbuchwert_ende: float
    ist_gwg: bool = False


def berechne_lineare_afa(
    ak_hk_netto: float,
    anschaffung_jahr: int,
    anschaffung_monat: int,
    nutzungsdauer_jahre: int,
    gwg_grenze: float = GWG_GRENZE_NETTO,
) -> list[AfaJahr]:
    """Lineare AfA-Reihe inkl. Anschaffungsjahr-Zwoelftelung; GWG (<= Grenze) sofort.

    - ak_hk_netto <= gwg_grenze -> Sofortabschreibung im Anschaffungsjahr (GWG).
    - sonst: ak/Nutzungsdauer pro Jahr, im Anschaffungsjahr nur (13-Monat)/12 Anteil,
      Rest faellt ins Jahr nach Ablauf der Nutzungsdauer (klassische lineare AfA).
    Betraege auf 2 Nachkommastellen gerundet; die Summe ergibt exakt ak_hk_netto
    (Rundungsrest faellt ins letzte Jahr ueber min(jahresrate, restbuchwert)).
    """
    if ak_hk_netto <= 0:
        return []
    if nutzungsdauer_jahre < 1:
        raise ValueError('nutzungsdauer_jahre muss >= 1 sein')
    if not (1 <= anschaffung_monat <= 12):
        raise ValueError('anschaffung_monat muss 1..12 sein')

    ak = Decimal(str(ak_hk_netto))

    if ak <= Decimal(str(gwg_grenze)):
        return [AfaJahr(anschaffung_jahr, float(_q(ak)), 0.0, ist_gwg=True)]

    # Nutzungsdauer 1 Jahr (Computerhardware-Sofortabschreibung, BMF 26.02.2021/22.02.2022):
    # volle AfA im Anschaffungsjahr, KEINE Monats-Zwoelftelung ("nicht beanstandet").
    if nutzungsdauer_jahre == 1:
        return [AfaJahr(anschaffung_jahr, float(_q(ak)), 0.0)]

    jahresrate = ak / Decimal(nutzungsdauer_jahre)
    monate_jahr1 = 13 - anschaffung_monat  # Anschaffungsmonat zaehlt mit

    reihe: list[AfaJahr] = []
    afa1 = _q(jahresrate * Decimal(monate_jahr1) / Decimal(12))
    restbuchwert = _q(ak - afa1)
    reihe.append(AfaJahr(anschaffung_jahr, float(afa1), float(restbuchwert)))

    rate = _q(jahresrate)
    jahr = anschaffung_jahr + 1
    while restbuchwert > Decimal('0.005'):
        afa = min(rate, restbuchwert)            # letztes Jahr: Restbuchwert (Zwoelftelung-Rest)
        restbuchwert = _q(restbuchwert - afa)
        reihe.append(AfaJahr(jahr, float(afa), float(restbuchwert)))
        jahr += 1

    return reihe
