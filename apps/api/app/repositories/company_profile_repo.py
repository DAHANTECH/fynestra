"""company_profile (Singleton) - lesen + Stammdaten aktualisieren.

Stammdaten, Steuer-Identifikatoren und UVA-Fristen werden über eine feste Whitelist
gepflegt. Übrige Steuer-Flags bleiben unverändert.
"""
from __future__ import annotations

import json
import aiosqlite

# Nur diese Felder duerfen ueber den Settings-Update-Pfad geschrieben werden.
EDITABLE_FIELDS = (
    # Rechnungs-/Firmendaten
    'company_name', 'inhaber', 'strasse', 'plz', 'ort', 'land',
    'email', 'telefon', 'website', 'iban', 'bic', 'bank_name', 'logo_path',
    'paypal_me_handle', 'invoice_mail_subject_template',
    'invoice_mail_body_template', 'invoice_mail_signature',
    'datev_email_eingangsrechnung', 'datev_email_ausgangsrechnung', 'datev_email_sonstige',
    # Kern-Steuer-Identifikatoren (fuer Rechnung/Kopf)
    'legal_form', 'st_nr_de', 'ust_idnr', 'st_nr_at', 'finanzamt_nr', 'bundesland',
    # Gewerbesteuer-Hebesatz (C1: editierbar ueber das Break-Even-Hebesatz-Dropdown). Das ist der
    # einzige editierbare GewSt-Wert; gewst_active & co. bleiben bewusst
    # ausserhalb der Whitelist (kein Schreibpfad fuer die uebrige Steuerlogik, siehe Modul-Docstring).
    'gewst_hebesatz', 'ust_rhythm', 'dauerfristverlaengerung_aktiv', 'ust_fristen',
    'ust_idnr_at', 'finanzamt_name', 'oss_kassenzeichen', 'steuerberater_de_name', 'steuerberater_de_email', 'steuerberater_de_anrede', 'steuerberater_at_name', 'steuerberater_at_email', 'steuerberater_at_cc', 'steuerberater_at_anrede',
)


async def fetch_company_profile(db: aiosqlite.Connection) -> dict | None:
    db.row_factory = aiosqlite.Row
    row = await (await db.execute('SELECT * FROM company_profile LIMIT 1')).fetchone()
    if row is None:
        return None
    profile = dict(row)
    if profile.get('ust_fristen'):
        profile['ust_fristen'] = json.loads(profile['ust_fristen'])
    return profile


async def update_company_profile(db: aiosqlite.Connection, fields: dict) -> dict | None:
    """Partielles Update der Singleton-Zeile. Nur EDITABLE_FIELDS werden uebernommen.
    Existiert noch keine Zeile (frische DB - 013 seedet keine), wird sie mit
    Bootstrap-Pflichtdefaults angelegt (im Settings/spaeteren Steuer-Slice anpassbar),
    damit Settings nie dauerhaft read-only ist."""
    db.row_factory = aiosqlite.Row
    existing = await (await db.execute('SELECT id FROM company_profile LIMIT 1')).fetchone()
    if existing is None:
        # Pflichtfelder (NOT NULL, kein Default): legal_form/ust_mode/ust_rhythm.
        # Neutrale Bootstrap-Werte fuer ein Einzelunternehmen; legal_form ist im UI
        # editierbar, ust_mode/ust_rhythm im spaeteren Steuer-Einstellungen-Slice.
        await db.execute(
            "INSERT INTO company_profile (id, legal_form, ust_mode, ust_rhythm) "
            "VALUES ('default', 'EU', 'soll', 'm')"
        )
        row_id = 'default'
    else:
        row_id = existing['id']

    updates = {k: v for k, v in fields.items() if k in EDITABLE_FIELDS}
    if updates.get('ust_fristen') is not None:
        updates['ust_fristen'] = json.dumps(updates['ust_fristen'], ensure_ascii=False)
    if updates:
        set_clause = ', '.join(f'{k} = ?' for k in updates)  # Keys aus fixer Whitelist
        params = list(updates.values()) + [row_id]
        await db.execute(
            f"UPDATE company_profile SET {set_clause}, updated_at = datetime('now') WHERE id = ?",
            params,
        )
    return await fetch_company_profile(db)
