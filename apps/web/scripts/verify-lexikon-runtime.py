#!/usr/bin/env python3
"""
verify-lexikon-runtime.py - Runtime-Guard fuer Lexikon und Content im Rechner.

Prueft in der echten Native-UI:
- Suche und Kategorie-Filter reagieren
- die drei Popup-Links mit data-lex oeffnen den passenden Lexikon-Eintrag
- Eigenständige Erläuterungen sind vorhanden, entfernte PDF-Verweise fehlen
- keine Page-Errors waehrend der Lexikon-Interaktionen

Aufruf:
  python3 apps/web/scripts/verify-lexikon-runtime.py [URL]
"""
import sys
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

URL = sys.argv[1] if len(sys.argv) > 1 else 'http://localhost:5180/calculator'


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
    page.wait_for_timeout(100)


def click_if_present(page, test_id):
    locator = page.locator(f'[data-testid="{test_id}"]')
    if locator.count() > 0 and locator.first.is_visible(timeout=1000):
        locator.first.click(timeout=3000)
        page.wait_for_timeout(100)


def open_native(context):
    page = context.new_page()
    page.goto(URL, wait_until='networkidle')
    page.evaluate("document.body.classList.add('light')")
    page.locator('[data-testid="kern-root"]').wait_for(timeout=6000)
    return page


def open_popup_by_key(page, popup_key):
    seen = set()
    for _ in range(80):
        count = page.locator('button.fyn-info-btn').count()
        progressed = False
        for index in range(count):
            button = page.locator('button.fyn-info-btn').nth(index)
            try:
                if not button.is_visible(timeout=250):
                    continue
                box = button.bounding_box(timeout=500)
            except PlaywrightTimeoutError:
                continue
            if not box:
                continue
            marker = f'{round(box["x"])}:{round(box["y"])}:{round(box["width"])}:{round(box["height"])}'
            if marker in seen:
                continue
            seen.add(marker)
            progressed = True
            button.scroll_into_view_if_needed(timeout=3000)
            page.wait_for_timeout(30)
            button.click(timeout=3000)
            dialog = page.locator('[data-testid^="info-popup-"]').first
            dialog.wait_for(state='visible', timeout=3000)
            current = (dialog.get_attribute('data-testid') or '').replace('info-popup-', '')
            if current == popup_key:
                return dialog
            page.keyboard.press('Escape')
            dialog.wait_for(state='detached', timeout=3000)
            break
        if not progressed:
            break
    raise AssertionError(f'popup {popup_key} not reachable')


def assert_lex_open(page, lex_id):
    entry = page.locator(f'#lex-{lex_id}')
    entry.wait_for(state='visible', timeout=5000)
    page.wait_for_function(
        """
        (id) => {
          const entry = document.getElementById(`lex-${id}`)
          if (!entry || !entry.classList.contains('open')) return false
          const body = entry.querySelector('.lex-entry-body')
          if (!body) return false
          const style = getComputedStyle(body)
          const rect = body.getBoundingClientRect()
          return style.display !== 'none' && rect.height > 0 && (body.textContent || '').trim().length > 50
        }
        """,
        arg=lex_id,
        timeout=5000,
    )


def setup_for_popup(page, popup_key):
    if popup_key == 'steuerTipps-sweetspot':
        click_if_present(page, 'kern-rf-gmbh')
        set_control(page, 'kern-in-gewinn', 105000)
        set_control(page, 'kern-in-gfgehalt', 45000)
    else:
        set_control(page, 'kern-in-gewinn', 105000)


def verify_popup_link(context, popup_key, lex_id, failures):
    page = open_native(context)
    setup_for_popup(page, popup_key)
    try:
        dialog = open_popup_by_key(page, popup_key)
        link = dialog.locator(f'a[data-lex="{lex_id}"]')
        link.wait_for(state='visible', timeout=3000)
        link.click(timeout=3000)
        assert_lex_open(page, lex_id)
    except Exception as error:
        failures.append(f'{popup_key} -> lex-{lex_id}: {error}')


def main():
    failures = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 1900})
        page_errors = []
        context.on('page', lambda page: page.on('pageerror', lambda error: page_errors.append(str(error))))

        # Lexikon-Basis: Suche, Filter, statische Content-Bereiche.
        page = open_native(context)
        page.locator('[data-testid="lex-search"]').scroll_into_view_if_needed(timeout=5000)
        set_control(page, 'lex-search', 'Thesaurierung')
        count_text = norm(page.locator('[data-testid="lex-count"]').text_content(timeout=3000))
        if 'Einträge gefunden' not in count_text or count_text.startswith('0 '):
            failures.append(f'search: unexpected count {count_text!r}')
        page.locator('[data-testid="lex-cat-gmbh"]').click(timeout=3000)
        page.wait_for_timeout(100)
        filtered_count = norm(page.locator('[data-testid="lex-count"]').text_content(timeout=3000))
        if 'Einträge gefunden' not in filtered_count:
            failures.append(f'category filter: unexpected count {filtered_count!r}')

        if page.locator('.lex-entry').count() != 12:
            failures.append('lexicon: expected 12 independent explanations')
        if page.locator('.lex a[href*=".pdf"]').count() != 0:
            failures.append('lexicon: unexpected PDF reference')

        for popup_key, lex_id in [
            ('steuerTipps-sweetspot', 'steuerTipps'),
            ('bilanzpflicht-141ao', 'bilanz'),
            ('thesaurierung-34a', '34a'),
        ]:
            verify_popup_link(context, popup_key, lex_id, failures)

        if page_errors:
            failures.append(f'page errors: {page_errors[:5]}')
        browser.close()

    if failures:
        print('LEXIKON-RUNTIME FAILED')
        for failure in failures:
            print('-', failure)
        sys.exit(1)
    print('LEXIKON-RUNTIME OK: search/filter, data-lex jumps and content areas are reachable.')


if __name__ == '__main__':
    main()
