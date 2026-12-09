"""Versandherkunft je Bestellposition aus dem Shop-Attribut `pa_versand-ab`.

Die Herkunft entscheidet, welche Jurisdiktion greift (AT-UVA, deutscher OSS,
Ausfuhr), nicht das Kundenland. Bis zu diesem Slice leitete
`woocommerce_customer_sync.upsert_woocommerce_order_transactions` sie aus
`billing.country` ab. Das ist die Kundenland-Falle und erzeugt Scheinbefunde,
siehe Memory `lessons/2026-08-20-oss-sonderzonen-und-versandherkunft`.

Der Attributwert im Shop trägt die vollständige Regel und nicht nur ein Land,
weil die Herkunft bei den meisten Produkten am Zielgebiet hängt. Die Zuordnung
wird aus den Produktattributen des konfigurierten Shops gelesen.

⛔ Leitinvariante des Moduls: **Wo die Datenlage keine Herkunft hergibt, ist das
Ergebnis unaufgelöst, nie geraten.** Fehlendes Zielland, ein Produkt ohne
Attributwert, ein Streckengeschäft oder ein Betragsgleichstand zwischen DE und
AT liefern deshalb UNBEKANNT beziehungsweise None und nicht den bequemen
DE-Zweig. Jede stille Annahme wäre die Kundenland-Falle durch die Hintertür.

Dieses Modul ist reine Logik ohne I/O, damit die Regel testbar bleibt.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

# Statuswerte der Auflösung. Bewusst ohne Umlaute im Wert: sie werden mit
# Shop-Daten und DB-Werten verglichen (Lesson 2026-06-21, Umlaut-Linter bricht
# ASCII-Datenvergleiche).
DE = 'DE'
AT = 'AT'
MANUELL = 'MANUELL'      # Drittanbieter, Herkunft je Bestellung prüfen
OHNE_WARE = 'OHNE_WARE'  # Mitgliedschaft, Zahlungsposition
UNBEKANNT = 'UNBEKANNT'  # Datenlage lässt keine Bestimmung zu

# Positionen, die eine Warenbewegung sind, deren Herkunft aber offen bleibt.
# Eine einzige davon macht den ganzen Beleg unaufgelöst, unabhängig vom Betrag.
UNAUFGELÖST = frozenset({UNBEKANNT, MANUELL})

# ---------------------------------------------------------------------------
# Provenienz der Versandherkunft.
#
# `shipment_origin` allein kann zwei Dinge nicht auseinanderhalten, die beide als
# leeres Feld enden: "hier bewegt sich keine Ware" (Fördermitgliedschaft,
# Zahlungsposition - leer ist richtig) und "die Herkunft liess sich nicht
# bestimmen" (Produkt ohne Attributwert, gemischte Bestellung - leer ist eine
# Lücke). Ein drittes kommt dazu: ein bewusst geleertes Feld, weil eine geprüfte
# Buchung der Produktregel widerspricht, etwa bei einer belegten deutschen Ausfuhr.
#
# Ohne diese Unterscheidung muss jeder Leser raten, und beide möglichen Annahmen
# sind falsch: behandelt man alles als Lücke, blockiert der Klassifikations-Guard
# auch Belege ohne Warenbewegung; behandelt man alles als in Ordnung, klassifiziert
# er unbekannte Warenbewegungen automatisch als deutschen Umsatz.
#
# `shipment_origin_state` trägt deshalb, WARUM der Wert so aussieht, wie er
# aussieht. Zwei Regeln hängen daran:
#   1. Der Klassifikations-Guard blockiert nur UNRESOLVED, nicht NO_GOODS.
#   2. Der Resync darf UNRESOLVED heilen, sobald das Attribut gepflegt ist -
#      VERIFIED und VERIFIED_NONE niemals, das sind fachliche Prüfungen.
# ---------------------------------------------------------------------------

# Herkunft steht und stimmt mit der Attributregel überein.
STATE_RESOLVED = 'resolved'
# Herkunft steht und weicht bewusst von der Regel ab - eine geprüfte Buchung
# (DATEV-Kontierung, FiBu-Abstimmung gegen Konto 240) schlägt das Attribut.
STATE_VERIFIED = 'verified'
# Bewusst leer, obwohl die Regel einen Wert liefern würde.
STATE_VERIFIED_NONE = 'verified_none'
# Keine Warenbewegung - leer ist die richtige Antwort, keine Lücke.
STATE_NO_GOODS = 'no_goods'
# Jahr gegen das StB-Konto 240 abgestimmt, deshalb bewusst keine neue AT-Zuordnung.
STATE_FIBU_PROTECTED = 'fibu_protected'
# Die Herkunft ist im Feld nicht festgehalten und nicht geprüft. Das schliesst zwei
# Lagen ein, die dieselbe Behandlung brauchen: sie liess sich nicht bestimmen (Produkt
# ohne Attributwert, gemischte Bestellung), oder sie wäre bestimmbar, steht aber noch
# nicht da (Altbestand aus der Zeit, in der der Sync nur AT und NULL kannte). Beide
# gehören gemeldet, beide dürfen nicht automatisch als deutscher Umsatz klassifiziert
# werden, und die zweite heilt der nächste Sync von selbst.
STATE_UNRESOLVED = 'unresolved'

STATES = frozenset({STATE_RESOLVED, STATE_VERIFIED, STATE_VERIFIED_NONE,
                    STATE_NO_GOODS, STATE_FIBU_PROTECTED, STATE_UNRESOLVED})

# Zustände, die eine fachliche Prüfung festhalten. Kein automatischer Lauf ändert
# sie - weder der Resync noch ein Backfill.
GEPRÜFT = frozenset({STATE_VERIFIED, STATE_VERIFIED_NONE})

# Zustände, die ein Lauf selbst aus der Regel abgeleitet hat und deshalb neu ableiten
# darf. Alle drei stehen auf einer LEEREN Herkunft - das ist die eigentliche Invariante
# und der Grund, warum diese Revalidierung sicher ist: der Resync sieht beim Ableiten
# nur den Kandidaten, nicht den bestehenden Wert, und könnte deshalb eine gesetzte
# Herkunft an `schreibfreigabe()` vorbei ändern. Wo nichts steht, kann nichts überschrieben
# werden, und die Sperre für 2023 bis 2025 greift wie bei einem neuen Beleg.
#
# ⛔ `resolved` gehört deshalb NICHT dazu, obwohl es ebenfalls aus der Regel stammt: dort
# steht ein Wert. Eine Revalidierung, die ihn anfassen darf, braucht zuerst eine
# Schreibfreigabe, die den alten Wert kennt (Codex-Review 25.08.2026, Runde 4, P1-1).
REVALIDIERBAR = frozenset({STATE_UNRESOLVED, STATE_NO_GOODS, STATE_FIBU_PROTECTED})

# Ab diesem Jahr revalidiert ein Lauf auch einen Beleg OHNE Zustand (Plan Versandherkunft, P2-3),
# schreibt dort aber nur eine deutsche Herkunft: jeder Zustand ohne Herkunft wäre revalidierbar
# und gäbe einem späteren Lauf AT frei. Eine bewusste Leerung trägt `verified_none`.
# Vor der Datumsgrenze bleiben Belege ohne Zustand unverändert; ein leeres Zustandsfeld
# beweist keine fehlende Prüfung.
ZUSTANDSLOS_REVALIDIERBAR_AB = 2026

ATTRIBUT_ID = 13
ATTRIBUT_SLUG = 'pa_versand-ab'
ATTRIBUT_NAME = 'Versand ab'

# Nur diese Slugs sind gültig. Ein unbekannter Slug wird NICHT still als DE
# behandelt, sonst kehrt die Kundenland-Falle durch die Hintertür zurück.
GÜLTIGE_REGELN = frozenset({'de', 'at', 'at-bei-at', 'at-bei-at-ch',
                            'drittanbieter', 'keine-warenlieferung'})

# Regeln, die das Zielland brauchen. Ohne Zielland ist bei ihnen keine Aussage
# möglich (Codex-Review 21.08.2026, P1).
ZIELABHÄNGIG = frozenset({'at-bei-at', 'at-bei-at-ch'})

# Bestehende Jahressperre für die historische AT-Zuordnung.
# Automatische Produktregeln dürfen bereits geprüfte Buchungen nicht überschreiben.
FIBU_ABGESTIMMTE_JAHRE = frozenset({2023, 2024, 2025})


def schreibfreigabe(jahr: int | None, alt: str | None, neu: str | None,
                    gemischt: bool = False) -> str:
    """Darf ein Schreiblauf diesen Beleg anfassen?

    Gibt 'offen', 'geschützt' oder 'datenlücke' zurück. Betroffen ist nur, wo AT
    im Spiel ist: NULL nach DE ist steuerlich folgenlos, weil
    `vat_ledger.classify_vat_fall` ausschliesslich auf shipment_origin='AT'
    reagiert.

    `gemischt` gehört in diese Funktion und nicht in den Aufrufer: ein Beleg mit
    DE- und AT-Positionen hat nachweislich keine einzelne Herkunft, egal welche
    davon betragsmäßig dominiert. Ein Schreiblauf, der nur nach dem Ergebnis
    dieser Funktion filtert, würde ihm sonst eine falsche geben
    (Codex-Runde 4, P1).
    """
    if gemischt:
        return 'datenlücke'
    # Geschlossen formuliert: schreibbar ist NUR DE oder AT. Jeder andere Wert
    # (None bei Gleichstand, UNBEKANNT, MANUELL, OHNE_WARE) ist eine Lücke.
    # Eine Aufzählung der Ausnahmen hatte OHNE_WARE übersehen (Codex-Runde 3, P1).
    # `alt` darf None sein, das ist der normale leere Ausgangszustand.
    if neu not in (DE, AT):
        return 'datenlücke'
    if alt is not None and alt not in (DE, AT):
        return 'datenlücke'
    if AT in (alt, neu):
        # Ohne bekanntes Jahr lässt sich der FiBu-Schutz nicht bestimmen. Eine
        # Freigabe auf Verdacht könnte die StB-Abstimmung aufheben
        # (Codex-Runde 3, P1) - deshalb geschlossen statt offen.
        if jahr is None:
            return 'datenlücke'
        if jahr in FIBU_ABGESTIMMTE_JAHRE:
            return 'geschützt'
    return 'offen'


def auflösen(regel: str | None, lieferland_iso: str | None) -> str:
    """Löst Attributwert plus Lieferland zur tatsächlichen Versandherkunft auf."""
    schlüssel = (regel or '').strip().lower()
    land = (lieferland_iso or '').strip().upper()
    # Zielabhängige Regeln brauchen ein Zielland, und zwar ein formal gültiges.
    # Ein leeres Feld, "Deutschland" oder "??" fielen sonst in den DE-Zweig und
    # erzeugten eine erfundene Jurisdiktion (Codex-Runde 4, P1). WooCommerce
    # liefert ISO-3166-1-alpha-2, also genau zwei Buchstaben.
    if schlüssel in ZIELABHÄNGIG and not (len(land) == 2 and land.isalpha()):
        return UNBEKANNT
    if schlüssel == 'de':
        return DE
    if schlüssel == 'at':
        return AT
    if schlüssel == 'at-bei-at':
        return AT if land == 'AT' else DE
    if schlüssel == 'at-bei-at-ch':
        return AT if land in ('AT', 'CH') else DE
    if schlüssel == 'drittanbieter':
        return MANUELL
    if schlüssel == 'keine-warenlieferung':
        return OHNE_WARE
    return UNBEKANNT


def lieferland(order: dict) -> str | None:
    """Lieferland der Bestellung, ersatzweise das Rechnungsland.

    Die Lieferadresse bestimmt das Zielgebiet. Fehlt sie, wird die Rechnungsadresse verwendet.
    """
    for feld in ('shipping', 'billing'):
        block = order.get(feld)
        if isinstance(block, dict):
            wert = str(block.get('country') or '').strip().upper()
            if wert:
                return wert
    return None


def regel_je_produkt(produkte: list[dict], name_zu_slug: dict[str, str]) -> dict[int, str]:
    """Baut die Zuordnung Produkt-ID auf Regel-Slug aus WooCommerce-Produktobjekten.

    Erkannt wird primär über die stabile Attribut-ID. Name und Slug sind
    Rückfallebenen für Nutzlasten ohne `id`: ein umbenanntes Label würde das
    Attribut sonst verfehlen, und ein produktlokales Attribut gleichen Namens
    könnte fälschlich über die globalen Terms aufgelöst werden (Codex-Review
    21.08.2026, P2).

    Die REST-API liefert unter `attributes[].options` die Term-NAMEN, nicht die
    Slugs. `name_zu_slug` stammt aus `/products/attributes/<id>/terms`.
    Produkte mit mehr als einem Wert werden verworfen statt geraten, denn genau
    ein Wert je Produkt ist die Zusage des Attributs.
    """
    zuordnung: dict[int, str] = {}
    for produkt in produkte:
        pid = produkt.get('id')
        if not isinstance(pid, int):
            continue
        for attribut in produkt.get('attributes') or []:
            if not isinstance(attribut, dict):
                continue
            if not _ist_versand_ab(attribut):
                continue
            optionen = [str(o) for o in (attribut.get('options') or [])]
            if len(optionen) != 1:
                break
            slug = (name_zu_slug.get(optionen[0]) or '').strip().lower()
            if slug in GÜLTIGE_REGELN:
                zuordnung[pid] = slug
            break
    return zuordnung


def _ist_versand_ab(attribut: dict) -> bool:
    if attribut.get('id') == ATTRIBUT_ID:
        return True
    if attribut.get('id'):
        return False  # fremdes globales Attribut, Name/Slug nicht mehr prüfen
    return attribut.get('slug') == ATTRIBUT_SLUG or attribut.get('name') == ATTRIBUT_NAME


def positionen_herkunft(order: dict, zuordnung: dict[int, str]) -> list[dict]:
    """Herkunft je Position einer Bestellung.

    `item_id` (WooCommerce `line_items[].id`), `menge`, `netto_cent` und
    `steuer_cent` kamen mit der Aufteilung nach Sendungen dazu: eine Sendung
    verweist über `order_item_id` auf genau diese ID, und die Teilbeträge brauchen
    die Positionssteuer. Die Beträge dort in Cent, damit die Teile ohne
    float-Zwischenstufe auf den Belegkopf aufgehen. Ein unlesbarer Wert bleibt
    None und wird nicht zu 0.
    """
    land = lieferland(order)
    zeilen: list[dict] = []
    for item in order.get('line_items') or []:
        if not isinstance(item, dict):
            continue
        pid = item.get('product_id')
        regel = zuordnung.get(pid) if isinstance(pid, int) else None
        cent = _cent(item.get('total'))
        herkunft = auflösen(regel, land)
        # Ein unlesbarer Betrag nimmt der Dominanzrechnung ihre Grundlage. Still
        # als 0 zu zaehlen wuerde die andere Position gewinnen lassen, obwohl die
        # Datenlage das nicht hergibt (Codex-Runde 2, P1).
        if cent is None and herkunft != OHNE_WARE:
            herkunft = UNBEKANNT
        zeilen.append({
            'product_id': pid,
            'name': str(item.get('name') or ''),
            'netto': (cent / 100.0) if cent is not None else None,
            'regel': regel,
            'herkunft': herkunft,
            'item_id': item.get('id') if _ganzzahl(item.get('id')) else None,
            'menge': item.get('quantity') if _ganzzahl(item.get('quantity')) else None,
            'netto_cent': cent,
            'steuer_cent': _cent(item.get('total_tax')),
        })
    return zeilen


def beleg_herkunft(zeilen: list[dict]) -> tuple[str | None, bool]:
    """Herkunft des ganzen Belegs plus Hinweis, ob die Bestellung gemischt ist.

    `belegtransaktion.shipment_origin` führt genau einen Wert je Beleg. Bei
    gemischten Bestellungen mit mehreren Herkunftsländern kann dieses Feld
    die vollständige Herkunft nicht abbilden.

    Drei Fälle liefern deshalb bewusst kein Land (Codex-Review 21.08.2026, P1):

    1. Eine einzige unaufgelöste Warenposition (UNBEKANNT oder MANUELL) macht den
       ganzen Beleg unaufgelöst, unabhängig von ihrem Betrag. Sonst könnte eine
       20-EUR-Position ohne Attributwert neben einer 100-EUR-AT-Position
       untergehen und der Beleg würde als sauber AT durchgehen.
    2. Betragsgleichstand zwischen DE und AT: dann existiert keine Dominanz und
       die Einfügereihenfolge der Positionen würde die Jurisdiktion entscheiden.
    3. Gar keine Warenposition.

    Positionen ohne Warenbewegung zählen nicht mit, sonst würde eine
    Fördermitgliedschaft die Herkunft einer Warenlieferung verwässern.
    """
    # In Cent summieren. Ein float-Vergleich haette den Gleichstandsschutz
    # ausgehebelt: 0.10 + 0.20 ergibt 0.30000000000000004 und damit eine
    # Scheindominanz gegenueber 0.30 (Codex-Runde 2, P1).
    summen: dict[str, int] = {}
    unaufgelöst = False
    for zeile in zeilen:
        herkunft = zeile.get('herkunft')
        if herkunft == OHNE_WARE:
            continue
        # Geschlossen: schreibbar sind nur DE und AT. Jeder andere Wert, auch
        # None, ein leerer String oder ein künftig ergänzter Status, gilt als
        # unaufgelöst. Eine Aufzählung der bekannten Sonderfälle hätte fremde
        # Werte stillschweigend herausgefiltert und die verbleibende Zeile
        # gewinnen lassen (Codex-Runde 4, P1).
        if herkunft not in (DE, AT):
            unaufgelöst = True
        cent = _cent(zeile.get('netto'))
        # Der Betrag wird hier erneut geprüft und nicht dem Aufrufer geglaubt.
        # Eine weiterverarbeitete Zeilenliste kann das UNBEKANNT aus
        # positionen_herkunft überschrieben haben (Codex-Runde 3, P1).
        if cent is None:
            unaufgelöst = True
            cent = 0
        summen[herkunft] = summen.get(herkunft, 0) + abs(cent)
    if not summen:
        return None, False

    länder = {h: betrag for h, betrag in summen.items() if h in (DE, AT)}
    gemischt = len(länder) > 1
    if unaufgelöst:
        return UNBEKANNT, gemischt
    if not länder:
        return None, False
    höchste = max(länder.values())
    dominante = [h for h, betrag in länder.items() if betrag == höchste]
    if len(dominante) > 1:
        return None, True  # Gleichstand, keine Dominanz - nicht schreibbar
    return dominante[0], gemischt


# ---------------------------------------------------------------------------
# Aufteilung einer Bestellung nach Sendungen (docs/ai/plan-versandherkunft-split.md,
# Abschnitte 3 und 9).
#
# `beleg_herkunft` kann eine gemischte Bestellung nur als Lücke melden, weil der
# Belegkopf genau eine Herkunft trägt. Der Shop hält die Aufteilung aber fest: je
# Abgangsort eine eigene Shiptastic-Sendung. Daraus entstehen Teile (je Herkunft
# einer), die zusammen den Belegkopf auf den Cent ergeben. Das Abgangsland steht
# nicht in der Sendung (Absender ist bei allen Dienstleistern der DE-Fallback), es
# folgt aus ihrem Inhalt.
#
# Die Leitinvariante gilt unverändert: wo Sendungen und Attribute keine Herkunft
# hergeben, ist das Ergebnis unaufgelöst, und wo sie einander oder der Fachregel
# widersprechen, ein Prüffall. DE ist nie der Rückfall.
# ---------------------------------------------------------------------------

# Woher die Aufteilung stammt. Mit Umlaut, weil der Wert später als Klartext in der
# Aufteilungstabelle steht; ein ASCII-Ersatz fiele dem Umlaut-Linter zum Opfer.
# Palettenlieferungen werden anhand der konfigurierten Versandregel erkannt.
# Versand, Gebühren und Rundungsrest gehen an den Teil mit ihr (Plan 3., Schritt 5).
PALETTENREGEL = 'at-bei-at-ch'

# Sendungsstatus, ab dem sich die Aufteilung nicht mehr ändert. Entwurf und "processing" (Label
# angelegt, noch nicht abgeholt) gelten bewusst als offen: ob dort noch Positionen umgehängt
# werden, ist nicht belegt, und eine zu frühe Herkunft friert ein (Review P2-2). Unbekannte
# Status sind ebenfalls offen - der Beleg bleibt dann unaufgelöst, bis die Sendung unterwegs ist.
VERBINDLICHE_SENDUNGSSTATUS = frozenset({'shipped', 'delivered'})

QUELLE_SENDUNG = 'sendung'
QUELLE_VORLÄUFIG = 'vorläufig'  # noch keine Sendung, Versandverbund (Schritt 4)

# Ergebnisart. Nur EINHEITLICH und GEMISCHT tragen Teile; die übrigen tragen keine,
# damit ein Aufrufer aus einem Prüffall nicht doch eine Aufteilung schreibt.
ART_EINHEITLICH = 'einheitlich'  # ein Teil, eine Herkunft
ART_GEMISCHT = 'gemischt'        # ein DE-Teil und ein AT-Teil
ART_PRÜFFALL = 'prüffall'        # Datenlage lesbar, widerspricht aber einer Regel
ART_UNAUFGELÖST = 'unaufgelöst'  # Datenlage gibt keine Herkunft her
ART_OHNE_WARE = 'ohne_ware'      # keine Warenposition, keine Herkunft nötig


@dataclass(frozen=True)
class Teil:
    """Ein Teil einer Bestellung mit genau einer Herkunft."""

    herkunft: str                  # DE oder AT
    sendungs_ids: tuple[int, ...]  # Shiptastic-Sendungen; leer bei vorläufiger Regel
    item_ids: tuple[int, ...]      # WooCommerce line_items[].id, nie die Positions-PK
    netto_cent: int
    steuer_cent: int
    rest: bool                     # Versand, Gebühren und Rundungsrest liegen hier


@dataclass(frozen=True)
class Aufteilung:
    """Ergebnis von `aufteilung`. Die Teile summieren sich auf den Belegkopf."""

    quelle: str
    art: str
    teile: tuple[Teil, ...]
    gründe: tuple[str, ...]  # Klartext, bei Prüffall und unaufgelöst nie leer
    # Nur aus Sendungen, die alle versendet oder zugestellt sind (`VERBINDLICHE_SENDUNGSSTATUS`).
    # Shiptastic legt Sendungen automatisch als Entwurf an, der Owner teilt sie danach auf; eine
    # noch änderbare Aufteilung darf keine Herkunft festschreiben, die ein späterer Lauf nicht
    # mehr prüft (Review P2-2, P1).
    verbindlich: bool = False


def sendungen_lesen(antwort: object) -> tuple[list[dict], list[str]]:
    """Normalisiert die Antwort von `GET /wp-json/wc/v3/shipments?order_id=<id>`.

    Erwartetes API-Format: eine Liste, je Eintrag `{'data': {...},
    'headers': [...], 'status': 200}`, also eingebettete REST-Antworten mit der
    Sendung unter `data`; dort `id`, `type`, `status` und `items[]` mit
    `order_item_id` und `quantity` als Ganzzahlen. Die direkte Form ohne `data`
    wird ebenso gelesen.

    Gibt `(sendungen, fehler)` zurück, je Sendung `{'id', 'status',
    'positionen': {order_item_id: menge}}`. Retouren (`type = 'return'`) sind keine
    Abgangssendung und fehlen. Ein unlesbarer Eintrag wird nicht verworfen, sondern
    als Fehler gemeldet: fehlte still genau die Palettensendung, entschieden die
    übrigen über eine Herkunft, die sie nicht belegen.
    """
    if not isinstance(antwort, list):
        return [], ['Sendungsantwort des Shops ist keine Liste']
    sendungen: list[dict] = []
    fehler: list[str] = []
    retouren = 0
    for nr, eintrag in enumerate(antwort, start=1):
        nutzlast = _sendung_nutzlast(eintrag)
        sid = nutzlast.get('id') if nutzlast is not None else None
        if not _ganzzahl(sid):
            fehler.append(f'Sendungseintrag {nr} unlesbar')
            continue
        typ = nutzlast.get('type')
        if typ == 'return':
            retouren += 1
            continue
        if typ != 'simple':
            fehler.append(f'Sendung {sid}: unbekannter Sendungstyp {typ!r}')
            continue
        items = nutzlast.get('items')
        if not isinstance(items, list):
            fehler.append(f'Sendung {sid}: Positionsliste unlesbar')
            continue
        positionen: dict[int, int] = {}
        for item in items:
            oid = item.get('order_item_id') if isinstance(item, dict) else None
            menge = item.get('quantity') if isinstance(item, dict) else None
            if not (_ganzzahl(oid) and _ganzzahl(menge) and menge > 0):
                fehler.append(f'Sendung {sid}: Position unlesbar')
                continue
            positionen[oid] = positionen.get(oid, 0) + menge
        sendungen.append({'id': sid, 'status': nutzlast.get('status'),
                          'order_id': nutzlast.get('order_id'), 'positionen': positionen})
    if retouren and not sendungen and not fehler:
        # Nur Retouren heisst nicht "noch keine Sendung": die Hinsendung fehlt in der Antwort.
        fehler.append('nur Retouren, keine Hinsendung in der Sendungsantwort')
    return sendungen, fehler


def aufteilung(order: dict, zuordnung: dict[int, str], sendungen_antwort: object) -> Aufteilung:
    """Teilt eine Bestellung nach Versandherkunft auf (Plan 3., Schritte 1 bis 7).

    `sendungen_antwort` ist die unveränderte Shop-Antwort der Sendungs-API; eine
    leere Liste heisst "noch keine Sendung". Alles, was keine Liste ist, gilt als
    unlesbar, damit ein gescheiterter Abruf nicht wie "noch keine Sendung" aussieht.

    1. Grundregel je Position wie `auflösen`.
    2. Mit Sendungen: eine Sendung geht ab AT, wenn sie eine Position enthält, die
       nach 1. AT ergibt, und nimmt dann alle ihre Positionen mit. Sonst ab DE.
       Sendungen gleicher Herkunft bilden einen Teil.
    3. Eine Position mit Regel `de` in einer AT-Sendung ist ein Prüffall.
    4. Ohne Sendung vorläufig nach Versandverbund: `at-bei-at` folgt einer Position,
       die nach 1. AT ergibt; `de` bleibt DE. Mit Sendungen wird dieselbe
       Verbundregel gegengerechnet, jede Abweichung ist ein Prüffall. Die Funktion
       sieht keinen gespeicherten Stand, deshalb vergleicht sie mit der Verbundregel
       derselben Bestellung: für einen früher vorläufig angelegten Beleg ist das
       genau sein alter Stand, für einen neuen Beleg ist es die strengere Wahl.
    5. Versand, Gebühren, Positionen ohne Ware und der Rundungsrest (Belegkopf minus
       Warenpositionen) gehen an den AT-Teil mit einer nach 1. AT ergebenden
       Position (Palette), sonst an die einzige Herkunft.
    6. Eine geprüfte Ausnahme (`verified`, `verified_none`) sieht diese Funktion
       nicht; sie liefert immer das Regelergebnis. Dass kein Lauf eine geprüfte
       Aufteilung überschreibt, setzt der Sync über `GEPRÜFT` durch.
    7. Unbekannter Wert, Drittanbieter, Produkt mit zwei Werten (von
       `regel_je_produkt` verworfen), Position ganz oder teilweise in keiner
       Sendung und eine Sendungsposition, die in der Bestellung fehlt: unaufgelöst.
    """
    zeilen = positionen_herkunft(order, zuordnung)
    sendungen, unaufgelöst = sendungen_lesen(sendungen_antwort)
    quelle = QUELLE_SENDUNG if sendungen or unaufgelöst else QUELLE_VORLÄUFIG

    verbindlich = bool(sendungen) and all(
        str(s.get('status') or '').strip().lower() in VERBINDLICHE_SENDUNGSSTATUS
        for s in sendungen)

    def ergebnis(art: str, gründe: list[str], teile: tuple[Teil, ...] = ()) -> Aufteilung:
        return Aufteilung(quelle=quelle, art=art, teile=teile, gründe=tuple(gründe),
                          verbindlich=verbindlich)

    # Der Kopf wie im Sync: netto = total minus total_tax. Hier in Cent und ohne
    # Rückfall auf 0, weil die Teile sonst auf eine erfundene Summe aufgingen.
    kopf_brutto = _cent(order.get('total'))
    kopf_steuer = _cent(order.get('total_tax'))
    if kopf_brutto is None or kopf_steuer is None:
        unaufgelöst.append('Belegkopf unlesbar (total oder total_tax)')

    ids = [z['item_id'] for z in zeilen]
    if None in ids:
        unaufgelöst.append('Position ohne lesbare ID, Teile nicht bildbar')
    elif len(set(ids)) != len(ids):
        unaufgelöst.append('doppelte Positions-ID in der Bestellung')

    ware = [z for z in zeilen if z['herkunft'] != OHNE_WARE]
    for z in ware:
        if z['herkunft'] not in (DE, AT):
            unaufgelöst.append(f'{_bezeichnung(z)}: keine Herkunft (Attributwert fehlt, '
                               'Drittanbieter oder Betrag unlesbar)')
        elif z['steuer_cent'] is None:
            unaufgelöst.append(f'{_bezeichnung(z)}: Positionssteuer unlesbar')

    bekannt = set(ids)
    for sendung in sendungen:
        # Ignorierte der Shop den Filter `order_id`, entschieden fremde Sendungen mit.
        if sendung['order_id'] is not None and str(sendung['order_id']) != str(order.get('id')):
            unaufgelöst.append(f'Sendung {sendung["id"]} gehört zu Bestellung {sendung["order_id"]}')
        for oid in sendung['positionen']:
            if oid not in bekannt:
                unaufgelöst.append(f'Sendung {sendung["id"]}: Position {oid} fehlt in der Bestellung')

    if sendungen:
        for z in ware:
            geliefert = sum(s['positionen'].get(z['item_id'], 0) for s in sendungen)
            if geliefert == 0:
                unaufgelöst.append(f'{_bezeichnung(z)}: in keiner Sendung')
            elif z['menge'] is None or geliefert != z['menge']:
                unaufgelöst.append(f'{_bezeichnung(z)}: {geliefert} in Sendungen, '
                                   f'bestellt {z["menge"]}')

    if unaufgelöst:
        return ergebnis(ART_UNAUFGELÖST, unaufgelöst)
    if not ware:
        return ergebnis(ART_OHNE_WARE, [])

    grundregel = {z['item_id']: z['herkunft'] for z in ware}
    palette_da = AT in grundregel.values()
    vorläufig = {z['item_id']: AT if z['herkunft'] == AT or (z['regel'] == 'at-bei-at' and palette_da)
                 else z['herkunft'] for z in ware}

    prüffall: list[str] = []
    if sendungen:
        herkunft_je_sendung: dict[int, str] = {}
        for s in sendungen:
            inhalt = [oid for oid in s['positionen'] if oid in grundregel]
            if inhalt:  # eine Sendung nur mit Positionen ohne Ware bildet keinen Teil
                herkunft_je_sendung[s['id']] = AT if any(grundregel[o] == AT for o in inhalt) else DE
        endgültig: dict[int, str] = {}
        for z in ware:
            iid = z['item_id']
            herkünfte = {herkunft_je_sendung[s['id']] for s in sendungen if iid in s['positionen']}
            if len(herkünfte) > 1:
                prüffall.append(f'{_bezeichnung(z)}: auf Sendungen ab DE und ab AT verteilt')
                continue
            endgültig[iid] = herkünfte.pop()
            if z['regel'] == 'de' and endgültig[iid] == AT:
                prüffall.append(f'{_bezeichnung(z)}: Regel "de" in einer Sendung ab AT')
            if endgültig[iid] != vorläufig[iid]:
                prüffall.append(f'{_bezeichnung(z)}: Sendung ergibt {endgültig[iid]}, '
                                f'Versandverbund ergibt {vorläufig[iid]}')
        if prüffall:
            return ergebnis(ART_PRÜFFALL, prüffall)
    else:
        endgültig = vorläufig
        herkunft_je_sendung = {}

    # Teile je Herkunft. Der Rest ergibt sich als Differenz zum Kopf und macht die
    # Summe der Teile damit per Konstruktion zum Belegkopf, auch bei Gebührenzeilen
    # und einem abweichenden Rundungscent.
    herkünfte = sorted(set(endgültig.values()))
    regel_je_position = {z['item_id']: z['regel'] for z in ware}
    rest_an = [h for h in herkünfte
               if any(regel_je_position[i] == PALETTENREGEL for i, e in endgültig.items() if e == h)]
    if not rest_an and len(herkünfte) == 1:
        rest_an = herkünfte
    if len(rest_an) != 1:
        # Zwei Herkünfte und kein Teil mit der Palette (etwa Produkt A ab AT und Produkt B
        # ab DE nach Österreich): wem die Fracht gehört, sagt die Regel nicht (Plan 3., Schritt 5).
        return ergebnis(ART_PRÜFFALL, ['zwei Herkünfte ohne Palette, Versand nicht zuordenbar'])
    rest_netto = kopf_brutto - kopf_steuer - sum(z['netto_cent'] for z in ware)
    rest_steuer = kopf_steuer - sum(z['steuer_cent'] for z in ware)
    ohne_ware_ids = [z['item_id'] for z in zeilen if z['herkunft'] == OHNE_WARE]

    teile = []
    for h in herkünfte:
        eigene = [z for z in ware if endgültig[z['item_id']] == h]
        mit_rest = h == rest_an[0]
        teile.append(Teil(
            herkunft=h,
            sendungs_ids=tuple(sorted(s for s, sh in herkunft_je_sendung.items() if sh == h)),
            item_ids=tuple(sorted([z['item_id'] for z in eigene] + (ohne_ware_ids if mit_rest else []))),
            netto_cent=sum(z['netto_cent'] for z in eigene) + (rest_netto if mit_rest else 0),
            steuer_cent=sum(z['steuer_cent'] for z in eigene) + (rest_steuer if mit_rest else 0),
            rest=mit_rest,
        ))
    return ergebnis(ART_EINHEITLICH if len(teile) == 1 else ART_GEMISCHT, [], tuple(teile))


def braucht_sendungen(order: dict, zuordnung: dict[int, str]) -> bool:
    """Ob der Sendungsabruf der Bestellung lohnt: eine OBERMENGE, lieber einmal zu viel.

    Abgerufen wird, wenn die Sendungen die Herkunft ändern können (`sendung_aendert_herkunft`)
    oder wenn irgendeines der Daten der Bestellung (erstellt, bezahlt, abgeschlossen) in die
    sendungsbezogene Zeit fällt (`sendungsbezug_gilt`). Das Belegdatum ist eines dieser Daten
    (`_order_date` nimmt bezahlt vor abgeschlossen vor erstellt); eine Vorkasse-Bestellung, die
    im Juni erstellt und im Juli bezahlt wurde, hat Belegdatum Juli und braucht ihre Sendungen.
    Ältere Bestellungen behalten die bisherige Auswahl für den Herkunftsimport.
    """
    if not any(z['herkunft'] != OHNE_WARE for z in positionen_herkunft(order, zuordnung)):
        return False
    return sendung_aendert_herkunft(order, zuordnung) or any(
        sendungsbezug_gilt(order.get(feld))
        for feld in ('date_created', 'date_paid', 'date_completed'))


def sendung_aendert_herkunft(order: dict, zuordnung: dict[int, str]) -> bool:
    """Ob die Sendungen einer Bestellung ihre Herkunft ändern können.

    Nur bei einer Warenposition, die nach der Grundregel AT ergibt, UND einer weiteren, die
    nicht AT ergibt: ohne AT-Position geht jede Sendung ab DE (Schritt 2), mit lauter
    AT-Positionen reist alles ab AT. Alle übrigen Bestellungen entscheidet die Grundregel
    allein.
    """
    herkünfte = {z['herkunft'] for z in positionen_herkunft(order, zuordnung)
                 if z['herkunft'] != OHNE_WARE}
    return AT in herkünfte and len(herkünfte) > 1


def _sendung_nutzlast(eintrag: object) -> dict | None:
    if not isinstance(eintrag, dict):
        return None
    if 'data' not in eintrag:
        return eintrag
    # Eingebettete REST-Antwort: `status` ist dort der HTTP-Status des Eintrags. Ein
    # Fehlerobjekt an dieser Stelle ist keine Sendung.
    http = eintrag.get('status')
    if http is not None and not (_ganzzahl(http) and 200 <= http < 300):
        return None
    daten = eintrag.get('data')
    return daten if isinstance(daten, dict) else None


def _bezeichnung(zeile: dict) -> str:
    name = zeile.get('name')
    return f'Position {zeile.get("item_id")}' + (f' ({name})' if name else '')


def _ganzzahl(wert: object) -> bool:
    # bool ist in Python ein int; True als Positions-ID oder Menge wäre ein Parsefehler.
    return isinstance(wert, int) and not isinstance(wert, bool)


def _cent(wert: object) -> int | None:
    """Betrag in Cent, oder None wenn er sich nicht lesen lässt.

    None statt 0: ein nicht lesbarer Betrag ist keine Null, und die
    Unterscheidung entscheidet über die Dominanz eines gemischten Belegs.

    Über `Decimal` statt `float`, damit die Centbildung exakt ist. Der Umweg
    über float verschob einzelne Cent (`1.005` wurde 100, `1.015` wurde 101)
    und konnte damit einen echten Gleichstand in eine Dominanz verwandeln
    (Codex-Runde 3, P1).
    """
    if wert is None or isinstance(wert, bool):
        return None
    text = str(wert).strip().replace(',', '.')
    if not text:
        return None
    try:
        betrag = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    if not betrag.is_finite():
        return None
    try:
        return int(betrag.scaleb(2).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    except (InvalidOperation, OverflowError):
        return None


# Die bisherigen Quartale behalten ihre abgestimmte Belegperiodisierung.
AT_SENDUNG_AB = '2026-07-01'


def sendungsbezug_gilt(belegdatum: object) -> bool:
    """Das EINE Kriterium: Folgt der AT-Umsatz dieses Belegs der Sendung?

    Maßgeblich ist das Belegdatum, so wie es an der Belegtransaktion gespeichert ist (dasselbe
    Datum, das Ledger und Berichte lesen). Sync, Ledger, Kennzahlen, Rechnungsliste und Paket
    rufen alle diese Funktion auf. Belege davor bleiben vollständig auf dem alten Weg, ihre
    Altbuchungen werden nie verworfen und importierte Sendungen verändern dort keine Kennzahl.
    """
    datum = str(belegdatum or '')[:10]
    return len(datum) == 10 and datum[:4].isdigit() and datum >= AT_SENDUNG_AB


@dataclass(frozen=True)
class Sendung:
    """Importierte Shiptastic-Hinsendung; Absenderadresse ist keine Herkunftsquelle."""

    sendung_id: int
    order_id: str
    date_sent: date | None
    status: str
    provider: str
    order_item_ids: tuple[int, ...]
    positionen: dict[int, int]


def datierte_sendungen(antwort: object) -> tuple[list[Sendung], list[str]]:
    normalisiert, fehler = sendungen_lesen(antwort)
    nutzlasten = {_sendung_nutzlast(e).get('id'): _sendung_nutzlast(e)
                 for e in antwort if _sendung_nutzlast(e)} if isinstance(antwort, list) else {}
    ergebnis = []
    for s in normalisiert:
        daten = nutzlasten[s['id']]
        datum = None
        if daten.get('date_sent'):
            try:
                datum = datetime.fromisoformat(daten['date_sent']).date()
            except (ValueError, TypeError):
                fehler.append(f'Sendung {s["id"]}: Versanddatum unlesbar')
        ergebnis.append(Sendung(
            s['id'], str(s['order_id'] or ''), datum, str(s['status'] or ''),
            str(daten.get('shipping_provider') or ''), tuple(s['positionen']), s['positionen']))
    if len({s.sendung_id for s in ergebnis}) != len(ergebnis):
        fehler.append('Doppelte Sendungs-ID')
    return ergebnis, fehler


def warenbewegungen(order: dict, regeln: dict[int, str], sendungen: list[Sendung]) -> list[dict]:
    """Beträge und Datum je Sendung, unabhängig vom Bestellstatus.

    Eine AT-Position belegt den Abgang ihrer gemeinsamen Sendung. Provider und
    Absenderadresse sind dafür kein Beleg. Fehlende Daten bleiben offen. Mengen,
    die über mehrere Sendungen verteilt sind, brauchen eine eigene Teilmengenprüfung.
    """
    zeilen = [z for z in positionen_herkunft(order, regeln) if z['herkunft'] != OHNE_WARE]
    ids = [z['item_id'] for z in zeilen]
    if None in ids or len(ids) != len(set(ids)):
        return [dict(sendung_id=None, date_sent=None, herkunft=UNBEKANNT, item_ids=ids,
                     netto_cent=None, steuer_cent=None, fehlende_ust_netto_cent=None,
                     pruefhinweis='Positions-IDs fehlen oder sind doppelt')]
    result = []
    verwendet = set()
    for s in sendungen:
        eigene = [z for z in zeilen if z['item_id'] in s.order_item_ids]
        if not eigene:
            continue
        gründe = []
        if s.order_id != str(order.get('id')):
            gründe.append('Sendung gehört zu einer anderen Bestellung')
        if any(i not in ids for i in s.order_item_ids):
            gründe.append('Sendung enthält unbekannte Positionen')
        for z in eigene:
            iid = z['item_id']
            if sum(iid in t.order_item_ids for t in sendungen) != 1 or s.positionen[iid] != z['menge']:
                gründe.append(f'Position {iid}: Teilmenge oder mehrfache Sendungszuordnung prüfen')
            if z['herkunft'] not in (AT, DE):
                gründe.append(f'Position {iid}: Versandherkunft fehlt')
            if z['netto_cent'] is None or z['steuer_cent'] is None:
                gründe.append(f'Position {iid}: Rechnungsbetrag fehlt')
        # Eine unbestimmbare Herkunft wird nicht zu DE erklärt: sie bleibt UNBEKANNT und
        # damit in der Liste der offenen Sendungen sichtbar.
        herkunft = (AT if any(z['herkunft'] == AT for z in eigene)
                    else DE if all(z['herkunft'] == DE for z in eigene) else UNBEKANNT)
        if s.date_sent is None:
            gründe.append('Versanddatum fehlt; Positionen bleiben unaufgelöst')
        lesbar = all(z['netto_cent'] is not None and z['steuer_cent'] is not None for z in eigene)
        result.append(dict(
            sendung_id=s.sendung_id, date_sent=s.date_sent.isoformat() if s.date_sent else None,
            herkunft=herkunft, item_ids=[z['item_id'] for z in eigene],
            netto_cent=sum(z['netto_cent'] for z in eigene) if lesbar else None,
            steuer_cent=sum(z['steuer_cent'] for z in eigene) if lesbar else None,
            fehlende_ust_netto_cent=sum(z['netto_cent'] for z in eigene if z['steuer_cent'] == 0)
            if lesbar else None, pruefhinweis='; '.join(gründe)))
        verwendet.update(z['item_id'] for z in eigene)
    for z in zeilen:
        if z['item_id'] not in verwendet:
            result.append(dict(sendung_id=None, date_sent=None, herkunft=z['herkunft'],
                               item_ids=[z['item_id']], netto_cent=z['netto_cent'],
                               steuer_cent=z['steuer_cent'], fehlende_ust_netto_cent=None,
                               pruefhinweis='Sendung und Versanddatum fehlen; Position bleibt unaufgelöst'))
    if not result:
        return result

    # Nur fakturierte Versandzeilen verteilen, keinen unbekannten Belegrest erfinden.
    versand = order.get('shipping_lines')
    if not isinstance(versand, list):
        for r in result:
            r['pruefhinweis'] += '; Versandkostenangaben fehlen'
        return result
    net = [_cent(v.get('total')) for v in versand]
    tax = [_cent(v.get('total_tax')) for v in versand]
    if None in net or None in tax:
        for r in result:
            r['pruefhinweis'] += '; Versandkosten unlesbar'
        return result
    paletten = [i for i, r in enumerate(result)
                if any(z['regel'] == PALETTENREGEL and z['item_id'] in r['item_ids'] for z in zeilen)]
    # Bei mehreren Paletten oder ohne Gewichtsdaten greift die vorgegebene anteilige Regel.
    gewichte = [abs(r['netto_cent']) if r['netto_cent'] is not None else None for r in result]
    if len(paletten) == 1:
        gewichte = [int(i == paletten[0]) for i in range(len(result))]
    if (sum(net) or sum(tax)) and (None in gewichte or not sum(gewichte)):
        for r in result:
            r['pruefhinweis'] += '; Versandkosten nicht zuordenbar'
        return result

    def anteile(cent: int) -> list[int]:
        if not cent:
            return [0] * len(result)
        gesamt = sum(gewichte)
        # Größter Rest, stabil nach Positionsreihenfolge, erhält die Rechnungssumme exakt.
        roh = [Decimal(cent) * g / gesamt for g in gewichte]
        teile = [int(v) for v in roh]
        rest = cent - sum(teile)
        for i in sorted(range(len(teile)), key=lambda i: abs(roh[i] - teile[i]), reverse=True)[:abs(rest)]:
            teile[i] += 1 if rest > 0 else -1
        return teile

    versand_netto, versand_steuer = anteile(sum(net)), anteile(sum(tax))
    # Nullbesteuerte Versandzeilen bleiben als eigene Soll-Basis erhalten.
    null_netto = anteile(sum(n for n, t in zip(net, tax) if t == 0))
    for i, r in enumerate(result):
        if r['netto_cent'] is not None and r['steuer_cent'] is not None:
            r['netto_cent'] += versand_netto[i]
            r['steuer_cent'] += versand_steuer[i]
            if r['fehlende_ust_netto_cent'] is not None:
                r['fehlende_ust_netto_cent'] += null_netto[i]
    kopf_brutto, kopf_steuer = _cent(order.get('total')), _cent(order.get('total_tax'))
    if (kopf_brutto is not None and kopf_steuer is not None
            and all(r['netto_cent'] is not None and r['steuer_cent'] is not None for r in result)
            and (sum(r['netto_cent'] for r in result) != kopf_brutto - kopf_steuer
                 or sum(r['steuer_cent'] for r in result) != kopf_steuer)):
        for r in result:
            r['pruefhinweis'] += '; Warenbewegungen und Versand ergeben nicht die Rechnungssumme'
    return result
