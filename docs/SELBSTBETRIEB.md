# FYNESTRA selbst betreiben

## Selbst betreiben mit Docker

Voraussetzung: Docker mit dem Compose-Plugin und ein laufender Docker-Daemon.
Alle Befehle im Repository-Verzeichnis ausführen. Beim ersten Build werden die
Basis-Images und die in den Paketdateien festgelegten Abhängigkeiten heruntergeladen.

### Start

```sh
docker compose up -d --build
```

Danach ist FYNESTRA unter <http://127.0.0.1:8080> erreichbar. Nur dieser lokale
Port wird veröffentlicht. nginx liefert das Frontend aus und leitet `/api`
an das Backend weiter; direkte Aufrufe von SPA-Routen funktionieren ebenfalls.
Das Backend läuft als unprivilegierter Benutzer und startet erst nach seinen
Datenbankmigrationen erfolgreich. Das Frontend wartet auf dessen Healthcheck.

Standardmäßig gilt `APP_ENV=dev`. Das benannte Compose-Volume `fynestra-daten`
enthält unter `/var/lib/fynestra` die Datenbanken, Belege und den lokalen
Verschlüsselungsschlüssel (`FYNESTRA_DATA_DIR`). Die DATEV-Daten liegen darin
unter `datev` (`DATEV_DATA_ROOT`). Docker ergänzt den Volume-Namen um den
Compose-Projektnamen. Bei Updates denselben Projektnamen beziehungsweise
dasselbe Repository-Verzeichnis verwenden, damit das vorhandene Volume weiter
genutzt wird.

Für synthetische Demo-Daten beim ersten Start:

```sh
APP_ENV=demo FYNESTRA_DEMO_SEED=1 docker compose up -d --build
```

Der Seed benötigt `APP_ENV=demo`; andernfalls bricht der API-Start mit einer
Fehlermeldung ab. Eine vorhandene Demo-Datenbank wird nicht überschrieben.
Der Seed wird zunächst separat im Volume aufgebaut und erst nach erfolgreichem
Abschluss übernommen. Ein fehlgeschlagener Seed kann beim nächsten Start erneut
laufen. Ein bereits ohne Seed gestartetes Demo-System wird nicht nachträglich
befüllt. Die Standardumgebung `dev` enthält keine Demo-Daten.

Für dauerhaften Demo-Betrieb `APP_ENV=demo` in einer lokalen `.env` im
Repository-Verzeichnis setzen, damit spätere Compose-Aufrufe dieselbe Umgebung
verwenden. Compose übergibt nur die in `docker-compose.yml` aufgeführten
Variablen an das Backend. Weitere Einstellungen aus
[SELBSTBETRIEB-EINSTELLUNGEN.md](SELBSTBETRIEB-EINSTELLUNGEN.md) bei Bedarf dort
ergänzen; lokale `.env`-Dateien und private Daten werden nicht ins Image kopiert.
Ein Wechsel von `APP_ENV` wählt eine andere Datenbank innerhalb desselben Volumes.

Status, Protokolle und Stopp:

```sh
docker compose ps
docker compose logs --tail=100 api web
docker compose down
```

`docker compose down` erhält das Volume. `docker compose down -v` löscht es
einschließlich der gespeicherten Daten und darf für normale Stopps oder Updates
nicht verwendet werden.

### Update

Zuerst das Volume wie unten beschrieben sichern, dann den Repository-Stand
aktualisieren und die Images neu bauen:

```sh
git pull --ff-only
docker compose build --pull
docker compose up -d
```

Die Daten bleiben im Volume. Ausstehende Migrationen laufen beim Backend-Start.

### Sicherung des Volumes

Für verschlüsselte Exporte mit MEGA-Upload und geprüfter Wiederherstellung siehe [Datensicherung](DATENSICHERUNG.md).

Für eine konsistente Sicherung beide Dienste stoppen. Das folgende Beispiel
erzeugt ein datiertes Archiv im aktuellen Verzeichnis und liest das vollständige
Volume einschließlich Datenbanken und Verschlüsselungsschlüssel:

```sh
docker compose stop
docker compose run --rm --no-deps -T --entrypoint tar api \
  -C /var/lib/fynestra -czf - . > "fynestra-daten-$(date +%Y%m%d-%H%M%S).tar.gz"
docker compose start
```

Den Sicherungsbefehl auf erfolgreichen Abschluss prüfen, das Archiv mit
`tar -tzf ARCHIV.tar.gz` kontrollieren und außerhalb des Repositorys geschützt
aufbewahren. `ARCHIV.tar.gz` steht hier für die tatsächlich erzeugte Datei.
Das Archiv enthält vertrauliche Daten und den Schlüssel für Zugangsdaten.

Für eine Wiederherstellung in ein **neues, leeres Volume** zunächst
`docker compose create` ausführen und dann:

```sh
docker compose run --rm --no-deps -T --entrypoint tar api \
  -C /var/lib/fynestra -xzf - < ARCHIV.tar.gz
docker compose up -d
```

Nicht in einen laufenden oder bereits befüllten Datenbestand zurückspielen.
Zur Sicherung gehören außerdem der verwendete Repository-Stand und die lokale
Konfiguration, insbesondere `APP_ENV`.
