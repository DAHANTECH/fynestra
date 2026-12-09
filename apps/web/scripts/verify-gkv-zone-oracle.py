#!/usr/bin/env python3
"""
verify-gkv-zone-oracle.py - Runtime-Guard fuer GKV & Steuerzone.

Prueft, dass GKV und Steuerzone immer sichtbar sind und die gleichen Anzeige-Strings
nutzen wie die native View-Projektion:
- initiale Baseline bei 0 Gewinn
- Reset-Baseline
- EU-Gewinn
- Umsatz-abgeleiteter Gewinn
- GmbH mit GF-Gehalt

Aufruf:
  python3 apps/web/scripts/verify-gkv-zone-oracle.py [URL]
"""
import json
import os
import subprocess
import sys
from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else 'http://localhost:5180/calculator'
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))

BASE = {
    'mode': 'eu',
    'gewinn': 0,
    'hebesatz': 410,
    'verheiratet': False,
    'kinder': 0,
    'kiStSatz': 9,
    'soliOn': True,
    'gewStOn': True,
    'ustSatz': 19,
    'vstQuote': 100,
    'bnMode': 'netto',
    'ustManual': 0,
    'gfGehalt': 0,
}


def native_eval(cases):
    proc = subprocess.run(
        ['npx', 'vite-node', 'scripts/calculator-native-eval.ts'],
        input=json.dumps(cases),
        capture_output=True,
        text=True,
        cwd=os.path.join(ROOT, 'apps', 'web'),
    )
    if proc.returncode:
        raise RuntimeError(proc.stderr[-2000:])
    return json.loads(proc.stdout.strip().splitlines()[-1])


def set_control(page, test_id, value):
    page.evaluate(
        """
        ({ testId, value }) => {
          const element = document.querySelector(`[data-testid="${testId}"]`)
          if (!element) throw new Error(`missing ${testId}`)
          const prototype = Object.getPrototypeOf(element)
          const descriptor = Object.getOwnPropertyDescriptor(prototype, 'value')
          if (descriptor && descriptor.set) descriptor.set.call(element, String(value))
          else element.value = String(value)
          element.dispatchEvent(new Event('input', { bubbles: true }))
          element.dispatchEvent(new Event('change', { bubbles: true }))
        }
        """,
        {'testId': test_id, 'value': value},
    )
    page.wait_for_timeout(80)


def click_control(page, test_id):
    page.locator(f'[data-testid="{test_id}"]').click(timeout=3000)
    page.wait_for_timeout(100)


READ_SCRIPT = """
() => {
  function info(testId) {
    const element = document.querySelector(`[data-testid="${testId}"]`)
    if (!element) return { exists: false, visible: false, text: '', value: '' }
    const style = getComputedStyle(element)
    const rect = element.getBoundingClientRect()
    return {
      exists: true,
      visible: style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0,
      text: (element.textContent || '').replace(/\\s+/g, ' ').trim(),
      value: element.value || '',
    }
  }
  return {
    wrapper: info('kern-gkv-zone-wrapper'),
    strip: info('kern-gkv-zone-strip'),
    kvPanel: info('kern-kv-panel'),
    zonePanel: info('kern-zone-panel'),
    kvMon: info('kern-kv-mon'),
    kvJahr: info('kern-kv-jahr'),
    kvBmg: info('kern-kv-bmg'),
    zoneName: info('kern-zone-name'),
    zoneEff: info('kern-zone-eff'),
    zoneGrenz: info('kern-zone-grenz'),
  }
}
"""


def read_state(page):
    return page.evaluate(READ_SCRIPT)


def open_native(context):
    page = context.new_page()
    page.goto(URL, wait_until='networkidle')
    page.evaluate("document.body.classList.add('light')")
    page.locator('[data-testid="kern-root"]').wait_for(timeout=6000)
    return page


def assert_case(name, state, expected):
    failures = []
    def norm(text):
        return ' '.join(str(text or '').replace('\xa0', ' ').split())

    for key in ('wrapper', 'strip', 'kvPanel', 'zonePanel', 'kvMon', 'kvJahr', 'kvBmg', 'zoneName', 'zoneEff', 'zoneGrenz'):
        if not state[key]['exists'] or not state[key]['visible']:
            failures.append(f'{name}: {key} missing/invisible -> {state[key]}')

    comparisons = {
        'kvMon': expected['viewKvGesMonStr'],
        'kvJahr': expected['viewKvGesJahrStr'],
        'kvBmg': expected['viewKvBmgStr'],
        'zoneName': expected['viewZoneName'],
        'zoneEff': expected['viewZoneEffStr'],
        'zoneGrenz': expected['viewZoneGrenzStr'],
    }
    for key, expected_text in comparisons.items():
        if norm(state[key]['text']) != norm(expected_text):
            failures.append(f'{name}: {key} {state[key]["text"]!r} != {expected_text!r}')
    strip_text = norm(state['strip']['text'])
    if norm(expected['viewStripZoneText']) not in strip_text:
        failures.append(f'{name}: strip missing zone text -> {state["strip"]["text"]!r}')
    if norm(expected['viewStripKvText']) not in strip_text:
        failures.append(f'{name}: strip missing kv text -> {state["strip"]["text"]!r}')
    return failures


def scenario_initial(context):
    return dict(BASE), read_state(open_native(context))


def scenario_reset(context):
    page = open_native(context)
    set_control(page, 'kern-in-gewinn', 105000)
    click_control(page, 'kern-reset')
    return dict(BASE), read_state(page)


def scenario_eu(context):
    cfg = dict(BASE, gewinn=105000)
    page = open_native(context)
    set_control(page, 'kern-in-gewinn', cfg['gewinn'])
    return cfg, read_state(page)


def scenario_umsatz(context):
    cfg = dict(BASE, umsatz=200000, ausgaben=60000)
    page = open_native(context)
    set_control(page, 'kern-in-umsatz', cfg['umsatz'])
    set_control(page, 'kern-in-ausgaben', cfg['ausgaben'])
    return cfg, read_state(page)


def scenario_gmbh(context):
    cfg = dict(BASE, mode='gmbh', gewinn=105000, gfGehalt=45000)
    page = open_native(context)
    click_control(page, 'kern-rf-gmbh')
    set_control(page, 'kern-in-gewinn', cfg['gewinn'])
    set_control(page, 'kern-in-gfgehalt', cfg['gfGehalt'])
    return cfg, read_state(page)


def main():
    failures = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 1800})
        page_errors = []
        context.on('page', lambda page: page.on('pageerror', lambda error: page_errors.append(str(error))))
        scenarios = [
            ('initial', scenario_initial),
            ('reset', scenario_reset),
            ('eu-105k', scenario_eu),
            ('umsatz-200-60', scenario_umsatz),
            ('gmbh-105k-gf45k', scenario_gmbh),
        ]
        for name, fn in scenarios:
            cfg, state = fn(context)
            expected = native_eval([cfg])[0]
            failures.extend(assert_case(name, state, expected))
        if page_errors:
            failures.append(f'page errors: {page_errors[:5]}')
        browser.close()

    if failures:
        print('GKV-ZONE-ORACLE FAILED')
        for failure in failures:
            print('-', failure)
        sys.exit(1)
    print('GKV-ZONE-ORACLE OK: GKV and zone stay visible and match native projection.')


if __name__ == '__main__':
    main()
