#!/usr/bin/env python3
"""
verify-reset-oracle.py - Runtime-Guard fuer "Alles loeschen" im nativen Rechner.

Prueft, dass Reset nach verschiedenen Vorzustaenden keine stale Eingaben oder Ergebnisse
stehen laesst:
- Gewinn-only
- Umsatz-Rechner aktiv
- manuelle USt
- GmbH mit GF-Gehalt
- Wunsch-Netto / Reverse

Aufruf:
  python3 apps/web/scripts/verify-reset-oracle.py [URL]
"""
import sys
from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else 'http://localhost:5180/calculator'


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
    gewinn: info('kern-in-gewinn'),
    monatsgewinn: info('kern-in-monatsgewinn'),
    umsatz: info('kern-in-umsatz'),
    ausgaben: info('kern-in-ausgaben'),
    ust: info('kern-in-ust-manual'),
    gfGehalt: info('kern-in-gfgehalt'),
    nettoTop: info('kern-netto'),
    revHint: info('kern-rev-hint'),
    nettoRevHint: info('kern-netto-revhint'),
    ruecklage: info('kern-ruecklage'),
    kvWrapper: info('kern-gkv-zone-wrapper'),
    kvMon: info('kern-kv-mon'),
    zoneName: info('kern-zone-name'),
    slGewinn: info('kern-sl-gewinn'),
    slUmsatz: info('kern-sl-umsatz'),
    slAusgaben: info('kern-sl-ausgaben'),
    slGfGehalt: info('kern-sl-gfgehalt'),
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


def assert_reset(name, state, *, gmbh=False):
    failures = []
    for key in ('gewinn', 'monatsgewinn', 'umsatz', 'ausgaben', 'ust'):
        item = state[key]
        if not item['exists'] or item['value'] != '':
            failures.append(f'{name}: {key} not empty -> {item}')
    if gmbh and (not state['gfGehalt']['exists'] or state['gfGehalt']['value'] != ''):
        failures.append(f'{name}: gfGehalt not empty -> {state["gfGehalt"]}')
    if state['revHint']['exists'] and state['revHint']['visible']:
        failures.append(f'{name}: reverse hint still visible -> {state["revHint"]}')
    if state['nettoRevHint']['exists'] and state['nettoRevHint']['visible']:
        failures.append(f'{name}: top reverse hint still visible -> {state["nettoRevHint"]}')
    if state['ruecklage']['text'] != '-':
        failures.append(f'{name}: ruecklage stale -> {state["ruecklage"]}')
    if not state['kvWrapper']['visible']:
        failures.append(f'{name}: GKV/Zone wrapper hidden -> {state["kvWrapper"]}')
    if state['kvMon']['text'] != '275 €/Mon':
        failures.append(f'{name}: KV baseline mismatch -> {state["kvMon"]}')
    if state['zoneName']['text'] != 'Grundfreibetrag (steuerfrei)':
        failures.append(f'{name}: zone baseline mismatch -> {state["zoneName"]}')
    for key in ('slGewinn', 'slUmsatz', 'slAusgaben'):
        if state[key]['exists'] and state[key]['value'] != '0':
            failures.append(f'{name}: {key} not reset -> {state[key]}')
    if gmbh and state['slGfGehalt']['exists'] and state['slGfGehalt']['value'] != '0':
        failures.append(f'{name}: slGfGehalt not reset -> {state["slGfGehalt"]}')
    return failures


def run_case(context, name, setup, *, gmbh=False):
    page = open_native(context)
    setup(page)
    click_control(page, 'kern-reset')
    return assert_reset(name, read_state(page), gmbh=gmbh)


def main():
    failures = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 1800})
        page_errors = []
        context.on('page', lambda page: page.on('pageerror', lambda error: page_errors.append(str(error))))

        failures.extend(run_case(context, 'gewinn-only', lambda page: set_control(page, 'kern-in-gewinn', 105000)))
        failures.extend(run_case(context, 'umsatz-active', lambda page: (
            set_control(page, 'kern-in-umsatz', 200000),
            set_control(page, 'kern-in-ausgaben', 60000),
        )))
        failures.extend(run_case(context, 'manual-ust', lambda page: (
            set_control(page, 'kern-in-gewinn', 105000),
            set_control(page, 'kern-in-ust-manual', 1250),
        )))
        failures.extend(run_case(context, 'gmbh', lambda page: (
            click_control(page, 'kern-rf-gmbh'),
            set_control(page, 'kern-in-gewinn', 105000),
            set_control(page, 'kern-in-gfgehalt', 45000),
        ), gmbh=True))
        failures.extend(run_case(context, 'wunsch-netto', lambda page: set_control(page, 'kern-netto', 5000)))

        if page_errors:
            failures.append(f'page errors: {page_errors[:5]}')
        browser.close()

    if failures:
        print('RESET-ORACLE FAILED')
        for failure in failures:
            print('-', failure)
        sys.exit(1)
    print('RESET-ORACLE OK: reset clears amount inputs, sliders and derived results without hiding GKV/Zone.')


if __name__ == '__main__':
    main()
