"""Gemeinsamer TOCTOU-/Symlink-/FIFO-gehaerteter Lese-Open fuer lokale Quelldateien.

Drei Aufrufer teilten den sicherheitskritischen Datei-Open zuvor als Copy-Paste:
- ``repositories/tax_package_bundle_repo.py`` (klassifizierte Beleg-Ablage F1)
- ``services/fyrst_source.py`` (Kontoauszug-Quelle C2)
- ``services/breakeven_source.py`` (Fixkosten-Quelle G3)

Eine Kopie der Haertung zu aendern und die anderen zu vergessen war das konkrete Risiko
(P3 #3 Cross-Cutting-Review). Hier ist NUR der sicherheitskritische Kern zentralisiert:
- ``O_NOFOLLOW``: kein Symlink-Follow -> schliesst den Symlink-Swap-Race nach einer Vorpruefung.
- ``O_NONBLOCK``: ein FIFO/Device blockiert den async-Worker nicht (oeffnet sofort statt zu warten).
- ``fstat`` auf den FILE-DESCRIPTOR (nicht by-name): kein TOCTOU zwischen stat und open.
- regulaere-Datei-Pflicht: FIFO/Device/Verzeichnis -> ``SafeLocalReadNotRegular``.

Der Open ist BEWUSST in zwei Schritte getrennt (``open_nofollow_fd`` + ``regular_reader``):
nur so kann jeder Aufrufer die **Open-Phase** (Fehler oft auf eine Domaenen-Exception gemappt)
sauber von der **Post-Open-Phase** (fstat/set_blocking/fdopen - im Originalcode roh propagiert)
abgrenzen. Wuerde ein einziger Helfer alles in EINEM Aufruf machen, fielen Post-Open-Fehler in
das Open-Mapping des Aufrufers (z.B. 500 -> 422) und das nach aussen sichtbare Verhalten waere
NICHT mehr byte-gleich zu den vorherigen drei Kopien.
"""
from __future__ import annotations

import io
import os
import stat

# O_NOFOLLOW haertet gegen Symlink-TOCTOU, O_NONBLOCK gegen FIFO/Device-Blockade des async-Workers.
_OPEN_FLAGS = os.O_RDONLY | os.O_NONBLOCK | getattr(os, 'O_NOFOLLOW', 0)


class SafeLocalReadError(Exception):
    """Basis: lokale Datei konnte nicht sicher gelesen werden."""


class SafeLocalReadNotRegular(SafeLocalReadError):
    """Der geoeffnete fd ist keine regulaere Datei (FIFO/Device/Verzeichnis).

    BEWUSST kein ``OSError``-Subtyp, damit ein Aufrufer ``except OSError`` (generischer
    Lese-/Open-Fehler) sauber von 'kein regulaeres File' trennen kann.
    """


def open_nofollow_fd(path: str) -> int:
    """Sicherer Open (O_RDONLY|O_NONBLOCK|O_NOFOLLOW). Gibt den rohen fd zurueck.

    Open-Fehler werden UNVERAENDERT propagiert (``FileNotFoundError`` oder sonstige ``OSError``,
    z.B. ``ELOOP`` ueber O_NOFOLLOW bei einem Symlink-Ziel) - der Aufrufer mappt sie selbst und
    behaelt so seinen Original-Fehlertext bzw. (im Manifest-Fall) den Original-Klassennamen.
    Nur der Open, damit der Aufrufer die Open- von der Post-Open-Phase trennen kann.
    """
    return os.open(path, _OPEN_FLAGS)


def regular_reader(fd: int) -> tuple[io.BufferedReader, os.stat_result]:
    """Prueft per fstat-on-fd, dass der bereits geoeffnete ``fd`` eine regulaere Datei ist,
    schaltet O_NONBLOCK fuers Lesen wieder ab und gibt (offenes File, fstat) zurueck.

    Der Aufrufer UEBERNIMMT das File-Objekt und MUSS es schliessen (idiomatisch ``with``).
    - Keine regulaere Datei -> ``SafeLocalReadNotRegular`` (fd vorher geschlossen).
    - ``fstat``/``set_blocking``/``fdopen``-Fehler werden UNVERAENDERT propagiert (fd vorher
      geschlossen) - genau wie der frueher kopierte Code, der diese Post-Open-Fehler roh liess.
    """
    try:
        st = os.fstat(fd)
        is_regular = stat.S_ISREG(st.st_mode)
        # O_NONBLOCK war nur fuers gefahrlose Oeffnen noetig; fuers eigentliche Lesen wieder blockierend.
        # (Bei regulaeren Dateien ohne Effekt - aber wir lehnen Nicht-Regulaeres ohnehin ab.)
        os.set_blocking(fd, True)
    except BaseException:
        os.close(fd)
        raise
    if not is_regular:
        os.close(fd)
        raise SafeLocalReadNotRegular('kein regulaeres File')
    try:
        # fdopen uebernimmt den fd: das spaetere ``with`` des Aufrufers schliesst ihn genau einmal.
        return os.fdopen(fd, 'rb'), st
    except BaseException:
        os.close(fd)
        raise
