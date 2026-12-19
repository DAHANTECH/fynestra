import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync, existsSync } from 'node:fs'
import { join, resolve, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

/**
 * Gate 6 der Stabilitäts-Gates, in der Fassung, die den Zweck trifft.
 *
 * Ursprünglich lautete es "kein Modul darf ein anderes importieren". Das ist
 * zu grob: Module sind Build-Time-Einheiten. Eine reine Rechenfunktion aus
 * einem abgeschalteten Modul liegt weiter im Bundle und rechnet weiter.
 *
 * Gefährlich ist, was beim Abschalten in eine gesperrte API läuft:
 * - eine fremde Modul-KOMPONENTE rendern (ruft deren API), oder
 * - eine fremde Funktion beziehungsweise einen Hook nutzen, der selbst eine
 *   API ruft.
 *
 * Deshalb ist hier JEDER modulübergreifende Wert-Import erklärungspflichtig -
 * auf Symbolebene, nicht je Modulpaar. Er muss in genau eine der beiden
 * Positivlisten: als abgesicherte Einbettung oder als nachweislich reine
 * Funktion. "Nachweislich" heisst, der Test prüft die Zieldatei selbst auf
 * API-Zugriffe, statt es zu glauben.
 *
 * ⚠️ WAS DIESER PRÜFER NICHT LEISTET (bewusste Grenze, Codex-Review 13.08.):
 * Er arbeitet auf Textmustern, nicht auf einem Syntaxbaum. Er kann deshalb
 * NICHT beweisen, dass eine Absicherung den Kontrollfluss wirklich steuert
 * (`istModulAktiv(x) ? null : <Komponente/>` würde bestehen), und er verfolgt
 * keine transitiven Aufrufketten (eine "reine" Datei könnte einen Wrapper
 * importieren, der intern lädt). Beides bräuchte einen echten Import-Graphen,
 * etwa dependency-cruiser oder eine ESLint-Regel - im Projekt ist derzeit
 * keines von beiden eingerichtet.
 *
 * Er ist deshalb ein FRÜHWARNER, kein Beweis. Die tatsächliche Sicherheit beim
 * Abschalten kommt aus der Laufzeit und ist unabhängig davon wirksam:
 * `ModulFehlerGrenze` fängt jeden Renderfehler unabhängig von seiner Ursache,
 * die Auffangroute fängt tote Verweise, und `lade_zustand` startet im Zweifel
 * mit allem eingeschaltet. Zudem sperren nur zwei Module überhaupt eine API.
 */

const SRC = fileURLToPath(new URL('../..', import.meta.url))
const SEITEN = join(SRC, 'pages')

/** Fremde Komponenten, die bewusst eingebettet werden. */
const ERLAUBTE_EINBETTUNGEN: {
  quelle: string; ziel: string; komponente: string; absicherung: string
}[] = [
  {
    quelle: 'documents',
    ziel: 'classification',
    komponente: 'ClassificationWorkspace',
    // Der Klärungs-Reiter in Belege zeigt die Arbeitsfläche der Belegklärung.
    // Ist das Modul abgeschaltet, darf sie nicht rendern - sonst liefe sie in
    // die gesperrte /classification-API.
    // REAKTIV pruefen (useModulAktiv), nicht einmalig (istModulAktiv): sonst
    // rendert die Komponente weiter, wenn das Modul waehrend der Sitzung
    // abgeschaltet wird - der Nutzer saehe die Aenderung erst nach einem Neuladen.
    absicherung: "useModulAktiv('classification')",
  },
]

/** Fremde Funktionen ohne eigenen API-Zugriff. Die Reinheit wird geprüft. */
const ERLAUBTE_REINE_IMPORTE: {
  quelle: string; ziel: string; datei: string; symbole: string[]
}[] = [
  {
    quelle: 'tax',
    ziel: 'tax-package',
    // assessEinreichbarkeit rechnet nur auf übergebenen Daten.
    datei: 'tax-package/ustvaForm.ts',
    symbole: ['assessEinreichbarkeit'],
  },
  {
    quelle: 'steuerpaket',
    ziel: 'uva',
    // Reine Funktionen und Konstanten: Formatierung und Sperrentscheidung auf übergebenen Daten.
    datei: 'uva/paritaet.ts',
    symbole: ['kennzahlAnzeige', 'eigenerRechnerGesperrt', 'GENERATOR_SPERRE'],
  },
]

/** Jedes Symbol, das ein Modul aus einem anderen holen darf. */
const ERLAUBTE_SYMBOLE = new Set([
  ...ERLAUBTE_EINBETTUNGEN.map(e => `${e.quelle}->${e.ziel}:${e.komponente}`),
  ...ERLAUBTE_REINE_IMPORTE.flatMap(e => e.symbole.map(s => `${e.quelle}->${e.ziel}:${s}`)),
])

/** Muster, an denen ein API-Zugriff erkennbar ist. */
const API_ZUGRIFF = /\bfetch\s*\(|apiClient\.|useQuery\s*\(|useMutation\s*\(|axios\./

function dateienUnter(pfad: string, treffer: string[] = []): string[] {
  if (!existsSync(pfad)) return treffer
  for (const eintrag of readdirSync(pfad)) {
    const voll = join(pfad, eintrag)
    if (statSync(voll).isDirectory()) dateienUnter(voll, treffer)
    else if (/\.tsx?$/.test(eintrag) && !/\.test\.tsx?$/.test(eintrag)) treffer.push(voll)
  }
  return treffer
}

const modulVon = (datei: string) => datei.slice(SEITEN.length + 1).split('/')[0]

interface Fund {
  quelle: string
  ziel: string
  datei: string
  namen: string[]
  text: string
}

/**
 * Alle modulübergreifenden Wert-Importe.
 *
 * Bewusst über den GESAMTEN Dateiinhalt statt zeilenweise, damit mehrzeilige
 * Importe nicht durchrutschen. Erfasst statische Importe, `import(...)`,
 * `export ... from`, beide Anführungszeichen sowie Alias- und relative Pfade.
 */
function sammleModulImporte(): Fund[] {
  const funde: Fund[] = []
  const muster =
    /(?:import\s+([\s\S]*?)\s*from\s*|import\s*\(\s*|export\s+([\s\S]*?)\s*from\s*)['"]([^'"]+)['"]/g

  for (const datei of dateienUnter(SEITEN)) {
    const quelle = modulVon(datei)
    const inhalt = readFileSync(datei, 'utf-8')

    for (const tr of inhalt.matchAll(muster)) {
      const spez = (tr[1] ?? tr[2] ?? '').trim()
      const pfad = tr[3]

      // Zielmodul bestimmen - Alias und relativer Pfad.
      let ziel: string | null = null
      if (pfad.startsWith('@/pages/')) ziel = pfad.slice('@/pages/'.length).split('/')[0]
      // BEWUSST NICHT als Modulgrenze gewertet: '@/lib/api/<datei>' und
      // '@/features/<ordner>'. Sie sind nach Themen benannt, nicht nach Modulen,
      // und werden querbeet genutzt - genau das ist der Befund aus S1 (die APIs
      // sind nicht modulrein). Wuerde man sie zuordnen, meldete der Pruefer 155
      // Falschtreffer wie 'breakeven -> companyProfile', wo es gar keine
      // Modulgrenze gibt. Ein Pruefer, der falsch alarmiert, wird ignoriert.
      else if (pfad.startsWith('.')) {
        const abs = resolve(dirname(datei), pfad)
        if (abs.startsWith(SEITEN + '/')) ziel = abs.slice(SEITEN.length + 1).split('/')[0]
      }
      if (ziel === null || ziel === quelle) continue

      // `import type { ... }` ist reine Typinformation und verschwindet beim Bauen.
      if (/^type\b/.test(spez)) continue

      const namen = spez
        .replace(/^\{|\}$/g, '')
        .split(',')
        .map(s => s.trim())
        .filter(s => s && !/^type\s/.test(s))
        .map(s => s.split(/\s+as\s+/)[0].trim())

      funde.push({ quelle, ziel, datei: datei.slice(SEITEN.length + 1), namen, text: tr[0].trim() })
    }
  }
  return funde
}

describe('Gate 6: Modulgrenzen', () => {
  const funde = sammleModulImporte()

  it('hat für jeden modulübergreifenden Import einen Positivlisten-Eintrag', () => {
    // Auf SYMBOLEBENE, nicht auf Modulpaar-Ebene: sonst oeffnet ein einmal
    // freigegebenes Paar die Tuer fuer jeden weiteren Import zwischen beiden.
    const unerklaert = funde.flatMap(f =>
      (f.namen.length > 0 ? f.namen : ['(namenlos)'])
        .filter(n => !ERLAUBTE_SYMBOLE.has(`${f.quelle}->${f.ziel}:${n}`))
        .map(n => `${f.quelle} -> ${f.ziel}: ${n} (${f.datei})`),
    )
    expect(
      unerklaert,
      'Neue Kopplung zwischen Modulen. Entweder als abgesicherte Einbettung oder '
      + 'als nachweislich reine Funktion eintragen - sonst bricht das eine Modul, '
      + 'sobald das andere abgeschaltet wird.',
    ).toEqual([])
  })

  it('sichert jede Einbettung an ihrer eigenen Verwendungsstelle ab', () => {
    for (const e of ERLAUBTE_EINBETTUNGEN) {
      const dateien = dateienUnter(join(SEITEN, e.quelle))
        .filter(d => readFileSync(d, 'utf-8').includes(`<${e.komponente}`))
      expect(dateien.length, `${e.komponente} wird in ${e.quelle} gar nicht gerendert`)
        .toBeGreaterThan(0)

      for (const d of dateien) {
        const zeilen = readFileSync(d, 'utf-8').split('\n')
        zeilen.forEach((zeile, i) => {
          if (!zeile.includes(`<${e.komponente}`)) return
          const davor = zeilen.slice(Math.max(0, i - 8), i).join('\n')
          expect(
            davor.includes(e.absicherung),
            `${d.slice(SEITEN.length + 1)}:${i + 1} rendert ${e.komponente} ohne `
            + `${e.absicherung} in den 8 Zeilen davor`,
          ).toBe(true)
        })
      }
    }
  })

  it('belegt die Reinheit jedes erlaubten Funktions-Imports', () => {
    for (const e of ERLAUBTE_REINE_IMPORTE) {
      const ziel = join(SEITEN, e.datei)
      expect(existsSync(ziel), `${e.datei} existiert nicht mehr`).toBe(true)
      expect(
        API_ZUGRIFF.test(readFileSync(ziel, 'utf-8')),
        `${e.datei} gilt als rein, greift aber auf eine API zu. Damit ist der `
        + `Import aus ${e.quelle} nicht mehr harmlos.`,
      ).toBe(false)
    }
  })

  it('hat keine verwaisten Positivlisten-Einträge', () => {
    for (const e of [...ERLAUBTE_EINBETTUNGEN, ...ERLAUBTE_REINE_IMPORTE]) {
      expect(
        funde.some(f => f.quelle === e.quelle && f.ziel === e.ziel),
        `${e.quelle} -> ${e.ziel} steht in der Liste, existiert aber nicht mehr`,
      ).toBe(true)
    }
  })

  it('holt keine geteilte Hilfsfunktion mehr aus einem fremden Modul', () => {
    // fmtEur/round2 lagen in `revenue` und wurden von `invoice-create` geholt.
    // Sie liegen jetzt in lib/format.ts.
    const treffer = funde.filter(f => f.namen.some(n => n === 'fmtEur' || n === 'round2'))
    expect(treffer.map(f => `${f.datei}: ${f.text}`)).toEqual([])
  })
})
