#!/usr/bin/env python3
"""
verify-ust-data-truth.py - Runtime-Guard fuer die native USt-Ruecklage.

Prueft in der echten Native-UI, dass USt-Feld, USt-Karte und Gesamtruecklage dieselbe
Quelle verwenden:
- Auto-Schaetzung aus Gewinn
- manueller Override bei inaktivem Umsatz-Rechner
- exakte Zahllast aus Umsatz-Rechner mit Vorrang vor manuellem Override

Aufruf:
  python3 apps/web/scripts/verify-ust-data-truth.py [URL]
"""
import json
import os
import re
import subprocess
import sys
from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else 'http://localhost:5180/calculator'
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))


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
    page.wait_for_timeout(80)


def parse_eur(text):
    match = re.search(r'-?[\d.]+', text or '')
    return int(match.group(0).replace('.', '')) if match else None


READ_SCRIPT = """
() => {
  function info(testId) {
    const element = document.querySelector(`[data-testid="${testId}"]`)
    if (!element) return { exists: false, visible: false, text: '', value: '', disabled: false }
    const style = getComputedStyle(element)
    const rect = element.getBoundingClientRect()
    return {
      exists: true,
      visible: style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0,
      text: (element.textContent || '').replace(/\\s+/g, ' ').trim(),
      value: element.value || '',
      disabled: !!element.disabled,
    }
  }
  return {
    ustField: info('kern-in-ust-manual'),
    ustCardMon: info('kern-card-ust-mon'),
    ustCardYear: info('kern-card-ust-year'),
    ruecklage: info('kern-ruecklage'),
    ustHint: info('kern-ust-hint'),
    umsatzUstMon: info('kern-umsatz-ustmon'),
  }
}
"""


def read_state(page):
    pill = page.locator('[data-testid="kern-steuer-pill"]')
    if pill.count() > 0:
        body = page.locator('[data-testid="kern-steuer-body"]')
        if body.count() == 0 or not body.first.is_visible():
            pill.first.click(timeout=3000)
            page.wait_for_timeout(80)
    return page.evaluate(READ_SCRIPT)


def open_native(context):
    page = context.new_page()
    page.goto(URL, wait_until='networkidle')
    page.evaluate("document.body.classList.add('light')")
    page.locator('[data-testid="kern-root"]').wait_for(timeout=6000)
    return page


def assert_case(name, state, expected, *, hint_expected, disabled_expected):
    failures = []
    for key in ('ustField', 'ustCardMon', 'ustCardYear', 'ruecklage'):
        if not state[key]['exists'] or not state[key]['visible']:
            failures.append(f'{name}: {key} missing/invisible -> {state[key]}')

    field_mon = parse_eur(state['ustField']['value'])
    card_mon = parse_eur(state['ustCardMon']['text'])
    card_year = parse_eur(state['ustCardYear']['text'])
    ruecklage_mon = parse_eur(state['ruecklage']['text'])
    expected_ust = expected['ustMon']
    expected_ruecklage = expected['monatsRuecklage']

    if field_mon != expected_ust:
        failures.append(f'{name}: USt field {field_mon} != expected {expected_ust}')
    if card_mon != expected_ust:
        failures.append(f'{name}: USt card/month {card_mon} != expected {expected_ust}')
    if card_year != expected_ust * 12:
        failures.append(f'{name}: USt card/year {card_year} != expected {expected_ust * 12}')
    if ruecklage_mon != expected_ruecklage:
        failures.append(f'{name}: ruecklage {ruecklage_mon} != expected {expected_ruecklage}')
    if state['ustField']['disabled'] != disabled_expected:
        failures.append(f'{name}: disabled {state["ustField"]["disabled"]} != expected {disabled_expected}')

    hint_visible = state['ustHint']['exists'] and state['ustHint']['visible']
    if hint_expected and not hint_visible:
        failures.append(f'{name}: expected USt hint visible')
    if not hint_expected and hint_visible:
        failures.append(f'{name}: unexpected USt hint visible -> {state["ustHint"]["text"]}')
    return failures


def scenario_auto(context):
    cfg = {'mode': 'eu', 'gewinn': 105000, 'hebesatz': 410, 'kiStSatz': 9, 'soliOn': True, 'gewStOn': True, 'ustSatz': 19}
    page = open_native(context)
    set_control(page, 'kern-in-gewinn', cfg['gewinn'])
    return cfg, read_state(page)


def scenario_manual(context):
    cfg = {'mode': 'eu', 'gewinn': 105000, 'hebesatz': 410, 'kiStSatz': 9, 'soliOn': True, 'gewStOn': True, 'ustSatz': 19, 'ustManual': 1250}
    page = open_native(context)
    set_control(page, 'kern-in-gewinn', cfg['gewinn'])
    set_control(page, 'kern-in-ust-manual', cfg['ustManual'])
    return cfg, read_state(page)


def scenario_umsatz_overrides_manual(context):
    cfg = {
        'mode': 'eu', 'gewinn': 105000, 'hebesatz': 410, 'kiStSatz': 9, 'soliOn': True, 'gewStOn': True,
        'ustSatz': 19, 'ustManual': 1250, 'umsatz': 200000, 'ausgaben': 60000, 'vstQuote': 100,
    }
    page = open_native(context)
    set_control(page, 'kern-in-gewinn', cfg['gewinn'])
    set_control(page, 'kern-in-ust-manual', cfg['ustManual'])
    set_control(page, 'kern-in-umsatz', cfg['umsatz'])
    set_control(page, 'kern-in-ausgaben', cfg['ausgaben'])
    return cfg, read_state(page)


def scenario_gmbh_auto(context):
    cfg = {
        'mode': 'gmbh', 'gewinn': 105000, 'gfGehalt': 45000, 'hebesatz': 410,
        'kiStSatz': 9, 'soliOn': True, 'gewStOn': True, 'ustSatz': 19,
    }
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
            ('auto', scenario_auto, True, False),
            ('manual', scenario_manual, False, False),
            ('umsatz-overrides-manual', scenario_umsatz_overrides_manual, False, True),
            ('gmbh-auto', scenario_gmbh_auto, True, False),
        ]
        for name, fn, hint_expected, disabled_expected in scenarios:
            cfg, state = fn(context)
            expected = native_eval([cfg])[0]
            failures.extend(assert_case(name, state, expected, hint_expected=hint_expected, disabled_expected=disabled_expected))
        if page_errors:
            failures.append(f'page errors: {page_errors[:5]}')
        browser.close()

    if failures:
        print('UST-DATA-TRUTH FAILED')
        for failure in failures:
            print('-', failure)
        sys.exit(1)
    print('UST-DATA-TRUTH OK: USt field, card and total reserve use one source.')


if __name__ == '__main__':
    main()
