#!/usr/bin/env python3
"""Statische Demo aufnehmen: apps/api/.venv/bin/python -B scripts/demo-aufnahme.py.

Bestand geprüft: zentraler API-Client und scripts/seed-demo.py. Keine neuen
Abhängigkeiten. Migrationen und Seed sind die einzigen Geschäftsdatenquellen.
GET-Aufrufstellen werden mit dem vorhandenen TypeScript-Parser ermittelt;
Query-Varianten folgen den Frontend-Defaults und den Backend-Parameterschemata.
Nicht im Seed vorhandene Dokumente/IDs bleiben ausdrücklich nicht aufgezeichnet.
"""
from __future__ import annotations

import asyncio
import calendar
from contextlib import ExitStack, contextmanager
import fnmatch
import hashlib
import itertools
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
from types import ModuleType
from unittest.mock import patch
from urllib.parse import quote, urlencode

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'apps/web'
API = ROOT / 'apps/api'
SEED = ROOT / 'data/demo/seed_v2.sql'
OUTPUT = WEB / 'public/demo-daten'
YEARS = (2025, 2026)


def frontend_paths() -> list[str]:
    """AST statt Suche nach allen Strings: nur GETs und Datei-Links erfassen."""
    result = subprocess.run(['node', '--input-type=module', '-e', r'''
import ts from 'typescript';
import fs from 'node:fs';
const paths = new Set();
function literals(node) {
  if (!node) return;
  if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
    if (node.text.startsWith('/')) paths.add(node.text.split('?')[0]);
  } else if (ts.isTemplateExpression(node)) {
    paths.add(node.head.text.split('?')[0]);
  } else ts.forEachChild(node, literals);
}
function scan(file) {
  const tree = ts.createSourceFile(file, fs.readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true);
  function walk(node) {
    if (ts.isCallExpression(node)) {
      const call = node.expression.getText(tree);
      if (call === 'apiClient.get' || call === 'apiClient.getBlob' || call === 'apiUrl' ||
          (call === 'apiClient.response' && !node.arguments[1]?.getText(tree).includes('method:'))) {
        literals(node.arguments[0]);
      }
    }
    ts.forEachChild(node, walk);
  }
  walk(tree);
}
for (const name of fs.readdirSync('src/lib/api')) {
  if (name.endsWith('.ts') && !name.includes('.test.') && name !== 'client.ts') scan(`src/lib/api/${name}`);
}
for (const name of ['src/app/modules/runtime.ts', 'src/pages/revenue/InvoiceList.tsx',
                    'src/pages/invoice-create/index.tsx']) scan(name);
console.log(JSON.stringify([...paths].sort()));
'''], cwd=WEB, check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


def query_variants(route, schema: dict, ids: dict) -> list[dict]:
    params = {p['name']: p for p in schema.get('parameters', []) if p['in'] == 'query'}
    base = {}
    for name, parameter in params.items():
        if not parameter.get('required'):
            continue
        default = parameter['schema'].get('default')
        if default is not None:
            base[name] = default
        elif name in ('year', 'period_year', 'jahr'):
            base[name] = YEARS[-1]
        elif name == 'monat':
            base[name] = f'{YEARS[-1]}-01'
        elif name == 'month':
            base[name] = 1
        elif name == 'zeitraum':
            base[name] = str(YEARS[-1])
        elif name == 'period_kind':
            base[name] = 'monat'
        elif name == 'period_index':
            base[name] = 1
        elif name == 'scope':
            base[name] = 'customer_profile'
        else:
            # Keine unbekannten Pflichtwerte erfinden.
            raise ValueError(f'Pflichtparameter ohne belegte Demo-Auswahl: {route.path}: {name}')
    variants = [base]
    for year_name in ('year', 'period_year', 'jahr'):
        if year_name in params:
            variants += [{**base, year_name: year} for year in YEARS]
    if 'year' in params:
        for year in YEARS:
            for name, count in (('month', 12), ('quarter', 4)):
                if name in params:
                    variants += [{**base, 'year': year, name: i} for i in range(1, count + 1)]
    if 'period_kind' in params:
        variants = [dict(period_year=y, period_kind=k, period_index=i)
                    for y in YEARS for k, count in [('monat', 12), ('quartal', 4)]
                    for i in range(1, count + 1)]
    if 'zeitraum' in params:
        periods = [str(y) for y in YEARS] + [f'{y}-Q{q}' for y in YEARS for q in range(1, 5)]
        periods += [f'{y}-{m:02}' for y in YEARS for m in range(1, 13)]
        pattern = params['zeitraum']['schema'].get('pattern')
        if pattern:
            periods = [p for p in periods if re.fullmatch(pattern, p)]
        variants = [{'zeitraum': p} for p in periods]
        variants += [{'zeitraum': p, 'monat_aus_quartal': 'true'} for p in periods if re.fullmatch(r'\d{4}-\d{2}', p)]
    if 'monat' in params:
        variants = [{**base, 'monat': f'{y}-{m:02}'} for y in YEARS for m in range(1, 13)]
    if 'periode' in params:
        variants += [{**base, 'periode': f'{y}-{m:02}'} for y in YEARS for m in range(1, 13)]
    path = route.path.removeprefix('/api')
    # Wörtliche Defaults aus lib/api und ihren Seitenaufrufen.
    if path == '/customers':
        variants += [{'limit': 500}, {'status': 'active', 'limit': 1000}]
        variants += [{'year': y, 'limit': 5000, 'sort': sort, 'direction': direction}
                     for y in YEARS for sort in ('last_order_date', 'revenue', 'name', 'first_order_date', 'plz', 'ort',
                                                'order_count', 'revenue_brutto', 'sha_version', 'testimonial_status')
                     for direction in ('asc', 'desc')]
    if path == '/customers/review/duplicates':
        variants += [{'limit': 400}]
    if path == '/belegpruefung/faelle':
        variants += [{**v, 'limit': 1000} for v in variants.copy()]
    if path == '/documents/datev-assignment/import-runs':
        variants += [{'limit': 10}]
    if path == '/settings/custom-fields':
        variants += [{'scope': 'customer_profile'}]
    if path == '/settings/custom-connections':
        variants += [{'category': c} for c in ('ai', 'data')]
    if path == '/expenses':
        variants += [{'vendor_id': v, 'year': y} for v in ids['vendor'] for y in YEARS]
        variants += [{'vendor_id': v, 'year': y, 'limit': 100} for v in ids['vendor'] for y in YEARS]
    if path == '/vendors':
        for year in YEARS:
            variants.append({'over_plan': 1, 'year': year})
            for first, last in [(1, 12)] + [(m, m) for m in range(1, 13)] + [(m, m + 2) for m in (1, 4, 7, 10)]:
                variants.append({'year': year, 'date_from': f'{year}-{first:02}-01',
                                 'date_to': f'{year}-{last:02}-{calendar.monthrange(year, last)[1]}'})
    if path == '/invoices':
        variants += [{**v, 'state': state} for v in variants.copy() for state in ('active', 'cancelled', 'all')]
    if path == '/bookings':
        variants += [{**v, 'status': status} for v in variants.copy() for status in ('matched', 'unmatched', 'ignored')]
    if path == '/receipts':
        variants += [{**v, 'status': status} for v in variants.copy() for status in ('pending', 'verified', 'linked')]
    if path == '/einnahmen-klaerung':
        variants += [{**v, 'lage': lage} for v in variants.copy() for lage in ('bearbeitbar', 'fibu_abgestimmt', 'nicht_schreibbar')]
    if path in ('/tax-package/fyrst-matching/review', '/tax-package/fyrst-receipt-tasks'):
        defaults = {n: p['schema']['default'] for n, p in params.items()
                    if n in ('status', 'sort', 'limit', 'offset') and 'default' in p['schema']}
        variants += [{**v, **defaults, 'limit': 50, 'offset': 0} for v in variants.copy()]
    return variants


def concrete_paths(route, ids: dict) -> list[str]:
    path = route.path
    names = re.findall(r'\{([^}]+)\}', path)
    if not names:
        return [path]
    if path.startswith('/api/jahresendrechner/') and names == ['jahr']:
        return [path.replace('{jahr}', str(jahr)) for jahr in YEARS]
    if path.startswith('/api/invoices/'):
        values = ids['invoice']
    elif path.startswith('/api/customers/'):
        values = ids['customer']
    elif path.startswith('/api/receipts/'):
        values = ids['receipt']
    elif path.startswith('/api/belegpruefung/faelle/'):
        values = ids['case']
    elif path.startswith('/api/einnahmen-klaerung/'):
        values = ids['income']
    else:
        # Kein belegter Schlüssel für weitere externe Arbeitslisten oder Dateien.
        return []
    if len(names) != 1:
        return []
    return [path.replace('{' + names[0] + '}', quote(value, safe='')) for value in values]


@contextmanager
def isolated_demo():
    """Aufnahme und Abnahmetest nutzen dieselbe abgeschottete DB samt Migrationen.

    In einem frischen Prozess vor dem ersten App-Import aufrufen. Netzwerk,
    Produktiv-DBs, .env und Zugriffe auf private Ablagen sind technisch gesperrt.
    """
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(API))
    from pydantic_settings.sources import DotEnvSettingsSource

    with tempfile.TemporaryDirectory(prefix='fynestra-demo-') as temporary:
        data = Path(temporary).resolve()
        settings_env = {
            'APP_ENV': 'demo', 'FYNESTRA_DATA_DIR': str(data),
            'DATEV_DATA_ROOT': str(data / 'datev'),
            'DATEV_MANIFEST_PFAD': str(data / 'datev/belege_manifest.js'),
            'FYNESTRA_DATEV_ARBEITSLISTE_DIR': str(data / 'datev'),
            'STEUERPAKET_DRIVE_ROOT': str(data / 'drive'),
            'BUCHHALTUNG_DRIVE_ROOT': str(data / 'drive'),
            'FYNESTRA_PAYOUT_CSV_DIR': str(data / 'payout'),
            'DATEV_AUTHORITY_FILE': str(data / 'authority.json'),
            'FYNESTRA_RULES_FILE': str(data / 'rules.json'),
            'FYNESTRA_INBOX_DIRS': '[]',
        }
        # Konfiguration vor dem ersten App-Import isolieren. .env niemals lesen.
        with ExitStack() as cleanup, patch.dict(os.environ, settings_env), patch.object(DotEnvSettingsSource, '__call__', return_value={}):
            # Technische Schranken gelten bereits beim ersten Backend-Import.
            violations = []
            guard_enabled = [True]
            cleanup.callback(guard_enabled.clear)
            home = Path.home().resolve()
            readable = (API.resolve(), Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve(), data, OUTPUT)

            def deny(reason):
                violations.append(reason)
                raise RuntimeError(f'Demo-Aufnahme: Zugriff außerhalb der isolierten Umgebung gesperrt ({reason})')

            def audit(event, args):
                if not guard_enabled:
                    return
                if event in ('socket.connect', 'socket.bind', 'socket.getaddrinfo', 'subprocess.Popen', 'os.system'):
                    deny(event)
                if event == 'sqlite3.connect' and str(args[0]) != ':memory:':
                    if not Path(args[0]).resolve().is_relative_to(data):
                        deny('Datenbank')
                if event == 'open' and isinstance(args[0], (str, bytes)):
                    path = Path(os.fsdecode(args[0])).resolve()
                    if path.name == '.env':
                        deny('Umgebungsdatei')
                    flags = args[2] or 0
                    if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
                        if not any(path.is_relative_to(root) for root in (data, OUTPUT)):
                            deny('Schreiben: ' + path.name)
                    elif path.is_relative_to(home) and path != SEED and not any(path.is_relative_to(root) for root in readable):
                        deny('Lesen: ' + path.name)
            sys.addaudithook(audit)
            # ReportLab lädt sonst optional Python-Code aus dem Benutzerverzeichnis.
            for name in ('reportlab_mods', 'reportlab_settings',
                         'reportlab.local_rl_mods', 'reportlab.local_rl_settings'):
                sys.modules[name] = ModuleType(name)
            from app.core.config import settings
            from app.core.database import init_db
            from app.main import app
            if settings.app_env != 'demo' or not settings.db_path.is_relative_to(data):
                raise RuntimeError('Demo-Isolation fehlgeschlagen')
            asyncio.run(init_db())
            with sqlite3.connect(settings.db_path) as db:
                db.execute('PRAGMA foreign_keys = ON')
                db.executescript(SEED.read_text(encoding='utf-8'))
                ids = {
                    'vendor': [r[0] for r in db.execute('SELECT id FROM vendor')],
                    'customer': [r[0] for r in db.execute('SELECT id FROM customer')],
                    'income': [r[0] for r in db.execute("SELECT id FROM belegtransaktion WHERE type='income' AND tax_rate_id IS NULL")],
                    'receipt': [r[0] for r in db.execute('SELECT id FROM receipt')],
                    'case': [r[0] for r in db.execute('SELECT id FROM beleg_pruefung_fall')],
                    'invoice': [r[0] for r in db.execute("SELECT id FROM belegtransaktion WHERE type='income' AND source='manual'")],
                }
            yield app, settings.db_path, ids, violations


def main() -> None:
    for required in (SEED, WEB / 'node_modules/typescript/lib/typescript.js', API / 'app/main.py'):
        if not required.is_file():
            raise FileNotFoundError(f'Benötigte Eingabedatei fehlt: {required.relative_to(ROOT)}')
    if not list((API / 'migrations').glob('*.sql')):
        raise FileNotFoundError('Keine Migrationen vorhanden')
    # Bestehende Freigaben nur lesen; keine neuen Binär-Ausnahmen hinzufügen.
    pdf_allow = [line[5:] for line in (ROOT / '.leak-allow').read_text(encoding='utf-8').splitlines()
                 if line.startswith('pfad:')]
    prefixes = frontend_paths()
    from fastapi.testclient import TestClient

    with isolated_demo() as (app, db_path, ids, violations):
        data = db_path.parent.parent
        schema = app.openapi()['paths']
        routes = [r for r in app.routes if 'GET' in getattr(r, 'methods', set()) and any(
            r.path == '/api' + prefix or (prefix.endswith('/') and r.path.startswith('/api' + prefix))
            for prefix in prefixes)]
        unmatched = [p for p in prefixes if not any(r.path == '/api' + p or
                     (p.endswith('/') and r.path.startswith('/api' + p)) for r in routes)]
        if unmatched:
            raise ValueError(f'Frontend-Pfade ohne GET-Route: {unmatched}')
        requests = set()
        omitted = {}
        for route in routes:
            if '/oauth/' in route.path or '/source-search' in route.path:
                omitted[route.path] = 'Externe Anmeldung oder Suche in der Demo deaktiviert'
                continue
            paths = concrete_paths(route, ids)
            if not paths:
                omitted[route.path] = 'Kein zugehöriger Datensatz im Demo-Seed'
                continue
            for path, query in itertools.product(paths, query_variants(route, schema[route.path]['get'], ids)):
                requests.add(path + ('?' + urlencode(sorted(query.items())) if query else ''))

        index, payloads, errors = {}, {}, {}
        with TestClient(app, raise_server_exceptions=False) as client:
            for number, path in enumerate(sorted(requests), 1):
                response = client.get(path, follow_redirects=False)
                key = 'GET ' + path.removeprefix('/api')
                mime = response.headers.get('content-type', '')
                suffix = 'pdf' if mime.startswith('application/pdf') else 'xml' if 'xml' in mime else 'json'
                if suffix == 'pdf':
                    pdf_name = hashlib.sha256(key.encode()).hexdigest()[:24] + '.pdf'
                    relative = 'apps/web/public/demo-daten/' + pdf_name
                    if not any(fnmatch.fnmatch(relative, pattern) for pattern in pdf_allow):
                        omitted[key] = 'PDF nicht aufgezeichnet: kein freigegebener Binärpfad in .leak-allow'
                        continue
                if response.status_code >= 400:
                    errors[key] = response.status_code
                if suffix == 'json':
                    try:
                        body = response.json()
                    except ValueError:
                        body = {'detail': 'Demo: Diese Ansicht ist mit dem mitgelieferten Seed nicht verfügbar'}
                    if response.status_code >= 500:
                        body = {'detail': 'Demo: Diese Ansicht ist mit dem mitgelieferten Seed nicht verfügbar'}
                    # Nur temporäre Laufzeitpfade normalisieren, Geschäftswerte bleiben unverändert.
                    text = json.dumps({'status': response.status_code, 'body': body}, ensure_ascii=False, indent=2)
                    text = text.replace(str(data), '/demo')
                    content = (text + '\n').encode()
                else:
                    content = response.content
                filename = hashlib.sha256(key.encode()).hexdigest()[:24] + '.' + suffix
                index[key] = filename
                payloads[filename] = content
                if number % 100 == 0:
                    print(f'{number}/{len(requests)} GET-Antworten aufgenommen', flush=True)
        if violations:
            raise RuntimeError('Aufnahme wegen einer verletzten Isolationsgrenze verworfen: ' + ', '.join(sorted(set(violations))))
        # Löschumfang: nur nicht mehr erzeugte Hash-Dateien aus dem alten Index.
        # ok_-Dateien, fremde Dateien und Symlinks bleiben geschützt. Erst nach
        # vollständiger Aufnahme ersetzen, damit ein Abbruch den Bestand erhält.
        old_index = OUTPUT / 'index.json'
        previous = json.loads(old_index.read_text(encoding='utf-8')) if old_index.exists() else {}
        obsolete = sorted(set(previous.values()) - set(payloads))
        for filename in obsolete:
            if not re.fullmatch(r'[0-9a-f]{24}\.(json|pdf|xml)', filename):
                raise ValueError(f'Nicht erzeugter Dateiname im alten Index: {filename}')
            target = OUTPUT / filename
            if target.is_symlink():
                raise ValueError(f'Symlink statt Demo-Antwort: {filename}')
        print(f'{len(obsolete)} veraltete, zuvor erzeugte Antworten werden entfernt.', flush=True)
        OUTPUT.mkdir(parents=True, exist_ok=True)
        for filename, content in payloads.items():
            (OUTPUT / filename).write_bytes(content)
        (OUTPUT / 'index.json').write_text(json.dumps(index, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        (OUTPUT / 'aufnahme.json').write_text(json.dumps({
            'frontend_prefixes': prefixes, 'get_routes': [r.path for r in routes],
            'nicht_aufgezeichnet': omitted, 'fehlerantworten': errors,
            'jahre': YEARS, 'quelle': 'Migrationen und data/demo/seed_v2.sql',
            'datenstand': '2026-11-30',
            'bekannte_grenzen': [
                'Die Steuerquote ist eine eingebettete HTML-Datei mit festen Beispielwerten, ohne API-Anbindung.',
                'EÜR und BWA sind Platzhalter im Anwendungscode.',
                'Externe Originalbelege, DATEV-Arbeitslisten und Fristenquelle sind nicht Teil des SQL-Seeds.',
                'Rechnungs-PDFs nur für die zwei bereits in .leak-allow freigegebenen Beispielpfade.',
                'Cockpit-Umsatz umfasst nur Onlinekurse mit interner Quelle woocommerce; manuelle Webdesign-Rechnungen stehen separat.',
            ],
        }, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        for filename in obsolete:
            (OUTPUT / filename).unlink(missing_ok=True)
        print(f'{len(index)} Antworten, {len(errors)} klare Fehlerantworten, {len(omitted)} Pfade ohne Seed-Datensatz oder externen Zugriff.')


if __name__ == '__main__':
    try:
        main()
    except (FileNotFoundError, ValueError, RuntimeError) as error:
        raise SystemExit(f'ABBRUCH: {error}') from error
