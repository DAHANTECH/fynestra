from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import hashlib
import json
import re

import aiosqlite
import httpx

from app.repositories.tax_package_bundle_repo import _betrag_de
from app.services.connection_tests import _normalize_base
from app.services.vat_ledger import rebuild_vat_entries
from app.services.woocommerce_shipment_origin import (
    datierte_sendungen,
    sendungsbezug_gilt,
    warenbewegungen,
    ART_EINHEITLICH,
    ART_GEMISCHT,
    ART_OHNE_WARE,
    ART_PRÜFFALL,
    AT,
    ATTRIBUT_ID,
    DE,
    GEPRÜFT,
    REVALIDIERBAR,
    STATE_FIBU_PROTECTED,
    STATE_NO_GOODS,
    STATE_RESOLVED,
    STATE_UNRESOLVED,
    UNBEKANNT,
    QUELLE_SENDUNG,
    ZUSTANDSLOS_REVALIDIERBAR_AB,
    aufteilung,
    beleg_herkunft,
    braucht_sendungen,
    lieferland,
    positionen_herkunft,
    regel_je_produkt,
    schreibfreigabe,
    _cent,
)


PAID_STATUSES = {'completed', 'processing', 'on-hold', 'softech-v2'}

# ⛔ Der Sync überschreibt nie eine vorhandene Notiz. Bis 11.09.2026 setzte jeder Resync die
# Notiz eines bestehenden Belegs auf SYNC_NOTIZ zurück und löschte damit manuell angehängte
# Belegbegründungen (u.a. "Versandherkunft DE belegt durch die eingereichte UStVA" auf drei
# Juli-Bestellungen). Regel: Ist die Notiz leer oder genau ein Sync-Standardtext, setzt der
# Sync seinen Text; sonst bleibt sie stehen und ein neuer Sachverhalt (Storno) wird einmalig
# mit Zeilenumbruch angehängt, nicht bei jedem Lauf erneut. SYNC_NOTIZ selbst wird nie an
# eine manuelle Notiz gehängt. Erwartet den Parameter :notiz.
SYNC_NOTIZ = 'Aus WooCommerce synchronisiert.'
STORNO_NOTIZ = 'WooCommerce-Order nicht mehr als bezahlter Umsatz importiert.'
_NOTIZ_SQL = f"""CASE
    WHEN notes IS NULL OR TRIM(notes) = '' OR notes IN ('{SYNC_NOTIZ}', '{STORNO_NOTIZ}')
        THEN :notiz
    WHEN :notiz = '{SYNC_NOTIZ}' OR instr(notes, :notiz) > 0 THEN notes
    ELSE notes || char(10) || :notiz
END"""


def _is_realisiert(status: str) -> bool:
    """Realisierungsprädikat für realisiert_am (P1-a, Codex-Review Runde 5): PAID_STATUSES ist
    bewusst weiter gefasst als die tatsächliche Ledger-Realisierung (income_realisierungs_filter,
    tax_report_repo.py) - dort zählt für WooCommerce nur status=='completed' UND
    customer_order_snapshot.paid=1 (Steuerregel), on-hold/processing/refunded NICHT. paid=1 in
    der Snapshot-Zeile ist bereits äquivalent zu 'status war beim Sync in PAID_STATUSES' (s.
    _group_orders_by_email) - da 'completed' selbst Teil von PAID_STATUSES ist, reduziert sich die
    Bedingung auf status=='completed'. realisiert_am darf NUR bei diesem strengeren Prädikat
    gesetzt werden, sonst markiert der Marker auch nie-realisierte processing-Belege fälschlich als
    Berichtigungs-fähig. Ändert sich diese Herleitung, MUSS auch income_realisierungs_filter's
    WooCommerce-Fragment angepasst werden (eine Quelle, zwei Repräsentationen: Python hier, SQL
    dort)."""
    return str(status or '').strip().lower() == 'completed'


@dataclass
class WooCustomerSyncResult:
    orders_seen: int = 0
    paid_orders: int = 0
    revenue_inserted: int = 0
    revenue_updated: int = 0
    revenue_cancelled: int = 0
    # Wie viele der neu angelegten Belege ohne Versandherkunft entstanden sind. Ohne diese
    # Zahl ist der Zustand unsichtbar: der Resync überschreibt bestehende Werte nicht mehr,
    # ein einmal leer angelegter Beleg bleibt also leer, und "40 Umsatzbelege neu" liest
    # sich wie ein sauberer Lauf. Ursachen sind Produkte ohne Attributwert, gemischte
    # Bestellungen, Drittanbieter, Betragsgleichstand und der FiBu-Schutz 2023 bis 2025.
    # NICHT mitgezählt werden Bestellungen ohne jede Warenbewegung (Fördermitgliedschaft,
    # Zahlungsposition): dort ist das leere Feld die richtige Antwort, keine Lücke.
    revenue_ohne_herkunft: int = 0
    # Dieselben Fälle nach Ursache aufgeschlüsselt. Eine geratene Ursachenliste in der
    # Meldung wäre unvollständig und damit irreführend - hier stehen die tatsächlich
    # aufgetretenen Gründe, sonst nichts (Codex-Review 21.08.2026, Runde 3, P2).
    herkunft_gruende: dict[str, int] = field(default_factory=dict)
    # Bereits steuerlich eingeordnete Belege, deren Betrag oder Steuerbetrag sich in
    # diesem Lauf geändert hat. Ihre Einordnung bleibt stehen (sie kann geprüft sein),
    # gilt aber jetzt für eine andere Zahl - sie gehören erneut geprüft.
    revenue_steuerdrift: int = 0
    # Belege, deren zuvor unaufgelöste Herkunft dieser Lauf nachtragen konnte, weil das
    # Shop-Attribut inzwischen gepflegt ist. Vor Migration 099 blieb jede Lücke für
    # immer stehen, weil der Resync grundsätzlich nichts überschrieb.
    revenue_herkunft_geheilt: int = 0
    # Bestehende Belege, deren Attributregel der vorhandenen Steuerkennzeichnung
    # widerspricht. Getrennt von `revenue_ohne_herkunft`, das ausschliesslich neu
    # angelegte Belege zählt - ein Konflikt taucht bei jedem Resync erneut auf.
    revenue_herkunft_konflikte: int = 0
    # Bestellungen, deren Sendungen eine Aufteilung nach Herkunft zeigen oder der Versandregel
    # widersprechen (Plan Versandherkunft, P2-2). Mit `teilbelege` hat dieser Lauf die Aufteilung
    # als Teilbelege angelegt (P2-5); sonst bleibt der Beleg `unresolved`, und hier steht, was
    # der Shop über die Aufteilung weiss. Art `teilbelege_abweichung`: die Bestellung weicht von
    # ihren Teilbelegen ab (Steuerdrift).
    herkunft_prueffaelle: list[dict] = field(default_factory=list)
    created: int = 0
    updated: int = 0
    snapshots: int = 0
    skipped_without_email: int = 0
    errors: list[str] = field(default_factory=list)


def _stable_wc_customer_id(email: str) -> str:
    digest = hashlib.sha256(f'woocommerce:{email}'.encode('utf-8')).hexdigest()[:12]
    local = email.split('@', 1)[0]
    slug = re.sub(r'[^a-z0-9]+', '_', local.lower())[:28].strip('_') or 'kunde'
    return f'cust_wc_{slug}_{digest}'


def _billing_name(billing: dict) -> str | None:
    value = '{} {}'.format(billing.get('first_name', ''), billing.get('last_name', '')).strip()
    return value or None


def _street(billing: dict) -> str | None:
    parts = [billing.get('address_1'), billing.get('address_2')]
    value = ' '.join(str(p).strip() for p in parts if str(p or '').strip())
    return value or None


def _products(order: dict) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in order.get('line_items') or []:
        name = str(item.get('name') or '').strip()
        if not name:
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(name)
    return out


def _order_total(order: dict) -> float:
    try:
        return float(order.get('total') or 0)
    except (TypeError, ValueError):
        return 0.0


def _order_tax(order: dict) -> float:
    try:
        return round(float(order.get('total_tax') or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def _float_value(value: object, fallback: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _order_date(order: dict) -> str | None:
    for key in ('date_paid', 'date_completed', 'date_created'):
        value = str(order.get(key) or '').strip()
        if len(value) >= 10:
            return value[:10]
    return None


def _stable_wc_product_id(item: dict) -> str:
    raw_id = str(item.get('product_id') or item.get('variation_id') or '').strip()
    sku = str(item.get('sku') or '').strip()
    name = str(item.get('name') or 'WooCommerce Produkt').strip()
    key = raw_id or sku or name.lower()
    digest = hashlib.sha256(f'woocommerce-product:{key}'.encode('utf-8')).hexdigest()[:16]
    return f'prod_wc_{digest}'


async def _fetch_orders(creds: dict, year: int | None = None) -> list[dict]:
    base = _normalize_base(creds.get('base_url', ''))
    if base is None:
        raise ValueError('WooCommerce Shop-URL ist ungültig.')
    ck = (creds.get('consumer_key') or '').strip()
    cs = (creds.get('consumer_secret') or '').strip()
    un = (creds.get('username') or '').strip()
    ap = (creds.get('app_password') or '').strip()
    if ck and cs:
        auth = (ck, cs)
    elif un and ap:
        auth = (un, ap)
    else:
        raise ValueError('WooCommerce-Credentials unvollständig.')

    rows: list[dict] = []
    async with httpx.AsyncClient(base_url=base, auth=auth, timeout=30.0, trust_env=False) as client:
        page = 1
        total_pages: int | None = None
        while True:
            params: dict[str, object] = {'per_page': 100, 'page': page, 'orderby': 'id', 'order': 'asc'}
            if year is not None:
                params['after'] = f'{year}-01-01T00:00:00'
                params['before'] = f'{year}-12-31T23:59:59'
            res = await client.get(
                '/wp-json/wc/v3/orders',
                params=params,
            )
            res.raise_for_status()
            if total_pages is None:
                total_pages = int(res.headers.get('X-WP-TotalPages', '0') or 0)
            batch = res.json()
            if not isinstance(batch, list) or not batch:
                break
            rows.extend(batch)
            if total_pages and page >= total_pages:
                break
            if not total_pages and len(batch) < 100:
                break
            page += 1
    return rows


async def _alle_seiten(client: httpx.AsyncClient, pfad: str, params: dict) -> list[dict]:
    """Blättert eine WooCommerce-Collection vollständig durch, oder bricht ab.

    Ein stiller Teilabzug der Produkte wäre hier besonders teuer: fehlt ein
    Produkt, fehlt seine Regel, und der Beleg bekommt `shipment_origin = NULL`
    statt seiner echten Herkunft. Weil der Resync bestehende Werte nicht mehr
    überschreibt, würde dieses NULL dauerhaft einfrieren. Bei unvollständigen
    Antworten wirft der Service deshalb eine Exception. Die Attributregel liegt
    zentral in `woocommerce_shipment_origin`.
    """
    zeilen: list[dict] = []
    gesamt: int | None = None
    seiten: int | None = None
    seite = 1
    while True:
        res = await client.get(pfad, params={**params, 'page': seite})
        res.raise_for_status()
        roh_gesamt = res.headers.get('X-WP-Total')
        roh_seiten = res.headers.get('X-WP-TotalPages')
        if roh_gesamt is None or roh_seiten is None:
            raise ValueError(f'{pfad}: Paginierungs-Header fehlen, Vollständigkeit nicht beweisbar.')
        gesamt, seiten = int(roh_gesamt), int(roh_seiten)
        batch = res.json()
        if not isinstance(batch, list):
            raise ValueError(f'{pfad}: unerwartete Antwort statt Liste.')
        zeilen.extend(batch)
        if seite >= seiten:
            break
        if not batch:
            raise ValueError(f'{pfad}: leere Seite {seite} von {seiten}, Abzug unvollständig.')
        seite += 1
    if len(zeilen) < gesamt:
        raise ValueError(f'{pfad}: nur {len(zeilen)} von {gesamt} Zeilen geholt, Abzug unvollständig.')
    return zeilen


async def _fetch_produktregeln(creds: dict) -> dict[int, str]:
    """Holt die Zuordnung Produkt-ID -> Regel-Slug des Attributs `Versand ab`.

    Einmal je Sync, nicht je Bestellung. Die REST-API liefert unter
    `attributes[].options` die Term-NAMEN, deshalb braucht es zusätzlich die
    Term-Liste des Attributs, um auf die stabilen Slugs abzubilden.

    ⛔ Schlägt der Abruf fehl, propagiert die Exception und der ganze Sync
    bricht ab. Ein Weiterlaufen mit leerer Zuordnung wäre die schlechtere
    Wahl: jeder in diesem Lauf neu angelegte Beleg bekäme `shipment_origin =
    NULL`, und weil der Resync bestehende Werte nicht mehr überschreibt
    (Commit `0b1e8095`), bliebe dieser Zustand dauerhaft stehen. Ein
    abgebrochener Sync ist wiederholbar, ein eingefrorenes NULL nicht.
    """
    basis = _normalize_base(creds.get('base_url', ''))
    if basis is None:
        raise ValueError('WooCommerce Shop-URL ist ungültig.')
    ck = (creds.get('consumer_key') or '').strip()
    cs = (creds.get('consumer_secret') or '').strip()
    un = (creds.get('username') or '').strip()
    ap = (creds.get('app_password') or '').strip()
    if ck and cs:
        auth = (ck, cs)
    elif un and ap:
        auth = (un, ap)
    else:
        raise ValueError('WooCommerce-Credentials unvollständig.')

    async with httpx.AsyncClient(base_url=basis, auth=auth, timeout=60.0, trust_env=False) as client:
        terms = await _alle_seiten(
            client, f'/wp-json/wc/v3/products/attributes/{ATTRIBUT_ID}/terms', {'per_page': 100})
        name_zu_slug = {str(t.get('name')): str(t.get('slug')) for t in terms}
        # `status=any` statt einer Aufzählung: ein zwischenzeitlich depubliziertes
        # Produkt kommt in alten Bestellungen weiterhin vor, und eine Aufzählung
        # ('publish','draft','private') liesse 'pending' und 'future' still aus.
        # `orderby=id` friert die Reihenfolge ein - die Vorgabe sortiert nach Datum,
        # dann könnte ein während des Blätterns geändertes Produkt über eine bereits
        # gelesene Seitengrenze rutschen und unbemerkt fehlen (wie in _fetch_orders).
        # `_fields` holt nur, was regel_je_produkt liest; die vollen Produktobjekte
        # (Beschreibungen, Bilder, Meta) sind hier reine Last.
        produkte = await _alle_seiten(client, '/wp-json/wc/v3/products', {
            'per_page': 100, 'status': 'any', 'orderby': 'id', 'order': 'asc',
            '_fields': 'id,attributes',
        })

    # ⛔ Ein erfolgreicher Abruf mit leerem Ergebnis ist der gefährlichere Fall: er
    # wirft keine Exception und legte damit jeden neuen Beleg mit NULL an, dauerhaft
    # eingefroren. Genau der Zustand, gegen den der Abbruchpfad gebaut ist - nur
    # leise. Wird das Attribut umbenannt, gelöscht oder liefert die Produktroute ein
    # gefiltertes leeres Set, muss der Lauf ebenso abbrechen wie bei einem HTTP-Fehler.
    if not name_zu_slug:
        raise ValueError(
            f'WooCommerce-Attribut {ATTRIBUT_ID} liefert keine Terms - '
            'die Versandherkunft ist nicht bestimmbar.')
    regeln = regel_je_produkt(produkte, name_zu_slug)
    if not regeln:
        raise ValueError(
            f'{len(produkte)} Produkte geholt, aber keines trägt eine gültige '
            f'Regel des Attributs {ATTRIBUT_ID} - die Versandherkunft ist nicht bestimmbar.')
    return regeln


async def _fetch_sendungen(creds: dict, order_ids: list[str]) -> dict[str, list]:
    """Shiptastic-Sendungen je Bestellung (nur lesend), nur für die übergebenen Bestellungen.

    Der Sync fragt gemischte Herkünfte und ab Q3/2026 Warenbestellungen zur
    Versandperiodisierung ab (`braucht_sendungen`). Die Antwort bleibt
    unverändert; `aufteilung` liest sie. ⛔ Ein gescheiterter Abruf bricht den Lauf ab wie bei
    den Produktregeln: eine fehlende Antwort sähe sonst wie "noch keine Sendung" aus, und die
    vorläufige Verbundregel entschiede, wo der Shop längst anders aufgeteilt hat.
    """
    if not order_ids:
        return {}
    basis = _normalize_base(creds.get('base_url', ''))
    if basis is None:
        raise ValueError('WooCommerce Shop-URL ist ungültig.')
    ck = (creds.get('consumer_key') or '').strip()
    cs = (creds.get('consumer_secret') or '').strip()
    un = (creds.get('username') or '').strip()
    ap = (creds.get('app_password') or '').strip()
    if ck and cs:
        auth = (ck, cs)
    elif un and ap:
        auth = (un, ap)
    else:
        raise ValueError('WooCommerce-Credentials unvollständig.')
    sendungen: dict[str, list] = {}
    async with httpx.AsyncClient(base_url=basis, auth=auth, timeout=60.0, trust_env=False) as client:
        for oid in order_ids:
            sendungen[oid] = await _alle_seiten(
                client, '/wp-json/wc/v3/shipments', {'order_id': oid, 'per_page': 100, 'order': 'desc'})
    return sendungen


# ⛔ Dieser Grund ist der einzige, der sich NICHT durch einen weiteren Sync auflöst:
# `schreibfreigabe()` sperrt die automatische AT-Zuordnung in 2023 bis 2025 dauerhaft, ein
# erneuter Lauf erzeugt also wieder `fibu_protected`. Die Sync-Meldung muss ihn deshalb von
# den heilbaren Gründen trennen - sonst wartet der Nutzer auf eine Heilung, die nicht
# kommen kann (Codex-Review 26.08.2026, P2). Als Konstante, weil die Meldungen in
# routes/customers.py und routes/documents.py sowie das Frontend darauf matchen.
GRUND_FIBU_GESCHUETZT = 'Jahr gegen die FiBu abgestimmt'

# Gründe aus der Aufteilung nach Sendungen (Plan Versandherkunft, Abschnitt 3). Die gemischte
# Bestellung bleibt ohne Herkunft, bis Teilbelege stehen (P2-5); ein Widerspruch zwischen
# Sendung und Versandregel entscheidet kein Lauf.
GRUND_AUFTEILUNG_BEKANNT = 'gemischt, Aufteilung aus Sendungen bekannt'
GRUND_SENDUNG_PRUEFFALL = 'Sendungen widersprechen der Versandregel (Prüffall)'
GRUND_SENDUNG_UNAUFGELOEST = 'Versandherkunft aus den Sendungen nicht bestimmbar'
GRUND_VORLAEUFIG = 'vorläufig nach Versandverbund, Sendungen offen oder noch nicht versendet'


def herkunft_gruende_aufteilen(
    gesamt: int, gruende: dict[str, int],
) -> tuple[int, int, dict[str, int]]:
    """Trennt den FiBu-geschützten Grund von den übrigen.

    Gibt (uebrige, fibu_geschuetzt, uebrige_gruende) zurück.

    ⛔ "Übrig" heisst NICHT "heilbar" - genau diese Gleichsetzung war zweimal falsch
    (Codex-Review 26.08.2026, Runden 2 und 3). Von den vier Gründen löst nur ein Teilfall
    sich durch Datenpflege im Shop: der fehlende Attributwert. `gemischte Bestellung` und
    `Betragsgleichstand zwischen DE und AT` lösen sich erst, wenn sich die BESTELLUNG
    ändert; `Position ohne Attributwert oder Drittanbieter` deckt zusätzlich den
    Drittanbieter ab, den die Regel bewusst auf `MANUELL` abbildet ("Herkunft je Bestellung
    prüfen"), und `Jahr gegen die FiBu abgestimmt` löst sich nie automatisch.

    Die Meldungen behaupten deshalb keine Heilbarkeit mehr. Sie nennen die Gründe und sagen
    neutral, dass der nächste Lauf neu bewertet - wahr für jeden dieser Fälle. Nur beim
    FiBu-Grund ist eine konkrete Aussage belegbar, weil sie aus der Sperre selbst folgt:
    dort hilft ausschliesslich der geprüfte Korrekturlauf.

    Fehlt die Aufschlüsselung ganz, zählt der Gesamtwert als "übrig" - das ist dann keine
    Vermutung über Heilbarkeit mehr, sondern nur die Zahl ohne Grundangabe. Ohne diesen
    Zweig verschwiege die Meldung den Befund vollständig.
    """
    uebrige = dict(gruende)
    fibu = uebrige.pop(GRUND_FIBU_GESCHUETZT, 0)
    return (sum(uebrige.values()) if gruende else gesamt), fibu, uebrige


def _shipment_origin_aus_attribut(order: dict, produktregeln: dict[int, str] | None,
                                  jahr: int, sendungen: object = None,
                                  ) -> tuple[str | None, str, str | None]:
    """Versandherkunft eines NEUEN Belegs aus `pa_versand-ab` plus Lieferland.

    Die Warenbewegung bestimmt die Herkunft. Das Kundenland allein belegt nicht,
    von welchem Land aus die Ware versandt wurde.

    Ergebnis ist `None`, wo die Datenlage keine Herkunft hergibt: kein Produkt
    in der Zuordnung, kein Attributwert, gemischte Bestellung, Gleichstand,
    Drittanbieter. `None` ist steuerlich neutral, weil
    `vat_ledger.classify_vat_fall` ausschliesslich auf `'AT'` reagiert - ein
    geratenes `'AT'` wäre es nicht.

    `schreibfreigabe()` gilt auch für neue Belege in geschützten Jahren.
    Nachträgliche Altbestellungen dürfen bereits abgestimmte Kennzahlen nicht
    automatisch verändern; solche Änderungen benötigen einen geprüften Korrekturlauf.

    Der Schutz betrifft dabei nur `'AT'`, nicht jede Zuordnung: `'DE'` wird auch
    in diesen Jahren geschrieben. Konto 240 führt ausschliesslich österreichische
    Umsätze, eine deutsche Herkunft berührt die Abstimmung also nicht - und sie
    festzuhalten ist besser, als sie als `NULL` offen zu lassen.

    Gibt `(herkunft, zustand, grund)` zurück. Der Zustand hält fest, WARUM das
    Ergebnis so aussieht - `shipment_origin` allein kann "hier bewegt sich keine Ware"
    nicht von "die Herkunft liess sich nicht bestimmen" unterscheiden, beide enden als
    leeres Feld. An dieser Unterscheidung hängen zwei Regeln: der
    Klassifikations-Guard blockiert nur `unresolved`, und der Resync heilt nur
    `unresolved`. Siehe die Zustandsliste in `woocommerce_shipment_origin`.

    Der Grund ist der Klartext für die Sync-Meldung, oder `None`, wenn nichts fehlt.
    Nicht jeder leere Wert ist eine Lücke: eine Fördermitgliedschaft hat schlicht
    keine Warenbewegung.

    `sendungen` ist die Shop-Antwort der Sendungs-API für diese Bestellung, oder None, wenn
    der Sync sie nicht abgefragt hat (`braucht_sendungen`: die Sendungen können die Herkunft
    nicht ändern). Mit Antwort gilt Plan Versandherkunft Abschnitt 3: Sendung plus Attribut.
    Nur eine einheitliche Aufteilung aus verbindlichen Sendungen (alle versendet) gibt dem
    ganzen Beleg eine Herkunft (Palette mit Zubehör in einer Sendung in die Schweiz: AT). Die
    vorläufige Verbundregel ohne Sendung schreibt keine Herkunft: eine gesetzte Herkunft prüft
    kein späterer Lauf mehr, und kämen die Sendungen abweichend, fiele der Prüffall aus Schritt 4
    stumm weg (Review P2-2, P1). Gemischt, Prüffall und unaufgelöst bleiben ohne Herkunft, bis
    Teilbelege stehen (P2-5).
    """
    zeilen = positionen_herkunft(order, produktregeln or {})
    herkunft, gemischt = beleg_herkunft(zeilen)
    if sendungen is not None:
        teilung = aufteilung(order, produktregeln or {}, sendungen)
        if teilung.art == ART_EINHEITLICH and teilung.verbindlich:
            herkunft, gemischt = teilung.teile[0].herkunft, False
        elif teilung.art == ART_EINHEITLICH:
            return None, STATE_UNRESOLVED, GRUND_VORLAEUFIG
        elif teilung.art == ART_GEMISCHT:
            return None, STATE_UNRESOLVED, (GRUND_AUFTEILUNG_BEKANNT if teilung.verbindlich
                                            else 'gemischte Bestellung')
        elif teilung.art == ART_PRÜFFALL:
            # Aus noch nicht versendeten Sendungen meist nur eine noch nicht aufgeteilte
            # Bestellung; gemeldet wird der Prüffall erst aus verbindlichen Sendungen.
            return None, STATE_UNRESOLVED, (GRUND_SENDUNG_PRUEFFALL if teilung.verbindlich
                                            else GRUND_VORLAEUFIG)
        elif teilung.art != ART_OHNE_WARE:
            # Liegt die Ursache schon in der Grundregel (Attribut fehlt, Drittanbieter), bleibt
            # sie der Grund - die Sendungen ändern daran nichts.
            return None, STATE_UNRESOLVED, ('Position ohne Attributwert oder Drittanbieter'
                                            if herkunft == UNBEKANNT
                                            else GRUND_SENDUNG_UNAUFGELOEST)
    if schreibfreigabe(jahr, None, herkunft, gemischt) == 'geschützt':
        return None, STATE_FIBU_PROTECTED, GRUND_FIBU_GESCHUETZT
    if gemischt and herkunft in (DE, AT):
        return None, STATE_UNRESOLVED, 'gemischte Bestellung'
    if herkunft == UNBEKANNT:
        return None, STATE_UNRESOLVED, 'Position ohne Attributwert oder Drittanbieter'
    if herkunft is None and gemischt:
        return None, STATE_UNRESOLVED, 'Betragsgleichstand zwischen DE und AT'
    if herkunft in (DE, AT):
        return herkunft, STATE_RESOLVED, None
    # Bleibt: keine Warenposition (nur Mitgliedschaft/Zahlung, oder gar keine Position).
    # Kein Grund, weil hier nichts fehlt - es gibt schlicht keine Warenbewegung.
    return None, STATE_NO_GOODS, None


@dataclass(frozen=True)
class Revalidierung:
    """Was ein Lauf an einem bestehenden Beleg mit leerer Herkunft nachträgt.

    `revalidiere_herkunft` entscheidet zentral über zulässige Ergänzungen.
    """

    wert: str | None        # Herkunft der Regel; None lässt das Feld leer (COALESCE im Sync)
    zustand: str | None     # neuer Zustand; None nur im Konfliktfall
    zielland: str | None    # heutiges Lieferland, gilt nur mit `zielland_folgt`
    zielland_folgt: bool
    konflikt: bool          # die Regel stellt eine vorhandene Steuerkennzeichnung in Frage
    geheilt: bool           # der Lauf hat eine Herkunft aufgelöst
    grund: str | None       # warum die Herkunft offen bleibt, oder None


def revalidiere_herkunft(existing, order: dict, produktregeln: dict[int, str] | None,
                         jahr: int, billing_land: str | None,
                         sendungen: object = None) -> Revalidierung | None:
    """Revalidiert die Herkunft eines BESTEHENDEN Belegs; None, wenn er nicht dran ist.

    `existing` braucht `shipment_origin`, `shipment_origin_state`, `tax_rate_id` und
    `billing_land`; `billing_land` ist das heutige Lieferland der Bestellung (`lieferland()`),
    `sendungen` wie bei `_shipment_origin_aus_attribut`.

    ⛔ Heilung einer unaufgelösten Herkunft. Bis Migration 099 blieb jedes leere Feld für
    immer leer, weil der Resync keinen Wert überschreibt - richtig für eine geprüfte
    Zuordnung, falsch für eine Lücke, die nur entstand, weil das Attribut damals noch nicht
    gepflegt war. Der Zustand trennt beides: `unresolved` darf ein Lauf nachtragen,
    `verified` und `verified_none` niemals. `no_goods` und `fibu_protected` werden
    revalidiert, bleiben aber stehen, solange die Bestellung dieselbe ist.

    Revalidiert wird nur auf LEERER Herkunft, und ein Beleg ohne Zustand erst ab
    `ZUSTANDSLOS_REVALIDIERBAR_AB` (Plan Versandherkunft, P2-3; Begründung an der Konstante).
    Die Schreibfreigabe kennt dabei den alten Wert: er ist nach dieser Eingangsbedingung
    leer, und genau so reicht ihn `_shipment_origin_aus_attribut` an `schreibfreigabe()`
    weiter. Eine gesetzte Herkunft fasst die Funktion nicht an.

    ⛔ Bewusst offene Grenze: `no_goods` und `fibu_protected` sind Aussagen über die Datenlage
    zum Zeitpunkt ihrer Vergabe, und die kann sich ändern (Codex-Review 25.08.2026, Runde 3,
    P1). Der Versuch, ALLE selbst vergebenen Zustände zu revalidieren, hat in Runde 4 fünf
    neue P1 erzeugt, darunter die ausgehebelte FiBu-Sperre für 2023 bis 2025, weil
    `_shipment_origin_aus_attribut` den bestehenden Wert nicht sieht (Revert von 52fd3793).
    Eine Revalidierung, die eine BESTEHENDE Herkunft anfassen darf, ist ein eigener Slice.
    """
    alter_zustand = existing['shipment_origin_state']
    if existing['shipment_origin'] is not None:
        return None
    if not (alter_zustand in REVALIDIERBAR
            or (alter_zustand is None and jahr >= ZUSTANDSLOS_REVALIDIERBAR_AB)):
        return None
    kandidat, kandidat_zustand, grund = _shipment_origin_aus_attribut(
        order, produktregeln, jahr, sendungen)
    if alter_zustand is None and kandidat == AT:
        # ⛔ Ohne Zustand ist der alte Wert unbekannt. Ein leeres Feld kann auch eine gezielt
        # zurückgesetzte AT-Herkunft sein: ein Korrekturskript setzt die Herkunft auf NULL, und
        # der Trigger aus Migration 099 lässt den Zustand dabei auf NULL verfallen. AT daraus
        # neu zu setzen höbe die Korrektur auf und verschöbe Kz 022. DE ist dagegen steuerlich
        # folgenlos (`classify_vat_fall` reagiert nur auf AT), ebenso ein offener oder leerer
        # Zustand. Die Schreibfreigabe für einen zustandslosen Beleg gilt deshalb nie für AT;
        # ein solcher Beleg bleibt unberührt, bis ein geprüfter Lauf ihn einordnet.
        return None
    # ⛔ Stellt das Ergebnis der Regel eine vorhandene Steuerkennzeichnung in Frage,
    # entscheidet der Lauf das nicht - er meldet es. Drei Wege führen hierher:
    #
    #   `kandidat == AT`: der Beleg trägt eine deutsche Steuerkennzeichnung und die
    #   Attributregel sagt österreichische Herkunft. Genau die Kombination verbietet
    #   Migration 098 - eine Heilung liesse den ganzen Sync mit einem IntegrityError
    #   abbrechen. Eine geprüfte Kontierung darf der Sync nicht aufheben.
    #
    #   `kandidat_zustand == unresolved`: die Herkunft ist wieder offen, die vorhandene
    #   Kennzeichnung also nicht mehr gedeckt. Sie automatisch zu löschen wäre dieselbe
    #   fachliche Entscheidung nur in die andere Richtung, und sie stehen zu lassen, während
    #   der Zustand auf `unresolved` fällt, trüge zwei Wahrheiten: der Beleg bliebe in den
    #   Steuerberichten und fehlte zugleich in `fetch_ausgang_luecke`, die
    #   `tax_rate_id IS NULL` verlangt (Codex-Review 25.08.2026, Runde 6, P1).
    #
    #   `zielland_wechselt`: die Lieferung geht heute woandershin als beim letzten Lauf. Eine
    #   vorhandene Kennzeichnung galt damit für eine andere Lieferung. Welche Rate zum neuen
    #   Ziel passt, weiss der Klassifikator, nicht der Lauf; Zielland und Kennzeichnung
    #   bleiben stehen (Codex-Review 25.08.2026, Runde 7, P1).
    #
    # Ohne vorhandene `tax_rate_id` gibt es nichts in Frage zu stellen.
    zielland_wechselt = (existing['billing_land'] or None) != (billing_land or None)
    stellt_kennzeichnung_infrage = (
        kandidat == AT
        or kandidat_zustand == STATE_UNRESOLVED
        or zielland_wechselt)
    if stellt_kennzeichnung_infrage and existing['tax_rate_id'] is not None:
        return Revalidierung(wert=None, zustand=None, zielland=None, zielland_folgt=False,
                             konflikt=True, geheilt=False, grund=grund)
    if alter_zustand is None and kandidat is None:
        # ⛔ Ohne Zustand schreibt ein Lauf nur eine deutsche Herkunft, nie einen Zustand ohne
        # Herkunft. `unresolved`, `no_goods` und `fibu_protected` sind revalidierbar: ein
        # späterer Lauf dürfte aus ihnen AT heilen, und die Sperre "ohne Zustand nie
        # automatisch AT" fiele über zwei Läufe weg (erst Attribut fehlt, dann AT). Der Beleg
        # bleibt unberührt; der Klassifikations-Guard sperrt einen leeren Zustand wie
        # `unresolved` (Codex-Kettenreview 11.09.2026, P1).
        return None
    # Der Zustand folgt der heutigen Regel in BEIDE Richtungen: `no_goods` kann sich zu
    # `resolved` auflösen, wenn die Bestellung inzwischen Ware enthält, und ebenso zu
    # `unresolved` zurückfallen, wenn die neue Position gemischt oder ohne Attribut ist
    # (Codex-Review 25.08.2026, Runde 5, P1). Der WERT wird nur gesetzt, wenn die Regel einen
    # liefert; auf leerer Herkunft kann dabei nichts überschrieben werden.
    #
    # "Geheilt" zählt nur, was der Lauf AUFGELÖST hat. Ein Rückfall auf `unresolved` ist das
    # Gegenteil; er wirkt über den Klassifikations-Guard, der den Beleg ab 2026 sperrt.
    #
    # ⛔ Das Zielland zieht bei JEDER Revalidierung mit, nicht nur wenn eine Herkunft
    # herauskommt. Beide stammen aus derselben aktuellen Bestellung; bliebe das Ziel auf dem
    # Stand des ersten Syncs, beschriebe der Beleg zwei verschiedene Lieferungen (Codex-Review
    # 25.08.2026, Runden 5 und 7, P1).
    return Revalidierung(wert=kandidat, zustand=kandidat_zustand, zielland=billing_land,
                         zielland_folgt=True, konflikt=False,
                         geheilt=(kandidat_zustand != alter_zustand
                                  and kandidat_zustand != STATE_UNRESOLVED),
                         grund=grund)



def _aufteilung_als_prueffall(order: dict, produktregeln: dict[int, str] | None,
                              sendungen: object) -> dict | None:
    """Die Aufteilung einer Bestellung als Prüffall für die Sync-Meldung, oder None.

    Gemeldet wird eine gemischte Bestellung, deren Sendungen die Aufteilung zeigen, und jeder
    Widerspruch zwischen Sendung und Versandregel. Der Beleg selbst bleibt `unresolved`, bis
    Teilbelege stehen (P2-5); die Teile hier sind die Grundlage dafür, keine Buchung.
    """
    teilung = aufteilung(order, produktregeln or {}, sendungen)
    # Ein Prüffall aus noch nicht versendeten Sendungen ist meist nur eine noch nicht aufgeteilte
    # Bestellung (Shiptastic legt alle Positionen in einen Entwurf); gemeldet wird er erst, wenn
    # die Sendungen verbindlich sind. Die Aufteilung selbst zeigt die Meldung schon vorher.
    if not ((teilung.art == ART_PRÜFFALL and teilung.verbindlich)
            or (teilung.art == ART_GEMISCHT and teilung.quelle == QUELLE_SENDUNG)):
        return None
    return {
        'bestellung': str(order.get('number') or order.get('id') or ''),
        'art': teilung.art,
        'verbindlich': teilung.verbindlich,
        'teile': [{'herkunft': t.herkunft, 'netto': t.netto_cent / 100,
                   'steuer': t.steuer_cent / 100, 'sendungen': list(t.sendungs_ids),
                   'mit_versand': t.rest} for t in teilung.teile],
        'gruende': list(teilung.gründe),
    }


def prüffall_meldung(fall: dict) -> str:
    """Ein Satz für die Sync-Meldung zu einem Eintrag aus `herkunft_prueffaelle`.

    Eine Stelle für beide Syncs (Kunden-Sync und Jahressync der Belege); zwei Texte für denselben
    Fall liefen auseinander.
    """
    entwurf = '' if fall.get('verbindlich', True) else ' (Sendungen noch nicht versendet)'
    if fall['art'] == 'gemischt':
        teile = ', '.join(f'{t["herkunft"]} {_betrag_de(t["netto"])} EUR netto' for t in fall['teile'])
        if fall.get('teilbelege'):
            ausgang = ' als Teilbelege angelegt.'
        elif fall.get('nicht_aufteilbar'):
            ausgang = f' wird nicht automatisch aufgeteilt ({fall["nicht_aufteilbar"]}), erst prüfen.'
        else:
            ausgang = ' bleibt offen bis zu den Teilbelegen.'
        return f'Bestellung {fall["bestellung"]}: Aufteilung aus den Sendungen{entwurf} ({teile}),{ausgang}'
    if fall['art'] == 'teilbelege_abweichung':
        return (f'Bestellung {fall["bestellung"]}: die Bestellung weicht von ihren Teilbelegen ab'
                f' ({"; ".join(fall["gruende"])}); die Teilbeträge bleiben stehen und gehören erneut'
                ' geprüft.')
    return f'Bestellung {fall["bestellung"]}: Prüffall Versandherkunft{entwurf} ({"; ".join(fall["gruende"])}).'


def prüffall_offen(fall: dict) -> bool:
    """Ob ein Prüffall nach dem Lauf offen ist: alles ausser einer als Teilbelege angelegten
    Aufteilung."""
    return not fall.get('teilbelege')


# ---------------------------------------------------------------------------
# P2-5 Teilbelege (Plan Versandherkunft, Abschnitt 9, Migration 104). Eine Bestellung, die ab
# zwei Ländern versendet wird, bekommt je Herkunft einen eigenen Belegkopf mit derselben
# Bestell-ID und Rechnungsnummer. Die Regeln der Datenbank (Trigger 104) sind die Grenze; hier
# steht, wann der Sync aufteilt und wie er Teilbelege danach behandelt.
# ---------------------------------------------------------------------------

def _teilbar(teilung, jahr: int) -> bool:
    """Ob der Sync eine Bestellung in Teilbelege aufteilen darf.

    Nur eine gemischte Aufteilung aus verbindlichen Sendungen (alle versendet oder zugestellt):
    aus einem Entwurf oder der vorläufigen Verbundregel kann sich die Aufteilung noch ändern, und
    Teilbelege nimmt kein Lauf zurück. Nie in einem gegen die FiBu abgestimmten Jahr, weil der
    AT-Teil dort die abgestimmte Kz 022 verschöbe (`schreibfreigabe`).
    """
    return (teilung is not None and teilung.art == ART_GEMISCHT and teilung.verbindlich
            and teilung.quelle == QUELLE_SENDUNG
            and schreibfreigabe(jahr, None, AT) == 'offen')


def _warum_nicht_aufteilbar(existing, jahr: int) -> str | None:
    """Warum der Sync eine gemischte Bestellung nie selbst aufteilt, oder None, wenn er es tut,
    sobald ihre Sendungen versendet sind (`_teilbar`, `_umbaubar`). Die Meldung verspricht sonst
    eine Aufteilung, die nicht kommt (Code-Review Teilbelege 11.09.2026)."""
    if schreibfreigabe(jahr, None, AT) != 'offen':
        return 'Jahr gegen die FiBu abgestimmt'
    if existing is None or _umbaubar(existing):
        return None
    if existing['tax_rate_id'] is not None:
        return 'Beleg bereits steuerlich eingeordnet'
    if existing['shipment_origin_state'] is None:
        return 'Beleg ohne Herkunftszustand'
    return 'Beleg mit gesetzter oder geprüfter Herkunft'


def _umbaubar(existing) -> bool:
    """Ob ein bestehender ungeteilter Beleg zum Teil mit dem Rest werden darf.

    Nur ohne Herkunft, ohne Steuerkennzeichnung und mit einem Zustand, den ein Lauf neu bewerten
    darf (`REVALIDIERBAR`). Geprüfte Belege bleiben unberührt, ebenso zustandslose: ohne Zustand
    kann das leere Feld eine gezielt zurückgesetzte AT-Herkunft sein (wie in
    `revalidiere_herkunft`). Eine vorhandene `tax_rate_id` meldet die Revalidierung als Konflikt,
    statt dass ein Umbau sie still aufhebt.
    """
    return (existing['shipment_origin'] is None and existing['tax_rate_id'] is None
            and existing['shipment_origin_state'] in REVALIDIERBAR)


def _teile_abweichung(order: dict, teilung, bestand: list, teile_bestand: list) -> list[str]:
    """Warum eine Bestellung nicht mehr zu ihren Teilbelegen passt; leer, wenn sie passt.

    `bestand` sind die Zeilen aus `beleg_aufteilung`, `teile_bestand` die Teilbelege. Verglichen
    wird die Bestellsumme mit der Summe bei der Entscheidung, die Line-Item-IDs der Bestellung mit
    denen der Aufteilung und, wenn der Lauf die Sendungen gelesen hat, die heutige Aufteilung mit
    der gespeicherten, Beträge und Positionen je Teil.

    ⛔ Die IDs gehören in den Vergleich, nicht nur die Beträge: legt der Shop eine Position mit
    neuer ID und gleichem Betrag neu an, fände `_teile_nachziehen` sie in keinem Teil, und ihr
    Betrag landete still in der Restposition (Codex-Review P2-5, P2).
    """
    gründe = []
    if sorted(z['teil'] for z in teile_bestand) != sorted(r['teil'] for r in bestand):
        gründe.append('Teilbelege passen nicht zur gespeicherten Aufteilung')
    brutto, steuer = _cent(order.get('total')), _cent(order.get('total_tax'))
    kopf = (brutto - steuer if brutto is not None and steuer is not None else None, steuer)
    if bestand and kopf != (bestand[0]['bestell_netto_cent'], bestand[0]['bestell_steuer_cent']):
        gründe.append('Steuerdrift: die Bestellsumme weicht von der Summe der Teilbelege ab')
    line_items = order.get('line_items') if isinstance(order.get('line_items'), list) else []
    gespeichert = {(r['teil'], r['netto_cent'], r['steuer_cent'],
                    tuple(sorted(json.loads(r['item_ids'])))) for r in bestand}
    # Counter statt sorted: eine Position ohne ID (None neben Zahlen) ist eine Abweichung, kein
    # Abbruch des ganzen Laufs (Codex-Review P2-5, Runde 2).
    if (Counter(i.get('id') for i in line_items if isinstance(i, dict))
            != Counter(i for eintrag in gespeichert for i in eintrag[3])):
        gründe.append('Positionen der Bestellung passen nicht mehr zur gespeicherten Aufteilung')
    if teilung is not None and (
            teilung.art != ART_GEMISCHT
            or {(t.herkunft, t.netto_cent, t.steuer_cent, tuple(sorted(t.item_ids)))
                for t in teilung.teile} != gespeichert):
        gründe.append('Sendungen oder Positionen ergeben heute eine andere Aufteilung')
    return gründe


async def _teilbelege_schreiben(db: aiosqlite.Connection, order: dict, teilung,
                                external_id: str, bestand_id: str | None, felder: dict) -> None:
    """Legt die Aufteilung und je Herkunft einen Teilbeleg an.

    `bestand_id` ist der bisherige ungeteilte Beleg (`_umbaubar`), None bei einer neuen
    Bestellung. Der Teil mit dem Rest (Palette, Versand, Gebühren) behält dessen ID und damit,
    was an der Rechnung hängt (Beleg-PDF, Zahlung, Notiz); der andere Teil kommt als
    `wc_order_<id>_teil_<de/at>` dazu. Die Reihenfolge verlangen die Trigger aus Migration 104:
    erst die vollständige Aufteilung, dann der Teil mit dem Rest (ein Umbau muss vor dem zweiten
    Teil stehen, sonst stünde ein ungeteilter Beleg neben einem Teilbeleg), zuletzt der andere
    Teil, mit dem die Datenbank die Summe gegen die Bestellsumme prüft.

    Die Teilbeträge kommen aus `Teil.netto_cent`/`steuer_cent` und summieren sich per
    Konstruktion auf den Belegkopf. Die Bestellsumme dagegen kommt unabhängig davon aus dem Kopf
    der Bestellung, damit der Summen-Trigger etwas prüft und nicht sich selbst bestätigt.
    """
    kopf_steuer = _cent(order.get('total_tax'))
    bestell_netto = _cent(order.get('total')) - kopf_steuer
    for t in teilung.teile:
        await db.execute(
            "INSERT INTO beleg_aufteilung (source, external_id, teil, sendungs_ids, item_ids,"
            " rest, netto_cent, steuer_cent, quelle, zustand, bestell_netto_cent,"
            " bestell_steuer_cent) VALUES ('woocommerce', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (external_id, t.herkunft, json.dumps(list(t.sendungs_ids)),
             json.dumps(list(t.item_ids)), 1 if t.rest else 0, t.netto_cent, t.steuer_cent,
             teilung.quelle, STATE_RESOLVED, bestell_netto, kopf_steuer))
    line_items = order.get('line_items') if isinstance(order.get('line_items'), list) else []
    rest_nr = len(line_items) + 1
    if bestand_id is not None:
        await db.execute('DELETE FROM belegtransaktion_position WHERE belegtransaktion_id = ?',
                         (bestand_id,))
    for t in sorted(teilung.teile, key=lambda t: not t.rest):
        netto, ust = t.netto_cent / 100, t.steuer_cent / 100
        werte = {**felder, 'teil': t.herkunft, 'netto': netto, 'ust_amount': ust,
                 'brutto': (t.netto_cent + t.steuer_cent) / 100,
                 'ust_rate': round(ust / netto, 4) if netto else 0.0, 'notiz': SYNC_NOTIZ}
        if t.rest and bestand_id is not None:
            bt_id = bestand_id
            # Herkunft und Zustand in EINEM Statement, sonst verfiele der Zustand (Trigger 099).
            await db.execute(
                f"""
                UPDATE belegtransaktion
                   SET teil = :teil, brutto = :brutto, netto = :netto,
                       ust_amount = :ust_amount, ust_rate = :ust_rate,
                       shipment_origin = :teil, shipment_origin_state = 'resolved',
                       billing_land = :billing_land, customer_id = :customer_id,
                       date = :date, month = :month, year = :year,
                       invoice_number = :invoice_number, currency = :currency,
                       description = :description, payment_status = 'paid',
                       notes = {_NOTIZ_SQL}, is_cancelled = 0,
                       realisiert_am = CASE
                          WHEN :is_realisiert THEN COALESCE(realisiert_am, datetime('now'))
                          ELSE realisiert_am
                       END
                 WHERE id = :id
                """, {**werte, 'id': bt_id})
        else:
            bt_id = (f'wc_order_{external_id}' if t.rest
                     else f'wc_order_{external_id}_teil_{t.herkunft.lower()}')
            await db.execute(
                """
                INSERT INTO belegtransaktion (
                    id, type, customer_id, date, month, year, invoice_number,
                    brutto, netto, ust_amount, ust_rate, currency, description,
                    beleg_classification, payment_status, source, external_id,
                    needs_review, notes, is_cancelled, shipment_origin,
                    shipment_origin_state, billing_land, realisiert_am, teil
                ) VALUES (
                    :id, 'income', :customer_id, :date, :month, :year, :invoice_number,
                    :brutto, :netto, :ust_amount, :ust_rate, :currency, :description,
                    'rechnungsausgang', 'paid', 'woocommerce', :external_id,
                    0, :notiz, 0, :teil, 'resolved', :billing_land,
                    CASE WHEN :is_realisiert THEN datetime('now') ELSE NULL END, :teil
                )
                """, {**werte, 'id': bt_id})
        await _positionen_schreiben(
            db, bt_id, external_id,
            [(nr, item) for nr, item in enumerate(line_items, start=1)
             if item.get('id') in t.item_ids],
            netto, ust, werte['ust_rate'], rest_nr,
            f'wc_order_{external_id}_pos_{rest_nr}_{t.herkunft.lower()}')


async def _teile_nachziehen(db: aiosqlite.Connection, order: dict, teilung, external_id: str,
                            teile_bestand: list, felder: dict) -> list[str]:
    """Resync einer Bestellung mit Teilbelegen; gibt die Abweichungen zurück (leer: keine).

    Gemeinsame Felder (Kunde, Datum, Rechnungsnummer, Status, Realisierung) ziehen auf allen
    Teilen nach. Beträge, Herkunft, Zielland und Steuerkennzeichnung nie: eine entschiedene
    Aufteilung überschreibt kein Lauf (Trigger 104). Weicht die Bestellung davon ab, ist das eine
    Steuerdrift: der Lauf meldet sie, setzt den Prüfvorbehalt und lässt Beträge und Positionen
    stehen, damit Teilbelege und Positionen weiter zueinander passen.
    """
    bestand = await (await db.execute(
        "SELECT teil, item_ids, netto_cent, steuer_cent, bestell_netto_cent, bestell_steuer_cent"
        " FROM beleg_aufteilung WHERE source = 'woocommerce' AND external_id = ?",
        (external_id,))).fetchall()
    gründe = _teile_abweichung(order, teilung, bestand, teile_bestand)
    await db.execute(
        f"""
        UPDATE belegtransaktion
           SET customer_id = :customer_id, date = :date, month = :month, year = :year,
               invoice_number = :invoice_number, currency = :currency,
               description = :description, payment_status = 'paid',
               needs_review = CASE WHEN :needs_review THEN 1 ELSE needs_review END,
               notes = {_NOTIZ_SQL}, is_cancelled = 0,
               realisiert_am = CASE
                  WHEN :is_realisiert THEN COALESCE(realisiert_am, datetime('now'))
                  ELSE realisiert_am
               END
         WHERE source = 'woocommerce' AND external_id = :external_id
        """, {**felder, 'needs_review': 1 if gründe else 0, 'notiz': SYNC_NOTIZ})
    if gründe:
        return gründe
    await db.execute(
        "DELETE FROM belegtransaktion_position WHERE belegtransaktion_id IN"
        " (SELECT id FROM belegtransaktion WHERE source = 'woocommerce' AND external_id = ?)",
        (external_id,))
    line_items = order.get('line_items') if isinstance(order.get('line_items'), list) else []
    rest_nr = len(line_items) + 1
    items_je_teil = {r['teil']: set(json.loads(r['item_ids'])) for r in bestand}
    for z in teile_bestand:
        netto, ust = float(z['netto'] or 0.0), float(z['ust_amount'] or 0.0)
        await _positionen_schreiben(
            db, z['id'], external_id,
            [(nr, item) for nr, item in enumerate(line_items, start=1)
             if item.get('id') in items_je_teil[z['teil']]],
            netto, ust, round(ust / netto, 4) if netto else 0.0, rest_nr,
            f'wc_order_{external_id}_pos_{rest_nr}_{z["teil"].lower()}')
    return []


async def _positionen_schreiben(db: aiosqlite.Connection, bt_id: str, external_id: str,
                                positionen: list[tuple[int, dict]], netto: float,
                                ust_amount: float, ust_rate: float, rest_nr: int,
                                rest_id: str) -> None:
    """Positionen eines Belegkopfs aus WooCommerce-Line-Items, dazu die Residuum-Position.

    `positionen` sind (Positionsnummer, Line-Item). Die Nummer zählt je Bestellung durch, auch
    über Teilbelege hinweg, damit die Positions-IDs eindeutig bleiben; `rest_id` ebenso.
    """
    line_netto_sum = 0.0
    line_tax_sum = 0.0
    for position_nr, item in positionen:
        name = str(item.get('name') or 'WooCommerce Position').strip()
        quantity = _float_value(item.get('quantity'), 1.0)
        line_netto = round(_float_value(item.get('total')), 2)
        line_tax = round(_float_value(item.get('total_tax')), 2)
        line_netto_sum += line_netto
        line_tax_sum += line_tax
        line_brutto = round(line_netto + line_tax, 2)
        line_rate = round(line_tax / line_netto, 4) if line_netto else ust_rate
        unit_price = round(line_netto / quantity, 2) if quantity else line_netto
        product_id = _stable_wc_product_id(item)
        await db.execute(
            """
            INSERT INTO product (
                id, name, type, sku, unit, default_price_netto, ust_rate,
                product_source, external_id
            ) VALUES (
                :id, :name, 'digital', :sku, 'Stk', :price, :ust_rate,
                'woocommerce', :external_id
            )
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                sku = COALESCE(excluded.sku, product.sku),
                default_price_netto = excluded.default_price_netto,
                ust_rate = excluded.ust_rate,
                updated_at = datetime('now')
            """,
            {
                'id': product_id,
                'name': name,
                'sku': str(item.get('sku') or '').strip() or None,
                'price': unit_price,
                'ust_rate': line_rate,
                'external_id': str(item.get('product_id') or item.get('variation_id') or '').strip() or None,
            },
        )
        await db.execute(
            """
            INSERT INTO belegtransaktion_position (
                id, belegtransaktion_id, product_id, position_nr, description,
                quantity, unit_price_netto, ust_rate, total_netto, total_brutto
            ) VALUES (
                :id, :bt_id, :product_id, :position_nr, :description,
                :quantity, :unit_price_netto, :ust_rate, :total_netto, :total_brutto
            )
            """,
            {
                'id': f'wc_order_{external_id}_pos_{position_nr}',
                'bt_id': bt_id,
                'product_id': product_id,
                'position_nr': position_nr,
                'description': name,
                'quantity': quantity,
                'unit_price_netto': unit_price,
                'ust_rate': line_rate,
                'total_netto': line_netto,
                'total_brutto': line_brutto,
            },
        )

    # WooCommerce führt Versand (shipping_lines) und Gebühren (fee_lines) nicht in line_items -
    # der Belegkopf (netto/ust_amount aus order['total']/order['total_tax']) enthält sie aber.
    # Ohne diese Residuum-Position summieren sich die Positionen nicht auf den Kopf. Kz.022/vat_entry/UVA
    # lesen ausschließlich den Belegkopf, sind von dieser Position unberührt.
    # product_id bewusst NULL: dient income_realisierungs_filter (tax_report_repo.py) als
    # Marker "keine echte Verkaufsposition" (Codex-Review) - sonst könnte eine reine
    # Mitgliedschafts-Order allein durch einen Versandanteil fälschlich als Misch-Order mit
    # echtem Produkt gelten. quantity=0, damit fetch_woocommerce_revenue_summary keine
    # Phantom-Stückzahl mitzählt (Codex-Review).
    rest_netto = round(netto - line_netto_sum, 2)
    rest_tax = round(ust_amount - line_tax_sum, 2)
    if rest_netto or rest_tax:
        await db.execute(
            """
            INSERT INTO belegtransaktion_position (
                id, belegtransaktion_id, product_id, position_nr, description,
                quantity, unit_price_netto, ust_rate, total_netto, total_brutto
            ) VALUES (
                :id, :bt_id, NULL, :position_nr, :description,
                0, :unit_price_netto, :ust_rate, :total_netto, :total_brutto
            )
            """,
            {
                'id': rest_id,
                'bt_id': bt_id,
                'position_nr': rest_nr,
                'description': 'Versand / sonstige Position',
                'unit_price_netto': rest_netto,
                'ust_rate': round(rest_tax / rest_netto, 4) if rest_netto else ust_rate,
                'total_netto': rest_netto,
                'total_brutto': round(rest_netto + rest_tax, 2),
            },
        )


async def upsert_woocommerce_order_transactions(
    db: aiosqlite.Connection,
    orders: list[dict],
    email_to_customer_id: dict[str, str],
    *,
    produktregeln: dict[int, str] | None = None,
    sendungen: dict[str, object] | None = None,
    prueffaelle: list[dict] | None = None,
) -> tuple[int, int, int, dict[str, int], int, int, int]:
    """Spiegelt bezahlte WooCommerce-Bestellungen in die Umsatzquelle des Cockpits.

    `produktregeln` ist die Zuordnung Produkt-ID -> Regel-Slug des Shop-Attributs
    `pa_versand-ab` (`_fetch_produktregeln`). Ohne sie bleibt die Versandherkunft
    neuer Belege `NULL` - unaufgelöst statt geraten. Bewusst keyword-only: ein
    positional eingeschobenes Argument landete sonst an der Stelle von `orders`.

    Gibt (eingefügt, aktualisiert, storniert, Gründe, Steuerdrift, geheilt, Konflikte)
    zurück. "geheilt" zählt Belege, deren zuvor unaufgelöste Herkunft dieser Lauf
    nachtragen konnte, weil das Shop-Attribut inzwischen gepflegt ist. Die Gründe zählen
    je Ursache, wie oft ein neu eingefügter Beleg ohne Versandherkunft blieb; ihre Summe
    ist die Gesamtzahl. Nur neu eingefügte Belege zählen - aktualisierte behalten ihre
    bestehende Herkunft, sofern sie eine tragen.

    "Konflikte" zählt bestehende Belege, deren Attributregel der vorhandenen
    Steuerkennzeichnung widerspricht. Sie gehören bewusst NICHT zu den Gründen: die API
    meldet deren Summe als neu angelegte Belege, und ein Konflikt betrifft einen alten.

    `sendungen` bildet Bestell-ID auf die Antwort der Sendungs-API ab, nur für Bestellungen,
    deren Herkunft die Sendungen ändern können (`_fetch_sendungen`). `prueffaelle` sammelt,
    falls übergeben, je entschiedener Bestellung die Aufteilung aus den Sendungen oder den
    Widerspruch zur Versandregel (`_aufteilung_als_prueffall`).
    """
    inserted = 0
    updated = 0
    cancelled = 0
    gruende: Counter[str] = Counter()
    steuerdrift = 0
    geheilt = 0
    konflikte = 0

    for order in orders:
        external_id = str(order.get('id') or '').strip()
        if not external_id:
            continue
        status = str(order.get('status') or '')
        billing = order.get('billing') or {}
        email = str(billing.get('email') or '').strip().lower()
        customer_id = email_to_customer_id.get(email)
        date = _order_date(order)
        # ⛔ Die Versandherkunft wird NICHT mehr hier aus billing.country abgeleitet. Sie hängt
        # an der Warenbewegung (Shop-Attribut `pa_versand-ab` plus Lieferland) und wird erst im
        # INSERT-Zweig unten bestimmt, weil sie das Belegjahr für den FiBu-Schutz braucht -
        # s. _shipment_origin_aus_attribut. Ein bestehender Beleg wird weiterhin bewusst NICHT
        # überschrieben: geprüfte Korrekturen und die DATEV-Gegenprobe haben einzelne
        # Belege gezielt gesetzt, ein UPDATE bei jedem Resync würde das stillschweigend aufheben.
        # billing_land trägt das ZIELLAND dieser Order. Alle sieben Leser des Feldes nutzen
        # es so - `COALESCE(billing_land, c.land)` steht in vat_ledger.classify_vat_fall,
        # fetch_belegliste und fetch_vat_ledger_view jeweils für das Land, in das geliefert
        # wurde. Der Name ist historisch (früher kam der Wert aus billing.country), die
        # Bedeutung ist das Zielgebiet.
        # ⛔ Die Quelle muss dieselbe sein wie bei der Herkunft, sonst beschreiben Origin und
        # Ziel zwei verschiedene Lieferungen: eine Order mit Rechnung DE und Lieferung AT
        # bekäme Herkunft AT (aus dem Lieferland) und Ziel DE (aus der Rechnungsadresse) und
        # damit Fall 3 / Kz.81 statt Fall 2 / Kz.022 - eine österreichische Inlandslieferung,
        # verbucht als Lieferung nach Deutschland (Codex-Review 21.08.2026, P1, in beiden
        # Runden gemeldet). `lieferland()` fällt auf die Rechnungsadresse zurück, wenn keine
        # Lieferadresse gesetzt ist. Herkunft und Ziel nutzen dieselbe Länderquelle.
        billing_land = lieferland(order)
        # Alle Zeilen der Bestellung: ein ungeteilter Beleg oder ihre Teilbelege, nie beides
        # (eindeutiger Index und Trigger aus Migration 104). Bis P2-5 nahm dieser Lookup mit
        # `LIMIT 1` genau eine Zeile je Bestellung an.
        zeilen = await (await db.execute(
            "SELECT id, netto, ust_amount, shipment_origin, shipment_origin_state,"
            " tax_rate_id, billing_land, teil FROM belegtransaktion"
            " WHERE source = 'woocommerce' AND external_id = ? ORDER BY id",
            (external_id,),
        )).fetchall()
        teile_bestand = [z for z in zeilen if z['teil'] is not None]
        existing = zeilen[0] if zeilen and not teile_bestand else None

        if status not in PAID_STATUSES or not customer_id or not date:
            if zeilen:
                # realisiert_am wird hier bewusst NICHT angefasst (kein SET) - der One-Way-
                # Marker bleibt bei einer Stornierung erhalten, s. Kommentar am UPDATE-Zweig
                # oben (P1, Codex-Review Runde 4). Der Storno trifft alle Zeilen der Bestellung:
                # ein Teilbeleg, der aktiv bliebe, zählte weiter als Umsatz.
                await db.execute(
                    f"""
                    UPDATE belegtransaktion
                       SET is_cancelled = 1,
                           payment_status = 'unknown',
                           notes = {_NOTIZ_SQL}
                     WHERE source = 'woocommerce' AND external_id = :external_id
                    """,
                    {'external_id': external_id, 'notiz': STORNO_NOTIZ},
                )
                cancelled += 1
            continue

        year = int(date[:4])
        month = int(date[5:7])
        brutto = round(_order_total(order), 2)
        ust_amount = _order_tax(order)
        netto = round(brutto - ust_amount, 2)
        ust_rate = round(ust_amount / netto, 4) if netto else 0.0
        order_number = str(order.get('number') or external_id)
        description = 'WooCommerce Bestellung {}'.format(order_number)
        currency = str(order.get('currency') or 'EUR').upper()[:3] or 'EUR'
        bt_id = existing['id'] if existing is not None else f'wc_order_{external_id}'
        # P1-a (Codex-Review, Runde 5): realisiert_am gilt NUR bei _is_realisiert(status), nicht
        # bei jedem PAID_STATUSES-Status (s. Docstring dort) - sonst zeigt der Marker auch nie in
        # Kz.022 realisierte processing-Belege als berichtigungsfähig an.
        is_realisiert = 1 if _is_realisiert(status) else 0
        # None heisst "nicht abgefragt": die Sendungen können die Herkunft nicht ändern.
        sendungen_der_order = (sendungen or {}).get(external_id)
        teilung = (aufteilung(order, produktregeln or {}, sendungen_der_order)
                   if sendungen_der_order is not None else None)
        felder = {'external_id': external_id, 'customer_id': customer_id, 'date': date,
                  'month': month, 'year': year, 'invoice_number': order_number,
                  'currency': currency, 'description': description,
                  'billing_land': billing_land, 'is_realisiert': is_realisiert}
        bestellung = str(order.get('number') or order.get('id') or '')

        if teile_bestand:
            # Die Bestellung hat Teilbelege: nachziehen, was alle Teile teilen, und melden, wenn
            # die Bestellung nicht mehr zu ihnen passt (`_teile_nachziehen`).
            abweichung = await _teile_nachziehen(db, order, teilung, external_id,
                                                 teile_bestand, felder)
            updated += len(teile_bestand)
            if (abweichung and prueffaelle is not None
                    and all(p['bestellung'] != bestellung for p in prueffaelle)):
                prueffaelle.append({'bestellung': bestellung, 'art': 'teilbelege_abweichung',
                                    'verbindlich': True, 'teile': [], 'gruende': abweichung})
            continue

        if _teilbar(teilung, year) and (existing is None or _umbaubar(existing)):
            # Gemischt aus versendeten Sendungen: je Herkunft ein Teilbeleg (P2-5). Ein
            # bestehender offener Beleg wird zum Teil mit dem Rest umgebaut.
            await _teilbelege_schreiben(db, order, teilung, external_id,
                                        existing['id'] if existing is not None else None, felder)
            neu = len(teilung.teile) - (0 if existing is None else 1)
            inserted += neu
            updated += len(teilung.teile) - neu
            eintrag = (_aufteilung_als_prueffall(order, produktregeln, sendungen_der_order)
                       if prueffaelle is not None else None)
            if eintrag is not None and all(p['bestellung'] != eintrag['bestellung']
                                           for p in prueffaelle):
                prueffaelle.append({**eintrag, 'teilbelege': True})
            continue

        if existing is None:
            shipment_origin, herkunft_zustand, offen_grund = _shipment_origin_aus_attribut(
                order, produktregeln, year, sendungen_der_order)
            if offen_grund is not None:
                gruende[offen_grund] += 1
            await db.execute(
                """
                INSERT INTO belegtransaktion (
                    id, type, customer_id, date, month, year, invoice_number,
                    brutto, netto, ust_amount, ust_rate, currency, description,
                    beleg_classification, payment_status, source, external_id,
                    needs_review, notes, is_cancelled, shipment_origin,
                    shipment_origin_state, billing_land,
                    realisiert_am
                ) VALUES (
                    :id, 'income', :customer_id, :date, :month, :year, :invoice_number,
                    :brutto, :netto, :ust_amount, :ust_rate, :currency, :description,
                    'rechnungsausgang', 'paid', 'woocommerce', :external_id,
                    0, :notes, 0, :shipment_origin, :shipment_origin_state, :billing_land,
                    CASE WHEN :is_realisiert THEN datetime('now') ELSE NULL END
                )
                """,
                {
                    'id': bt_id,
                    'customer_id': customer_id,
                    'date': date,
                    'month': month,
                    'year': year,
                    'invoice_number': order_number,
                    'brutto': brutto,
                    'netto': netto,
                    'ust_amount': ust_amount,
                    'ust_rate': ust_rate,
                    'currency': currency,
                    'description': description,
                    'external_id': external_id,
                    'notes': 'Aus WooCommerce synchronisiert.',
                    'shipment_origin': shipment_origin,
                    'shipment_origin_state': herkunft_zustand,
                    'billing_land': billing_land,
                    'is_realisiert': is_realisiert,
                },
            )
            inserted += 1
        else:
            # ⛔ Steuerdrift: der Resync zieht Beträge, Steuerbeträge und Positionen nach,
            # lässt die steuerliche Einordnung (Herkunft, Zielland, tax_rate_id) aber
            # bewusst stehen - sie kann fachlich geprüft sein (DATEV-Gegenprobe, FiBu-
            # Abstimmung) und darf nicht automatisch überschrieben werden. Ändert sich
            # dabei der Betrag eines bereits eingeordneten Belegs, gilt die Prüfung für
            # eine andere Zahl als die, die danach im Ledger steht. Das ist kein Grund,
            # die Einordnung zu überschreiben, aber einer, es zu melden: der Beleg gehört
            # erneut geprüft (Codex-Review 21.08.2026, Runde 5, P1 - die dort
            # vorgeschlagene vierte Option ohne Provenienz-Migration).
            # Heilung und Revalidierung einer leeren Herkunft. Regeln und Grenzen stehen in
            # `revalidiere_herkunft`, die auch der Einmallauf P2-3 nutzt - eine Heilungsregel,
            # nicht zwei.
            revalidierung = revalidiere_herkunft(existing, order, produktregeln, year,
                                                 billing_land, sendungen_der_order)
            herkunft_konflikt = revalidierung is not None and revalidierung.konflikt
            heilt = revalidierung is not None and not revalidierung.konflikt
            geheilt_wert = revalidierung.wert if heilt else None
            geheilt_zustand = revalidierung.zustand if heilt else None
            geheiltes_zielland = revalidierung.zielland if heilt else None
            # ⛔ Eigener Schalter statt "geheiltes_zielland ist gesetzt": raeumt WooCommerce
            # Liefer- UND Rechnungsland ab, liefert `lieferland()` None, und ein COALESCE
            # liesse dann das ALTE Zielland stehen. Bei `no_goods` - der Zustand gibt die
            # automatische Klassifikation frei - klassifizierte der Klassifikator danach
            # nach einer Jurisdiktion, die die Bestellung nicht mehr hat. Ein geraeumtes
            # Land muss als NULL ankommen (Codex-Review 25.08.2026, Runde 9, P2).
            zielland_folgt = heilt
            if herkunft_konflikt:
                # ⛔ Eigener Zähler, NICHT `gruende`: dessen Summe meldet die API als
                # "neue Belege ohne Versandherkunft angelegt". Hier geht es um einen
                # BESTEHENDEN Beleg, und der Konflikt taucht bei jedem Resync erneut
                # auf - in `gruende` behauptete die Meldung jedes Mal einen neu
                # angelegten Beleg (Codex-Review 25.08.2026, Runde 5, P2).
                konflikte += 1
            elif heilt and revalidierung.geheilt:
                geheilt += 1
            eingeordnet = (existing['shipment_origin'] is not None
                           or existing['tax_rate_id'] is not None)
            # ⛔ Diese Bedingung ist wörtlich in Migration 100 nachgebaut (Trigger
            # `belegtransaktion_tax_basis_*`). Ändert sie sich hier, gehört die Migration
            # mitgezogen - sonst meldet dieser Lauf einen Driftfall, den der Bestand nicht
            # kennt. Ein Test hält die Deckungsgleichheit beider Sichten fest.
            if eingeordnet and (
                    round(float(existing['netto'] or 0.0), 2) != netto
                    or round(float(existing['ust_amount'] or 0.0), 2) != ust_amount):
                steuerdrift += 1
            # ⛔ Der Lauf trägt hier BEWUSST keine Bemessungsbasis nach. Ein früherer Anlauf
            # setzte bei einem erkannten Drift den letzten bekannten Betrag als Basis, weil
            # der aus der Datenbank gelesen und nicht geraten ist. Er ist trotzdem eine
            # Vermutung über die Vergabe: hatte der Beleg vor Migration 100 bereits einen
            # ungezählten Betragswechsel, ist es nur der letzte Stand davor. Vergabe bei 100,
            # ungezählt auf 120, erster erkannter Drift auf 130 speicherte 120 - kehrt der
            # Shop später auf 120 zurück, verschwände der Fall aus dem Bestand, obwohl die
            # Einordnung weiter für 100 gilt. Umgekehrt entstünde eine erfundene Drift, wenn
            # der Betrag gerade auf den echten Vergabewert zurückwandert (Codex-Review
            # 26.08.2026, P1). Eine unbekannte Altbasis bleibt deshalb unbekannt und wird als
            # `steuerdrift_unbestimmt` ausgewiesen, bis eine echte Neuvergabe sie setzt.
            await db.execute(
                f"""
                UPDATE belegtransaktion
                   SET customer_id = :customer_id,
                       date = :date,
                       month = :month,
                       year = :year,
                       invoice_number = :invoice_number,
                       brutto = :brutto,
                       netto = :netto,
                       ust_amount = :ust_amount,
                       ust_rate = :ust_rate,
                       currency = :currency,
                       description = :description,
                       payment_status = 'paid',
                       -- ⛔ Ein gemeldeter Konflikt braucht einen Marker AM BELEG, nicht nur
                       -- einen Zaehler in der Sync-Meldung: sonst weiss der Nutzer, dass N
                       -- Belege zu klaeren sind, findet aber keinen davon wieder
                       -- (Codex-Review 25.08.2026, Runde 8, P2). `needs_review=1` ist die im
                       -- Projekt etablierte Markierung fuer "unklarer Fall, kein Raten" -
                       -- dieselbe, die der geprüfte Abgleich und die Klassifikationsroute
                       -- setzen. Der Sync setzt es nur, er senkt es nie: ein manuell gesetzter
                       -- Prüfvorbehalt würde sonst bei einem Resync ohne Konflikt verschwinden.
                       needs_review = CASE WHEN :needs_review THEN 1 ELSE needs_review END,
                       notes = {_NOTIZ_SQL},
                       is_cancelled = 0,
                       -- P1 (Codex-Review, Runde 4): dauerhafter One-Way-Realisierungsnachweis -
                       -- wird beim ersten beobachteten _is_realisiert(status) gesetzt und danach
                       -- NIE zurückgesetzt (auch nicht durch eine spätere Stornierung, s. Cancel-
                       -- Zweig unten, der realisiert_am bewusst nicht anfasst). Ohne diesen Marker
                       -- verliert ein Beleg bei cancelled/refunded (payment_status->'unknown')
                       -- den einzigen Nachweis, dass er vorher realisiert war. P1-a (Runde 5): NUR
                       -- bei _is_realisiert(status) setzen (status=='completed'), nicht bei jedem
                       -- PAID_STATUSES-Status - sonst markiert der Marker auch processing-Belege,
                       -- die nie in Kz.022 realisiert waren, fälschlich als berichtigungsfähig.
                       -- Bleibt der Beleg bei einem Resync unterhalb der Schwelle (z.B. weiterhin
                       -- 'processing'), bleibt realisiert_am unangetastet (ELSE-Zweig), nicht
                       -- zurückgesetzt - dieselbe One-Way-Eigenschaft wie beim Cancel-Zweig.
                       realisiert_am = CASE
                          WHEN :is_realisiert THEN COALESCE(realisiert_am, datetime('now'))
                          ELSE realisiert_am
                       END,
                       -- ⛔ shipment_origin wird bei einem Resync NICHT mehr überschrieben.
                       -- Bis 21.08.2026 konvergierten Orders ab 2026 bei jedem Sync auf
                       -- billing.country, also auf das Kundenland statt auf die Warenbewegung.
                       -- Das setzte jede fachlich geprüfte Zuordnung still zurück: die
                       -- DATEV-Gegenprobe gegen das Kontoblatt der Kanzlei und den Korrekturlauf
                       -- geprüfte Herkunftskorrekturen. Ein automatischer Sync darf
                       -- eine geprüfte Herkunft nicht überstimmen - dieselbe Lehre, die
                       -- 2023-2025 schon über die Datumsgrenze geschützt hat, jetzt ohne
                       -- Datumsgrenze. Neue Belege bekommen ihren Wert weiterhin beim INSERT.
                       -- ⛔ billing_land bleibt seit dem Versandherkunft-Slice ebenfalls
                       -- stehen. Es ist keine reine Adressinfo mehr, sondern das ZIELLAND
                       -- derselben Lieferung, aus der auch shipment_origin stammt. Konvergiert
                       -- nur eines von beiden, beschreibt der Beleg zwei verschiedene
                       -- Lieferungen: eine nachtraeglich korrigierte Lieferadresse zoege das
                       -- Ziel nach, waehrend die daraus abgeleitete Herkunft eingefroren
                       -- bleibt, und rebuild_vat_entries baute das Ledger aus dieser
                       -- Mischung neu (Codex-Review 21.08.2026, Runde 3, P1). Beide gehoeren
                       -- zusammen, und beide aendert nur der gepruefte Korrekturlauf.
                       -- Ein gesetzter Wert bleibt unangetastet; nur eine als
                       -- `unresolved` markierte Lücke wird nachgetragen, und auch das
                       -- nur, wenn die Attributregel jetzt eine eindeutige Herkunft
                       -- hergibt (COALESCE greift also nur, wenn :geheilt_wert nicht
                       -- NULL ist). Migration 099 hält zusätzlich fest, dass Wert und
                       -- Zustand zueinander passen müssen.
                       shipment_origin = COALESCE(:geheilt_wert, shipment_origin),
                       shipment_origin_state = COALESCE(:geheilt_zustand, shipment_origin_state),
                       billing_land = CASE WHEN :zielland_folgt
                                           THEN :geheiltes_zielland ELSE billing_land END,
                       -- P1-2 (Codex-Review): atomar mit shipment_origin - wird ein Beleg (ab
                       -- 2026) neu als AT-Ledger-Fall erkannt (shipment_origin->'AT'), muss eine
                       -- vorhandene tax_rate_id (DE/OSS-Klassifikation) im SELBEN UPDATE auf NULL,
                       -- sonst trägt derselbe Umsatz zwei Steuerwahrheiten gleichzeitig
                       -- (fetch_belegliste erkennt AT-Ledger-Fälle nur bei tax_rate_id IS NULL).
                       -- Umgekehrt (billing nicht mehr AT) wird tax_rate_id NICHT angefasst - die
                       -- Neuklassifikation macht dann der bestehende DE/OSS-Backfill-Pfad.
                       -- ⛔ tax_rate_id bleibt hier IMMER unangetastet, und das ist kein
                       -- Versehen: jede Lage, in der sie zum Ergebnis der Regel nicht mehr
                       -- passt, wird oben als Konflikt gemeldet und erreicht dieses UPDATE
                       -- gar nicht erst (s. `stellt_kennzeichnung_infrage`). Was hier
                       -- ankommt, ist entweder eine Herkunft, die zur Kennzeichnung passt,
                       -- oder ein Beleg ohne Kennzeichnung.
                       -- tax_basis_netto/ust fasst der Sync nicht an. Sie gehören an die
                       -- Vergabe einer Einordnung, und die vergibt dieser Lauf nicht neu -
                       -- er lässt tax_rate_id ausdrücklich stehen. Setzt er eine Herkunft
                       -- erstmalig, erledigt der Trigger aus Migration 100 den Rest.
                       tax_rate_id = tax_rate_id
                 WHERE id = :id
                """,
                {
                    'id': bt_id,
                    'customer_id': customer_id,
                    'date': date,
                    'month': month,
                    'year': year,
                    'invoice_number': order_number,
                    'brutto': brutto,
                    'netto': netto,
                    'ust_amount': ust_amount,
                    'ust_rate': ust_rate,
                    'geheilt_wert': geheilt_wert,
                    'geheilt_zustand': geheilt_zustand,
                    'geheiltes_zielland': geheiltes_zielland,
                    'zielland_folgt': 1 if zielland_folgt else 0,
                    'needs_review': 1 if herkunft_konflikt else 0,
                    'billing_land': billing_land,
                    'currency': currency,
                    'description': description,
                    'notiz': SYNC_NOTIZ,
                    'is_realisiert': is_realisiert,
                },
            )
            updated += 1

        # Die Aufteilung zeigen, wo die Herkunft offen ist - bei einem neuen Beleg und bei jedem
        # bestehenden ohne Herkunft, nicht bei einem geprüften oder gesetzten Beleg. Die Meldung
        # liest nur; sie hängt deshalb nicht daran, ob dieser Lauf schreiben darf (ein Beleg ohne
        # Zustand bleibt unberührt und zeigt seine Aufteilung trotzdem, Codex-Review P1-Slice, P2).
        if (prueffaelle is not None and sendungen_der_order is not None
                and (existing is None
                     or (existing['shipment_origin'] is None
                         and existing['shipment_origin_state'] not in GEPRÜFT))):
            eintrag = _aufteilung_als_prueffall(order, produktregeln, sendungen_der_order)
            if eintrag is not None and eintrag['art'] == ART_GEMISCHT:
                eintrag['nicht_aufteilbar'] = _warum_nicht_aufteilbar(existing, year)
            if eintrag is not None and all(p['bestellung'] != eintrag['bestellung']
                                           for p in prueffaelle):
                prueffaelle.append(eintrag)

        await db.execute('DELETE FROM belegtransaktion_position WHERE belegtransaktion_id = ?', (bt_id,))
        line_items = order.get('line_items') if isinstance(order.get('line_items'), list) else []
        if not line_items:
            line_items = [{'name': description, 'quantity': 1, 'total': netto, 'total_tax': ust_amount}]
        rest_position_nr = len(line_items) + 1
        await _positionen_schreiben(db, bt_id, external_id, list(enumerate(line_items, start=1)),
                                    netto, ust_amount, ust_rate, rest_position_nr,
                                    f'wc_order_{external_id}_pos_{rest_position_nr}')

    await _sendungen_speichern(db, orders, produktregeln or {}, sendungen or {})
    return inserted, updated, cancelled, dict(gruende), steuerdrift, geheilt, konflikte


def _group_orders_by_email(orders: list[dict], result: WooCustomerSyncResult) -> tuple[dict[str, dict], list[tuple]]:
    grouped: dict[str, dict] = {}
    snapshots: list[tuple] = []
    for order in orders:
        billing = order.get('billing') or {}
        email = str(billing.get('email') or '').strip().lower()
        status = str(order.get('status') or '')
        paid = status in PAID_STATUSES
        if paid:
            result.paid_orders += 1
        if not email:
            result.skipped_without_email += 1
            continue

        date = str(order.get('date_created') or '')[:10] or None
        name = _billing_name(billing) or email
        company = str(billing.get('company') or '').strip() or None
        total = _order_total(order)
        group = grouped.setdefault(email, {
            'name': name,
            'display_name': company,
            'contact_person': name,
            'phone': str(billing.get('phone') or '').strip() or None,
            'strasse': _street(billing),
            'plz': str(billing.get('postcode') or '').strip() or None,
            'ort': str(billing.get('city') or '').strip() or None,
            'land': str(billing.get('country') or '').strip() or None,
            'first_order_date': date,
            'last_order_date': date,
            'total_orders': 0,
            'total_revenue_brutto': 0.0,
            'external_id': str(order.get('customer_id') or email),
        })
        for key in ('display_name', 'contact_person', 'phone', 'strasse', 'plz', 'ort', 'land'):
            if not group.get(key):
                group[key] = company if key == 'display_name' else (
                    name if key == 'contact_person' else
                    str(billing.get('phone') or '').strip() or None if key == 'phone' else
                    _street(billing) if key == 'strasse' else
                    str(billing.get('postcode') or '').strip() or None if key == 'plz' else
                    str(billing.get('city') or '').strip() or None if key == 'ort' else
                    str(billing.get('country') or '').strip() or None
                )
        if date:
            if not group['first_order_date'] or date < group['first_order_date']:
                group['first_order_date'] = date
            if not group['last_order_date'] or date > group['last_order_date']:
                group['last_order_date'] = date
        if paid:
            group['total_orders'] += 1
            group['total_revenue_brutto'] += total

        oid = str(order.get('id') or '')
        if oid:
            snapshots.append((
                f'wc_order_{oid}',
                email,
                'woocommerce',
                oid,
                str(order.get('number') or oid),
                date,
                status or None,
                1 if paid else 0,
                json.dumps(_products(order), ensure_ascii=False),
                total,
                str(order.get('currency') or 'EUR'),
                # Das Lieferland, wie der Shop es heute führt (Migration 103). Die Sperre
                # vergleicht es mit dem gespeicherten Zielland des Belegs, das der Resync
                # bewusst stehen lässt.
                lieferland(order),
            ))
    return grouped, snapshots


async def sync_woocommerce_customers(
    db: aiosqlite.Connection,
    creds: dict,
    year: int | None = None,
) -> WooCustomerSyncResult:
    result = WooCustomerSyncResult()
    orders = await _fetch_orders(creds, year=year)
    # Einmal je Sync, nicht je Bestellung: die Attributzuordnung ist für alle Orders dieselbe.
    # Bewusst VOR dem ersten Schreibzugriff - schlägt der Abruf fehl, bricht der Lauf ab, bevor
    # Belege ohne Herkunft entstehen können (s. _fetch_produktregeln).
    produktregeln = await _fetch_produktregeln(creds)
    # Sendungen nur, wo sie die Herkunft ändern können, und wie die Produktregeln VOR dem ersten
    # Schreibzugriff: ein gescheiterter Abruf bricht den Lauf ab (s. _fetch_sendungen).
    sendungen = await _fetch_sendungen(creds, [
        str(o.get('id')) for o in orders
        if o.get('id') and str(o.get('status') or '') in PAID_STATUSES
        and braucht_sendungen(o, produktregeln)])
    result.orders_seen = len(orders)
    grouped, snapshot_rows = _group_orders_by_email(orders, result)

    existing_rows = await (await db.execute(
        "SELECT id, LOWER(TRIM(email)) AS email FROM customer WHERE email IS NOT NULL AND TRIM(email) != ''"
    )).fetchall()
    by_email = {str(row['email']): str(row['id']) for row in existing_rows if row['email']}
    email_to_customer_id: dict[str, str] = {}

    for email, data in grouped.items():
        customer_id = by_email.get(email)
        if customer_id:
            await db.execute(
                """
                UPDATE customer
                   SET display_name = COALESCE(NULLIF(display_name, ''), :display_name),
                       contact_person = COALESCE(NULLIF(contact_person, ''), :contact_person),
                       phone = COALESCE(NULLIF(phone, ''), :phone),
                       strasse = COALESCE(NULLIF(strasse, ''), :strasse),
                       plz = COALESCE(NULLIF(plz, ''), :plz),
                       ort = COALESCE(NULLIF(ort, ''), :ort),
                       land = COALESCE(NULLIF(land, ''), :land),
                       first_order_date = COALESCE(first_order_date, :first_order_date),
                       last_order_date = CASE
                          WHEN last_order_date IS NULL
                            OR (:last_order_date IS NOT NULL AND :last_order_date > last_order_date)
                          THEN :last_order_date
                          ELSE last_order_date
                       END,
                       total_orders = MAX(total_orders, :total_orders),
                       total_revenue_brutto = MAX(total_revenue_brutto, :total_revenue_brutto),
                       external_source = COALESCE(external_source, 'woocommerce'),
                       external_id = COALESCE(external_id, :external_id),
                       updated_at = datetime('now')
                 WHERE id = :id
                """,
                {**data, 'id': customer_id},
            )
            result.updated += 1
        else:
            customer_id = _stable_wc_customer_id(email)
            await db.execute(
                """
                INSERT INTO customer (
                    id, name, display_name, email, contact_person, phone, strasse,
                    plz, ort, land, status, external_source, external_id,
                    first_order_date, last_order_date, total_orders,
                    total_revenue_netto, total_revenue_brutto, notes
                ) VALUES (
                    :id, :name, :display_name, :email, :contact_person, :phone, :strasse,
                    :plz, :ort, :land, 'active', 'woocommerce', :external_id,
                    :first_order_date, :last_order_date, :total_orders,
                    0.0, :total_revenue_brutto, :notes
                )
                """,
                {
                    **data,
                    'id': customer_id,
                    'email': email,
                    'notes': 'Aus WooCommerce synchronisiert.',
                },
            )
            by_email[email] = customer_id
            result.created += 1
        email_to_customer_id[email] = customer_id

    snapshots = [
        (sid, email_to_customer_id[email], source, oid, number, date, status, paid, products, total,
         currency, land)
        for sid, email, source, oid, number, date, status, paid, products, total, currency, land
        in snapshot_rows
        if email in email_to_customer_id
    ]
    if snapshots:
        await db.executemany(
            """
            INSERT INTO customer_order_snapshot (
                id, customer_id, source, external_order_id, order_number,
                date, status, paid, products_json, total_brutto, currency, lieferland
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source, external_order_id) DO UPDATE SET
                customer_id = excluded.customer_id,
                order_number = excluded.order_number,
                date = excluded.date,
                status = excluded.status,
                paid = excluded.paid,
                products_json = excluded.products_json,
                total_brutto = excluded.total_brutto,
                currency = excluded.currency,
                lieferland = excluded.lieferland,
                updated_at = datetime('now')
            """,
            snapshots,
        )
    result.snapshots = len(snapshots)
    (inserted, updated, cancelled, gruende, steuerdrift,
     geheilt, konflikte) = await upsert_woocommerce_order_transactions(
        db, orders, email_to_customer_id, produktregeln=produktregeln,
        sendungen=sendungen, prueffaelle=result.herkunft_prueffaelle)
    result.revenue_herkunft_geheilt = geheilt
    result.revenue_herkunft_konflikte = konflikte
    result.revenue_steuerdrift = steuerdrift
    result.herkunft_gruende = gruende
    result.revenue_ohne_herkunft = sum(gruende.values())
    result.revenue_inserted = inserted
    result.revenue_updated = updated
    result.revenue_cancelled = cancelled
    # Konvergenz-Invariante AT-Ledger: rebuild_vat_entries baut die Ausgangs-vat_entry-Zeilen
    # (Kz.022/Fall 2, Fall 3, OSS/Fall 1) aus dem AKTUELLEN shipment_origin/Kundenland neu -
    # synchron im selben Sync-Lauf. Ohne diesen Aufruf blieb shipment_origin zwar gesetzt, aber
    # neue/aktualisierte AT-Belege erschienen erst nach einem manuellen Skript-Aufruf im Ledger
    # (Kz.022, at_ledger-Status, Rechnungsliste hängen alle an vat_entry). Volltabelle ist
    # winzig, delete-and-rebuild ist deterministisch/idempotent - EINE Wahrheit statt zweier
    # Zustände, die auseinanderlaufen können.
    await rebuild_vat_entries(db)
    return result


async def _sendungen_speichern(db: aiosqlite.Connection, orders: list[dict],
                              regeln: dict[int, str], antworten: dict[str, object]) -> None:
    """Importiert Sendungsdaten und leitet Bewegungen im selben Sync ab, ohne Netzwerk.

    Nur Belege mit Sendungsbezug (`sendungsbezug_gilt` auf dem gespeicherten Belegdatum,
    demselben Datum, das Ledger und Berichte lesen) bekommen Bewegungen; ältere Belege
    bleiben vollständig beim Altweg. Geprüfte Belegköpfe bleiben geschützt. Der neue Ledger
    liest ausschließlich diese nachvollziehbaren Bewegungen. Keine Bewegung geht verloren:
    ohne eindeutigen Beleg hängt sie am Beleg mit der kleinsten ID, mit Prüfhinweis.
    """
    vorhanden = await (await db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='woocommerce_warenbewegung'")).fetchone()
    if not vorhanden:
        return
    for order in orders:
        oid = str(order.get('id') or '')
        belege = await (await db.execute(
            "SELECT id, date, teil, shipment_origin, shipment_origin_state, needs_review"
            " FROM belegtransaktion"
            " WHERE source='woocommerce' AND external_id=? AND is_cancelled=0 ORDER BY id",
            (oid,))).fetchall()
        if not any(sendungsbezug_gilt(b['date']) for b in belege):
            continue
        if oid not in antworten:
            importiert = await (await db.execute(
                'SELECT 1 FROM woocommerce_sendung WHERE order_id=? LIMIT 1', (oid,))).fetchone()
            if importiert:
                continue  # Nicht abgefragt ist keine leere Antwort.
        sendungen, fehler = datierte_sendungen(antworten.get(oid, []))
        # Antworten anderer Bestellungen niemals importieren oder bestehende Sendungen verdrängen.
        if any(s.order_id != oid for s in sendungen):
            fehler.append('Sendung gehört zu einer anderen Bestellung')
        bewegungen = warenbewegungen(order, regeln, sendungen if not fehler else [])
        hinweise = list(fehler)
        # Ein Mischbeleg ohne Teilbelege lässt sich keiner Herkunft zuordnen: nichts zählt.
        if (len(belege) == 1 and belege[0]['teil'] is None
                and len({b['herkunft'] for b in bewegungen}) > 1):
            hinweise.append('Mischbeleg ohne Teilbelege: Aufteilung nicht möglich')
        for b in bewegungen:
            if hinweise:
                b['pruefhinweis'] = '; '.join(filter(None, [b['pruefhinweis'], *hinweise]))
        await db.execute('DELETE FROM woocommerce_warenbewegung WHERE order_id=?', (oid,))
        await db.execute('DELETE FROM woocommerce_sendung WHERE order_id=?', (oid,))
        if not fehler:
            for s in sendungen:
                await db.execute(
                    "INSERT INTO woocommerce_sendung"
                    " (sendung_id, order_id, date_sent, status, provider, order_item_ids, positionen_json)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (s.sendung_id, oid, s.date_sent.isoformat() if s.date_sent else None,
                     s.status, s.provider, json.dumps(s.order_item_ids), json.dumps(s.positionen)))
        for nr, bewegung in enumerate(bewegungen):
            kandidaten = [b for b in belege if b['teil'] is None or b['teil'] == bewegung['herkunft']]
            hinweis = bewegung['pruefhinweis']
            if len(kandidaten) == 1:
                beleg = kandidaten[0]
            else:
                beleg = belege[0]
                hinweis = '; '.join(filter(None, [hinweis, 'kein eindeutiger Beleg']))
            if (beleg['shipment_origin_state'] in GEPRÜFT
                    and beleg['shipment_origin'] != bewegung['herkunft']):
                hinweis = '; '.join(filter(None, [hinweis, 'Sendung widerspricht geprüfter Versandherkunft']))
            if beleg['needs_review']:
                hinweis = '; '.join(filter(None, [hinweis, 'Bestehender Prüfvorbehalt am Beleg']))
            await db.execute(
                "INSERT INTO woocommerce_warenbewegung"
                " (id, order_id, belegtransaktion_id, sendung_id, date_sent, herkunft, lieferland,"
                " item_ids, netto_cent, steuer_cent, fehlende_ust_netto_cent, pruefhinweis)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (f'wc_bewegung_{oid}_{nr}', oid, beleg['id'], bewegung['sendung_id'],
                 bewegung['date_sent'], bewegung['herkunft'], lieferland(order),
                 json.dumps(bewegung['item_ids']), bewegung['netto_cent'], bewegung['steuer_cent'],
                 bewegung['fehlende_ust_netto_cent'], hinweis))
