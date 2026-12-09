#!/usr/bin/env python3
"""
verify-result-cards-oracle.py - Runtime-Guard fuer Ruecklagenkarten.

Prueft in der echten Native-UI:
- Karten-/Chip-Reihenfolge
- Monatswerte und Jahreswerte
- Gesamtruecklage
- Toggle-Faelle EU/GmbH

Aufruf:
  python3 apps/web/scripts/verify-result-cards-oracle.py [URL]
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


def norm(text):
    return ' '.join(str(text or '').replace('\xa0', ' ').split())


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


def set_checked(page, test_id, checked):
    locator = page.locator(f'[data-testid="{test_id}"]')
    current = locator.is_checked(timeout=3000)
    if current != checked:
        locator.click(timeout=3000)
        page.wait_for_timeout(80)


def click_control(page, test_id):
    page.locator(f'[data-testid="{test_id}"]').click(timeout=3000)
    page.wait_for_timeout(100)


READ_SCRIPT = """
() => {
  function text(testId) {
    const element = document.querySelector(`[data-testid="${testId}"]`)
    return element ? (element.textContent || '').replace(/\\s+/g, ' ').trim() : null
  }
  const chipNodes = Array.from(document.querySelectorAll('[data-testid^="kern-chip-"]'))
  const chips = chipNodes.map((element) => ({
    key: element.getAttribute('data-testid').replace('kern-chip-', ''),
    text: (element.textContent || '').replace(/\\s+/g, ' ').trim(),
  }))
  const body = document.querySelector('[data-testid="kern-steuer-body"]')
  const cards = body ? Array.from(body.querySelectorAll('[data-testid^="kern-card-"][data-testid$="-mon"]')).map((element) => {
    const testId = element.getAttribute('data-testid')
    const key = testId.replace('kern-card-', '').replace('-mon', '')
    return {
      key,
      mon: (element.textContent || '').replace(/\\s+/g, ' ').trim(),
      year: text(`kern-card-${key}-year`),
    }
  }) : []
  return {
    ruecklage: text('kern-ruecklage'),
    chips,
    cards,
    bodyVisible: !!body,
  }
}
"""


def read_state(page):
    if page.locator('[data-testid="kern-steuer-body"]').count() == 0:
        click_control(page, 'kern-steuer-pill')
    return page.evaluate(READ_SCRIPT)


def open_native(context):
    page = context.new_page()
    page.goto(URL, wait_until='networkidle')
    page.evaluate("document.body.classList.add('light')")
    page.locator('[data-testid="kern-root"]').wait_for(timeout=6000)
    return page


def assert_case(name, state, expected):
    failures = []
    expected_cards = expected['viewCards']
    expected_keys = [card['key'] for card in expected_cards]
    chip_keys = [chip['key'] for chip in state['chips']]
    card_keys = [card['key'] for card in state['cards']]
    if norm(state['ruecklage']) != norm(expected['ruecklageStr']):
        failures.append(f'{name}: ruecklage {state["ruecklage"]!r} != {expected["ruecklageStr"]!r}')
    if chip_keys != expected_keys:
        failures.append(f'{name}: chip order {chip_keys} != {expected_keys}')
    if card_keys != expected_keys:
        failures.append(f'{name}: card order {card_keys} != {expected_keys}')
    if not state['bodyVisible']:
        failures.append(f'{name}: steuer body not visible after opening')

    cards_by_key = {card['key']: card for card in state['cards']}
    chips_by_key = {chip['key']: chip for chip in state['chips']}
    for expected_card in expected_cards:
        key = expected_card['key']
        card = cards_by_key.get(key)
        chip = chips_by_key.get(key)
        if not card:
            continue
        if norm(card['mon']) != norm(expected_card['monStr']):
            failures.append(f'{name}: card {key} mon {card["mon"]!r} != {expected_card["monStr"]!r}')
        if norm(card['year']) != norm(expected_card['yearStr']):
            failures.append(f'{name}: card {key} year {card["year"]!r} != {expected_card["yearStr"]!r}')
        if chip and norm(expected_card['monStr']) not in norm(chip['text']):
            failures.append(f'{name}: chip {key} missing mon {expected_card["monStr"]!r} -> {chip["text"]!r}')
    return failures


def scenario_eu(context):
    cfg = dict(BASE, gewinn=105000)
    page = open_native(context)
    set_control(page, 'kern-in-gewinn', cfg['gewinn'])
    return cfg, read_state(page)


def scenario_eu_toggles(context):
    cfg = dict(BASE, gewinn=105000, soliOn=False, gewStOn=False, kiStSatz=0)
    page = open_native(context)
    set_control(page, 'kern-in-gewinn', cfg['gewinn'])
    set_checked(page, 'kern-in-soli', False)
    set_checked(page, 'kern-in-gewst', False)
    set_checked(page, 'kern-kist-andere', False)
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


def scenario_gmbh_soli_off(context):
    cfg = dict(BASE, mode='gmbh', gewinn=105000, gfGehalt=45000, soliOn=False)
    page = open_native(context)
    click_control(page, 'kern-rf-gmbh')
    set_control(page, 'kern-in-gewinn', cfg['gewinn'])
    set_control(page, 'kern-in-gfgehalt', cfg['gfGehalt'])
    set_checked(page, 'kern-in-soli', False)
    return cfg, read_state(page)


def main():
    failures = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 1800})
        page_errors = []
        context.on('page', lambda page: page.on('pageerror', lambda error: page_errors.append(str(error))))
        scenarios = [
            ('eu-105k', scenario_eu),
            ('eu-toggles-off', scenario_eu_toggles),
            ('umsatz-200-60', scenario_umsatz),
            ('gmbh-105k-gf45k', scenario_gmbh),
            ('gmbh-soli-off', scenario_gmbh_soli_off),
        ]
        for name, fn in scenarios:
            cfg, state = fn(context)
            expected = native_eval([cfg])[0]
            failures.extend(assert_case(name, state, expected))
        if page_errors:
            failures.append(f'page errors: {page_errors[:5]}')
        browser.close()

    if failures:
        print('RESULT-CARDS-ORACLE FAILED')
        for failure in failures:
            print('-', failure)
        sys.exit(1)
    print('RESULT-CARDS-ORACLE OK: chips, cards and total reserve match native projection.')


if __name__ == '__main__':
    main()
