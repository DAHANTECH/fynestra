# PLZ-Schwerpunkte (Deutschland, Österreich, Schweiz)

`plz_schwerpunkte.csv` enthält je Land und Postleitzahl einen Mittelpunkt (Breite, Länge, vier
Nachkommastellen). Er ist der Durchschnitt aller Orte, die GeoNames unter dieser Postleitzahl führt.

- Quelle: GeoNames Postal Code Files `DE.zip`, `AT.zip`, `CH.zip` von
  https://download.geonames.org/export/zip/ (Abruf 19.12.2026)
- Lizenz: Creative Commons Attribution 4.0 (https://creativecommons.org/licenses/by/4.0/),
  Urheber GeoNames (https://www.geonames.org/)
- Änderung: auf Land, Postleitzahl, Breite und Länge gekürzt und je Postleitzahl gemittelt.

FYNESTRA nutzt die Datei nur lokal. Kundenadressen verlassen dafür das Gerät nicht; es gibt keinen
Abruf bei einem Geocoding-Dienst und keine Kartenkacheln von fremden Servern.
