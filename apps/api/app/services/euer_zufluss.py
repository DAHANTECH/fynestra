"""Monatliche Kontoauszug-EÜR nach Zufluss und Abfluss."""
import re
from decimal import Decimal

from app.core.operator_rules import rule_list, rule_pairs, rule_strings
from app.repositories.company_profile_repo import fetch_company_profile

PRIVAT_VWZ_IMMER = [
    (r"kraftfahrzeugsteuer|kfz[- ]?steuer|\bkraftst\b",
     "Kfz-Steuer auf privates Fahrzeug, nicht EÜR-wirksam"),
    (r"geldtransfer\s+intern|umbuchung\s+eigen|eigenübertrag|eigenuebertrag",
     "Interner Transfer zwischen eigenen Konten - nicht EÜR-wirksam"),
    (r"rücksendung|ruecksendung|rückerstattung|rueckerstattung",
     "Kundenerstattung oder Rücksendung - kein Betriebsaufwand"),
]
PRIVAT_VWZ_NUR_KARTE_AUSGANG = [
    (r"\baral\b|\bbp\b|\bshell\b|\besso\b|\bjet\b|\btotal\b|totalenergies|\bomv\b"
     r"|\bagip\b|\bavia\b|\bhem\b|\bbft\b|\bstar\s|tankstelle",
     "Sprit - privat (betriebliche Fahrten laufen über die "
     "Kilometerpauschale)"),
]

EST = [r"einkommensteuer", r"\best\b"]

GEWST = [r"gewerbesteuer", r"\bgewst\b"]

UST = [r"\buva\b", r"umsatzsteuer", r"\bust\b", r"sondervorauszahlung",
       r"fa österreich|finanzamt österreich", r"bundeskasse"]

NEBENLEISTUNG = [r"säumniszuschl", r"saeumniszuschl", r"stundungszins", r"\bzinsen zur\b",
                 r"verspätungszuschlag", r"verspaetungszuschlag", r"nachzahlungszins",
                 r"erstattungszins"]

KATEGORIEN = ("betrieb", "ust", "gewst", "est", "privat", "unklar")


def _trifft(muster_liste, text):
    return any(re.search(m, text) for m in muster_liste)


async def _privat_empfänger(db) -> list[tuple[str | re.Pattern[str], str]]:
    """Private Empfänger einmal pro Aufruf aus Regeln und Firmenprofil lesen."""
    profile = await fetch_company_profile(db) or {}
    namen = (*rule_strings('owner_names'), str(profile.get('inhaber') or '').strip())
    # Wortgrenzen: ein einteiliger Name darf nicht in Firmennamen hineintreffen.
    muster = [
        (r'(?<!\w)' + r'\s+'.join(re.escape(teil) for teil in name.lower().split()) + r'(?!\w)',
         'Privatentnahme (Einzelunternehmer zahlt sich kein Gehalt)')
        for name in namen if name.strip()
    ]
    for regex, grund in rule_pairs('euer_privat_empfaenger'):
        try:
            kompiliert = re.compile(regex, re.IGNORECASE)
        except re.error:
            continue
        if kompiliert.search(''):
            # Ein Muster, das den leeren Text trifft (z. B. "x*"), träfe jeden Empfänger.
            continue
        muster.append((kompiliert, grund))
    return muster


def klassifiziere(name: str, vwz: str, betrag: Decimal, art: str = "",
                  privat_empfaenger=()) -> tuple[str, str]:
    """Gibt (kategorie, begründung) zurück.

    Reihenfolge ist bedeutungstragend: privat vor den Steuerregeln (die Kfz-Steuer zieht
    dieselbe Bundeskasse ein wie die OSS-Umsatzsteuer), Nebenleistungen nach ihrer
    Hauptsteuer.
    """
    n = name.lower()
    v = vwz.lower()
    t = f"{n} {v}"
    ist_karte = ("karte" in art.lower() or "abrechnung karte" in n or "kartenzahlung" in n)

    for muster, grund in privat_empfaenger:
        if re.search(muster, n):
            return "privat", grund
    for muster, grund in PRIVAT_VWZ_IMMER:
        if re.search(muster, v):
            return "privat", grund
    if ist_karte and betrag < 0:
        for muster, grund in PRIVAT_VWZ_NUR_KARTE_AUSGANG:
            if re.search(muster, v):
                return "privat", grund

    treffer = [k for k, muster in (("gewst", GEWST), ("est", EST), ("ust", UST))
               if _trifft(muster, t)]

    if _trifft(NEBENLEISTUNG, t):
        if len(treffer) > 1:
            return "unklar", ("Nebenleistung zu mehreren Steuerarten (" + ", ".join(treffer)
                              + ") - aufteilen")
        if treffer == ["gewst"]:
            if betrag > 0:
                return "unklar", ("Eingang mit Gewerbesteuerbezug (Erstattung oder "
                                  "Erstattungszinsen) - das Abzugsverbot des § 4 Abs. 5b "
                                  "EStG gilt dafür nicht ohne Weiteres, steuerlich klären")
            return "gewst", "Nebenleistung zur Gewerbesteuer, § 4 Abs. 5b EStG nicht abzugsfähig"
        if treffer == ["ust"]:
            return "ust", "Nebenleistung zur Umsatzsteuer - abzugsfähige Betriebsausgabe"
        if treffer == ["est"]:
            return "est", "Nebenleistung zur Einkommensteuer, privat (§ 12 Nr. 3 EStG)"
        return "unklar", "Nebenleistung ohne erkennbare Hauptsteuer - Steuerart klären"

    if len(treffer) > 1:
        return "unklar", ("Sammelzahlung über mehrere Steuerarten (" + ", ".join(treffer)
                          + ") - aufteilen, sonst fällt der abzugsfähige Anteil weg")
    if treffer == ["gewst"]:
        return "gewst", "Gewerbesteuer, § 4 Abs. 5b EStG nicht abzugsfähig"
    if treffer == ["est"]:
        return "est", "Einkommensteuer, privat"
    if treffer == ["ust"]:
        return "ust", "Umsatzsteuer ans Finanzamt, bei EÜR Betriebsausgabe"
    return "betrieb", ""


_KARTEN_ZEITSTEMPEL = re.compile(r"(?<!\d)\d{2}-\d{2}-\d{4}T\d{2}:\d{2}:\d{2}(?!\d)")


def _umsatzart(vwz: str) -> str:
    return 'Kartenzahlung' if _KARTEN_ZEITSTEMPEL.search(vwz) else ''


def kanzleiwert(jahr: int) -> dict | None:
    """Den jüngsten gültigen Kanzleistand des Jahres mit Decimal-Beträgen lesen."""
    gewählt = None
    for eintrag in rule_list('euer_kanzleiwerte'):
        if not isinstance(eintrag, dict):
            continue
        if (type(eintrag.get('jahr')) is not int or eintrag['jahr'] != jahr
                or type(eintrag.get('bis_monat')) is not int
                or not 1 <= eintrag['bis_monat'] <= 12
                or not isinstance(eintrag.get('quelle'), str)):
            continue
        beträge = [eintrag.get('ergebnis'), eintrag.get('nicht_abziehbare_gewst', 0)]
        if any(type(wert) not in (int, float) for wert in beträge):
            continue
        ergebnis, gewst = (Decimal(str(wert)) for wert in beträge)
        if not ergebnis.is_finite() or not gewst.is_finite():
            continue
        if gewählt is None or eintrag['bis_monat'] > gewählt['bis_monat']:
            gewählt = {**eintrag, 'ergebnis': ergebnis, 'nicht_abziehbare_gewst': gewst}
    return gewählt


async def euer_monate(db, jahr: int) -> dict[int, dict]:
    privat_empfaenger = await _privat_empfänger(db)
    rows = await (await db.execute(
        "SELECT date, month, counterparty, purpose, amount, direction FROM bank_transaction "
        "WHERE year = ? AND direction IN ('inflow','outflow')", (jahr,),
    )).fetchall()
    ohne_richtung = await (await db.execute(
        "SELECT month, COUNT(*), MAX(date) FROM bank_transaction "
        "WHERE year = ? AND (direction IS NULL OR direction NOT IN ('inflow','outflow')) "
        "GROUP BY month", (jahr,),
    )).fetchall()
    monate = {}
    for monat in sorted({row[1] for row in rows} | {row[0] for row in ohne_richtung}):
        monate[monat] = {
            **{f'{k}_{seite}': Decimal('0') for k in KATEGORIEN for seite in ('ein', 'aus')},
            'anzahl': 0, 'unklar_anzahl': 0, 'ohne_richtung': 0, 'stand': None,
        }
    for datum, monat, name, vwz, amount, direction in rows:
        m = monate[monat]
        betrag = Decimal(str(amount))
        if direction == 'outflow':
            betrag = -betrag
        text = (vwz or '').replace('\n', ' ')
        kategorie, _ = klassifiziere(name or '', text, betrag, _umsatzart(text), privat_empfaenger)
        m[f"{kategorie}_{'ein' if betrag >= 0 else 'aus'}"] += betrag
        m['anzahl'] += 1
        m['unklar_anzahl'] += kategorie == 'unklar'
        m['stand'] = max(m['stand'] or datum, datum)
    for monat, anzahl, datum in ohne_richtung:
        m = monate[monat]
        m['ohne_richtung'] = anzahl
        m['stand'] = max(m['stand'] or datum, datum)
    for m in monate.values():
        eb = m['betrieb_ein'] + m['ust_ein']
        ba = -(m['betrieb_aus'] + m['ust_aus'])
        m['ergebnis'] = eb - ba
    return monate
