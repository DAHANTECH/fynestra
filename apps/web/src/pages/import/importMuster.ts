// Beispieldateien als Text: *.csv ist im Repo ausgeschlossen, und ein Import aus dem
// Fahrten-Modul wäre eine Kopplung zwischen Modulen (Gate 6).
export const fahrtenMuster = 'datum;abfahrt;ankunft;start;ziel;km;zweck;betrieblich\n03.02.2026;08:15;10:40;Funkelquell;Wolkensteg;142,5;Kundentermin;ja\n03.02.2026;17:00;19:05;Wolkensteg;Funkelquell;142,5;Rückfahrt;ja\n08.02.2026;;;Funkelquell;Zimtwiese;23;Einkauf;nein\n'

export const tankMuster = 'datum;uhrzeit;ort;betrag;anbieter\n03.02.2026;09:30;Wolkensteg;61,20;Funkeltankstelle\n14.02.2026;;Funkelquell;48,75;Funkeltankstelle\n'
