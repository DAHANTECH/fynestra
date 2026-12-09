"""Gmail-Beleg-Scan-Engine (Option C, Slice 3b/3c).

Read-only: durchsucht Gmail per IMAP fuer einen Zeitraum, zieht PDF-Anhaenge, extrahiert
Metadaten, klassifiziert (EK/AR/EB) und schlaegt den kanonischen Dateinamen vor. Liefert eine
Trefferliste (Kandidaten) - KEIN Drive-Write, KEIN Auto-Import (Review-Staging). Dedup gegen die
bereits verarbeiteten Nachrichten (processed_message) markiert Bekanntes als 'dublette'.

Aufbau: duenner IMAP-Wrapper (Netzwerk) + reine, testbare Kernlogik (MIME-Parse, Hit-Bau).
"""
from __future__ import annotations

import email
import hashlib
import imaplib
from dataclasses import dataclass, asdict
from datetime import date, datetime, timedelta
from email import policy as _email_policy
from email.parser import BytesParser
from typing import Callable, Optional

import aiosqlite

from app.core.operator_rules import rule_strings
from app.repositories import gmail_scan_repo as scan_repo
from app.services.gmail_beleg_extract import (
    extrahiere_datum, extrahiere_betrag, extrahiere_rechnungsnr, extrahiere_aussteller,
)
from app.services.gmail_beleg_naming import BelegTyp, klassifiziere, ziel_dateiname

GMAIL_IMAP_HOST = 'imap.gmail.com'
IMAP_TIMEOUT_S = 30.0
MAX_HITS = 300

# Eigene Domains werden ausschließlich durch Betreiberregeln festgelegt.
_EIGENBELEG_MARKER = ('eigenbeleg', 'eigenbeleg_', 'eb-2026', 'ersatzbeleg')
# Mehrdeutige Leistungsrichtung (Self-Billing/Gutschrift/Payout) -> NICHT als EK raten, sondern
# manuell pruefen. Inbox-PDFs sind ueberwiegend EK (Lieferantenrechnung), aber genau diese
# Marker kippen es Richtung Ausgang/Gutschrift.
_AMBIG_MARKER = ('self-billing', 'self billing', 'self bill', 'gutschrift', 'credit note',
                 'payout', 'auszahlung', 'self-invoice')
# Grobe Beleg-Schluesselbegriffe fuer die IMAP-Suche (Vorfilter, NICHT Periodengrenze).
# Nur ASCII -> kein IMAP-CHARSET-Problem (Umlaut-Begriffe bewusst weggelassen).
_BELEG_TERME = ('rechnung', 'invoice', 'receipt', 'quittung', 'beleg')


@dataclass
class ScanHit:
    gmail_message_id: str
    attachment_idx: int
    attachment_name: str
    betreff: str
    absender: str
    mail_datum: Optional[str]          # ISO, NUR Anzeige - Periode bestimmt das Rechnungsdatum
    rechnungsdatum: Optional[str]      # ISO aus PDF (None -> manuell)
    betrag: Optional[float]
    beleg_typ: Optional[str]           # EK/AR/EB oder None
    vorschlag_dateiname: Optional[str]
    status: str                        # 'neu' | 'dublette' | 'manuell'


def _addr(value: Optional[str]) -> str:
    return (value or '').strip()


def klassifiziere_aus_mail(absender: str, attachment_name: str, betreff: str = '') -> Optional[BelegTyp]:
    """Beleg-Typ aus Mail-Metadaten. None = unentscheidbar -> Manuell-Queue (kein Raten).
    Eigenbeleg-Marker -> EB; eigene Domain als Absender -> AR; Self-Billing/Gutschrift/Payout
    mehrdeutig -> None; sonst (Lieferantenrechnung im Posteingang) -> EK."""
    domain = email.utils.parseaddr(absender)[1].rsplit('@', 1)[-1].lower().strip()
    blob = f'{attachment_name} {betreff}'.lower()
    if any(m in blob for m in _EIGENBELEG_MARKER):
        return BelegTyp.EB
    # Eigene Domain als ABSENDER (geparste Adresse, nicht Header-Substring) -> Ausgangsrechnung.
    domains = (d.lower().strip('.') for d in rule_strings('own_domains'))
    if domain and any(d and (domain == d or domain.endswith('.' + d)) for d in domains):
        return BelegTyp.AR
    if any(m in blob for m in _AMBIG_MARKER):
        return None
    return BelegTyp.EK


def extract_pdf_attachments(raw: bytes) -> list[tuple[str, bytes]]:
    """Alle PDF-Anhaenge einer rohen MIME-Nachricht. Logo/Inline-Bilder werden ignoriert
    (nur application/pdf bzw. .pdf-Dateiname)."""
    msg = BytesParser(policy=_email_policy.default).parsebytes(raw)
    out: list[tuple[str, bytes]] = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        # Nur echte Anhaenge (Content-Disposition: attachment) - inline/embedded PDFs ignorieren.
        if (part.get_content_disposition() or '').lower() != 'attachment':
            continue
        ctype = (part.get_content_type() or '').lower()
        fname = part.get_filename() or ''
        if ctype == 'application/pdf' or fname.lower().endswith('.pdf'):
            try:
                payload = part.get_payload(decode=True)
            except Exception:
                payload = None
            if payload:
                out.append((fname or 'beleg.pdf', bytes(payload)))
    return out


def pdf_to_text(data: bytes) -> str:
    """PDF->Text. pdfplumber ist optionaler Dep: fehlt es, kein Text -> Detail-Extraktion
    entfaellt, der Hit landet ehrlich in 'manuell' (wird nicht geraten)."""
    try:
        import io
        import pdfplumber  # optionaler Dep
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return '\n'.join((p.extract_text() or '') for p in pdf.pages[:3])
    except Exception:
        return ''


def build_hit_offline(
    *,
    gmail_message_id: str,
    attachment_idx: int,
    attachment_name: str,
    betreff: str,
    absender: str,
    mail_datum: Optional[str],
    pdf_bytes: bytes,
    pdf_text_fn: Callable[[bytes], str] = pdf_to_text,
) -> ScanHit:
    """Reine, DB-freie Verarbeitung eines Anhangs (MIME/PDF/Extraktion/Klassifikation/Naming).
    Laeuft komplett im Threadpool (PDF-Text ist CPU/blockierend) - KEIN Event-Loop-Blocking.
    Der Dublette-Status wird separat per mark_dubletten() (schnelle DB-Pruefung) gesetzt."""
    base = dict(
        gmail_message_id=gmail_message_id, attachment_idx=attachment_idx,
        attachment_name=attachment_name, betreff=betreff, absender=absender, mail_datum=mail_datum,
    )
    text = pdf_text_fn(pdf_bytes) or ''
    rdatum = extrahiere_datum(text)
    betrag = extrahiere_betrag(text)
    nr = extrahiere_rechnungsnr(text)
    vendor = extrahiere_aussteller(text, fallback=_addr(absender).split('@')[-1] or 'unbekannt')
    typ = klassifiziere_aus_mail(absender, attachment_name, betreff)

    # Kein Datum ODER unentscheidbarer Typ -> Manuell-Queue (kein Raten). Ein evtl. vorhandenes
    # Rechnungsdatum BLEIBT erhalten (auch bei ambigem Typ), damit der Perioden-Post-Filter
    # datierte Manuell-Treffer ausserhalb der Periode korrekt aussortieren kann.
    if rdatum is None or typ is None:
        return ScanHit(**base, rechnungsdatum=(rdatum.isoformat() if rdatum else None), betrag=betrag,
                       beleg_typ=(typ.value if typ else None), vorschlag_dateiname=None, status='manuell')

    name = ziel_dateiname(datum=rdatum, typ=typ, anbieter=vendor, beleg_nr=nr, betrag=betrag,
                          idx=attachment_idx + 1)
    return ScanHit(**base, rechnungsdatum=rdatum.isoformat(), betrag=betrag, beleg_typ=typ.value,
                   vorschlag_dateiname=name, status='neu')


async def mark_dubletten(db: aiosqlite.Connection, hits: list[ScanHit]) -> None:
    """Schnelle async DB-Pruefung: bereits verarbeitete Nachrichten/Anhaenge auf 'dublette' setzen
    (Vorschlag entfernt). Laeuft NACH der Threadpool-Verarbeitung, nur SQL - kein Blocking."""
    for hit in hits:
        st = await scan_repo.processed_status(db, hit.gmail_message_id, hit.attachment_idx)
        if st == 'manuell':
            # Review-Kandidat (z.B. semantischer Dedup-Treffer, NICHT hochgeladen): sichtbar als
            # 'manuell' halten, NICHT zur Dublette machen - sonst wuerde ein evtl. echter Beleg
            # bei jedem Re-Scan still verschwinden (Invariante: kein stiller Belegverlust).
            hit.status = 'manuell'
        elif st is not None:
            # Tatsaechlich verarbeitet/hochgeladen (oder in-flight 'claimed') -> Dublette.
            hit.status = 'dublette'
            hit.vorschlag_dateiname = None


def _imap_date(d: date) -> str:
    return d.strftime('%d-%b-%Y')   # IMAP-Datumsformat, z.B. 01-Jan-2026


def _search_ids_for_period(conn: imaplib.IMAP4_SSL, von: Optional[date], bis: Optional[date]) -> tuple[list[bytes], bool]:
    """IMAP-Suche: Beleg-Begriff im Betreff (OR-Kette), optional Datumsrange (NUR Vorfilter,
    nie Periodengrenze - die echte Periode bestimmt das Rechnungsdatum)."""
    parts = []
    if von is not None:
        parts += ['SINCE', _imap_date(von)]
    if bis is not None:
        # IMAP BEFORE ist exklusiv -> Folgetag, damit 'bis' (inklusiv) noch erfasst wird.
        parts += ['BEFORE', _imap_date(bis + timedelta(days=1))]
    terms = list(_BELEG_TERME)
    expr = f'SUBJECT "{terms[-1]}"'
    for t in reversed(terms[:-1]):
        expr = f'OR SUBJECT "{t}" ({expr})'
    query = (' '.join(parts) + ' ' + expr).strip()
    status, data = conn.search(None, query)
    if status != 'OK' or not data or not data[0]:
        return [], False
    ids = data[0].split()
    truncated = len(ids) > MAX_HITS
    return ids[-MAX_HITS:], truncated


def scan_gmail_period(
    email_address: str,
    password: str,
    *,
    von: Optional[date],
    bis: Optional[date],
) -> tuple[list[bytes], bool]:
    """Duenner IMAP-Wrapper: (rohe MIME-Bytes der Treffer, truncated). truncated=True heisst, es
    gab mehr Treffer als MAX_HITS - der Aufrufer MUSS das melden (kein Schein-'vollstaendig').
    Verarbeitung (build_hit) laeuft danach rein/testbar in der Orchestrierung."""
    conn = imaplib.IMAP4_SSL(GMAIL_IMAP_HOST, 993, timeout=IMAP_TIMEOUT_S)
    raws: list[bytes] = []
    try:
        # App-Passwoerter werden oft mit Leerzeichen gespeichert ("abcd efgh ...") - IMAP-Login
        # braucht sie ohne (wie die bestehenden Gmail-Pfade), sonst 502 trotz gueltiger Creds.
        conn.login(email_address.strip(), ''.join(str(password).split()))
        conn.select('INBOX', readonly=True)
        ids, truncated = _search_ids_for_period(conn, von, bis)
        for mid in reversed(ids):
            st, data = conn.fetch(mid, '(BODY.PEEK[])')
            if st != 'OK' or not data:
                continue
            for chunk in data:
                if isinstance(chunk, tuple) and isinstance(chunk[1], (bytes, bytearray)):
                    raws.append(bytes(chunk[1]))
                    break
        return raws, truncated
    finally:
        try:
            conn.logout()
        except Exception:
            pass


def fetch_attachment_by_message_id(
    email_address: str,
    password: str,
    *,
    message_id: str,
    attachment_idx: int,
) -> Optional[tuple[str, bytes]]:
    """Gezielter Re-Fetch GENAU EINER Mail per RFC822-Message-ID (kein Re-Scan der Periode) fuer die
    Beleg-Uebernahme. Gibt (dateiname, pdf_bytes) des Anhangs [attachment_idx] zurueck oder None,
    wenn die Mail nicht (mehr) auffindbar ist bzw. der Anhang fehlt.

    `extract_pdf_attachments` ist deterministisch -> derselbe Index wie beim Scan adressiert denselben
    Anhang. Synthetische 'sha-'-Keys (Mail ohne Message-ID-Header) sind nicht referenzierbar -> None
    (ehrlich uebersprungen, kein falscher Beleg). Read-only (INBOX wird readonly geoeffnet)."""
    mid = (message_id or '').strip()
    if not mid or mid.startswith('sha-'):
        return None
    conn = imaplib.IMAP4_SSL(GMAIL_IMAP_HOST, 993, timeout=IMAP_TIMEOUT_S)
    try:
        conn.login(email_address.strip(), ''.join(str(password).split()))
        conn.select('INBOX', readonly=True)
        # Message-IDs enthalten nie Anfuehrungszeichen -> strippen reicht als Quoting-Schutz.
        status, data = conn.search(None, 'HEADER', 'Message-ID', '"{}"'.format(mid.replace('"', '')))
        if status != 'OK' or not data or not data[0]:
            return None
        ids = data[0].split()
        if not ids:
            return None
        st, fetched = conn.fetch(ids[-1], '(BODY.PEEK[])')
        if st != 'OK' or not fetched:
            return None
        raw = None
        for chunk in fetched:
            if isinstance(chunk, tuple) and isinstance(chunk[1], (bytes, bytearray)):
                raw = bytes(chunk[1])
                break
        if raw is None:
            return None
        # IMAP-SEARCH HEADER ist bei manchen Servern Substring-fuzzy -> verifizieren, dass die
        # gelieferte Mail wirklich GENAU diese Message-ID traegt (sonst falscher Beleg).
        found_mid, _, _, _ = message_meta(raw)
        if found_mid.strip() != mid:
            return None
        atts = extract_pdf_attachments(raw)
        if attachment_idx < 0 or attachment_idx >= len(atts):
            return None
        return atts[attachment_idx]
    finally:
        try:
            conn.logout()
        except Exception:
            pass


def message_meta(raw: bytes) -> tuple[str, str, str, Optional[str]]:
    """(message_id, betreff, absender, mail_datum-iso) aus roher MIME-Nachricht."""
    msg = BytesParser(policy=_email_policy.default).parsebytes(raw)
    # Fehlt die Message-ID, stabiler Hash der Rohbytes als Schluessel - sonst kollidieren alle
    # ID-losen Mails auf denselben Key und wuerden faelschlich als Dublette uebersprungen.
    mid = (msg.get('Message-ID') or '').strip() or 'sha-' + hashlib.sha256(raw).hexdigest()[:16]
    subj = str(msg.get('Subject') or '(ohne Betreff)')
    frm = str(msg.get('From') or '')
    mdate = None
    try:
        dt = email.utils.parsedate_to_datetime(msg.get('Date'))
        mdate = dt.date().isoformat() if dt else None
    except (TypeError, ValueError, IndexError):
        mdate = None
    return mid, subj, frm, mdate


def hit_to_dict(hit: ScanHit) -> dict:
    return asdict(hit)


def scan_and_build_offline(
    email_address: str,
    password: str,
    *,
    von: Optional[date],
    bis: Optional[date],
    pdf_text_fn: Callable[[bytes], str] = pdf_to_text,
) -> tuple[list[ScanHit], bool]:
    """EIN blockierender/CPU-Schritt fuer den Threadpool: IMAP-Fetch + komplette Offline-
    Verarbeitung (MIME/PDF/Extraktion/Naming) ohne DB. Gibt (hits, truncated) zurueck. Der
    Aufrufer setzt danach per mark_dubletten() den Dublette-Status (schnelle async DB-Pruefung)."""
    raws, truncated = scan_gmail_period(email_address, password, von=von, bis=bis)
    hits: list[ScanHit] = []
    for raw in raws:
        mid, betreff, absender, mdate = message_meta(raw)
        for idx, (fname, pdf) in enumerate(extract_pdf_attachments(raw)):
            hits.append(build_hit_offline(
                gmail_message_id=mid, attachment_idx=idx, attachment_name=fname,
                betreff=betreff, absender=absender, mail_datum=mdate, pdf_bytes=pdf,
                pdf_text_fn=pdf_text_fn,
            ))
    return hits, truncated
