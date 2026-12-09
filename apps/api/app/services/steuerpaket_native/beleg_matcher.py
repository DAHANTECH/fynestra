"""Steuerpaket-Slice 4: Beleg-Matcher (native).

Port des gehaerteten Kerns aus `scripts/steuerpaket/de/beleg_arbeitsbasis.py`.
Der native Pfad erzeugt keine Excel-Datei, sondern die fachlich relevante
Arbeitsbasis: Position, Betrag, Status und DATEV-Beleg-ID je FYRST-Buchung.
"""
from __future__ import annotations

import csv
import re
import unicodedata
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, Iterable, List, Optional

import aiosqlite

from app.core.operator_rules import generic_private_marker, matcher_stopwords, matching_context, read_matcher_profile, rule_list, rule_pairs, rule_strings
from app.repositories.tax_package_matching_repo import FyrstMatchReviewItem, fetch_fyrst_match_review
from app.services.steuerpaket_native.zeitraum import Zeitraum


def norm(s):
    if s is None:
        return ""
    return unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()


def rn(s):
    return re.sub(r"[^a-z0-9]", "", norm(s))


def cents(s):
    """Deutsche/strukturierte Betragsangabe -> Absolutbetrag in Cent (int) oder None."""
    if s is None or s == "":
        return None
    if isinstance(s, (int, float)):
        return int(round(abs(float(s)) * 100))
    text = str(s).strip()
    if not text:
        return None
    if "," in text and "." in text:
        text = text.replace(".", "").replace(",", ".")
    elif "," in text:
        text = text.replace(",", ".")
    try:
        return int(round(abs(float(text)) * 100))
    except Exception:
        return None


STOP = set("""the und der die das von fur mit per inh gmbh mbh co kg ag ltd inc llc gbr eur usd chf
rechnung invoice receipt beleg payment zahlung bezahlt kunde bestellung order woocommerce
kartentransaktion kartenzahlung abrechnung karte
sammelpost kleinbetrag diverse kreditoren debitoren generalumkehr storniert storno teilzahlung
ueberweisung paypal stripe klarna vorkasse shop direktrechnung
steuer steuern finanzamt mahnung mahngebuhr zahlungserinnerung leistungssperre lastschrift
lastschriftmandat mandat sepa service center hosting media platforms limited ireland
fremdleistung fremdleist wareneinkauf wareneinka sammellieferant sammelrechnung lieferant
gutschrift erstattung ruckerstattung kundenzahlung eigenbeleg betrag versicherung reise
reiseversicherung mietwagen billiger nummer fremdsystem zahlungsausg zahlungseingang
intern durchlaufend tilgung darlehen privat
germany deutschland deutsche berlin hotel hotels jena erfurt wien munchen graz limited
gesellschaft steuerberatung steuerberater kanzlei""".split())


def toks(*p):
    t = set()
    stopwords = STOP | matcher_stopwords(norm)
    for x in p:
        for w in re.split(r"[^a-z0-9]+", norm(x)):
            if len(w) >= 4 and not w.isdigit() and w not in stopwords:
                t.add(w)
    return t


def tokmatch(a, b):
    """Gestemmte Token-Ueberlappung: Praefix-Match, min. Laenge 5."""
    for x in a:
        for y in b:
            if x == y or (len(x) >= 5 and len(y) >= 5 and (x.startswith(y) or y.startswith(x))):
                return True
    return False


def pdate(s):
    if s in (None, ""):
        return None
    if isinstance(s, (datetime, date)):
        return s.date() if isinstance(s, datetime) else s
    for f in ("%d.%m.%Y", "%Y-%m-%d", "%d.%m.%y"):
        try:
            return datetime.strptime(str(s).strip(), f).date()
        except Exception:
            pass
    return None


def date_ok(d, pd, lo=70, hi=7):
    bd = d.get("datum")
    if pd is None or bd is None:
        return False
    return -hi <= (pd - bd).days <= lo


def hcents(h):
    out = set()
    t = norm(h)
    for m in re.finditer(r"(?<![\d.])(\d{1,3}(?:[._]\d{3})*)[,_](\d{2})\s*-?\s*(?:eur|usd|chf|gbp)\b", t):
        out.add(int(m.group(1).replace(".", "").replace("_", "")) * 100 + int(m.group(2)))
    return out


def hdate(h):
    m = re.match(r"(\d{8})", h or "")
    if m:
        try:
            return datetime.strptime(m.group(1), "%Y%m%d").date()
        except ValueError:
            return None
    return None


def _entgelt_cents(vz):
    m = re.search(r"entgelt\s+(\d[\d.]*,\d{2})\s*eur", norm(vz))
    return cents(m.group(1)) if m else None


def load_datev(path):
    """DATEV-Vollexport (CSV, ';', utf-8-sig) -> Index-Liste."""
    out = []
    with open(path, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f, delimiter=";"):
            h = r.get("Herkunft", "") or ""
            bid = r.get("Beleg-ID", "") or ""
            if not bid and not h:
                continue
            c = set()
            cc = cents(r.get("Rechnungsbetrag", ""))
            if cc:
                c.add(cc)
            renrs = set()
            for x in re.findall(r"\d{5,}", rn(r.get("Rechnungs-Nr.", ""))):
                renrs.add(x)
            rr = rn(r.get("Rechnungs-Nr.", ""))
            if len(rr) >= 5:
                renrs.add(rr)
            gebucht = (r.get("Gebucht", "") or "").strip().lower() == "ja"
            ablageort = (r.get("Ablageort", "") or "").strip()
            out.append(dict(
                typ=r.get("Belegtyp", "").strip(),
                partner=r.get("Geschäftspartner-Name", "").strip(),
                cents=c,
                renrs=renrs,
                datum=pdate(r.get("Rechnungsdatum", "")) or pdate(r.get("Eingangsdatum", "")),
                herkunft=h,
                beleg_id=bid,
                buchungstext=r.get("Buchungstext", "").strip(),
                gebucht=gebucht,
                ablageort=ablageort,
                tok=toks(r.get("Geschäftspartner-Name", ""), r.get("Buchungstext", ""), h),
                ptok_partner=toks(r.get("Geschäftspartner-Name", "")),
                h_cents=hcents(h),
                h_datum=hdate(h),
                squash=rn((r.get("Geschäftspartner-Name", "") or "") + " "
                          + (r.get("Buchungstext", "") or "") + " " + h),
            ))
    return out


def find(p, datev, used=frozenset()):
    """(status, via, beleg) - nur bei Aussteller, Betrag UND Zeitraum."""
    pren = rn(p["re_nr"])
    pc = p["cents"]
    pd = p["datum"]
    is_einnahme = (p.get("klass") == "Einnahme")
    ptok = toks(p["vendor"], p["buchungstext"])
    pnums = set(re.findall(r"\d{5,}", pren))
    pool = [d for d in datev if d["beleg_id"] not in used] if used else datev

    pcs = [pc] if pc else []
    _eng = _entgelt_cents(p.get("buchungstext", ""))
    if pc and _eng and pc - _eng > 0:
        pcs.append(pc - _eng)
    pvsq = rn(p.get("vendor", ""))
    _pv_multiword = len([w for w in re.split(r"[^a-z0-9]+", norm(p.get("vendor", ""))) if len(w) >= 3]) >= 2

    def vmatch(tokens, d):
        if tokmatch(tokens, d["tok"]):
            return True
        return _pv_multiword and len(pvsq) >= 8 and pvsq in d.get("squash", "")

    def cmatch(field, d):
        return bool(d[field]) and any(x in d[field] for x in pcs)

    def betr_nah(d, tol):
        return d["cents"] and any(abs(bc - pc) <= tol for bc in d["cents"])

    for d in pool:
        if pren and len(pren) >= 6 and (pren in d["renrs"]
                                        or any(pren in x or (len(x) >= 6 and x in pren) for x in d["renrs"])):
            if pc and d["cents"] and not betr_nah(d, max(round(pc * 0.05), 20)):
                return ("PRUEFEN", "RE-/WC-Nr trifft Beleg, aber Betrag weicht ab "
                        f"(Beleg {min(d['cents'])/100:.2f} vs Zahlung {pc/100:.2f} EUR) - manuell prüfen", d)
            if pd and d.get("datum") and not date_ok(d, pd, lo=120, hi=25):
                return ("PRUEFEN", f"RE-/WC-Nr trifft Beleg, aber Beleg-Datum {d['datum']} passt zeitlich "
                        f"nicht zur Zahlung {pd} - manuell prüfen", d)
            return ("JA", "RE-Nr/WC-Nr", d)
    for d in pool:
        if pnums and (pnums & d["renrs"]):
            return ("JA", "WC-Nr", d)

    if pcs:
        for d in pool:
            if cmatch("cents", d) and vmatch(ptok, d) and date_ok(d, pd):
                return ("JA", "Betrag+Name+Datum", d)

    def resolve_named(named, src):
        if pcs:
            hit = [d for d in named if cmatch("cents", d) and date_ok(d, pd)]
            if hit:
                hit.sort(key=lambda d: abs((pd - d["datum"]).days))
                return ("JA", f"Betrag+Anbieter+Datum ({src})", hit[0])
        if not is_einnahme and pc:
            near = [d for d in named if date_ok(d, pd, lo=21) and betr_nah(d, min(max(round(pc * 0.07), 30), 250))]
            if len(near) == 1:
                d = near[0]
                bbc = min(d["cents"], key=lambda c: abs(c - pc))
                return ("ANBIETER", f"Beleg des Anbieters in DATEV (datums-plausibel {d['datum']}; EUR-Buchung "
                        f"{pc/100:.2f} weicht wechselkursbedingt vom Beleg {bbc/100:.2f} EUR ab) - Einzelzuordnung "
                        f"beim Ausziffern in DATEV ({src})", d)
        return ("FEHLT", f"Anbieter über '{src}' in DATEV bekannt, aber der zur Zahlung passende Beleg "
                "(Betrag+Zeitraum) fehlt - Monatsbeleg nachreichen", None)

    best_fehlt = None
    d3 = set(t for t in ptok if len(t) >= 3)
    if d3:
        named = [d for d in pool if tokmatch(d3, d["ptok_partner"])]
        if named:
            r = resolve_named(named, "DATEV-Partner")
            if r[0] != "FEHLT":
                return r
            best_fehlt = r
    d4 = set(t for t in ptok if len(t) >= 4)
    if d4 or len(pvsq) >= 6:
        named = [d for d in pool if vmatch(d4, d)]
        if named:
            r = resolve_named(named, "Name")
            if r[0] != "FEHLT":
                return r
            best_fehlt = best_fehlt or r

    vt = set(t for t in ptok if len(t) >= 4)
    if vt or len(pvsq) >= 6:
        post = [d for d in pool if not d["cents"] and "posteingang" in norm(d.get("ablageort", ""))
                and (d["h_cents"] or d["h_datum"]) and vmatch(vt, d)]
        if pcs:
            p1 = [d for d in post if cmatch("h_cents", d) and d["h_datum"] and pd
                  and abs((pd - d["h_datum"]).days) <= 75]
            if p1:
                p1.sort(key=lambda d: abs((pd - d["h_datum"]).days))
                return ("ANBIETER", f"Beleg im DATEV-Posteingang (ungebucht) - Aussteller + Betrag "
                        f"{pc/100:.2f} EUR über Dateiname bestätigt, Zuordnung in DATEV", p1[0])
        if pd and p.get("solo", True):
            p2 = [d for d in post if d["h_datum"] and d["h_datum"].year == pd.year
                  and d["h_datum"].month == pd.month]
            if len(p2) == 1:
                d = p2[0]
                fx_ok = (not d["h_cents"] or not pc or any(0.5 <= bc / pc <= 2.0 for bc in d["h_cents"]))
                if fx_ok:
                    return ("ANBIETER", f"Beleg im DATEV-Posteingang (ungebucht) - Aussteller + Monat "
                            f"{pd.month:02d}/{pd.year} über Dateiname bestätigt (Betrag "
                            f"wechselkursbedingt abweichend), Zuordnung in DATEV", d)
        if post and p.get("posteingang_ok", False):
            nm = sum(1 for d in post if d["h_datum"] and pd
                     and d["h_datum"].year == pd.year and d["h_datum"].month == pd.month)
            if nm > 0:
                return ("POSTEINGANG", f"Anbieter-Belege im DATEV-Posteingang ({len(post)} gesamt, "
                        f"{nm} im Buchungsmonat, Monat gedeckt) - Einzelzuordnung beim Buchen; "
                        f"kein erneuter Upload", None)

    if pcs:
        ah = [d for d in pool if not d["cents"] and "posteingang" in norm(d.get("ablageort", ""))
              and cmatch("h_cents", d) and d["h_datum"] and pd and abs((pd - d["h_datum"]).days) <= 45]
        if len(ah) == 1:
            return ("PRUEFEN", f"Kandidat im DATEV-Posteingang mit exaktem Betrag {pc/100:.2f} EUR + Datum "
                    f"(Aussteller-Name in DATEV abweichend/abgekürzt) - beim Buchen prüfen/zuordnen", ah[0])

    if pc:
        cand = [d for d in pool if pc in d["cents"] and date_ok(d, pd)]
        if cand:
            return ("PRUEFEN", f"nur Betrag+Datum, kein Aussteller-Treffer ({len(cand)}x) - manuell prüfen", None)
    if best_fehlt:
        return best_fehlt
    return ("FEHLT", "kein passender Beleg (Aussteller/Betrag/Zeitraum) in DATEV gefunden", None)


KAT_BETRIEB_AUS = {"SOFTWAREABO", "EINKAUF_LIEFERANT", "VERSAND_LOGISTIK",
                   "BUCHHALTUNG_STEUER", "MARKETING", "BETRIEBSAUSGABE"}
KAT_KEIN_BELEG = {"PRIVATAUSGABE", "PRIVATENTNAHME", "BANKGEBUEHREN",
                  "STEUER_ZAHLUNG", "FINANZIERUNG", "INTERN", "KRAFTSTOFF"}

ST_ZUGEORDNET = "Beleg in DATEV vorhanden und zugeordnet"
ST_ZUORDNUNG = "Beleg in DATEV vorhanden - Zuordnung in DATEV"
ST_HOCHLADEN = "Beleg vorhanden - noch in DATEV hochzuladen"
ST_KEIN_BELEG = "kein Beleg nötig"
ST_STORNO = "Storno liegt in Datev"
ST_KLAEREN = "noch zu klären"
ST_FEHLT = "Beleg fehlt - nachzureichen"
ST_POSTEINGANG = "Anbieter-Beleg im DATEV-Posteingang - beim Buchen zuordnen"
ST_BELEG_VERKNUEPFT = "Beleg direkt mit Belegtransaktion verknüpft (kein DATEV-Match)"


def _nachweis_kein_beleg(b, kat):
    v = norm(b.get("Empfaenger_Auftraggeber", ""))
    if any(x in v for x in ("paypal", "stripe", "klarna", "mollie")):
        return "Sammelzahlung Zahlungsdienstleister - kein Einzelbeleg nötig (Kontoauszug)"
    if kat in ("PRIVATAUSGABE", "PRIVATENTNAHME", "KRAFTSTOFF"):
        return "Privatentnahme/privat - kein betrieblicher Beleg"
    if kat == "BANKGEBUEHREN":
        return "Bankgebühr - Kontoauszug ist Nachweis"
    if kat == "STEUER_ZAHLUNG":
        return "Steuerzahlung - kein Beleg"
    return "durchlaufend/intern - kein Beleg"


def status_of(b, datev, solo=True, posteingang_ok=False, used=frozenset()):
    kat = b.get("Kategorie", "")
    vz = b.get("Verwendungszweck", "")
    rs = (b.get("Rechnung_Status", "") or "").strip().lower()

    if "storno" in norm(vz) or "generalumkehr" in norm(vz):
        return dict(status=ST_STORNO, beleg_id="", dateiname="", nachweis="Storno/Generalumkehr - in DATEV")
    if rs.startswith("nicht erforderlich") or kat in KAT_KEIN_BELEG:
        return dict(status=ST_KEIN_BELEG, beleg_id="", dateiname="", nachweis=_nachweis_kein_beleg(b, kat))

    p = dict(re_nr="", cents=cents(b.get("Betrag", "")),
             datum=pdate(b.get("Datum", "")), vendor=b.get("Empfaenger_Auftraggeber", ""),
             buchungstext=vz, klass="Einnahme" if kat == "BETRIEBSEINNAHME" else "", solo=solo,
             posteingang_ok=posteingang_ok)
    st, via, beleg = find(p, datev, used=used)

    if st in ("JA", "ANBIETER") and beleg:
        bid = beleg.get("beleg_id", "")
        datei = beleg.get("herkunft", "")
        if st == "JA" and beleg.get("gebucht"):
            return dict(status=ST_ZUGEORDNET, beleg_id=bid, dateiname=datei, nachweis=via)
        return dict(status=ST_ZUORDNUNG, beleg_id=bid, dateiname=datei, nachweis=via)

    if st == "POSTEINGANG":
        return dict(status=ST_POSTEINGANG, beleg_id="", dateiname="", nachweis=via)

    if st == "PRUEFEN" and beleg:
        return dict(status=ST_KLAEREN, beleg_id=beleg.get("beleg_id", ""),
                    dateiname=beleg.get("herkunft", ""), nachweis=via)

    if rs == "vorhanden":
        return dict(status=ST_HOCHLADEN, beleg_id="", dateiname="",
                    nachweis="Beleg im Belegarchiv/Steuerpaket vorhanden, im DATEV-Export nicht auffindbar - hochladen bzw. zuordnen")
    if rs.upper() in ("PRUEFEN", "PRÜFEN") or st == "PRUEFEN":
        return dict(status=ST_KLAEREN,
                    beleg_id=(beleg.get("beleg_id", "") if beleg else ""),
                    dateiname=(beleg.get("herkunft", "") if beleg else ""), nachweis=via)
    return dict(status=ST_FEHLT, beleg_id="", dateiname="", nachweis=via)


def _canonical_card_merchant(empf: str, zweck: str) -> str:
    if "abrechnung karte" not in norm(empf):
        return empf.strip()
    prefix = (zweck.split("//", 1)[0] or "").strip()
    n = norm(prefix)
    mapping = [
        ("google", "Google"), ("elevenlabs", "ElevenLabs"), ("db vertrieb", "Deutsche Bahn"),
        ("captions", "Captions"), ("woo-", "WooCommerce.com"), ("anthropic", "Anthropic"),
        ("manychat", "ManyChat"), ("hubspot", "HubSpot"), ("openai", "OpenAI"),
        ("apple.com", "Apple"), ("salt.ch", "Salt Mobile"),
        ("stan raycf", "Stan"), ("kombai", "Kombai"),
        ("caya", "Caya"), ("typeform", "Typeform"), ("opus clip", "OpusClip"),
        ("wp media", "WP Media / Imagify"),
    ]
    for needle, name in (*rule_pairs('card_merchants'), *mapping):
        if norm(needle) in n:
            return name
    cleaned = re.sub(r"\s+", " ", prefix).strip(" .")
    return cleaned.title() if cleaned else empf.strip()


def _auto_kategorie(empf: str, zweck: str, betrag_f: float) -> tuple[str, str, str]:
    e = empf.lower()
    z = zweck.lower()
    both = f"{e} {z}"

    for rule in rule_list('vendor_categories'):
        if not isinstance(rule, dict):
            continue
        needle = rule.get('contains')
        category = rule.get('category')
        receipt_status = rule.get('receipt_status', 'pruefen')
        note = rule.get('note', '')
        direction = rule.get('direction', 'outflow')
        if (isinstance(needle, str) and needle.strip()
                and isinstance(category, str) and category.strip()
                and isinstance(receipt_status, str) and isinstance(note, str)
                and (direction == 'any' or direction == ('inflow' if betrag_f > 0 else 'outflow'))
                and needle.lower() in both):
            return category, receipt_status, note
    if any(k in both for k in ["rücksendung", "rückerstattung", "rücküberweisung", "darlehen", "überzahlung", "doppelt bezahlter"]):
        return "INTERN", "nicht erforderlich", "Erstattung/Rücksendung/Darlehen/interner Transfer - kein Betriebsaufwand"
    if betrag_f > 0:
        if "stripe" in e:
            return "BETRIEBSEINNAHME", "nicht erforderlich", "Stripe-Auszahlung"
        return "BETRIEBSEINNAHME", "pruefen", ""

    if generic_private_marker(both):
        return "PRIVATAUSGABE", "nicht erforderlich", "Privat: kein Betriebsaufwand"
    if any(name.lower() in e for name in rule_strings('owner_names')):
        return "PRIVATENTNAHME", "nicht erforderlich", "Privatentnahme Unternehmerlohn"
    if "kontoabrechnung" in e or "deutsche bank ag" in e:
        return "BANKGEBUEHREN", "nicht erforderlich", "kein Beleg noetig - Kontoauszug ist Nachweis"
    if "dhl" in e or "deutsche post" in e:
        return "VERSAND_LOGISTIK", "vorhanden", "vorhanden"
    if "manychat" in e:
        return "MARKETING", "vorhanden", "vorhanden"
    if any(k in e for k in [
        "google", "elevenlabs", "captions", "woocommerce", "openai", "apple",
        "salt mobile", "telefonica", "hubspot", "kombai", "caya", "typeform",
    ]):
        return "SOFTWAREABO", "vorhanden", "vorhanden"
    if any(k in e for k in [
        "anthropic", "stan", "opusclip",
        "wp media", "haufe service center",
    ]):
        return "BETRIEBSAUSGABE", "vorhanden", "vorhanden"
    return "BETRIEBSAUSGABE", "pruefen", f"Bitte prüfen: {empf}"


def _raw_amount(value: str) -> float:
    return float(str(value).strip().replace(".", "").replace(",", "."))


def load_fyrst_buchungen(path: str | Path, start: str, end: str) -> List[Dict]:
    """Liest rohes FYRST-CSV und konvertiert in das interne Buchungsformat."""
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    with open(path, encoding="utf-8-sig") as f:
        alle_zeilen = f.readlines()
    header_idx = None
    for i, z in enumerate(alle_zeilen):
        stripped = z.strip()
        if stripped.startswith("Buchungstag") or "Buchungsdatum" in stripped:
            header_idx = i
            break
    if header_idx is None:
        return []

    out = []
    for r in csv.DictReader(alle_zeilen[header_idx:], delimiter=";"):
        raw_datum = (r.get("Buchungstag") or r.get("Buchungsdatum") or "").strip()
        d = pdate(raw_datum)
        if not d or not (s <= d <= e):
            continue
        betrag_raw = (r.get("Betrag") or r.get("Betrag in EUR") or "").strip()
        if not betrag_raw:
            betrag_raw = (r.get("Soll") or r.get("Haben") or "").strip()
        betrag_f = _raw_amount(betrag_raw)
        empf = (r.get("Begünstigter / Auftraggeber") or r.get("Empfängername/Auftraggeber") or "").strip()
        zweck = (r.get("Verwendungszweck") or "").strip()
        empf = _canonical_card_merchant(empf, zweck)
        kat, status, anm = _auto_kategorie(empf, zweck, betrag_f)
        out.append({
            "Datum": raw_datum,
            "Betrag": str(abs(betrag_f)).replace(".", ","),
            "Empfaenger_Auftraggeber": empf,
            "Verwendungszweck": zweck,
            "Kategorie": kat,
            "Rechnung_Status": status,
            "Anmerkung": anm,
        })
    return out


def _vendor_solo_flags(buchungen: List[Dict]) -> List[bool]:
    vts = [set(t for t in toks(b.get("Empfaenger_Auftraggeber", "")) if len(t) >= 4) for b in buchungen]
    out = []
    for i, vi in enumerate(vts):
        others = sum(1 for j, vj in enumerate(vts) if j != i and vi and tokmatch(vi, vj))
        out.append(others == 0)
    return out


def _posteingang_coverage(buchungen: List[Dict], datev: List[Dict]) -> List[bool]:
    def keymonth(b):
        ts = sorted((t for t in toks(b.get("Empfaenger_Auftraggeber", "")) if len(t) >= 4), key=len, reverse=True)
        d = pdate(b.get("Datum", ""))
        return (ts[0] if ts else None, (d.year, d.month) if d else None)

    keys = [keymonth(b) for b in buchungen]
    bcount = Counter(k for k in keys if k[0] and k[1])
    cache, out = {}, []
    for k in keys:
        tok, ym = k
        if not tok or not ym:
            out.append(False)
            continue
        if k not in cache:
            cache[k] = sum(1 for d in datev
                           if not d["cents"] and "posteingang" in norm(d.get("ablageort", ""))
                           and tok in d["tok"] and d["h_datum"]
                           and (d["h_datum"].year, d["h_datum"].month) == ym)
        out.append(cache[k] >= bcount[k])
    return out


def build_matcher_rows(label: str, konto_csv: str | Path, datev_export_csv: str | Path,
                       profile: dict | None = None) -> List[Dict]:
    if profile is None:
        profile = read_matcher_profile()
    with matching_context(norm, profile):
        return _build_matcher_rows(label, konto_csv, datev_export_csv)


def _build_matcher_rows(label: str, konto_csv: str | Path, datev_export_csv: str | Path) -> List[Dict]:
    """Erzeugt die Golden-vergleichbare Matcher-Arbeitsbasis fuer einen Monat YYYY-MM."""
    y, m = int(label[:4]), int(label[5:7])
    start = date(y, m, 1)
    end = date(y + (m == 12), (m % 12) + 1, 1).toordinal() - 1
    end = date.fromordinal(end)
    datev = load_datev(datev_export_csv)
    buchungen = load_fyrst_buchungen(konto_csv, start.isoformat(), end.isoformat())
    solo_flags = _vendor_solo_flags(buchungen)
    pcov_flags = _posteingang_coverage(buchungen, datev)

    used = set()
    zeilen = []
    for i, b in enumerate(buchungen):
        st = status_of(b, datev, solo=solo_flags[i], posteingang_ok=pcov_flags[i], used=used)
        if st["beleg_id"] and st["status"] in (ST_ZUGEORDNET, ST_ZUORDNUNG):
            used.add(st["beleg_id"])
        be = cents(b.get("Betrag", ""))
        zeilen.append({
            "position": b.get("Empfaenger_Auftraggeber", ""),
            "betrag": (be / 100 if be else 0),
            "status": st["status"],
            "beleg_id": st["beleg_id"],
        })
    return zeilen


def _live_window(label: str) -> tuple[Zeitraum, str, str]:
    period = Zeitraum.parse(label)
    return period, period.start.isoformat(), (period.end + timedelta(days=1)).isoformat()


def _live_status(item: FyrstMatchReviewItem) -> str:
    if item.status == "ignored":
        return ST_KEIN_BELEG
    if item.belegtransaktion_detail is not None:
        if item.reconciliation_status == "matched_with_receipt":
            return ST_BELEG_VERKNUEPFT
        return ST_FEHLT
    if item.reconciliation_status == "matched_with_receipt":
        return ST_ZUGEORDNET
    if item.reconciliation_status == "missing_receipt":
        return ST_FEHLT
    return ST_KLAEREN


def _live_basis(item: FyrstMatchReviewItem) -> str:
    if item.status == "ignored":
        return "FYRST-Rohbuchung ist im bestehenden Matching-Workflow ignoriert."
    if item.belegtransaktion_detail is not None:
        if item.reconciliation_status == "matched_with_receipt":
            return "FYRST-Rohbuchung ist über den Bankabgleich direkt mit einer Belegtransaktion verknüpft (kein Expense/DATEV-Match)."
        return item.receipt_issue or "Belegtransaktion ist verknüpft, aber ohne hinterlegten Belegpfad."
    if item.reconciliation_status == "matched_with_receipt":
        return "FYRST-Rohbuchung ist mit Expense und echtem Receipt verknuepft."
    if item.reconciliation_status == "missing_receipt":
        return item.receipt_issue or "Expense ist gematcht, aber ein echter Receipt fehlt."
    if item.status == "unmatched":
        suggestions = len(item.expense_suggestions) + len(item.beleg_suggestions) + len(item.vendor_suggestions)
        if suggestions:
            return f"FYRST-Rohbuchung ist offen; {suggestions} Vorschlaege sind nur Hinweise."
        return "FYRST-Rohbuchung ist offen; keine eindeutige Zuordnung."
    if item.reconciliation_status == "missing_expense":
        return item.receipt_issue or "Gematchte Bankbuchung ohne belastbare Expense."
    return item.reconciliation_label


def _row_from_live_item(item: FyrstMatchReviewItem) -> Dict:
    receipt_id: Optional[str] = item.receipt_detail.id if item.receipt_detail else None
    beleg_id = item.belegtransaktion_detail.id if item.belegtransaktion_detail else (receipt_id or "")
    status = _live_status(item)
    return {
        "position": item.counterparty or item.expense_vendor_name or item.vendor_name or item.id,
        "betrag": round(abs(float(item.amount or 0)), 2),
        "status": status,
        "beleg_id": beleg_id,
        "booking_id": item.id,
        "booking_date": item.date,
        "source": "tax_package_matching_repo.fetch_fyrst_match_review",
        "matching_status": item.status,
        "reconciliation_status": item.reconciliation_status,
        "reconciliation_label": item.reconciliation_label,
        "receipt_check": item.receipt_check,
        "expense_id": item.expense_id or "",
        "receipt_id": receipt_id or "",
        "receipt_task_id": item.receipt_task.id if item.receipt_task else "",
        "matching_basis": _live_basis(item),
        "suggestion_count": len(item.expense_suggestions) + len(item.beleg_suggestions) + len(item.vendor_suggestions),
        "is_live": True,
    }


async def build_live_matcher_preview(db: aiosqlite.Connection, label: str) -> Dict:
    """Steuerpaket-Preview aus der bestehenden FYRST/tax-package Matching-Review.

    Die Funktion erzeugt keine Matches. Sie liest nur den vorhandenen
    Matching-/Klaerfall-Stand und uebersetzt ihn in die Steuerpaket-Preview-Zeilen.
    """
    period, date_from, date_to = _live_window(label)
    statuses = ("matched", "unmatched", "ignored")
    results = [
        await fetch_fyrst_match_review(
            db,
            year=period.start.year,
            status=status,
            limit=2000,
            offset=0,
            date_from=date_from,
            date_to=date_to,
            include_suggestions=False,
        )
        for status in statuses
    ]
    summary = results[0].summary
    items = [item for result in results for item in result.items]
    items.sort(key=lambda item: (item.date, item.amount, item.id), reverse=True)
    rows = [_row_from_live_item(item) for item in items]
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1

    auto_matched_count = sum(1 for row in rows if row["reconciliation_status"] == "matched_with_receipt")
    missing_receipt_count = sum(1 for row in rows if row["reconciliation_status"] == "missing_receipt")
    clarification_count = sum(1 for row in rows if row["status"] in {ST_KLAEREN, ST_FEHLT, ST_HOCHLADEN})
    no_receipt_needed_count = counts.get(ST_KEIN_BELEG, 0)
    fetched_count = len(rows)
    total_count = int(summary.total or 0)
    return {
        "period": label,
        "source": "tax_package_matching_repo.fetch_fyrst_match_review",
        "data_available": total_count > 0,
        "total": total_count,
        "fetched_count": fetched_count,
        "truncated": fetched_count < total_count,
        "auto_matched_count": auto_matched_count,
        "clarification_count": clarification_count,
        "no_receipt_needed_count": no_receipt_needed_count,
        "missing_receipt_count": missing_receipt_count,
        "unmatched_count": int(summary.unmatched_count or 0),
        "matched_count": int(summary.matched_count or 0),
        "ignored_count": int(summary.ignored_count or 0),
        "status_counts": counts,
        "rows": rows,
        "note": (
            "Read-only aus FYRST/tax-package Matching-Review. "
            "Vorschlaege sind Hinweise; es werden keine Belege oder Steuer-KZ erzeugt."
        ),
    }
