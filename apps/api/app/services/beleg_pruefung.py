"""Belegprüfung: Fallschlüssel, Antwort-Normalisierung, Konflikterkennung.

Reine Funktionen ohne Datenbank- oder Dateizugriff auf den Kernpfaden, damit die
Regeln einzeln prüfbar sind. Der Datenbankteil liegt in
`repositories/beleg_pruefung_repo.py`, die einmalige Übernahme in
`scripts/import_belegpruefung.py`.

Warum es diese Datei gibt (erhoben am 2026-08-13 an den laufenden Werkzeugen):
Der Prüfserver auf Port 8766 schreibt Entscheidungen unter LAUF-RELATIVEN
Gruppen-IDs. 'Z-HASH-235' aus Runde 3 und '2026-06-D01' aus dem Juni-Lauf können
dieselbe Belegpaarung meinen oder zwei völlig verschiedene - die ID sagt es
nicht. Wer die Entscheidungen unter diesen IDs zusammenführt, führt Zufall
zusammen. Der einzige über Läufe hinweg stabile Bezug ist die Menge der
DATEV-Beleg-GUIDs. Daraus wird hier der Fallschlüssel gebildet.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field

# Die vier Ausgänge, die der Dubletten-Modus von 8766 fest anbietet. Nur diese
# vier werden übersetzt. Alles andere ist eine fallspezifische Antwort und geht
# als 'sonstiges' mitsamt Klartext durch - siehe ANTWORT_FREITEXT_REGEL unten.
ANTWORT_ZU_ERGEBNIS: dict[str, str] = {
    'Dublette(n) löschen (Empfehlung)': 'entfernen',
    'Alle behalten (keine Dublette)': 'alle_behalten',
    'Komplett entfernen (gehört nicht in DATEV)': 'komplett_entfernen',
    'Unsicher - später klären': 'vertagt',
}

# ANTWORT_FREITEXT_REGEL: Was nicht wörtlich in der Tabelle darüber steht, wird
# NICHT gedeutet. 'Unklar - PDF prüfen', 'Bahnticket - 7%' oder
# 'Auslands-/US-Anbieter - 0% (Reverse Charge)' sind Optionen einzelner
# Prüffälle. Sie klingen zuordenbar, aber jede Zuordnung wäre geraten - und
# geratene Steuersemantik ist in diesem Projekt verboten. Sie werden zu
# 'sonstiges' mit erhaltenem Wortlaut. Nichts geht verloren, nichts wird erfunden.
ERGEBNIS_SONSTIGES = 'sonstiges'

# Standardoptionen eines Dublettenfalls, in der Reihenfolge von 8766
# (beleg_pruefung_server.py, Zeile 915-919: 1 Löschen, 2 Behalten, 3 Unsicher,
# 4 Anderer Fall, 5 Komplett entfernen). Bewusst NICHT aus ANTWORT_ZU_ERGEBNIS
# abgeleitet: 'Anderer Fall - siehe Nachricht' ist eine feste 8766-Option, aber
# kein fester Ausgang - sie bleibt 'sonstiges' (s. ANTWORT_FREITEXT_REGEL) und
# gehört deshalb NICHT in die Übersetzungstabelle, wohl aber in die Knopfliste.
DUBLETTEN_OPTIONEN: tuple[str, ...] = (
    'Dublette(n) löschen (Empfehlung)',
    'Alle behalten (keine Dublette)',
    'Unsicher - später klären',
    'Anderer Fall - siehe Nachricht',
    'Komplett entfernen (gehört nicht in DATEV)',
)

# Fachregel: der reine Datenbezug ("Dubletten?") erklärte dem
# Menschen nicht, WAS hier eigentlich geprüft wird - derselbe Vorgang zweimal
# importiert oder zwei tatsächlich verschiedene Belege.
# Erkennt den Freitext-Hinweis 'gebucht - nicht löschbar, Partner prüfen'.
# EINE Wahrheit für beide Schreibwege: die Schnittstelle (_pruefe_entscheidung)
# und den Importer, der direkt per SQL schreibt. Bewusst Freitext - einen
# strukturierten Buchungsstatus gibt es weder hier noch in den Quell-JSONs.
# Die Regel SPERRT nur und gibt nie frei.
_NICHT_LOESCHBAR = re.compile(r'nicht\s+löschbar', re.IGNORECASE)


def ist_nicht_loeschbar(hinweis: str | None) -> bool:
    """Meldet die Quelle diesen Beleg als gebucht und damit nicht löschbar?"""
    return bool(_NICHT_LOESCHBAR.search(hinweis or ''))


STANDARDFRAGE_DUBLETTE = 'Möglicher Duplikat-Import: Gehören diese Belege zusammen, und welcher bleibt?'


def normalisiere_guid(wert: str) -> str:
    """DATEV-Beleg-GUIDs vereinheitlichen.

    Die Quellen schreiben sie durchweg in Grossbuchstaben, aber der Schlüssel
    darf nicht daran hängen: eine einzige klein geschriebene GUID würde sonst
    einen zweiten Fall für dieselbe Belegpaarung erzeugen - also genau die
    Doppelung, die dieses Modul beseitigen soll.
    """
    return wert.strip().upper()


def fallkennung(art: str, beleg_ids: list[str], ersatzbezug: str = '') -> str:
    """Stabiler Schlüssel eines Prüffalls.

    Für Dubletten der Fingerabdruck über die sortierte, entdoppelte GUID-Menge -
    dasselbe Verfahren, das datev_app.py als groupFingerprint nutzt. Damit
    erkennen sich zwei Läufe wieder, obwohl sie verschiedene Gruppen-IDs vergeben.

    Fachliche Prüffälle haben keine GUIDs (die Quelle prüffälle_<monat>.json
    benennt Belege über Dateinamen). Für sie tritt `ersatzbezug` an die Stelle
    der GUID-Menge, üblicherweise 'quelldatei#fall-id'. Der Schlüssel ist dann
    nur innerhalb derselben Quelle stabil - das ist die ehrliche Obergrenze
    dessen, was die Quelle hergibt, und wird nicht als mehr ausgegeben.
    """
    if art not in ('dublette', 'fachlich'):
        raise ValueError(f'Unbekannte Fallart: {art}')
    ids = sorted({normalisiere_guid(v) for v in beleg_ids if v and v.strip()})
    # Der Trenner darf in keinem Bestandteil vorkommen, sonst sind zwei
    # verschiedene Mengen nicht mehr unterscheidbar: ['A|B'] und ['A', 'B']
    # ergaeben denselben Rohstoff und damit denselben Fall. Die GUIDs stammen
    # ungeprueft aus fremden JSON-Dateien, also wird das hier abgefangen statt
    # angenommen.
    if any('|' in wert for wert in ids):
        raise ValueError('Beleg-GUID enthält das Trennzeichen "|" und ist nicht verwendbar')
    if ids:
        rohstoff = art + '|' + '|'.join(ids)
    elif ersatzbezug:
        rohstoff = art + '|ersatz|' + ersatzbezug
    else:
        raise ValueError('Fall ohne Beleg-GUIDs und ohne Ersatzbezug ist nicht identifizierbar')
    return hashlib.sha256(rohstoff.encode('utf-8')).hexdigest()[:32]


def ergebnis_aus_antwort(antwort: str) -> str:
    """Antworttext der Quelle in einen stabilen Ergebnisschlüssel übersetzen."""
    return ANTWORT_ZU_ERGEBNIS.get(antwort.strip(), ERGEBNIS_SONSTIGES)


@dataclass(frozen=True)
class QuellStand:
    """Ein Entscheidungsstand, wie er in genau einer Ergebnis-JSON steht."""

    fall_id: str
    art: str
    quelldatei: str
    quell_gruppen_id: str
    quell_antwort: str
    ergebnis: str
    behalten_id: str | None
    entfernen_ids: tuple[str, ...]
    beleg_ids: tuple[str, ...]
    dateien: tuple[str, ...] = ()
    frage: str = ''
    optionen: tuple[str, ...] = ()
    periode_von: str = ''
    periode_bis: str = ''
    # False = von der Gruppe sind nur die Löschkandidaten bekannt, nicht ihre
    # vollständige Mitgliedschaft. Muss bis in die Datenbank durchgereicht werden,
    # sonst sähe der Fall dort wie eine normale Gruppe aus.
    gruppe_vollstaendig: bool = True
    rohdaten: dict = field(default_factory=dict)

    @property
    def kern(self) -> tuple[str, str | None, tuple[str, ...], str]:
        """Der entscheidungsrelevante Teil - Grundlage des Konfliktvergleichs.

        Notiz, 'aktion_erledigt' und 'tausch' gehören bewusst NICHT dazu: zwei
        Stände mit gleicher Entscheidung und verschiedener Notiz widersprechen
        einander nicht, und sie deshalb dem Menschen erneut vorzulegen wäre Lärm.

        Der Antworttext gehört bei 'sonstiges' dagegen sehr wohl dazu. Dort ist er
        die EINZIGE Trägerin der Bedeutung: Keeper und Zielmenge sind bei diesem
        Ergebnis immer leer, also wären 'Anderer Fall - siehe Nachricht' und
        'Privat - raus aus der Buchhaltung' ohne ihn identisch. Ein echter
        Widerspruch zwischen zwei Läufen ginge als Einigkeit durch und der erste
        Wortlaut würde willkürlich zur geltenden Entscheidung.

        Bei den vier festen Ausgängen bleibt der Text aussen vor - dort trägt der
        Ergebnisschlüssel die Bedeutung, und eine abweichende Beschriftung
        desselben Ausgangs ist kein fachlicher Widerspruch.
        """
        wortlaut = self.quell_antwort.strip() if self.ergebnis == ERGEBNIS_SONSTIGES else ''
        return (self.ergebnis, self.behalten_id, self.entfernen_ids, wortlaut)


def _periode_aus_monat(monat: str) -> tuple[str, str]:
    """'2026-06' oder '2025-08 bis 2026-07' in Anfang und Ende zerlegen.

    Der Mehrmonats-Modus von 8766 schreibt den Bereich als einen Text in das
    Feld 'monat'. Ihn ungetrennt zu übernehmen würde jede Zeitraumabfrage
    unmöglich machen.
    """
    text = (monat or '').strip()
    if ' bis ' in text:
        von, _, bis = text.partition(' bis ')
        return von.strip(), bis.strip()
    return text, text


def _rollen_nach_tausch(kandidaten: tuple[str, ...], keeper: str | None,
                        getauscht: bool) -> tuple[tuple[str, ...], str | None]:
    """Die Rollen 'bleibt' und 'soll weg' drehen, wenn der Mensch getauscht hat.

    8766 speichert `löschkandidaten` und `behalten_ids` aus der STATISCHEN
    Gruppendefinition (`daten["gruppen"]`) und rechnet den Tausch beim Schreiben
    NICHT ein - er steht nur als `tausch: true` in der Antwort. Die Oberfläche
    dreht die Rollen erst bei der Anzeige (beleg_pruefung_server.py Zeile 641,
    Statustext: "Rollen getauscht - jetzt wird die andere Seite gelöscht").

    Wer den Tausch beim Übernehmen ignoriert, übernimmt für diese Fälle genau die
    umgekehrte Entscheidung - und entfernt am Ende in DATEV den Beleg, den der
    Mensch behalten wollte.

    Mehr als ein Kandidat lässt sich nicht drehen, ohne mehrere Keeper zu
    erzeugen; das gibt das Modell nicht her und wird deshalb als nicht
    auftragsfähig zurückgegeben (kein Keeper), statt eine Auflösung zu erfinden.
    """
    if not getauscht:
        return kandidaten, keeper
    if len(kandidaten) != 1 or not keeper:
        return (), None
    return (keeper,), kandidaten[0]


def lies_ergebnis_datei(inhalt: dict, dateiname: str) -> list[QuellStand]:
    """Eine Ergebnis-JSON von 8766 in einzelne Stände zerlegen.

    Erwartete Form: {'monat': ..., 'antworten': {gid: {...}},
    'löschkandidaten': {gid: [guid]}, 'behalten_ids': {gid: guid}}.

    Wichtig: `löschkandidaten` ist NICHT die getroffene Anweisung, sondern die
    Rollenverteilung der Gruppe. Sie steht auch dann in der Datei, wenn der
    Mensch 'Alle behalten' geantwortet oder den Fall zurückgestellt hat.
    Sie ungeprüft als Entfernen-Auftrag zu übernehmen würde
    Entscheidungen erzeugen, die sich selbst widersprechen. Was weg soll, wird
    deshalb aus dem ERGEBNIS abgeleitet, nicht aus der Rollenliste.
    """
    von, bis = _periode_aus_monat(inhalt.get('monat', ''))
    antworten = inhalt.get('antworten') or {}
    entfernen_je_gruppe = inhalt.get('löschkandidaten') or {}
    behalten_je_gruppe = inhalt.get('behalten_ids') or {}

    staende: list[QuellStand] = []
    for gruppen_id, rohdaten in antworten.items():
        if not isinstance(rohdaten, dict):
            continue
        antwort = str(rohdaten.get('antwort') or '').strip()
        if not antwort:
            continue  # ohne Antwort gibt es nichts zu übernehmen

        kandidaten = tuple(sorted(
            normalisiere_guid(v) for v in (entfernen_je_gruppe.get(gruppen_id) or []) if v
        ))
        keeper_roh = behalten_je_gruppe.get(gruppen_id)
        keeper = normalisiere_guid(keeper_roh) if isinstance(keeper_roh, str) else ''
        # Erst NACH dem Normalisieren auf leer prüfen: ein Keeper aus lauter
        # Leerzeichen ist wahrheitswertig wahr, aber kein Beleg.
        keeper = keeper or None
        # Je GRUPPE prüfen, nicht je Datei: der Schlüssel kann auf Dateiebene da
        # sein und für diese eine Gruppe trotzdem fehlen, leer oder kein Text
        # sein. Dann ist ihre Mitgliedschaft genauso unvollständig wie in der
        # alten Datei ohne das Feld.
        gruppe_vollstaendig = keeper is not None

        # Die Gruppenmitgliedschaft ändert sich durch einen Rollentausch nicht -
        # der Fallschlüssel bleibt also stabil, egal wie herum entschieden wurde.
        beleg_ids = tuple(sorted(set(kandidaten) | ({keeper} if keeper else set())))
        kandidaten, keeper = _rollen_nach_tausch(kandidaten, keeper, bool(rohdaten.get('tausch')))
        ergebnis = ergebnis_aus_antwort(antwort)

        if not beleg_ids:
            # Kein GUID-Bezug: ein fachlicher Prüffall (P1..P5). Der Schlüssel
            # kann nur an die Quelle gebunden werden, mehr gibt sie nicht her.
            art = 'fachlich'
            kennung = fallkennung(art, [], f'{dateiname}#{gruppen_id}')
            frage, optionen = '', ()
            # Ein fachlicher Prüffall hat gar keine BelegGRUPPE, also auch keine
            # unvollständige. `gruppe_vollstaendig` wurde oben aus dem fehlenden
            # Keeper abgeleitet - ein Kriterium, das nur für Dubletten etwas
            # bedeutet. Ungeprüft übernommen deutete der Importer die Antwort der
            # Quelle als "Gruppe unbekannt", verwarf sie und liess den Fall offen
            # zurück. Fachliche Fälle benötigen keine Dublettengruppe.
            gruppe_vollstaendig = True
            # Der Fall trägt seine Bedeutung ausschliesslich im Wortlaut: seine
            # Optionen sind fallspezifisch, und ohne GUIDs gibt es weder Keeper
            # noch Zielmenge. Trifft eine fachliche Antwort zufällig den Wortlaut
            # eines Dubletten-Ausgangs ('Alle behalten'), wäre die Übersetzung in
            # diesen Ausgang geraten - deshalb hier immer 'sonstiges'.
            ergebnis = ERGEBNIS_SONSTIGES
        elif not gruppe_vollstaendig:
            # Ohne das Keeper-Feld kennen wir nur die Kandidaten, nicht die ganze
            # Gruppe. Diese Teilmenge zu fingerprinten hätte zwei Folgen, die
            # beide schlimmer sind als kein Fingerabdruck: Der Fall bekäme eine
            # ANDERE Kennung als dieselbe Gruppe in späteren Läufen, sein
            # Widerspruch bliebe also unentdeckt - und zwei verschiedene Gruppen
            # mit derselben Kandidatenmenge würden zu einem Fall verschmelzen.
            # Er wird deshalb an seine Quelle gebunden und bleibt für sich.
            art = 'dublette'
            kennung = fallkennung(art, [], f'{dateiname}#{gruppen_id}')
            frage, optionen = STANDARDFRAGE_DUBLETTE, DUBLETTEN_OPTIONEN
        else:
            art = 'dublette'
            kennung = fallkennung(art, list(beleg_ids))
            frage, optionen = STANDARDFRAGE_DUBLETTE, DUBLETTEN_OPTIONEN

        # Ein Auftrag zum Entfernen ist nur dann einer, wenn beide Seiten
        # feststehen: was weg soll und was bleibt. Fehlt eine, bleibt der Stand
        # als 'sonstiges' mit Wortlaut erhalten - dokumentiert, aber nicht als
        # Auftrag lesbar. Den Keeper zu raten kostet im Zweifel die ganze Gruppe.
        if ergebnis == 'entfernen' and (not kandidaten or not keeper):
            ergebnis = ERGEBNIS_SONSTIGES

        # Ein 'komplett entfernen' ohne vollständig bekannte Gruppe wäre ein
        # Auftrag über eine Teilmenge, der wie ein Auftrag über das Ganze aussieht:
        # der unbekannte Keeper bliebe stehen, obwohl nichts von der Gruppe nach
        # DATEV gehört. Der Stand bleibt als Wortlaut erhalten, aber ohne Auftrag.
        if ergebnis == 'komplett_entfernen' and not gruppe_vollstaendig:
            ergebnis = ERGEBNIS_SONSTIGES

        # Was weg soll, folgt aus dem Ergebnis - nie aus der Rollenliste allein.
        if ergebnis == 'entfernen':
            entfernen, behalten = kandidaten, keeper
        elif ergebnis == 'komplett_entfernen' and gruppe_vollstaendig:
            # Die ganze Gruppe gehört nicht in DATEV, also auch der Keeper.
            entfernen, behalten = beleg_ids, None
        else:
            # 'alle_behalten', 'vertagt' und 'sonstiges' sind kein Auftrag zum
            # Entfernen. 'sonstiges' trägt seine Bedeutung im Wortlaut und wird
            # bewusst nicht in eine Zielmenge übersetzt - das wäre geraten.
            entfernen, behalten = (), None

        staende.append(QuellStand(
            fall_id=kennung,
            art=art,
            quelldatei=dateiname,
            quell_gruppen_id=str(gruppen_id),
            quell_antwort=antwort,
            ergebnis=ergebnis,
            behalten_id=behalten,
            entfernen_ids=tuple(sorted(entfernen)),
            beleg_ids=beleg_ids,
            frage=frage,
            optionen=optionen,
            periode_von=von,
            periode_bis=bis,
            gruppe_vollstaendig=gruppe_vollstaendig,
            rohdaten=dict(rohdaten),
        ))
    return staende


def reichere_fachfaelle_an(
    staende: list[QuellStand],
    fachfaelle: dict[str, dict],
    quelldatei: str,
) -> list[QuellStand]:
    """Frage, Optionen und Dateibezug aus prüffälle_<monat>.json ergänzen.

    Ohne diesen Schritt stünde ein fachlicher Fall ohne seine Frage in der
    Warteschlange - unbeantwortbar, weil niemand mehr weiss, was gefragt war.
    Nur Stände aus derselben Quelldatei werden angereichert; die Prüffall-IDs
    ('P1') sind nicht global eindeutig.
    """
    ergebnis: list[QuellStand] = []
    for stand in staende:
        passend = fachfaelle.get(stand.quell_gruppen_id) if stand.quelldatei == quelldatei else None
        if stand.art != 'fachlich' or not passend:
            ergebnis.append(stand)
            continue
        dateien = [d for d in (passend.get('dateien') or []) if d]
        if not dateien and passend.get('datei'):
            dateien = [passend['datei']]
        ergebnis.append(QuellStand(
            **{**stand.__dict__,
               'frage': str(passend.get('frage') or ''),
               'optionen': tuple(passend.get('optionen') or ()),
               'dateien': tuple(dateien)},
        ))
    return ergebnis


@dataclass
class FallZusammenfassung:
    """Alle Stände zu EINEM Fall plus das Urteil, ob sie sich widersprechen."""

    fall_id: str
    art: str
    beleg_ids: tuple[str, ...]
    dateien: tuple[str, ...]
    frage: str
    optionen: tuple[str, ...]
    periode_von: str
    periode_bis: str
    gruppe_vollstaendig: bool
    staende: list[QuellStand]

    @property
    def strittig(self) -> bool:
        """True, sobald zwei Stände etwas fachlich Verschiedenes sagen.

        Bewusst streng: verglichen wird das vollständige Tripel aus Ergebnis,
        Keeper und Entfernen-Menge. Zwei Läufe, die beide 'Dublette entfernen'
        sagen, sich aber im Keeper unterscheiden, sind der gefährlichste Fall
        überhaupt - er sieht nach Einigkeit aus und würde bei automatischer
        Zusammenführung beide Belege kosten. Er zählt hier als Widerspruch.
        """
        return len({s.kern for s in self.staende}) > 1

    @property
    def geltender_stand(self) -> QuellStand | None:
        """Der eine Stand, der übernommen werden darf - oder keiner.

        Bei Widerspruch bewusst None: es gibt dann keine geltende Entscheidung,
        und eine zu erfinden (etwa 'der neueste gewinnt') würde in zehn von
        dreizehn Fällen eine Maschinenempfehlung zur menschlichen Entscheidung
        erklären. Der Fall geht als 'konflikt' zurück an den Menschen.
        """
        if self.strittig:
            return None
        return self.staende[0] if self.staende else None


def fasse_faelle_zusammen(staende: list[QuellStand]) -> list[FallZusammenfassung]:
    """Stände aus allen Quelldateien nach Fallschlüssel bündeln.

    Reihenfolge der Ausgabe folgt dem ersten Auftreten, damit ein Übernahmelauf
    reproduzierbar bleibt.
    """
    nach_fall: dict[str, FallZusammenfassung] = {}
    for stand in staende:
        vorhanden = nach_fall.get(stand.fall_id)
        if vorhanden is None:
            nach_fall[stand.fall_id] = FallZusammenfassung(
                fall_id=stand.fall_id,
                art=stand.art,
                beleg_ids=stand.beleg_ids,
                dateien=stand.dateien,
                frage=stand.frage,
                optionen=stand.optionen,
                periode_von=stand.periode_von,
                periode_bis=stand.periode_bis,
                gruppe_vollstaendig=stand.gruppe_vollstaendig,
                staende=[stand],
            )
            continue
        vorhanden.staende.append(stand)
        # Sobald ein Lauf die Gruppe vollständig kannte, gilt sie als vollständig -
        # die Information ist dann da und geht nicht dadurch verloren, dass ein
        # älterer Lauf sie nicht hatte.
        if stand.gruppe_vollstaendig:
            vorhanden.gruppe_vollstaendig = True
        # Beschreibende Felder aus dem reichhaltigsten Stand übernehmen: ein
        # späterer Lauf kann Frage oder Dateiliste kennen, die dem ersten fehlte.
        if not vorhanden.frage and stand.frage:
            vorhanden.frage = stand.frage
        if not vorhanden.optionen and stand.optionen:
            vorhanden.optionen = stand.optionen
        if not vorhanden.dateien and stand.dateien:
            vorhanden.dateien = stand.dateien
        # Der Zeitraum wächst auf die Spannweite aller Stände, sonst fiele ein
        # Fall aus der Monatsabfrage heraus, in dem er tatsächlich vorkam.
        if stand.periode_von and (not vorhanden.periode_von or stand.periode_von < vorhanden.periode_von):
            vorhanden.periode_von = stand.periode_von
        if stand.periode_bis and stand.periode_bis > vorhanden.periode_bis:
            vorhanden.periode_bis = stand.periode_bis
    return list(nach_fall.values())


def belege_mit_rollenstreit(entscheidungen: list[dict]) -> dict[str, set[str]]:
    """Belege finden, die in einem Fall bleiben und in einem anderen weg sollen.

    Ein Speicherort je Entscheidung genügt nicht. Die Fälle überlappen sich:
    dieselbe Beleg-GUID kann in mehreren Gruppen vorkommen, weil 8766 die Gruppen
    zwischen den Läufen anders geschnitten hat. Jede Entscheidung ist dann für
    sich widerspruchsfrei, im Verbund aber nicht - Fall X behält Beleg A, Fall Y
    lässt ihn entfernen. Am Ende ist A weg, obwohl X ihn ausdrücklich behalten
    wollte, und der Beleg, für den X ihn behalten hat, ist auch weg.

    Automatisch aufgelöst wird nichts: es kann eine Kette echter Dubletten sein oder ein Fehler, und das
    zu unterscheiden ist eine fachliche Entscheidung. Die betroffenen Fälle gehen
    deshalb als Konflikt an den Menschen.

    Erwartet je Eintrag: {'fall_id', 'ergebnis', 'behalten_id', 'entfernen_ids',
    'beleg_ids'}.
    Liefert: {beleg_guid: {fall_id, ...}} für jeden strittigen Beleg.
    """
    bleibt: dict[str, set[str]] = {}
    weg: dict[str, set[str]] = {}
    for eintrag in entscheidungen:
        fall_id = eintrag['fall_id']
        keeper = eintrag.get('behalten_id')
        if keeper:
            bleibt.setdefault(normalisiere_guid(keeper), set()).add(fall_id)
        # 'alle_behalten' nennt keinen einzelnen Keeper - es behält JEDEN Beleg
        # der Gruppe. Ohne diese Zeile trüge so ein Fall gar keine Bleibe-Rolle
        # bei, und ein überlappender Fall dürfte einen seiner Belege entfernen,
        # obwohl hier ausdrücklich entschieden wurde, alle zu behalten.
        if eintrag.get('ergebnis') == 'alle_behalten':
            for guid in eintrag.get('beleg_ids') or []:
                bleibt.setdefault(normalisiere_guid(guid), set()).add(fall_id)
        for guid in eintrag.get('entfernen_ids') or []:
            weg.setdefault(normalisiere_guid(guid), set()).add(fall_id)

    strittig: dict[str, set[str]] = {}
    for guid, haltende in bleibt.items():
        entfernende = weg.get(guid)
        if entfernende:
            strittig[guid] = haltende | entfernende
    return strittig


def hinweise_je_fall(zusatzgruppen: list[dict]) -> dict[str, str]:
    """Hinweise aus Zusatzgruppen_*.json nach Fallkennung schlüsseln.

    Die Datei begründet, warum eine Gruppe überhaupt gebildet wurde - etwa
    'an Bankbewegung zugeordnet - Umsatz zuerst umhängen'. Ohne diese Zeile
    stünde eine nackte Belegpaarung in der Warteschlange und niemand wüsste
    mehr, worauf beim Entscheiden zu achten ist.

    Zugeordnet wird über die GUID-Menge, nicht über die 'id' der Datei: deren
    IDs sind wie überall lauf-relativ und würden falsch treffen.
    """
    nach_fall: dict[str, str] = {}
    for gruppe in zusatzgruppen:
        if not isinstance(gruppe, dict):
            continue
        hinweis = str(gruppe.get('hinweis') or '').strip()
        ids = [str(g) for g in (gruppe.get('beleg_ids') or []) if g]
        if not hinweis or not ids:
            continue
        nach_fall[fallkennung('dublette', ids)] = hinweis
    return nach_fall


def als_json(werte) -> str:
    """JSON-Text für die Ablage in TEXT-Spalten, stabil sortiert."""
    return json.dumps(list(werte), ensure_ascii=False)
