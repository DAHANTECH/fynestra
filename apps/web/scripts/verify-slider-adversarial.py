#!/usr/bin/env python3
"""
verify-slider-adversarial.py - Runtime-Guard fuer native Rechner-Slider.

Vergleicht direkte Eingabe gegen Slider-Eingabe im nativen Rechner und prueft, dass
Pflichtfelder sichtbar bleiben:
- USt-Ruecklage / Monat
- Gesamtruecklage
- GKV & Steuerzone
- KV- und Steuerzonen-Panels

Aufruf:
  python3 apps/web/scripts/verify-slider-adversarial.py [URL]
"""
import json
import sys
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

URL = sys.argv[1] if len(sys.argv) > 1 else 'http://localhost:5180/calculator'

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
      disabled: !!element.disabled,
    }
  }
  return {
    umsatz: info('kern-in-umsatz'),
    ausgaben: info('kern-in-ausgaben'),
    gewinn: info('kern-in-gewinn'),
    monatsgewinn: info('kern-in-monatsgewinn'),
    ust: info('kern-in-ust-manual'),
    gfGehalt: info('kern-in-gfgehalt'),
    ruecklage: info('kern-ruecklage'),
    kvWrapper: info('kern-gkv-zone-wrapper'),
    kvStrip: info('kern-gkv-zone-strip'),
    kvPanel: info('kern-kv-panel'),
    zonePanel: info('kern-zone-panel'),
    kvMon: info('kern-kv-mon'),
    zoneName: info('kern-zone-name'),
    zoneEff: info('kern-zone-eff'),
    zoneGrenz: info('kern-zone-grenz'),
  }
}
"""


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


def read_state(page):
    return page.evaluate(READ_SCRIPT)


def assert_visible(state, scenario, test_ids):
    failures = []
    for test_id in test_ids:
        item = state[test_id]
        if not item['exists'] or not item['visible']:
            failures.append(f'{scenario}: {test_id} not visible/existing -> {item}')
    if state['ruecklage']['text'] in ('', '-'):
        failures.append(f'{scenario}: ruecklage empty -> {state["ruecklage"]}')
    if state['ust']['value'] == '':
        failures.append(f'{scenario}: ust value empty -> {state["ust"]}')
    if state['zoneName']['text'] in ('', 'Noch keine Steuerzone'):
        failures.append(f'{scenario}: zone missing -> {state["zoneName"]}')
    return failures


def comparable(state):
    keys = [
        'umsatz', 'ausgaben', 'gewinn', 'monatsgewinn', 'ust', 'gfGehalt',
        'ruecklage', 'kvMon', 'zoneName', 'zoneEff', 'zoneGrenz',
    ]
    return {
        key: {'text': state[key]['text'], 'value': state[key]['value'], 'disabled': state[key].get('disabled', False)}
        for key in keys
        if state[key]['exists']
    }


def compare_states(name, direct, slider):
    direct_cmp = comparable(direct)
    slider_cmp = comparable(slider)
    if direct_cmp != slider_cmp:
        return [f'{name}: direct != slider\\nDIRECT {json.dumps(direct_cmp, ensure_ascii=False, sort_keys=True)}\\nSLIDER {json.dumps(slider_cmp, ensure_ascii=False, sort_keys=True)}']
    return []


def open_native(context):
    page = context.new_page()
    page.goto(URL, wait_until='networkidle')
    page.evaluate("document.body.classList.add('light')")
    page.locator('[data-testid="kern-root"]').wait_for(timeout=6000)
    return page


def scenario_direct_gewinn(context):
    page = open_native(context)
    set_control(page, 'kern-in-gewinn', 105000)
    return read_state(page)


def scenario_slider_gewinn(context):
    page = open_native(context)
    set_control(page, 'kern-sl-gewinn', 105000)
    return read_state(page)


def scenario_direct_umsatz(context):
    page = open_native(context)
    set_control(page, 'kern-in-umsatz', 200000)
    set_control(page, 'kern-in-ausgaben', 60000)
    return read_state(page)


def scenario_slider_umsatz(context):
    page = open_native(context)
    set_control(page, 'kern-sl-umsatz', 200000)
    set_control(page, 'kern-sl-ausgaben', 60000)
    return read_state(page)


def scenario_direct_gmbh(context):
    page = open_native(context)
    click_control(page, 'kern-rf-gmbh')
    set_control(page, 'kern-in-gewinn', 105000)
    set_control(page, 'kern-in-gfgehalt', 45000)
    return read_state(page)


def scenario_slider_gmbh(context):
    page = open_native(context)
    click_control(page, 'kern-rf-gmbh')
    set_control(page, 'kern-in-gewinn', 105000)
    set_control(page, 'kern-sl-gfgehalt', 45000)
    return read_state(page)


def main():
    failures = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 1800})
        page_errors = []
        context.on('page', lambda page: page.on('pageerror', lambda error: page_errors.append(str(error))))
        try:
            cases = [
                ('gewinn', scenario_direct_gewinn(context), scenario_slider_gewinn(context)),
                ('umsatz', scenario_direct_umsatz(context), scenario_slider_umsatz(context)),
                ('gmbh-gf', scenario_direct_gmbh(context), scenario_slider_gmbh(context)),
            ]
        except PlaywrightTimeoutError as error:
            failures.append(f'timeout: {error}')
            cases = []
        for name, direct_state, slider_state in cases:
            visible_keys = ['kvWrapper', 'kvStrip', 'kvPanel', 'zonePanel', 'ust', 'ruecklage']
            failures.extend(assert_visible(direct_state, f'{name} direct', visible_keys))
            failures.extend(assert_visible(slider_state, f'{name} slider', visible_keys))
            failures.extend(compare_states(name, direct_state, slider_state))
        if page_errors:
            failures.append(f'page errors: {page_errors[:5]}')
        browser.close()

    if failures:
        print('SLIDER-ADVERSARIAL FAILED')
        for failure in failures:
            print('-', failure)
        sys.exit(1)
    print('SLIDER-ADVERSARIAL OK: direct input and slider input match; required fields stay visible.')


if __name__ == '__main__':
    main()
