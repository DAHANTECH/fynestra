#!/usr/bin/env python3
"""
verify-prog-opt-runtime.py - Runtime-Guard fuer Progression und Steuer-Optimizer.

Prueft in der echten Native-UI:
- Progression rendert EU-, GmbH- und Vergleichsmodus stabil
- Result-Panels, Dots/Kurven und Vergleichs-Info sind sichtbar
- Optimizer rendert Diagnose und Ausgaben-Szenario stabil
- keine Page-Errors bei Moduswechseln und Eingaben

Die exakten Fachwerte werden von den bestehenden Differential-Skripten gegen das Original bewiesen.
Dieser Guard sichert das gerenderte React-UI gegen Render-/Visibility-Regressionen ab.

Aufruf:
  python3 apps/web/scripts/verify-prog-opt-runtime.py [URL]
"""
import sys
from playwright.sync_api import sync_playwright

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


def click_control(page, test_id):
    page.locator(f'[data-testid="{test_id}"]').click(timeout=5000)
    page.wait_for_timeout(120)


def visible_text(page, test_id):
    locator = page.locator(f'[data-testid="{test_id}"]')
    if locator.count() == 0:
        return None
    locator.first.wait_for(state='visible', timeout=5000)
    return norm(locator.first.text_content(timeout=3000))


def assert_visible(page, failures, label, test_id, contains=None):
    text = visible_text(page, test_id)
    if text is None:
        failures.append(f'{label}: missing {test_id}')
        return ''
    if not text:
        failures.append(f'{label}: empty {test_id}')
    if contains and contains not in text:
        failures.append(f'{label}: {test_id} {text!r} does not contain {contains!r}')
    return text


def main():
    failures = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 1900})
        page_errors = []
        context.on('page', lambda page: page.on('pageerror', lambda error: page_errors.append(str(error))))
        page = context.new_page()
        page.goto(URL, wait_until='networkidle')
        page.evaluate("document.body.classList.add('light')")
        page.locator('[data-testid="kern-root"]').wait_for(timeout=6000)

        # Kerngewinn macht Optimizer sichtbar; Progression hat zusaetzlich eigenen lokalen Gewinn.
        set_control(page, 'kern-in-gewinn', 105000)
        page.locator('[data-testid="prog-chart"]').scroll_into_view_if_needed(timeout=5000)
        set_control(page, 'prog-in-gewinn', 105000)

        # EU-Modus.
        assert_visible(page, failures, 'eu', 'prog-res-title', 'Jahresgewinn')
        for test_id in ['prog-res-row-est', 'prog-res-row-gesamt', 'prog-res-row-netto', 'prog-top-label-eff', 'prog-top-label-grenz']:
            assert_visible(page, failures, 'eu', test_id)
        if page.locator('[data-testid="prog-grenz-curve"]').count() == 0:
            failures.append('eu: missing prog-grenz-curve')

        # GmbH-Modus.
        click_control(page, 'prog-mode-gmbh')
        assert_visible(page, failures, 'gmbh', 'prog-res-title', 'GmbH')
        assert_visible(page, failures, 'gmbh', 'prog-res-grid-gmbh')
        assert_visible(page, failures, 'gmbh', 'prog-gmbh-info')
        if page.locator('[data-testid="prog-gmbh-curve"]').count() == 0:
            failures.append('gmbh: missing prog-gmbh-curve')
        if page.locator('[data-testid="prog-gmbh-dot"]').count() == 0:
            failures.append('gmbh: missing prog-gmbh-dot')

        # Vergleichsmodus inkl. eigenes Info-Popup.
        click_control(page, 'prog-mode-compare')
        assert_visible(page, failures, 'compare', 'prog-res-title', 'Jahresgewinn')
        assert_visible(page, failures, 'compare', 'prog-res-grid-compare')
        assert_visible(page, failures, 'compare', 'prog-compare-info')
        click_control(page, 'prog-compare-info-btn')
        assert_visible(page, failures, 'compare', 'prog-compare-popup', 'Vollausschüttung')

        # Optimizer: Diagnose + Szenario + Quickbuttons.
        page.locator('[data-testid="opt-panel"]').scroll_into_view_if_needed(timeout=5000)
        assert_visible(page, failures, 'optimizer', 'opt-panel', 'Steuer-Optimizer')
        for test_id in ['opt-tip-grenz', 'opt-tip-threshold', 'opt-tip-tenk']:
            assert_visible(page, failures, 'optimizer', test_id)
        set_control(page, 'opt-scenario-input', 20000)
        for test_id in [
            'opt-scenario-row-ausgabe',
            'opt-scenario-row-ersparnis',
            'opt-scenario-row-nettokosten',
            'opt-scenario-row-neuergewinn',
            'opt-scenario-highlight',
        ]:
            assert_visible(page, failures, 'optimizer', test_id)
        before = visible_text(page, 'opt-scenario-highlight')
        click_control(page, 'opt-quick-5000')
        after = visible_text(page, 'opt-scenario-highlight')
        if before == after:
            failures.append('optimizer: quick button did not update scenario highlight')

        if page_errors:
            failures.append(f'page errors: {page_errors[:5]}')
        browser.close()

    if failures:
        print('PROG-OPT-RUNTIME FAILED')
        for failure in failures:
            print('-', failure)
        sys.exit(1)
    print('PROG-OPT-RUNTIME OK: Progression modes and optimizer UI stay visible and interactive.')


if __name__ == '__main__':
    main()
