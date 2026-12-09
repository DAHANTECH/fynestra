import type { TaxClassificationResponse } from '@/lib/api/taxReport'

// Reine Fachlogik fuer das tax-package-Modul: leitet aus der bestehenden
// tax-report-Antwort (1) das Einreichbarkeits-Verdikt einer periodischen UStVA
// und (2) ein KZ-geordnetes Formularabbild ab. KEIN Backend-Aufruf, keine zweite
// Wahrheit - nur Umformung der bereits berechneten Werte. Auf KZ referenziert,
// nicht auf (jaehrlich wechselnde) Zeilennummern (steuer-referenzdaten.md).

export type Verdikt = 'einreichbar' | 'offen' | 'leer' | 'nicht_periodisch'

export interface Einreichbarkeit {
  verdikt: Verdikt
  /** Offene, noch nicht klassifizierte Ausgangsumsaetze der Periode (inkl. Betrag-unbekannt). */
  ausgangOffenCount: number
  ausgangOffenNetto: number
  betragUnbekanntCount: number
  /** Ungeklaerte auslaendische USt auf der Vorsteuerseite (keine abziehbare dt. Vorsteuer). */
  vorsteuerReviewCount: number
  vorsteuerReviewUst: number
  /** Menschlich lesbare Gruende, warum (noch) nicht einreichbar. Leer bei 'einreichbar'. */
  gruende: string[]
}

/**
 * Einreichbarkeits-Gate fuer eine periodische dt. UStVA.
 *
 * Eine Voranmeldung ist immer periodisch (Monat/Quartal) - all-time/Jahr ist
 * keine Voranmeldung ('nicht_periodisch'). Innerhalb einer Periode gilt sie als
 * einreichbar, wenn BEIDE Bedingungen erfuellt sind (Fachregel:
 * Ausgang + Vorsteuer-Plausibilitaet):
 *   1. Ausgangsseite vollstaendig: keine offenen, unklassifizierten income-Belege
 *      mehr (ausgang_luecke.aktuell.count == 0; historische Vor-Regime-Belege
 *      zaehlen bewusst NICHT als offene Arbeit, siehe Backend).
 *   2. Vorsteuer plausibel: keine ungeklaerte auslaendische USt
 *      (vorsteuer.review_auslands_ust.count == 0).
 *   3. Keine serverseitige Paketsperre (sperrbefund.gesperrt). Das Ergebnis von
 *      prüfe_offene_punkte wird übernommen, nicht in TypeScript nachgebaut; seine
 *      Zeilen erscheinen als Gründe. Eine gesperrte Periode ist nie 'leer'.
 *
 * Eine Periode ganz ohne Belege ergibt KEIN gruenes Licht ('leer') - sie koennte
 * eine Nullmeldung sein, aber auch ein fehlender Import; das System behauptet
 * nicht stillschweigend Vollstaendigkeit (Datenwahrheit vor Optik).
 */
export function assessEinreichbarkeit(data: TaxClassificationResponse): Einreichbarkeit {
  const luecke = data.ausgang_luecke.aktuell
  const review = data.vorsteuer.review_auslands_ust
  const base = {
    ausgangOffenCount: luecke.count,
    ausgangOffenNetto: luecke.netto,
    betragUnbekanntCount: luecke.betrag_unbekannt.count,
    vorsteuerReviewCount: review.count,
    vorsteuerReviewUst: review.ust_sum,
  }

  // Voranmeldung nur periodisch (Monat ODER Quartal). Jahr/all-time ist keine UVA.
  const istPeriodisch = data.period.scoped &&
    (data.period.month != null || data.period.quarter != null)
  if (!istPeriodisch) {
    return { ...base, verdikt: 'nicht_periodisch', gruende: [] }
  }

  const sperre = data.sperrbefund
  if (data.total === 0 && !sperre?.gesperrt) {
    return { ...base, verdikt: 'leer', gruende: [] }
  }

  const gruende: string[] = []
  if (luecke.count > 0) {
    const wort = luecke.count === 1
      ? 'noch nicht klassifizierter Ausgangsumsatz'
      : 'noch nicht klassifizierte Ausgangsumsätze'
    gruende.push(
      `${luecke.count} ${wort} (Netto ${luecke.netto.toFixed(2)} €) - die Ausgangs-USt ist insoweit untererfasst.`,
    )
  }
  if (review.count > 0) {
    const wort = review.count === 1 ? 'Beleg' : 'Belege'
    gruende.push(
      `${review.count} ${wort} mit ungeklärter ausländischer USt (${review.ust_sum.toFixed(2)} €) - keine abziehbare deutsche Vorsteuer, manuell zu klären.`,
    )
  }
  if (sperre?.gesperrt) gruende.push(...sperre.zeilen)

  return {
    ...base,
    verdikt: gruende.length === 0 && !sperre?.gesperrt ? 'einreichbar' : 'offen',
    gruende,
  }
}

export type KzGruppe =
  | 'steuerpflichtig'
  | 'steuerfrei'
  | 'reverse_charge'
  | 'igerwerb'
  | 'oss_nachrichtlich'
  | 'vorsteuer'
  | 'ergebnis'

export interface KzZeile {
  /** Amtliche Kennziffer(n), z.B. '81' oder '46/47'. Stabil ueber Jahre. */
  kz: string
  label: string
  gruppe: KzGruppe
  bemessung: number | null
  steuer: number | null
  /** Geht die Steuer dieser Zeile in die UStVA-Zahllast ein? */
  inZahllast: boolean
  /** Nachrichtlich (z.B. OSS KZ 45) - kein Teil der dt. Zahllast. */
  nachrichtlich: boolean
}

// Kanonische Reihenfolge der Ausgangs-/Schuld-KZ (numerisch aufsteigend, amtliche
// Logik). Das Backend liefert ausgang[] bereits so sortiert; diese Map dient als
// stabiler Tie-Break und Dokumentation der erwarteten KZ.
const _KZ_ORDER: Record<string, number> = {
  '81': 1, '86': 2, '35': 3, '41': 4, '43': 5, '89': 6, '46': 7, '84': 8,
}

/**
 * Baut das KZ-geordnete Formularabbild der Periode aus der bestehenden Antwort.
 *
 * Es werden nur KZ mit tatsaechlichen Werten gezeigt (keine erfundenen Null-Zeilen,
 * die Vollstaendigkeit vortaeuschen wuerden) - PLUS die beiden festen Summenzeilen
 * Vorsteuer (KZ 66) und Ergebnis (KZ 83), weil diese die UStVA strukturell
 * abschliessen. OSS (KZ 45) erscheint nachrichtlich, da die Steuer ueber die
 * separate BZSt-OSS-Meldung laeuft und NICHT in die dt. Zahllast eingeht.
 */
export function buildUstvaForm(data: TaxClassificationResponse): KzZeile[] {
  const u = data.ustva
  const zeilen: KzZeile[] = []

  for (const r of u.ausgang) {
    const kz = r.kz_tax && r.kz_tax !== r.kz_base
      ? `${r.kz_base}/${r.kz_tax}`
      : (r.kz_base ?? '-')
    const gruppe: KzGruppe =
      r.kategorie === 'steuerfrei' ? 'steuerfrei'
      : r.kategorie === 'reverse_charge' ? 'reverse_charge'
      : r.kategorie === 'igerwerb' ? 'igerwerb'
      : 'steuerpflichtig'
    zeilen.push({
      kz,
      label: r.label,
      gruppe,
      bemessung: r.bemessung,
      steuer: r.kategorie === 'steuerfrei' ? null : r.steuer,
      inZahllast: r.in_zahllast,
      nachrichtlich: false,
    })
  }

  zeilen.sort((a, b) => {
    const ka = _KZ_ORDER[a.kz.split('/')[0]] ?? 999
    const kb = _KZ_ORDER[b.kz.split('/')[0]] ?? 999
    return ka - kb
  })

  // OSS nachrichtlich (KZ 45) - nur wenn vorhanden.
  if (u.oss.count > 0) {
    zeilen.push({
      kz: u.oss.kz,
      label: 'OSS EU-B2C - im Inland nicht steuerbar (separate BZSt-OSS-Meldung)',
      gruppe: 'oss_nachrichtlich',
      bemessung: u.oss.bemessung,
      steuer: u.oss.ust_bestimmungsland,
      inZahllast: false,
      nachrichtlich: true,
    })
  }

  // Vorsteuer aus innergem. Erwerb (KZ 61) - eigene amtliche Kennziffer, NICHT in
  // KZ 66. Sichtbar sobald der Betrag von 0 verschieden ist - auch NEGATIV (Gutschrift/
  // Korrektur): der Wert steckt in vorsteuer_total und damit in KZ 83, also muss er als
  // Zeile erscheinen, sonst ist das Formular intern inkonsistent. Exakt 0 = keine Zeile.
  if (u.summen.igerwerb_vorsteuer_kz61 !== 0) {
    zeilen.push({
      kz: '61',
      label: 'Vorsteuer aus innergem. Erwerb',
      gruppe: 'vorsteuer',
      bemessung: null,
      steuer: -u.summen.igerwerb_vorsteuer_kz61,
      inZahllast: true,
      nachrichtlich: false,
    })
  }

  // Feste Summenzeile Vorsteuer (KZ 66) = NUR Vorsteuer aus inlaendischen Rechnungen.
  // Die §13b-Vorsteuer gehoert in KZ 67 (unten), die ig.-Erwerb-Vorsteuer in KZ 61 (oben).
  // Alle drei zusammen ergeben vorsteuer_total und damit die Zahllast (KZ 83).
  zeilen.push({
    kz: '66',
    label: 'Abziehbare Vorsteuer (Rechnungen)',
    gruppe: 'vorsteuer',
    bemessung: null,
    steuer: -u.summen.vorsteuer_kz66,
    inZahllast: true,
    nachrichtlich: false,
  })
  // Vorsteuer aus § 13b-Leistungen (KZ 67) - eigene amtliche Kennziffer. Sichtbar sobald
  // der Betrag von 0 verschieden ist (steckt in vorsteuer_total -> KZ 83). Exakt 0 = keine Zeile.
  if ((u.summen.vorsteuer_kz67 ?? 0) !== 0) {
    zeilen.push({
      kz: '67',
      label: 'Vorsteuer aus § 13b-Leistungen',
      gruppe: 'vorsteuer',
      bemessung: null,
      steuer: -(u.summen.vorsteuer_kz67 ?? 0),
      inZahllast: true,
      nachrichtlich: false,
    })
  }
  zeilen.push({
    kz: '83',
    label: u.summen.zahllast >= 0
      ? 'Verbleibende USt-Vorauszahlung (Zahllast)'
      : 'Verbleibender Überschuss (Erstattung)',
    gruppe: 'ergebnis',
    bemessung: null,
    steuer: u.summen.zahllast,
    inZahllast: true,
    nachrichtlich: false,
  })

  return zeilen
}
