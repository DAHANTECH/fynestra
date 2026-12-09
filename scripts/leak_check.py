#!/usr/bin/env python3
"""Leak-Sperre: findet echte Personen-, Konto- und Steuerdaten in Repo-Dateien.

Aufruf: python3 scripts/leak_check.py [DATEI ...]
Ohne Argumente: alle getrackten und nicht ignorierten Dateien. Exit 1 bei Treffern.

Generische Muster stehen hier. Projektfremde, private Begriffe (Namen, Kunden) gehören in eine
Wortliste AUSSERHALB des Repos: Pfad in FYNESTRA_LEAK_WORDLIST (eine Zeile je Begriff) oder Inhalt
in FYNESTRA_LEAK_WORDS (zeilengetrennt, z.B. als CI-Secret). Ausnahmen: .leak-allow
(Zeilen "pfad:<glob>" oder "wert:<exakter Treffer>").
"""
import fnmatch
import os
import re
import subprocess
import sys

ROOT = subprocess.run(['git', 'rev-parse', '--show-toplevel'], capture_output=True, text=True,
                      check=True).stdout.strip()

BINÄR_VERBOTEN = ('.pdf', '.xlsx', '.xls', '.db', '.sqlite', '.sqlite3', '.eml', '.msg', '.docx')
MUSTER = {
    'iban': re.compile(r'\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b'),
    'ust-idnr': re.compile(r'\b(?:DE\d{9}|ATU\d{8})\b'),
    'steuernummer': re.compile(r'\b\d{2,3}/\d{3}/\d{4,5}\b'),
    'email': re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b'),
    'lokaler-pfad': re.compile(r'(?:/Users/[a-z][\w.-]*|[A-Z]:\\\\Users\\\\\w+)'),
    'drive-id': re.compile(r'(?<![\w-])1[A-Za-z0-9_-]{32}(?![\w-])'),
}
EMAIL_ERLAUBT = re.compile(
    r'@(?:[\w.-]+\.)?(?:example\.(?:com|org|net|de)|example|test|invalid|localhost|'
    r'users\.noreply\.github\.com|fynestra\.local)$', re.I)


def iban_gültig(text):
    s = text.replace(' ', '')
    if not 15 <= len(s) <= 34:
        return False
    r = s[4:] + s[:4]
    try:
        return int(''.join(str(int(c, 36)) for c in r)) % 97 == 1
    except ValueError:
        return False


def lade_allow():
    pfade, werte = [], set()
    p = os.path.join(ROOT, '.leak-allow')
    if os.path.exists(p):
        for zeile in open(p, encoding='utf-8'):
            zeile = zeile.strip()
            if zeile.startswith('pfad:'):
                pfade.append(zeile[5:])
            elif zeile.startswith('wert:'):
                werte.add(zeile[5:])
    return pfade, werte


def lade_wörter():
    text = os.environ.get('FYNESTRA_LEAK_WORDS', '')
    pfad = os.environ.get('FYNESTRA_LEAK_WORDLIST')
    if pfad and os.path.exists(pfad):
        text += '\n' + open(pfad, encoding='utf-8').read()
    wörter = [w.strip() for w in text.splitlines() if w.strip() and not w.startswith('#')]
    return [re.compile(r'(?<![^\W_])' + re.escape(w) + r'(?![^\W_])', re.I) for w in wörter]


def dateien(args):
    # Ordner und Dateien relativ zum Repo; ohne Argumente das ganze Repo.
    rel = [os.path.relpath(os.path.abspath(a), ROOT) for a in args] or ['.']
    out = subprocess.run(['git', 'ls-files', '-co', '--exclude-standard', '--', *rel], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout
    return [f for f in out.splitlines() if f]


def prüfe(rel, allow_pfade, allow_werte, wörter):
    if any(fnmatch.fnmatch(rel, g) for g in allow_pfade):
        return []
    pfad = os.path.join(ROOT, rel)
    if not os.path.isfile(pfad):
        return []
    if rel.lower().endswith(BINÄR_VERBOTEN):
        return [(rel, 0, 'binärdatei', 'Dateityp nicht erlaubt (in .leak-allow freigeben)')]
    roh = open(pfad, 'rb').read()
    if b'\0' in roh[:4096]:
        return []
    funde = []
    lock = rel.endswith(('package-lock.json', '.lock'))
    for nr, zeile in enumerate(roh.decode('utf-8', 'replace').splitlines(), 1):
        for art, rx in MUSTER.items():
            if lock and art == 'drive-id':
                continue
            for m in rx.finditer(zeile):
                wert = m.group(0)
                if wert in allow_werte:
                    continue
                if art == 'iban' and not iban_gültig(wert):
                    continue
                if art == 'email' and EMAIL_ERLAUBT.search(wert):
                    continue
                if art == 'drive-id' and not (re.search('[A-Z]', wert) and re.search('[a-z]', wert)):
                    continue
                funde.append((rel, nr, art, wert))
        for rx in wörter:
            m = rx.search(zeile)
            if m and m.group(0) not in allow_werte:
                funde.append((rel, nr, 'privater-begriff', m.group(0)))
    if any(rx.search(rel) for rx in wörter):
        funde.append((rel, 0, 'privater-begriff', 'im Dateinamen'))
    return funde


def main():
    allow_pfade, allow_werte = lade_allow()
    wörter = lade_wörter()
    funde = []
    for rel in dateien(sys.argv[1:]):
        funde += prüfe(rel, allow_pfade, allow_werte, wörter)
    for rel, nr, art, wert in funde:
        print(f'{rel}:{nr}: {art}: {wert}')
    hinweis = '' if wörter else ' (ohne private Wortliste)'
    print(f'leak_check: {len(funde)} Treffer{hinweis}', file=sys.stderr)
    return 1 if funde else 0


if __name__ == '__main__':
    sys.exit(main())
