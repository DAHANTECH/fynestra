#!/usr/bin/env python3
"""
verify-responsive-runtime.py - Responsive/Visual-Smoke fuer den nativen Rechner.

Prueft in der echten Native-UI:
- Desktop, Tablet und Mobile laden ohne Page-Errors
- kein horizontaler Dokument-Overflow in kritischen Rechnerzustaenden
- Kerninputs, Rücklagen, GKV/Zone, Progression, Optimizer und Lexikon bleiben erreichbar

Aufruf:
  python3 apps/web/scripts/verify-responsive-runtime.py [URL]
"""
import sys
from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else 'http://localhost:5180/calculator'

VIEWPORTS = [
    ('desktop', 1440, 1900),
    ('tablet', 900, 1400),
    ('mobile', 390, 1200),
]

CRITICAL_TEST_IDS = [
    'kern-root',
    'kern-settings-grid',
    'kern-in-gewinn',
    'kern-in-ust-manual',
    'kern-ruecklage',
    'kern-gkv-zone-wrapper',
    'kern-kv-panel',
    'kern-zone-panel',
    'prog-chart',
    'prog-in-gewinn',
    'opt-panel',
    'lex-search',
]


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


def overflow_report(page):
    return page.evaluate(
        """
        () => {
          const vw = window.innerWidth
          const docOverflow = Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) - vw
          const offenders = Array.from(document.querySelectorAll('body *'))
            .map((el) => {
              const rect = el.getBoundingClientRect()
              return {
                tag: el.tagName.toLowerCase(),
                testId: el.getAttribute('data-testid') || '',
                cls: typeof el.className === 'string' ? el.className : '',
                left: Math.round(rect.left),
                right: Math.round(rect.right),
                width: Math.round(rect.width),
                text: (el.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 80),
              }
            })
            .filter((item) => item.width > 0 && (item.left < -2 || item.right > vw + 2))
            .slice(0, 12)
          return { vw, docOverflow: Math.round(docOverflow), offenders }
        }
        """
    )


def assert_reachable(page, failures, label, test_id):
    locator = page.locator(f'[data-testid="{test_id}"]').first
    if locator.count() == 0:
        failures.append(f'{label}: missing {test_id}')
        return
    locator.scroll_into_view_if_needed(timeout=5000)
    try:
        locator.wait_for(state='visible', timeout=5000)
    except Exception as error:
        failures.append(f'{label}: {test_id} not visible after scroll: {error}')
        return
    box = locator.bounding_box(timeout=3000)
    if not box or box['width'] <= 0 or box['height'] <= 0:
        failures.append(f'{label}: {test_id} has empty box {box}')


def main():
    failures = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        for label, width, height in VIEWPORTS:
            context = browser.new_context(viewport={'width': width, 'height': height})
            page_errors = []
            context.on('page', lambda page: page.on('pageerror', lambda error: page_errors.append(str(error))))
            page = context.new_page()
            page.goto(URL, wait_until='networkidle')
            page.evaluate("document.body.classList.add('light')")
            page.locator('[data-testid="kern-root"]').wait_for(timeout=6000)
            set_control(page, 'kern-in-gewinn', 105000)
            page.locator('[data-testid="prog-chart"]').scroll_into_view_if_needed(timeout=5000)
            set_control(page, 'prog-in-gewinn', 105000)

            for test_id in CRITICAL_TEST_IDS:
                assert_reachable(page, failures, label, test_id)

            report = overflow_report(page)
            if report['docOverflow'] > 2:
                failures.append(f'{label}: document horizontal overflow {report["docOverflow"]} px -> {report["offenders"][:6]}')
            if page_errors:
                failures.append(f'{label}: page errors {page_errors[:5]}')
            context.close()
        browser.close()

    if failures:
        print('RESPONSIVE-RUNTIME FAILED')
        for failure in failures:
            print('-', failure)
        sys.exit(1)
    print('RESPONSIVE-RUNTIME OK: desktop, tablet and mobile critical calculator areas are reachable without horizontal overflow.')


if __name__ == '__main__':
    main()
