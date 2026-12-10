# Verschlüsselte Datensicherung

Die CLI sichert den gesamten `FYNESTRA_DATA_DIR`, erstellt für jede SQLite-Datei
konsistente Schnappschüsse, verschlüsselt das Archiv und lädt es über MEGAcmd hoch.
Die Wiederherstellungsprobe läuft in einem getrennten, zunächst leeren Prüfort.
Es werden keine neuen Python-Abhängigkeiten benötigt.

## Sicherung in der App

**Die API hat keine Anmeldung. Jeder lokale Prozess kann eine Wiederherstellung
vormerken. Deshalb nur auf dem eigenen Rechner betreiben und nicht öffentlich
erreichbar machen.** Die Herkunftsprüfung erlaubt lokale Adressen; sie ersetzt
keine Anmeldung.

Die API für einen Knopf „Sicherung herunterladen“ ist vorhanden; die Anbindung eines
Knopfs in der Oberfläche gehört nicht zu dieser Backend-Erweiterung. Der Ablauf:
ein Passwort mit mindestens 12 Zeichen wählen und die heruntergeladene `.fbk`-Datei
aufbewahren. **Passwort weg = Sicherung wertlos.** Es gibt keinen Ersatzschlüssel
und keine Passwortwiederherstellung. Ein langes, zufälliges Passwort getrennt von
der Datei aufbewahren. Export und Probe-Entschlüsselung benötigen keine Schlüsselablage.

Beim Einspielen werden Datei und Passwort an die API gesendet. Die App entschlüsselt
und prüft Dateihashes, SQLite-Integrität, Tabellenzeilen und Schema im privaten
Datenunterordner `.wiederherstellung/`. Der Bericht nennt Erstellungszeit, Umgebung,
Commit, Schema sowie Datei-, Tabellen- und Zeilenzahlen der Hauptdatenbank. Nur ein
erfolgreich geprüfter Stand kann ausdrücklich vorgemerkt werden. Eine fremde Umgebung
oder ein abweichender Hauptdatenbankpfad benötigt zusätzlich
`andere_umgebung_erlauben: true`. Diese Erlaubnis wird gespeichert; beim Start
wird die Umgebung erneut geprüft. Eine Schema-Version oberhalb der höchsten
Migration im Code erfordert beim Vormerken zusätzlich `neueres_schema_erlauben: true`
(Standard `false`). Die Vormerkung verändert keine Live-Daten.

**Der Ersatz erfolgt beim nächsten Start der App, vor dem Öffnen der Datenbank.**
Dabei werden Manifest und Daten vollständig erneut geprüft. Die bisherigen Daten
bleiben unter `.vor-wiederherstellung-JJJJMMTT-HHMMSS/` im Datenordner erhalten,
zusammen mit `WIEDERHERSTELLUNG.json`. Der Datenordner selbst wird nicht umbenannt;
damit funktioniert der Ersatz auch auf einem eingehängten Docker-Volume. Bei einem
abfangbaren Fehler werden die Verschiebungen zurückgerollt und
`.wiederherstellung/FEHLGESCHLAGEN.json` meldet den Fehler. Ein harter Prozessabbruch
(SIGKILL, Stromausfall) ist davon nicht abgedeckt. Bei einem zusätzlich fehlgeschlagenen
Rückrollen wird der App-Start mit einer Fehlermeldung abgebrochen, die den
Altordner nennt. Die erhaltenen Altstände müssen vor einem weiteren Start geprüft werden.

Die Vormerkung lässt sich vor dem Neustart verwerfen. Ein neuer Upload ist erst danach
zulässig. Frühere Altstände werden nicht automatisch gelöscht. `.wiederherstellung`
und alle obersten Einträge mit Präfix `.vor-wiederherstellung-` sind von neuen
Sicherungen und deren Manifest ausgeschlossen.

Endpunkte stehen in [API.md](API.md#datensicherung). Es läuft höchstens eine
Sicherungsoperation je API-Prozess gleichzeitig. Exporte liegen bis zum Ausliefern
in einem privaten temporären Ordner und werden danach entfernt. Vor Export und
Einspielprüfung werden eigene, markierte Exportreste älter als eine Stunde
bereinigt; laufende, gesperrte Exporte bleiben erhalten. Die Statusabfrage
bleibt auch während einer Sicherungsoperation verfügbar.
`FYNESTRA_BACKUP_WORK_DIR` legt das Elternverzeichnis fest;
`FYNESTRA_BACKUP_UPLOAD_MAX_MB` begrenzt Uploads, Standard 4096 MiB.
`FYNESTRA_BACKUP_UNPACK_MAX_MB` begrenzt die entpackte Gesamtgröße auf standardmäßig
20480 MiB. Vor dem Entpacken muss freier Speicher für die Summe aller
Archivmitgliedsgrößen zuzüglich 10 Prozent Reserve vorhanden sein.
Der Datenordner muss bereits existieren, bevor ein Arbeitsbereich angelegt wird.

## Einrichtung

Befehle aus `apps/api` mit dessen Python-Umgebung ausführen:

```sh
.venv/bin/python scripts/datensicherung.py --help
```

Für entfernte Befehle muss MEGAcmd installiert und bereits angemeldet sein.
Anmeldung und Kontoverwaltung erfolgen außerhalb dieser CLI. Uploads und
Downloads haben ein Zeitlimit von 3600 Sekunden, andere MEGAcmd-Aufrufe und
Schlüsselbundzugriffe von 120 Sekunden; Zeitüberschreitungen sind Fehler. Die
[MEGAcmd-Anleitung](https://github.com/meganz/MEGAcmd/blob/master/UserGuide.md)
beschreibt die Installation. `mega-put -c` erhält einen Zielordner; die CLI
stellt den gewünschten Uploadnamen lokal bereit.

| Umgebungsvariable | Bedeutung |
| --- | --- |
| `FYNESTRA_DATA_DIR` | Bestehender Datenordner |
| `APP_ENV` | `dev`, `demo` oder `live`; bestimmt die Hauptdatenbank |
| `FYNESTRA_BACKUP_REMOTE_DIR` | Absoluter MEGA-Zielpfad; selbst festlegen, kein Standardwert |
| `FYNESTRA_BACKUP_WORK_DIR` | Optionales Elternverzeichnis privater Arbeitsordner, Standard System-Temp-Verzeichnis |
| `FYNESTRA_BACKUP_KEY` | `keychain:<dienstname>` oder `file:<pfad>` |
| `FYNESTRA_BACKUP_KEEP_DAILY` | Anzahl jüngster belegter Tage, Standard 30 |
| `FYNESTRA_BACKUP_KEEP_MONTHLY` | Anzahl jüngster belegter Monate, Standard 12 |
| `FYNESTRA_MEGACMD_DIR` | Optionaler Ordner der `mega-*`-Programme |
| `FYNESTRA_APP_COMMIT` | Ersatz für den Commit, wenn Git ihn nicht ermitteln kann |

Ohne Schlüsselkonfiguration verwendet macOS `keychain:fynestra-datensicherung`.
Auf anderen Systemen muss die Ablage ausdrücklich konfiguriert werden. Der
Pfad einer Schlüsseldatei muss nach Auflösen von `~` absolut sein; ihr
Elternordner muss existieren. Dateien werden exklusiv mit
0600 angelegt; vorhandene Schlüssel werden niemals überschrieben. Der
Schlüsselbund erhält Geheimnisse über stdin, nicht als Prozessargument.

```sh
.venv/bin/python scripts/datensicherung.py schluessel-anlegen
.venv/bin/python scripts/datensicherung.py schluessel-nach-ziel
```

Der erste Befehl zeigt nur den Fingerabdruck. Der zweite legt im Unterordner
`schluessel/` die Datei `fynestra-datensicherung-schluessel_<fingerabdruck>.txt`
an. Eine vorhandene Kopie bleibt unverändert. Die Datei enthält eine Kopfzeile
`FYNESTRA-Datensicherungsschluessel v1` und anschließend den Base64-Schlüssel.
Temporäre Schlüsseldateien liegen in einem privaten Ordner und werden auch bei
Uploadfehlern entfernt. `sichern` und `schluessel-nach-ziel` erzeugen dafür
jeweils einen neuen Ordner mit Rechten 0700 unter `tempfile.gettempdir()`.
`--arbeitsordner` oder `FYNESTRA_BACKUP_WORK_DIR` überschreibt dessen
Elternverzeichnis; es muss bereits existieren. Der Standard verwendet weder
das aktuelle Arbeitsverzeichnis noch den Elternordner des Datenordners.
SIGTERM und SIGHUP lösen einen geordneten Abbruch mit Exit 2 und Bereinigung aus.
Beim Start von `sichern` und `schluessel-nach-ziel` werden über eine Stunde alte, eigene markierte
Arbeitsordner gemeldet und entfernt; gesperrte laufende Sicherungen bleiben erhalten. Eine weitere geschützte Schlüsselkopie unabhängig vom
MEGA-Konto aufbewahren.

## Befehle

Die Platzhalter in den folgenden Beispielen durch selbst gewählte Pfade ersetzen.
Gemeinsame Optionen nach dem Unterbefehl: `--data-dir`, `--env`, und, soweit
benötigt, `--ziel` und `--schluessel`. Sie überschreiben die Einstellungen.

```sh
.venv/bin/python scripts/datensicherung.py sichern
.venv/bin/python scripts/datensicherung.py sichern --ohne-aufraeumen
.venv/bin/python scripts/datensicherung.py sichern --nur-lokal /PFAD/ZUM/EXPORT
.venv/bin/python scripts/datensicherung.py liste
.venv/bin/python scripts/datensicherung.py aufraeumen
.venv/bin/python scripts/datensicherung.py aufraeumen --ausfuehren
```

`sichern` vergleicht nach einer Probe-Entschlüsselung den SHA-256 des tar.gz.
Erst danach wird `<name>.fbk.teil` hochgeladen, dessen entfernte Größe geprüft
und die Datei zu `<name>.fbk` umbenannt. Aufbewahrung folgt erst nach diesem
Schritt. Der Bericht nennt Größe, Dateianzahl, Schema-Version, Zeilenanzahl der
Hauptdatenbank (einschließlich `_migrations`), Fingerabdruck und übersprungene
Dateien. Ein zweiter Lauf innerhalb derselben Sekunde überschreibt keine
vorhandene Sicherung. `--nur-lokal` schreibt zuerst eine `.teil`-Datei und
benennt sie erst nach vollständigem Schreiben um. Scheitert die Aufbewahrung
nach erfolgreichem Upload, enthält das Ergebnis `aufraeumen_fehler`; der Exit-Code
bleibt 0. Die Aufbewahrung dann gesondert prüfen und erneut ausführen. Läufe für dasselbe Ziel nacheinander ausführen.

Die Dateinamen lauten `fynestra-sicherung_<env>_JJJJ-MM-TT_HHMMSS.fbk`, jeweils UTC,
mit `env` aus `live`, `demo` oder `dev`. Namen ohne Umgebung gelten nicht als Sicherung.
`liste` zeigt alle Umgebungen chronologisch; `pruefen --stand neueste` verwendet
nur die aktuelle Umgebung (`--env` beziehungsweise `APP_ENV`).
Die Regel gilt **je Umgebung getrennt** und behält die neueste Sicherung der 30 jüngsten Tage **mit Sicherungen**
und der 12 jüngsten Monate **mit Sicherungen**. Die Vereinigungsmenge bleibt
erhalten, die neueste Sicherung jeder Umgebung immer. `--taeglich` / `--keep-daily`
und `--monatlich` / `--keep-monthly` überschreiben die Zahlen; negative Werte
sind ungültig. `aufraeumen` zeigt zunächst nur einen Plan. Mit `--ausfuehren`
werden ausschließlich passende Dateien der aktuellen Umgebung (`--env` beziehungsweise `APP_ENV`) direkt im Ziel gelöscht; andere Umgebungen bleiben unverändert. Unterordner,
Schlüsselkopien und fremde Namen bleiben erhalten. `.teil`-Dateien werden nie
gelöscht; anhand des Namens über einen Tag alte Reste werden nur gemeldet.

### CLI mit Passwort

```sh
.venv/bin/python scripts/datensicherung.py sichern --mit-passwort --nur-lokal /PFAD/ZUM/EXPORT
.venv/bin/python scripts/datensicherung.py pruefen --datei /PFAD/ZUR/DATEI.fbk --pruefort /PFAD/ZUR/PROBE
```

`sichern --mit-passwort` erzeugt Version 2. `pruefen` erkennt die Version automatisch,
auch nach einem Download mit `--stand`. Beide lesen `FYNESTRA_BACKUP_PASSWORD`, wenn
diese Umgebungsvariable gesetzt ist, sonst verdeckt per `getpass`. Beim interaktiven
Sichern muss das Passwort zweimal gleich eingegeben werden. Passwörter niemals als
Shellargument oder in Protokolle schreiben. Im Passwortmodus wird keine
Schlüsselablage benötigt; ohne `--mit-passwort` bleibt der v1-Schlüsselmodus erhalten.

## Wiederherstellung

1. Einen getrennten, leeren Prüfort wählen. Er darf weder im Datenordner liegen
   noch diesen enthalten. Auch aufgelöste Symlinks werden berücksichtigt.

   ```sh
   .venv/bin/python scripts/datensicherung.py pruefen --stand neueste --pruefort /PFAD/ZUR/PROBE
   # Alternativ einen konkreten Sicherungsnamen oder eine lokale Datei wählen:
   .venv/bin/python scripts/datensicherung.py pruefen --datei /PFAD/ZUR/DATEI.fbk --pruefort /PFAD/ZUR/PROBE
   ```

2. `PRUEFBERICHT.json` und die Zusammenfassung lesen. `ok: true` bedeutet:
   Dateimenge, Größen, SHA-256, SQLite-Integrität, Tabellenzeilen und
   Schema-Versionen stimmen mit dem Manifest überein. Eine neuere Schema-Version
   als im Code erzeugt einen Hinweis; vor App-Start passenden Code bereitstellen.
   Downloads und Klartext-tar werden entfernt. Die geprüften Daten bleiben
   absichtlich als Klartext unter `daten/` im privaten Prüfort erhalten.
3. App und andere Programme mit Zugriff auf den Datenordner stoppen.
4. Zunächst den Plan anzeigen, anschließend bewusst bestätigen:

   ```sh
   .venv/bin/python scripts/datensicherung.py live-ersetzen --pruefort /PFAD/ZUR/PROBE
   .venv/bin/python scripts/datensicherung.py live-ersetzen --pruefort /PFAD/ZUR/PROBE --bestaetigen
   ```

`live-ersetzen` darf ausschließlich bei gestoppter App laufen. Umgebung und
relativer Hauptdatenbankpfad müssen mit der aktuellen Konfiguration übereinstimmen.
Der Plan zeigt bei lesbarem Manifest mit `umgebung_passt`, ob beide Angaben passen, andernfalls `null`.
Nur `--andere-umgebung-erlauben` hebt diese beiden Vergleiche bewusst auf.
Ein als Einhängepunkt eingebundener Datenordner oder ein nicht beschreibbarer
Elternordner führt zum Abbruch, weil der Ersatz `os.rename` benötigt.

Vor dem Ersatz werden Manifest und alle Dateihashes erneut geprüft. Die neuen
Daten werden zunächst neben dem Datenordner bereitgestellt und nochmals geprüft.
`lsof +D` prüft offene Dateien anderer Prozesse. Fehlt `lsof`, wird abgebrochen;
`--ohne-prozesspruefung` ist ein ausdrücklich gewählter Verzicht auf diese
Prüfung. Das Stoppen der App bleibt erforderlich, da die Prüfung nur eine
Momentaufnahme ist.

Der alte Datenordner wird nach `<data_dir>.vor-wiederherstellung-JJJJMMTT-HHMMSS`
umbenannt und niemals gelöscht. Anschließend wird die geprüfte Kopie an seine
Stelle verschoben. Scheitert dieser letzte Schritt, versucht die CLI, den alten
Ordner zurückzubenennen. Wiederhergestellte Dateien erhalten 0600, Ordner 0700
und gehören dem ausführenden Nutzer. Die Ausgabe nennt den Ort der alten Daten.

Nach einem harten Abbruch (Stromausfall, SIGKILL) können während `live-ersetzen` ein Ordner `.wiederherstellung-*` neben dem Datenordner und während `pruefen` entpackte Daten im Prüfort liegen bleiben, die von Hand zu löschen sind.

Exit-Codes: **0** erfolgreich, **1** Datenprüfung fehlgeschlagen,
**2** Aufruf- oder Konfigurationsfehler. Ein fehlgeschlagener Prüflauf mit Bericht
verwendet Exit 1. Für einen erneuten Prüflauf einen neuen leeren Prüfort wählen.

## Archiv und Containerformat v1

Alle Integer im Container sind unsigned und Big-Endian. Der AES-Schlüssel hat
32 Byte. Fingerabdruck: die ersten acht Byte von SHA-256 des Schlüssels, in
Ausgaben als 16 hexadezimale Zeichen.

| Offset | Länge | Inhalt |
| --- | --- | --- |
| 0 | 8 | Magic `46 59 4e 42 41 4b 31 00` (`FYNBAK1\0`) |
| 8 | 1 | Version `01` |
| 9 | 4 | Blockgröße, standardmäßig 1048576 Byte |
| 13 | 8 | Zufälliges Nonce-Präfix |
| 21 | 8 | Schlüssel-Fingerabdruck |

Auf den vollständigen 29-Byte-Kopf folgen Datensätze:

- 1 Byte Endkennung: `00` für Zwischenblöcke, `01` für den letzten Block.
- 4 Byte Länge des folgenden Chiffrats **einschließlich** 16-Byte-GCM-Tag.
- Chiffrat mit angehängtem Tag.

Für Block `i` ab null ist die 12-Byte-Nonce `Präfix || uint32_be(i)`.
Die Additional Authenticated Data sind exakt
`Kopf[29 Byte] || uint32_be(i) || Endkennung[1 Byte]`.
Jeder Zwischenblock enthält genau die angegebene Klartext-Blockgröße; der letzte
enthält höchstens so viel. Leere Eingabe besteht aus einem leeren Endblock mit
16-Byte-Tag. Bei ganzzahlig vielen vollen Blöcken ist der letzte volle Block der
Endblock. Mehr als 2^32 Blöcke sind unzulässig; Indexmaximum ist 2^32−1. Die
Implementierung akzeptiert Blockgrößen von 1 Byte bis 64 MiB, damit ein
manipulierter Kopf keinen beliebig großen Speicherbedarf auslöst.

Zur Entschlüsselung **ohne App** genügt eine AES-256-GCM-Implementierung, etwa
Python mit `cryptography`: Base64-Schlüssel aus der Ablage dekodieren, Kopf lesen,
Magic/Version und Fingerabdruck prüfen und Datensätze nacheinander mit
`AESGCM(key).decrypt(nonce, ciphertext_with_tag, aad)` entschlüsseln. Die
Klartexte ergeben ein tar.gz. Jeden Tag prüfen; fehlender Endblock, ungültige
Längen oder weitere Bytes nach dem Endblock sind Fehler. Bis zum vollständigen
Erfolg nichts als wiederhergestellt behandeln. Schlüssel nie als Shellargument
oder in Protokolle schreiben.

Im tar.gz stehen `MANIFEST.json` (UTF-8) sowie reguläre Dateien und Ordner unter `daten/`.
Beim Entpacken absolute Pfade, `..`, Links, Geräte, doppelte Mitglieder und
Mitglieder außerhalb dieser Struktur verweigern. Python zusätzlich mit
`filter='data'` verwenden, soweit verfügbar. Dateirechte auf 0600 und
Ordnerrechte auf 0700 begrenzen; Besitzernamen nicht übernehmen.

Das Manifest enthält Formatkennung `fynestra-datensicherung`, Version 1,
UTC-Erstellungszeit, App-Commit oder null, App-Umgebung, relativen Hauptdatenbankpfad
und die höchste numerisch angewandte Migration als vollständigen Dateinamen.
`ordner` enthält alle relativen Ordnerpfade unter `daten/`, sortiert, einschließlich
leerer Ordner. Fehlende und zusätzliche Ordner gelten als Prüfabweichung.
Bei älteren Manifesten der Version 1 ohne dieses Feld entfällt die Ordnerprüfung.
`dateien` enthält Pfad, Größe, SHA-256 und Art (`datei` oder
`sqlite-schnappschuss`). `datenbanken` enthält pro Schnappschuss Tabellenzeilen,
Schema-Version und das Ergebnis von `PRAGMA integrity_check`. Ohne
`_migrations` ist die Schema-Version null. `uebersprungen` nennt Pfade und Gründe.

SQLite-Dateien werden an den ersten 16 Byte `SQLite format 3\0` erkannt und mit
der SQLite-Backup-API aus einer read-only URI kopiert. WAL-, SHM- und
Journal-Begleiter dieser Datenbanken gehören nicht ins Archiv. Das Öffnen
einer WAL-Datenbank für den Schnappschuss kann neben der Quelldatei `-wal` und
`-shm` anlegen; das ist normales SQLite-Verhalten auch bei einer read-only URI.
Je Datenbank gilt neben der Schrittfrist von 60 Sekunden eine Gesamtfrist
von 30 Minuten. Ein fehlender
oder fehlerhafter Hauptdatenbank-Schnappschuss bricht die Sicherung ab;
Nebendatenbankfehler werden im Manifest gemeldet. Symlinks und Sonderdateien
werden übersprungen. Die SQLite-Schnappschüsse sind jeweils konsistent, aber
keine gemeinsame Transaktion über mehrere Datenbanken und Belegdateien.

## Passwortcontainer Version 2

Version 1 bleibt unverändert lesbar und schreibbar. Version 2 verwendet ebenfalls
AES-256-GCM und dieselben Blockdatensätze, Nonces und Endkennungen, aber einen
49-Byte-Kopf. Alle Integer sind unsigned und Big-Endian:

| Offset | Länge | Inhalt |
| --- | --- | --- |
| 0 | 8 | Magic `FYNBAK1\0` |
| 8 | 1 | Version `02` |
| 9 | 4 | Blockgröße |
| 13 | 8 | Zufälliges Nonce-Präfix |
| 21 | 1 | KDF-Kennung `01` für scrypt |
| 22 | 1 | log2(N), Standard 17 |
| 23 | 1 | r, Standard 8 |
| 24 | 1 | p, Standard 1 |
| 25 | 16 | Zufälliges Salt |
| 41 | 8 | Erste acht Byte SHA-256 des abgeleiteten Schlüssels |

Das Passwort wird vor der Ableitung in Unicode NFC normalisiert und dann als
UTF-8 kodiert. NFC und NFD derselben Zeichenkette öffnen dieselbe Datei.
Ein Passwort aus nur Leerraum wird abgelehnt.
scrypt leitet aus dem UTF-8-Passwort einen 32-Byte-Schlüssel ab (N=2^17, r=8, p=1).
Beim Lesen gelten log2(N) von 14 bis 18, r von 1 bis 8 und p von 1 bis 2;
andere Parameter oder KDF-Kennungen werden vor der Ableitung abgelehnt.
Ein abweichender Fingerabdruck meldet „falsches Passwort“, bevor Klartext entsteht.
Die AAD jedes Blocks sind der **vollständige 49-Byte-Kopf**, die vier Byte Blocknummer
und das eine Byte Endkennung. Mindestlänge beim Verschlüsseln: 12 Zeichen nach NFC-Normalisierung.

## Betrieb und Grenzen

Ohne Schlüssel ist jede Sicherung wertlos. Wer Ziel und dort abgelegten Schlüssel
hat, hat Zugriff auf alle gesicherten Daten. Die zusätzliche Verschlüsselung
ersetzt deshalb keinen geschützten MEGA-Zugang. Schlüsselkopie, Datenordner und
Prüfort vertraulich behandeln. Entfernen temporärer Klartextdateien bedeutet
Dateilöschung, keine garantierte physische Überschreibung auf SSDs oder in
Dateisystem-Schnappschüssen. Für Archiv, Schnappschüsse und verschlüsselte Kopie
muss genügend freier Speicher vorhanden sein.

Als **unverbindliches launchd-Beispiel** könnte ein täglicher Job mit
`StartCalendarInterval` (`Hour=3`, `Minute=0`) den absoluten Python-Pfad und
`scripts/datensicherung.py sichern` als `ProgramArguments` aufrufen. Dafür das
Arbeitsverzeichnis auf `apps/api` setzen und die oben genannten Einstellungen
in der Job-Umgebung bereitstellen. Schlüsselmaterial gehört nicht in eine
Plist. `StandardOutPath` und `StandardErrorPath` auf geschützte lokale
Protokolldateien setzen. Es wird hier kein Zeitplan installiert.

Monatlich eine Wiederherstellungsprobe in einem neuen Prüfort durchführen,
Bericht lesen und den Prüfort anschließend nach eigener Aufbewahrungsentscheidung
entfernen. Fehlgeschlagene Jobs und ausgebliebene tägliche Sicherungen über die
jeweilige Betriebsüberwachung melden. Ein Job gilt erst nach Exit 0 und
vorhandener fertiger `.fbk` als erfolgreich; `.teil` allein genügt nicht.
