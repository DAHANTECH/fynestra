"""Kontobewegungen je Fall-Monat und Jahr, als Kontext neben der Warteschlange.

Nachbau der Seitenspalten-Zahlen von 8766. Zwei Dinge daran sind wichtig und
werden hier bewusst festgehalten, weil sie leicht als mehr gelesen werden, als
sie sind:

**Die Zahlen sagen nichts über den einzelnen Fall.** Es sind die GLOBALEN
Monatssummen des Kontos, gruppiert nach dem Belegdatum des Falls - genau wie in
8766. Eine fallgenaue Betragszuordnung gäbe es nur über eine Relation
Beleg -> Kontoumsatz, und die ist leer: `belegtransaktion.external_id` trifft
zwar 149 der GUIDs, aber bei keiner einzigen ist
`paid_via_bank_transaction_id` gesetzt. Jede fallgenaue Zahl wäre also erfunden.
Die Beschriftung muss das tragen ("Kontobewegungen des Monats", nicht "Belege").

**Die Quelle ist `bank_transaction`, nicht der DATEV-Kontoumsatz-Export.** 8766
liest `kontobewegungen_LATEST.csv`; das FYNESTRA-Äquivalent ist der
FYRST-Kontoauszug in `bank_transaction` (Steuer-Datenquellen-SSOT: Kz66/Kz62).
Einen DATEV-Kontoumsatz-Spiegel als Tabelle gibt es hier nicht, und ihn zu
importieren wäre eine zweite Wahrheit für dasselbe Konto. Die Aggregation kommt
deshalb ungeteilt aus `finance_cockpit_repo.fetch_bank_months`.

Zwei bekannte Grenzen, bewusst offen gelassen statt geraten:

**'teil' erkennt nur die LETZTE angefangene Periode.** Bricht ein Import mitten
in einem früheren Monat ab und ein späterer Monat ist vollständig da, sieht der
lückenhafte frühere Monat wie ein voller aus. Das zu erkennen bräuchte den
Abdeckungszeitraum je Import - den führt das Schema nicht, und ihn aus
`source_file` zu erraten wäre eine erfundene Zusicherung. 8766 kann es
ebensowenig; die Grenze wird geerbt, nicht neu eingeführt.

**Der Endpunkt liest ohne Transaktion.** Ein Aufruf macht mehrere Abfragen
(Fälle, Anreicherung, letzter Buchungstag, je Jahr die Bankwerte). Ein
gleichzeitig laufender Importlauf kann dazwischen committen, dann stammen die
Teile aus verschiedenen Ständen. Read-only heisst hier nicht konsistent. Das
teilt dieser Endpunkt mit jedem anderen Leseweg des Moduls; eine
Snapshot-Isolation wäre ein eigener, modulweiter Schritt.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

import aiosqlite

from app.repositories.finance_cockpit_repo import (
    fetch_bank_months,
    fetch_bank_ohne_richtung,
)
from app.services.beleg_pruefung_anreicherung import fall_monat, lade_beleg_anzeige

# Ein Monat ohne jede Kontobewegung. Nicht dasselbe wie "Summe 0" - deshalb
# hängt der Status an der Buchungsanzahl, nicht am Betrag.
STATUS_KEINE = 'keine'
# Der Monat, in dem der letzte bekannte Buchungstag liegt: er ist angefangen,
# nicht vollständig. Ohne diesen Vermerk läse sich ein halber August wie ein
# ganzer und der Saldo wäre still zu niedrig.
STATUS_TEIL = 'teil'
STATUS_VOLL = 'voll'


@dataclass(frozen=True)
class MonatsZahlen:
    monat: str  # 'JJJJ-MM'
    ein: float
    aus: float
    saldo: float
    status: str
    bis: str | None  # nur bei STATUS_TEIL gesetzt
    faelle: int
    ohne_richtung_anzahl: int
    ohne_richtung_summe: float


@dataclass(frozen=True)
class JahresZahlen:
    jahr: str
    ein: float
    aus: float
    saldo: float
    # M = Anzahl der Fall-Monate dieses Jahres, NICHT 12. Der Vermerk in der
    # Oberfläche lautet "nur N von M Monaten mit Kontodaten" und meint genau
    # die Monate, die hier auch als Gruppe stehen.
    monate_mit_daten: int
    monate_gesamt: int
    ohne_richtung_anzahl: int
    ohne_richtung_summe: float
    monate: list[MonatsZahlen] = field(default_factory=list)


@dataclass(frozen=True)
class Monatsbilanz:
    jahre: list[JahresZahlen]
    # Fälle, für die kein einziger Beleg ein Datum trägt. Sie bekommen keinen
    # Monat angedichtet, sondern eine eigene Gruppe.
    ohne_datum: int


def _geld(wert: float) -> float:
    return round(wert or 0.0, 2)


def baue_monatsbilanz(
    fall_monate: list[str | None],
    bank: dict[int, dict[int, dict[str, float]]],
    ohne_richtung: dict[int, dict[int, dict[str, float]]],
    letzter_buchungstag: str | None,
) -> Monatsbilanz:
    """Reine Rechnung, ohne Datenbank - damit die Semantik prüfbar bleibt.

    `fall_monate` ist EIN Eintrag je Fall ('JJJJ-MM' oder None), `bank` und
    `ohne_richtung` sind nach Jahr und Monat geschachtelt, `letzter_buchungstag`
    ist das grösste bekannte Buchungsdatum über ALLE Jahre.

    Es entstehen nur Gruppen für Monate, in denen wirklich Fälle liegen. Ein
    Monat mit Kontobewegungen, aber ohne Fall, wäre in dieser Ansicht eine
    leere Zeile ohne Anlass; umgekehrt bekommt ein Fall-Monat ohne
    Kontobewegungen den ehrlichen Status 'keine' statt gar keiner Zeile.
    """
    je_monat: dict[str, int] = {}
    ohne_datum = 0
    for monat in fall_monate:
        if monat is None:
            ohne_datum += 1
        else:
            je_monat[monat] = je_monat.get(monat, 0) + 1

    teil_monat = letzter_buchungstag[:7] if letzter_buchungstag else None

    nach_jahr: dict[str, list[MonatsZahlen]] = {}
    for monat in sorted(je_monat):
        jahr_text, monat_text = monat.split('-')
        jahr, nummer = int(jahr_text), int(monat_text)
        werte = bank.get(jahr, {}).get(nummer, {})
        anzahl = int(werte.get('anzahl', 0) or 0)
        ein = _geld(werte.get('inflow', 0.0))
        aus = _geld(werte.get('outflow', 0.0))
        fehlend = ohne_richtung.get(jahr, {}).get(nummer, {})

        fehlende_anzahl = int(fehlend.get('anzahl', 0) or 0)
        # 'keine' heisst "in diesem Monat gab es GAR KEINE Kontobewegung" - deshalb
        # zählen die richtungslosen Zeilen hier mit, obwohl sie in keine Summe
        # eingehen. Ohne sie behauptete dieselbe Antwort gleichzeitig "keine
        # Kontobewegungen" und wiese daneben N Buchungen über X Euro aus. Ein
        # Monat, von dem nur ungerichtete Zeilen bekannt sind, ist nicht leer: er
        # hat Bewegungen, deren Richtung fehlt - und genau das sagen dann
        # ein/aus = 0 zusammen mit dem ausgewiesenen `ohne_richtung`.
        if anzahl == 0 and fehlende_anzahl == 0:
            status = STATUS_KEINE
        elif monat == teil_monat:
            status = STATUS_TEIL
        else:
            status = STATUS_VOLL

        nach_jahr.setdefault(jahr_text, []).append(MonatsZahlen(
            monat=monat,
            ein=ein,
            aus=aus,
            saldo=_geld(ein - aus),
            status=status,
            bis=letzter_buchungstag if status == STATUS_TEIL else None,
            faelle=je_monat[monat],
            ohne_richtung_anzahl=fehlende_anzahl,
            ohne_richtung_summe=_geld(fehlend.get('summe', 0.0)),
        ))

    jahre = []
    for jahr_text in sorted(nach_jahr):
        monate = nach_jahr[jahr_text]
        # Die Jahressumme deckt genau die Monate ab, die darunter stehen - nicht
        # das ganze Kalenderjahr. Sonst stimmte die Kopfzahl nicht mit den
        # sichtbaren Zeilen überein, und die Differenz käme aus Monaten, die der
        # Nutzer hier gar nicht sieht.
        ein = _geld(sum(m.ein for m in monate))
        aus = _geld(sum(m.aus for m in monate))
        jahre.append(JahresZahlen(
            jahr=jahr_text,
            ein=ein,
            aus=aus,
            saldo=_geld(ein - aus),
            monate_mit_daten=sum(1 for m in monate if m.status != STATUS_KEINE),
            monate_gesamt=len(monate),
            ohne_richtung_anzahl=sum(m.ohne_richtung_anzahl for m in monate),
            ohne_richtung_summe=_geld(sum(m.ohne_richtung_summe for m in monate)),
            monate=monate,
        ))
    return Monatsbilanz(jahre=jahre, ohne_datum=ohne_datum)


def _beleg_ids(roh: str | None) -> list[str]:
    """`beleg_ids_json` in eine Liste von GUID-Zeichenketten lesen.

    Der Spaltentyp ist TEXT ohne CHECK; gültiges JSON ist noch keine Liste von
    Zeichenketten. `'null'` parst fehlerfrei zu None, `'[1,2]'` zu einer Liste
    von Zahlen - beides brächte den Endpunkt zu Fall, das eine schon beim
    Aufzählen, das andere erst tief drin beim Normalisieren der GUID. Ein
    halber Schutz, der nur `json.loads` umschliesst, täuscht eine Robustheit
    vor, die er nicht einlöst; deshalb wird hier auch die Form geprüft.

    Unlesbares gilt als "keine Belege" - der Fall landet dann unter "ohne
    Datum" statt den ganzen Endpunkt mit einem 500er zu beenden.
    """
    try:
        gelesen = json.loads(roh) if roh else []
    except (TypeError, ValueError):
        return []
    if not isinstance(gelesen, list):
        return []
    return [wert for wert in gelesen if isinstance(wert, str)]


async def _letzter_buchungstag(db: aiosqlite.Connection) -> str | None:
    """Grösstes Buchungsdatum über alle Jahre - der Anker für 'teil'.

    `fetch_bank_months` liefert das Fenster nur je Jahr; welcher Monat wirklich
    der letzte angefangene ist, entscheidet sich aber über alle Jahre hinweg.

    Zeilen OHNE `direction` zählen hier mit, obwohl sie in keine Summe eingehen.
    Sonst widerspräche sich das Modul selbst: der Monatsstatus behandelt sie als
    vorhandene Kontobewegungen (ein Monat mit nur ungerichteten Zeilen ist nicht
    'keine'), und derselbe Monat dürfte dann nicht am Anker vorbeifallen. Bestünde
    der neueste Monat ausschliesslich aus ungerichteten Zeilen, zeigte er sonst
    'voll' und ein älterer Monat trüge fälschlich das 'teil'.

    Der Anker zählt nur Zeilen, deren `date` ein echtes Kalenderdatum ist UND zu
    den Spalten `year`/`month` passt. `date` ist TEXT ohne CHECK: ein einzelner
    kaputter Wert gewänne in `MAX()` lexikografisch und der Anker zeigte auf
    einen Monat, den es in der Aggregation gar nicht gibt - dann trüge KEIN Monat
    mehr das 'teil' und der tatsächlich letzte Datenmonat sähe vollständig aus.
    Die Monatssummen laufen über `year`/`month`, also muss der Anker aus
    derselben, in sich stimmigen Menge kommen.
    """
    try:
        zeile = await (await db.execute(
            """SELECT MAX(date) FROM bank_transaction
               WHERE amount IS NOT NULL
                 AND date(date) = date
                 AND CAST(substr(date, 1, 4) AS INTEGER) = year
                 AND CAST(substr(date, 6, 2) AS INTEGER) = month"""
        )).fetchone()
    except aiosqlite.OperationalError as fehler:
        if 'no such table' not in str(fehler):
            raise
        return None
    return zeile[0] if zeile else None


async def lade_monatsbilanz(db: aiosqlite.Connection) -> Monatsbilanz:
    """Die Bilanz für alle Jahre, in denen Fälle liegen."""
    anzeige = await lade_beleg_anzeige(db)
    zeilen = await (await db.execute(
        'SELECT beleg_ids_json FROM beleg_pruefung_fall'
    )).fetchall()

    monate: list[str | None] = []
    for (roh,) in zeilen:
        monate.append(fall_monat(_beleg_ids(roh), anzeige))

    jahre = {int(m[:4]) for m in monate if m}
    bank = {}
    ohne_richtung = {}
    for jahr in jahre:
        monatswerte, _, _, _ = await fetch_bank_months(db, jahr)
        bank[jahr] = monatswerte
        ohne_richtung[jahr] = await fetch_bank_ohne_richtung(db, jahr)

    return baue_monatsbilanz(monate, bank, ohne_richtung, await _letzter_buchungstag(db))
