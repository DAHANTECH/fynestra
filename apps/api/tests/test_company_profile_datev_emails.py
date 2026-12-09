import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_v2_db
from app.main import app
from test_receipt_booking_link import _setup_db


@pytest.mark.asyncio
async def test_company_profile_datev_emails_are_saved_and_returned():
    db = await _setup_db()
    await db.executescript(
        """
        CREATE TABLE company_profile (
          id TEXT PRIMARY KEY NOT NULL,
          legal_form TEXT NOT NULL,
          ust_mode TEXT NOT NULL,
          ust_rhythm TEXT NOT NULL,
          kleinunternehmer_19 INTEGER NOT NULL DEFAULT 0,
          dauerfristverlaengerung_aktiv INTEGER NOT NULL DEFAULT 0,
          sondervorauszahlung_betrag REAL,
          oss_aktiv INTEGER NOT NULL DEFAULT 0,
          threshold_exceeded_previous_year INTEGER NOT NULL DEFAULT 0,
          threshold_exceeded_current_year INTEGER NOT NULL DEFAULT 0,
          waiver_active_until TEXT,
          oss_pflicht_ab TEXT,
          oss_registrierung_datum TEXT,
          oss_wirksamkeitsquartal TEXT,
          bzst_oss_nr TEXT,
          gewst_active INTEGER NOT NULL DEFAULT 0,
          gewst_hebesatz REAL,
          skr_variant TEXT NOT NULL DEFAULT 'SKR04',
          wirtschaftsjahr_start TEXT NOT NULL DEFAULT '01-01',
          wirtschaftsjahr_ende TEXT NOT NULL DEFAULT '12-31',
          gobd_stichtag TEXT,
          finanzamt_nr TEXT,
          bundesland TEXT,
          st_nr_de TEXT,
          ust_idnr TEXT,
          st_nr_at TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT,
          company_name TEXT,
          inhaber TEXT,
          strasse TEXT,
          plz TEXT,
          ort TEXT,
          land TEXT,
          email TEXT,
          telefon TEXT,
          website TEXT,
          iban TEXT,
          bic TEXT,
          bank_name TEXT,
          logo_path TEXT,
          paypal_me_handle TEXT,
          invoice_mail_subject_template TEXT,
          invoice_mail_body_template TEXT,
          invoice_mail_signature TEXT,
          datev_email_eingangsrechnung TEXT,
          datev_email_ausgangsrechnung TEXT,
          datev_email_sonstige TEXT
        );
        """
    )
    await db.commit()

    async def override_v2_db():
      yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            put_response = await client.put('/api/company-profile', json={
                'company_name': 'FYNESTRA GmbH',
                'datev_email_eingangsrechnung': 'eingang@absender04.example.com',
                'datev_email_ausgangsrechnung': 'ausgang@absender04.example.com',
                'datev_email_sonstige': 'sonstige@absender04.example.com',
            })
            get_response = await client.get('/api/company-profile')
    finally:
        app.dependency_overrides.clear()

    assert put_response.status_code == 200
    assert get_response.status_code == 200
    payload = get_response.json()['profile']
    assert payload['company_name'] == 'FYNESTRA GmbH'
    assert payload['datev_email_eingangsrechnung'] == 'eingang@absender04.example.com'
    assert payload['datev_email_ausgangsrechnung'] == 'ausgang@absender04.example.com'
    assert payload['datev_email_sonstige'] == 'sonstige@absender04.example.com'

    await db.close()


@pytest.mark.asyncio
async def test_neues_profil_speichert_alle_betreiberfelder_und_ust_fristen():
    import aiosqlite
    from app.core.database import _run_migrations
    async with aiosqlite.connect(':memory:') as db:
        await _run_migrations(db)
        async def override():
            yield db
        app.dependency_overrides[get_v2_db] = override
        fields = {
            'company_name': 'Musterbetrieb', 'ust_idnr_at': 'ATU12345678',
            'oss_kassenzeichen': '900000000009', 'finanzamt_name': 'Finanzamt Musterstadt',
            'steuerberater_de_name': 'Musterberatung', 'steuerberater_de_email': 'de@example.com',
            'steuerberater_de_anrede': 'Guten Tag,', 'steuerberater_at_name': 'Musterberatung AT',
            'steuerberater_at_email': 'at@example.com', 'steuerberater_at_cc': 'assistenz@example.com',
            'steuerberater_at_anrede': 'Guten Tag,', 'ust_rhythm': 'q',
            'dauerfristverlaengerung_aktiv': 1,
            'ust_fristen': {'jahre': [{'jahr': 2028, 'ab_monat': 10, 'ust_rhythm': 'm',
                                     'dauerfristverlaengerung_aktiv': 0}],
                            'fristen': [{'periode': '2028-Q1', 'datum': '2028-06-12'}]},
        }
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
                response = await client.put('/api/company-profile', json=fields)
                assert response.status_code == 200, response.text
                profile = (await client.get('/api/company-profile')).json()['profile']
                assert {key: profile[key] for key in fields} == fields
                response = await client.put('/api/company-profile', json={'ort': 'Musterstadt'})
                assert response.json()['profile']['ust_fristen'] == fields['ust_fristen']
                for invalid in [
                    {'ust_rhythm': None}, {'ust_rhythm': 'woechentlich'},
                    {'dauerfristverlaengerung_aktiv': 2},
                    {'ust_fristen': {'jahre': [{'jahr': 2028, 'ab_monat': 2, 'ust_rhythm': 'q', 'dauerfristverlaengerung_aktiv': 0}]}},
                    {'ust_fristen': {'fristen': [{'periode': '2028-Q1', 'datum': '2028-02-31'}]}},
                ]:
                    assert (await client.put('/api/company-profile', json=invalid)).status_code == 422
                response = await client.put('/api/company-profile', json={'ust_fristen': None})
                assert response.json()['profile']['ust_fristen'] is None
        finally:
            app.dependency_overrides.pop(get_v2_db, None)
