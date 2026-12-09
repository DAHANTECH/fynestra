-- 103_order_snapshot_lieferland.sql
--
-- Lieferland der Bestellung, wie der Shop es beim letzten Sync führt.
--
-- `belegtransaktion.billing_land` ist das Zielland, auf dem die Steuerbehandlung eines Belegs
-- beruht. Der Resync zieht es bewusst nicht nach: eine geprüfte Einordnung darf ein
-- automatischer Lauf nicht überstimmen. Weicht es vom heutigen Lieferland der Bestellung ab,
-- beruht die Einordnung auf einer anderen Lieferung. So standen zwei Januar-Belege 2026 mit
-- Lieferung nach Deutschland und 19 % deutscher USt als Ausfuhr in Kz 43, weil ihr Zielland
-- beim Einfügen noch aus der Rechnungsadresse kam (Plan Versandherkunft, Abschnitt 8).
--
-- Die Sperre (`fetch_unklassifizierte_ausgangsumsaetze`) liest nur die Datenbank. Damit sie die
-- Abweichung sieht, muss das Lieferland des Shops hier stehen; der Sync schreibt es bei jedem
-- Lauf, mit derselben Funktion `lieferland()`, aus der Herkunft und Zielland neuer Belege stammen.
--
-- NULL heisst "vom Shop noch nicht gelesen" oder "Bestellung ohne Land": keine Aussage, die
-- Prüfung greift dann nicht.

ALTER TABLE customer_order_snapshot ADD COLUMN lieferland TEXT;
