// Eigenständig formulierte Hilfen zu den Rechnerfeldern. Keine Berechnungslogik.
export interface PopupEntry {
  title: string
  html: string
}

export const POPUP_DATA = {
  jahresumsatz: {
    title: `Jahresumsatz / USt-Satz`,
    html: `Gib den Jahresumsatz ohne Umsatzsteuer ein. Der gewählte Umsatzsteuersatz beeinflusst die Bruttobeträge und die Rücklage.`,
  },
  betriebsausgaben: {
    title: `Betriebsausgaben / Vorsteuer-Anteil`,
    html: `Erfasse betriebliche Ausgaben ohne Umsatzsteuer. Der Vorsteueranteil beschreibt den im Modell abziehbaren Anteil; gleiche ihn mit deinen Belegen ab.`,
  },
  "steuerTipps-sweetspot": {
    title: `Geschäftsführergehalt und Rücklagen`,
    html: `Vergleiche Geschäftsführergehalt und verbleibenden Gewinn mit deinem Privatbedarf. Ein festes Zielgehalt passt nicht zu jeder Situation.<br><br><a class="fyn-popup-link" href="#lex-steuerTipps" data-lex="steuerTipps">Mehr erfahren</a>`,
  },
  "bilanzpflicht-141ao": {
    title: `Bilanzierungspflicht § 141 AO`,
    html: `Welche Buchführung erforderlich ist, hängt von Rechtsform, Tätigkeit und Bescheiden ab. Prüfe die Voraussetzungen anhand deiner Unterlagen.<br><br><a class="fyn-popup-link" href="#lex-bilanz" data-lex="bilanz">Mehr erfahren</a>`,
  },
  "thesaurierung-34a": {
    title: `Thesaurierungsbegünstigung § 34a EStG`,
    html: `Im Betrieb belassener Gewinn und spätere Entnahmen müssen gemeinsam betrachtet werden. Die Anwendung einer Begünstigung erfordert eine individuelle Prüfung.<br><br><a class="fyn-popup-link" href="#lex-34a" data-lex="34a">Mehr erfahren</a>`,
  },
  "ust-ruecklage": {
    title: `USt-Rücklage - was du wissen musst`,
    html: `Die Rücklage bildet die im Modell verbleibende Umsatzsteuer nach Abzug der erfassten Vorsteuer ab. Tatsächliche Zahlungen richten sich nach den Meldungen.`,
  },
  "effektiver-steuersatz": {
    title: `Effektiver Steuersatz - Was du wirklich zahlst`,
    html: `Der effektive Steuersatz setzt die berechneten Steuern ins Verhältnis zum zugrunde gelegten Betrag. Beachte, welche Steuerarten die Anzeige umfasst.`,
  },
  grenzsteuersatz: {
    title: `Grenzsteuersatz - Was der nächste Euro kostet`,
    html: `Der Grenzsteuersatz zeigt die zusätzliche Modellbelastung bei einem weiteren Euro Gewinn. Er gilt nicht rückwirkend für den gesamten Gewinn.`,
  },
  "est-jahresbetrag": {
    title: `ESt Jahresbetrag - Nur Einkommensteuer`,
    html: `Dieser Betrag umfasst die modellierte Einkommensteuer für das gewählte Jahr. Weitere Steuerarten werden gesondert angezeigt.`,
  },
  "naechste-10k": {
    title: `Nächste 10.000 EUR Gewinn - Grenzbelastung`,
    html: `Die Anzeige vergleicht die Modellrechnung vor und nach 10.000 Euro zusätzlichem Gewinn. Die Differenz zeigt die zusätzliche Belastung.`,
  },
  "steuersatz-unterschiede": {
    title: `Effektiv-, Grenz- und Spitzensteuersatz`,
    html: `Der Durchschnittssatz beschreibt den gesamten Modellbetrag, der Grenzsatz eine kleine Veränderung. Der Spitzensteuersatz ist eine Tarifgröße.`,
  },
  "ust-erklaerung": {
    title: `Was ist Umsatzsteuer / Vorsteuer?`,
    html: `Umsatzsteuer auf Umsätze und abziehbare Vorsteuer auf Eingangsleistungen werden getrennt erfasst. Die Differenz beeinflusst die Rücklage.`,
  },
  "steuerprogression-chart": {
    title: `Wie lese ich diese Grafik?`,
    html: `Die horizontale Achse zeigt den Gewinn. Die Kurven vergleichen die daraus berechneten Beträge oder Steuersätze mit den gewählten Parametern.`,
  },
  "ergebnis-aufschluesselung": {
    title: `Was bedeuten diese Steuerarten?`,
    html: `Die Aufschlüsselung trennt die im Modell berücksichtigten Steuerarten. Prüfe die Einzelbeträge und die gewählte Rechtsform.`,
  },
  steueroptimizer: {
    title: `Was macht der Steuer-Optimizer?`,
    html: `Der Vergleich zeigt, wie geänderte Eingaben das Rechenergebnis beeinflussen. Eine Modellvariante ist keine automatische Handlungsempfehlung.`,
  },
  faustformeln: {
    title: `Was bedeuten diese Faustformeln?`,
    html: `Faustformeln vereinfachen die Planung. Vergleiche sie mit der vollständigen Rechnung und passe Rücklagen an tatsächliche Bescheide an.`,
  },
  strukturvergleich: {
    title: `EU vs. GmbH - was ist wirklich besser?`,
    html: `Vergleiche verfügbares Privatgeld, Firmenrücklagen und laufende Kosten. Gleiche Gewinne können bei unterschiedlichen Entnahmen zu anderen Ergebnissen führen.`,
  },
  "vier-prozent-regel": {
    title: `Was ist die 4%-Regel?`,
    html: `Das Modell teilt die jährlichen Ausgaben durch 0,04. Diese angenommene Entnahmequote garantiert weder Rendite noch eine bestimmte Laufzeit.`,
  },
  "monatlicher-ruecklagenbedarf": {
    title: `Warum monatlich zurücklegen?`,
    html: `Der Jahresbedarf wird auf Monate verteilt. Bereits geleistete Zahlungen und tatsächliche Fälligkeiten müssen zusätzlich berücksichtigt werden.`,
  },
  gesamtruecklage: {
    title: `Was steckt in der Gesamtrücklage?`,
    html: `Die Gesamtrücklage fasst die angezeigten Teilbeträge zusammen. Prüfe, ob bereits gezahlte Vorauszahlungen und vorhandene Rücklagen berücksichtigt sind.`,
  },
  "monatsbudget-planer": {
    title: `Wie nutze ich den Budget-Planer?`,
    html: `Trage monatliche Ausgaben ein und vergleiche sie mit dem verfügbaren Netto. Der Restbetrag zeigt den geplanten Überschuss oder eine Unterdeckung.`,
  },
  "netto-verfuegbar": {
    title: `Was darf ich wirklich ausgeben?`,
    html: `Das verfügbare Netto ergibt sich aus den erfassten Einnahmen und Abzügen. Fehlende Ausgaben oder Rücklagen verändern den tatsächlichen Spielraum.`,
  },
  "kv-pv-auto": {
    title: `KV/PV - Wie wird das berechnet?`,
    html: `Die Schätzung nutzt die im Rechner hinterlegten Parameter für Kranken- und Pflegeversicherung. Gleiche das Ergebnis mit deinen tatsächlichen Beiträgen ab.`,
  },
} satisfies Record<string, PopupEntry>

export type PopupKey = keyof typeof POPUP_DATA
