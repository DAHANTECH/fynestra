import json

from app.core.config import settings
from app.core.operator_rules import rule_list, rule_pairs, rule_strings
from app.services.breakeven_bankanalyze import _classify_type
from app.services.datev_assignment_matcher import _tokens
from app.services.gmail_beleg_extract import extrahiere_aussteller
from app.services.gmail_beleg_naming import BelegTyp
from app.services.gmail_beleg_scan import klassifiziere_aus_mail
from app.services.steuerpaket_native.beleg_matcher import _auto_kategorie, _canonical_card_merchant, toks
from app.services.steuerpaket_native.live_uva_classification import confident_land_for_vendor, _is_service_vendor


def test_ohne_datei_bleiben_betreiberregeln_neutral(monkeypatch, tmp_path):
    monkeypatch.delenv('FYNESTRA_RULES_FILE', raising=False)
    monkeypatch.setattr(settings, 'fynestra_rules_file', None)
    assert rule_list('owner_names') == []
    monkeypatch.setenv('FYNESTRA_RULES_FILE', str(tmp_path / 'fehlt.json'))
    assert rule_list('owner_names') == []
    assert _classify_type('Erika Musterfrau', 1, False) == 'einmalig'
    assert _auto_kategorie('Erika Musterfrau', '', -1)[0] == 'BETRIEBSAUSGABE'
    assert confident_land_for_vendor('Beispiel GmbH') is None
    assert _is_service_vendor('Beispiel GmbH') is False
    assert klassifiziere_aus_mail('info@wolkenwerk.example', 'rechnung.pdf') is BelegTyp.EK


def test_regeldatei_steuert_matcher_und_extraktion(monkeypatch, tmp_path):
    path = tmp_path / 'regeln.json'
    path.write_text(json.dumps({
        'owner_names': ['Erika Musterfrau'],
        'stopwords': ['Musterfrau'],
        'own_domains': ['wolkenwerk.example'],
        'issuer_aliases': [['Beispielkanzlei Beratung', 'Musterkanzlei']],
        'card_merchants': [['wolkenbedarf', 'Fiktiver Wolkenbedarf']],
        'vendor_categories': [{'contains': 'Wolkenbedarf', 'category': 'EINKAUF_LIEFERANT',
                               'receipt_status': 'vorhanden', 'note': 'Betreiberregel'}],
        'vendor_countries': [['Beispiel GmbH', 'AT', 'Betreiberregel']],
        'rc_service_vendors': ['Beispiel GmbH'],
    }))
    monkeypatch.setenv('FYNESTRA_RULES_FILE', str(path))
    assert _classify_type('Erika Musterfrau', 1, False) == 'umbuchung_entnahme'
    assert _auto_kategorie('Erika Musterfrau', '', -1)[0] == 'PRIVATENTNAHME'
    assert 'musterfrau' not in toks('Musterfrau')
    assert 'musterfrau' not in _tokens('Musterfrau')
    assert extrahiere_aussteller('Beispielkanzlei Beratung') == 'Musterkanzlei'
    assert _canonical_card_merchant('ABRECHNUNG KARTE', 'Wolkenbedarf//Ort') == 'Fiktiver Wolkenbedarf'
    assert _auto_kategorie('Wolkenbedarf', '', -1) == ('EINKAUF_LIEFERANT', 'vorhanden', 'Betreiberregel')
    assert _auto_kategorie('Wolkenbedarf', '', 1)[0] == 'BETRIEBSEINNAHME'
    assert confident_land_for_vendor('Beispiel GmbH') == ('AT', 'Betreiberregel')
    assert _is_service_vendor('Beispiel GmbH') is True
    assert klassifiziere_aus_mail('info@shop.wolkenwerk.example', 'rechnung.pdf') is BelegTyp.AR
    assert klassifiziere_aus_mail('info@falsch-wolkenwerk.example', 'rechnung.pdf') is BelegTyp.EK
    assert klassifiziere_aus_mail('info@wolkenwerk.example.falsch', 'rechnung.pdf') is BelegTyp.EK


def test_unbrauchbare_und_leere_regeln_treffen_nichts(monkeypatch, tmp_path):
    path = tmp_path / 'regeln.json'
    monkeypatch.setenv('FYNESTRA_RULES_FILE', str(path))
    for contents in ('kein JSON', '[]', '{"owner_names": null}'):
        path.write_text(contents)
        assert rule_strings('owner_names') == ()
    path.write_text(json.dumps({
        'owner_names': ['', ' ', None, 1, []],
        'issuer_aliases': [['', 'falsch'], ['falsch'], None],
        'vendor_categories': [None, {'contains': '', 'category': 'PRIVATENTNAHME'}],
        'vendor_countries': [['', 'AT', 'falsch']],
    }))
    assert rule_strings('owner_names') == ()
    assert rule_pairs('issuer_aliases') == ()
    assert _auto_kategorie('Unbekannt', '', -1)[0] == 'BETRIEBSAUSGABE'
    assert confident_land_for_vendor('Unbekannt') is None


def test_dateiaenderung_wird_ohne_neustart_gelesen(monkeypatch, tmp_path):
    path = tmp_path / 'regeln.json'
    monkeypatch.setenv('FYNESTRA_RULES_FILE', str(path))
    path.write_text('{"owner_names": []}')
    assert rule_strings('owner_names') == ()
    path.write_text('{"owner_names": ["Erika Musterfrau"]}')
    assert rule_strings('owner_names') == ('Erika Musterfrau',)


def test_regeldatei_aus_settings(monkeypatch, tmp_path):
    path = tmp_path / 'regeln.json'
    path.write_text('{"owner_names": ["Erika Musterfrau"]}')
    monkeypatch.delenv('FYNESTRA_RULES_FILE', raising=False)
    monkeypatch.setattr(settings, 'fynestra_rules_file', path)
    assert rule_strings('owner_names') == ('Erika Musterfrau',)
    monkeypatch.setenv('FYNESTRA_RULES_FILE', '')
    assert rule_strings('owner_names') == ()


def test_inbox_umgebung_akzeptiert_json_und_doppelpunkte(monkeypatch):
    from pathlib import Path
    from app.core.config import Settings
    for raw, expected in [('/tmp/eingang:/tmp/belege', [Path('/tmp/eingang'), Path('/tmp/belege')]),
                          ('["/tmp/eingang"]', [Path('/tmp/eingang')]), (' : ', []), ('[]', [])]:
        monkeypatch.setenv('FYNESTRA_INBOX_DIRS', raw)
        assert Settings(_env_file=None).fynestra_inbox_dirs == expected


def test_leere_inbox_liste_hat_verstaendliche_meldung(monkeypatch):
    import pytest
    from app.api.routes import documents
    monkeypatch.setattr(documents, '_DEFAULT_DRIVE_INBOX_CANDIDATES', ())
    with pytest.raises(ValueError, match='Kein Inbox-Ordner konfiguriert.*FYNESTRA_INBOX_DIRS'):
        documents._resolve_drive_inbox_path(None)


def test_matcher_stoppwoerter_aus_profil_und_datei_einmal_pro_lauf(monkeypatch):
    from app.core import operator_rules
    from app.services.datev_assignment_matcher import _norm
    from app.services.steuerpaket_native.beleg_matcher import norm
    calls = []
    def rules(key):
        calls.append(key)
        return ('Zusatzwort',)
    monkeypatch.setattr(operator_rules, 'rule_strings', rules)
    for normalizer, tokens in [(_norm, _tokens), (norm, toks)]:
        with operator_rules.matching_context(normalizer, {'company_name': 'Wolken-Werk', 'inhaber': 'Max Mustermann'}):
            for _ in range(10):
                assert tokens('Wolken Werk Max Mustermann Zusatzwort Lieferdienst') == {'lieferdienst'}
    assert calls == ['stopwords', 'stopwords']
    assert 'wolken' in toks('Wolken')


def test_generische_privatmarker_ohne_betreiberdatei():
    from app.repositories.tax_package_bundle_repo import _is_private_bank_transaction
    for marker in ('Tankstelle', 'Shell', 'Aral', 'Esso', 'Jet', 'Total', 'Sprit', 'Krankenkasse', 'Kfz-Steuer'):
        assert _is_private_bank_transaction({'counterparty': marker})
        assert _auto_kategorie(marker, '', -10)[0] == 'PRIVATAUSGABE'
        assert _auto_kategorie(marker, '', 10)[0] == 'BETRIEBSEINNAHME'


def test_kurze_tankstellenmarker_treffen_keine_softwareanbieter():
    from app.repositories.tax_package_bundle_repo import _is_private_bank_transaction
    assert not _is_private_bank_transaction({'counterparty': 'JetBrains', 'purpose': 'Software'})
    assert not _is_private_bank_transaction({'counterparty': 'Totalsoftware', 'purpose': 'Lizenz'})


def test_dateibasierter_matcher_liest_profil_ohne_schreibzugriff(monkeypatch, tmp_path):
    import sqlite3
    from app.core.operator_rules import read_matcher_profile
    monkeypatch.setattr(settings, 'fynestra_data_dir', tmp_path)
    monkeypatch.setattr(settings, 'app_env', 'dev')
    assert read_matcher_profile() == {}
    assert not settings.db_path.exists()
    settings.db_path.parent.mkdir()
    with sqlite3.connect(settings.db_path) as db:
        db.execute('CREATE TABLE company_profile (company_name TEXT, inhaber TEXT)')
        db.execute("INSERT INTO company_profile VALUES ('Musterwerk', 'Max Mustermann')")
    before = settings.db_path.read_bytes()
    assert read_matcher_profile() == {'company_name': 'Musterwerk', 'inhaber': 'Max Mustermann'}
    assert settings.db_path.read_bytes() == before


def test_ustva_prüfstatus_kommt_nur_aus_konfiguration(monkeypatch, tmp_path):
    from app.services import ustva_authority_importer as importer

    text = """
    13 Steuerpflichtige Umsätze 19 v.H. 81 1.000 190,00
    37 Summe Umsatzsteuer 190,00
    38 Abziehbare Vorsteuer 66 40,00
    50 Umsatzsteuer-Vorauszahlung 83 150,00
    """
    monkeypatch.setattr(importer, '_extract_text', lambda path: text)
    rules = tmp_path / 'regeln.json'
    monkeypatch.setenv('FYNESTRA_RULES_FILE', str(rules))
    # Auch ein historisches Quartal bekommt ohne ausdrückliche Regel keinen Prüfstatus.
    for period in ('2025-Q4', '2030-Q1'):
        pdf = tmp_path / f'UStVA_{period}.pdf'
        pdf.write_bytes(b'%PDF-synthetischer-Test')
        assert importer.parse_ustva_pdf(pdf).owner_verified == 0
    rules.write_text(json.dumps({'verified_ustva_periods': ['2030-Q1']}))
    row = importer.parse_ustva_pdf(tmp_path / 'UStVA_2030-Q1.pdf')
    assert row.owner_verified == 1
    assert row.kz83_zahllast == 150
    assert json.loads(row.provenance_json)['owner_verified'] is True
    assert importer.parse_ustva_pdf(tmp_path / 'UStVA_2025-Q4.pdf').owner_verified == 0
