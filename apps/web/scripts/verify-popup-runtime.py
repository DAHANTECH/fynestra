#!/usr/bin/env python3
"""
verify-popup-runtime.py - Runtime-Guard fuer native Rechner-Erklaerpopups.

Prueft in der echten Native-UI:
- alle POPUP_DATA-Keys sind in erreichbaren UI-Zustaenden anklickbar
- jeder Klick oeffnet genau ein Dialog-Popup mit Inhalt
- ESC schliesst das Popup wieder
- keine Page-Errors waehrend der Popup-Interaktionen

Aufruf:
  python3 apps/web/scripts/verify-popup-runtime.py [URL]
"""
import os
import re
import sys
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

URL = sys.argv[1] if len(sys.argv) > 1 else 'http://localhost:5180/calculator'
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
POPUP_DATA = os.path.join(ROOT, 'apps', 'web', 'src', 'pages', 'calculator', 'popupData.ts')


def expected_popup_keys():
    source = open(POPUP_DATA, encoding='utf-8').read()
    block = source.split('export const POPUP_DATA = {', 1)[1].split('} satisfies Record', 1)[0]
    keys = set()
    for match in re.finditer(r'^\s*(?:"([^"]+)"|([a-zA-Z][a-zA-Z0-9-]*))\s*:\s*{', block, re.MULTILINE):
        keys.add(match.group(1) or match.group(2))
    return keys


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


def click_if_present(page, test_id):
    locator = page.locator(f'[data-testid="{test_id}"]')
    if locator.count() > 0 and locator.first.is_visible(timeout=1000):
        locator.first.click(timeout=3000)
        page.wait_for_timeout(120)
        return True
    return False


def open_native(context):
    page = context.new_page()
    page.goto(URL, wait_until='networkidle')
    page.evaluate("document.body.classList.add('light')")
    page.locator('[data-testid="kern-root"]').wait_for(timeout=6000)
    return page


def open_all_visible_popups(page, label, opened_keys, failures):
    # Scroll von oben nach unten und klicke jeweils den stabilen ersten noch ungeprueften Button.
    seen_buttons = set()
    for _ in range(80):
        button_count = page.locator('button.fyn-info-btn').count()
        candidate_index = None
        candidate_box = None
        for index in range(button_count):
            button = page.locator('button.fyn-info-btn').nth(index)
            try:
                if not button.is_visible(timeout=250):
                    continue
                box = button.bounding_box(timeout=500)
            except PlaywrightTimeoutError:
                continue
            if not box:
                continue
            key = f'{round(box["x"])}:{round(box["y"])}:{round(box["width"])}:{round(box["height"])}'
            if key in seen_buttons:
                continue
            candidate_index = index
            candidate_box = key
            break
        if candidate_index is None:
            break

        button = page.locator('button.fyn-info-btn').nth(candidate_index)
        seen_buttons.add(candidate_box)
        try:
            button.scroll_into_view_if_needed(timeout=2000)
            page.wait_for_timeout(40)
            button.click(timeout=3000)
            dialog = page.locator('[data-testid^="info-popup-"]').first
            dialog.wait_for(state='visible', timeout=3000)
            popup_test_id = dialog.get_attribute('data-testid') or ''
            popup_key = popup_test_id.replace('info-popup-', '')
            title = dialog.get_attribute('aria-label') or ''
            text = ' '.join((dialog.text_content(timeout=2000) or '').split())
            if not popup_key:
                failures.append(f'{label}: popup without key from {popup_test_id!r}')
            elif len(text) < 30:
                failures.append(f'{label}: popup {popup_key} has too little content -> {text!r}')
            elif not title:
                failures.append(f'{label}: popup {popup_key} has no aria-label')
            else:
                opened_keys.add(popup_key)
            page.keyboard.press('Escape')
            dialog.wait_for(state='detached', timeout=3000)
        except Exception as error:
            failures.append(f'{label}: failed to open info button #{candidate_index}: {error}')
            try:
                page.keyboard.press('Escape')
            except Exception:
                pass


def prepare_common_state(page):
    set_control(page, 'kern-in-umsatz', 200000)
    set_control(page, 'kern-in-ausgaben', 60000)
    click_if_present(page, 'kern-steuer-pill')


def prepare_gmbh_state(page):
    click_if_present(page, 'kern-rf-gmbh')
    set_control(page, 'kern-in-gewinn', 105000)
    set_control(page, 'kern-in-gfgehalt', 45000)
    click_if_present(page, 'kern-steuer-pill')


def main():
    expected = expected_popup_keys()
    opened_keys = set()
    failures = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 1900})
        page_errors = []
        context.on('page', lambda page: page.on('pageerror', lambda error: page_errors.append(str(error))))

        page = open_native(context)
        prepare_common_state(page)
        open_all_visible_popups(page, 'eu-umsatz-state', opened_keys, failures)

        page = open_native(context)
        prepare_gmbh_state(page)
        open_all_visible_popups(page, 'gmbh-state', opened_keys, failures)

        if page_errors:
            failures.append(f'page errors: {page_errors[:5]}')
        browser.close()

    missing = sorted(expected - opened_keys)
    extra = sorted(opened_keys - expected)
    if missing:
        failures.append(f'missing reachable popups: {missing}')
    if extra:
        failures.append(f'unknown popup keys opened: {extra}')

    if failures:
        print('POPUP-RUNTIME FAILED')
        print(f'opened {len(opened_keys)}/{len(expected)}: {sorted(opened_keys)}')
        for failure in failures:
            print('-', failure)
        sys.exit(1)

    print(f'POPUP-RUNTIME OK: opened all {len(opened_keys)}/{len(expected)} calculator popups.')


if __name__ == '__main__':
    main()
