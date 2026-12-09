import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import {
  Search, ChevronDown,
} from 'lucide-react'
import { entryMatches, type Cat } from './lexikonView'
import SectionHeader from './SectionHeader'

// Eigenständig formulierte Erläuterungen zu den Eingaben und Ergebnissen der Rechner.

interface Entry {
  id: string
  q: string
  tags: Cat[]
  body: ReactNode
}

const CAT_LABEL: Record<Cat, string> = { eu: 'EU', gmbh: 'GmbH', strat: 'Strategie' }

function Tag({ cat }: { cat: Cat }) {
  return <span className={`lex-tag lex-tag--${cat}`}>{CAT_LABEL[cat]}</span>
}

export default function LexikonContent() {
  const [query, setQuery] = useState('')
  const [cats, setCats] = useState<Set<Cat>>(() => new Set())
  const [open, setOpen] = useState<Set<string>>(() => new Set())

  // Such-Index: textContent je Eintrag (inkl. Frage, Tags, Body - byte-treu zum
  // Oracle, das auf e.textContent matcht). Einmal nach Mount aufgebaut (statisch).
  const entryRefs = useRef<Map<string, HTMLDivElement>>(new Map())
  const searchIndex = useRef<Map<string, string>>(new Map())
  useLayoutEffect(() => {
    entryRefs.current.forEach((el, id) => searchIndex.current.set(id, (el.textContent || '').toLowerCase()))
  }, [])

  function toggleEntry(id: string) {
    setOpen((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  function toggleCat(cat: Cat) {
    setCats((prev) => {
      const next = new Set(prev)
      if (next.has(cat)) next.delete(cat)
      else next.add(cat)
      return next
    })
  }

  // Stabil (setOpen ist stabil) - hält useEntries/visibility memoisiert.
  const openAndScroll = useCallback((id: string) => {
    setOpen((prev) => new Set(prev).add(id))
    requestAnimationFrame(() => {
      const el = document.getElementById(`lex-${id}`)
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' })
    })
  }, [])

  // Lexikon-Empfaenger (P4): die "Mehr erfahren"-Links der Info-Popups (InfoButton) feuern ein
  // entkoppeltes `fyn-open-lexikon`-CustomEvent mit der Eintrags-ID (data-lex: 'steuerTipps'/'bilanz'/
  // '34a' usw.). Wir oeffnen + scrollen den passenden #lex-<id>-Eintrag. Die IDs sind byte-treu die
  // Lexikon-Eintrags-IDs - kein Mapping noetig.
  useEffect(() => {
    const onOpen = (e: Event) => {
      const id = (e as CustomEvent).detail
      if (typeof id === 'string' && id) openAndScroll(id)
    }
    window.addEventListener('fyn-open-lexikon', onOpen)
    return () => window.removeEventListener('fyn-open-lexikon', onOpen)
  }, [openAndScroll])

  const entries = ENTRIES

  const q = query.trim().toLowerCase()
  const isFiltered = q.length > 0 || cats.size > 0
  const visibility = useMemo(() => {
    const map = new Map<string, boolean>()
    let visible = 0
    for (const e of entries) {
      const match = entryMatches({ searchText: searchIndex.current.get(e.id) || '', tags: e.tags }, query, cats)
      map.set(e.id, match)
      if (match) visible++
    }
    return { map, visible }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, cats, entries])

  return (
    <div className="lex">
      <ScopedStyles />

      {/* ===== Steuer-Wissensdatenbank ===== */}
      <SectionHeader>Steuer-Wissensdatenbank</SectionHeader>

      <div className="lex-search-wrap">
        <Search size={14} className="lex-search-icon" aria-hidden />
        <input
          type="text"
          className="lex-search"
          data-testid="lex-search"
          placeholder="Suchen: GmbH, §34a, Thesaurierung, Bilanz ..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>

      <div className="lex-cats" role="group" aria-label="Kategorie-Filter">
        {(['eu', 'gmbh', 'strat'] as Cat[]).map((c) => (
          <button
            key={c}
            type="button"
            className={`lex-cat-btn lex-cat-btn--${c}${cats.has(c) ? ' active' : ''}`}
            data-testid={`lex-cat-${c}`}
            aria-pressed={cats.has(c)}
            onClick={() => toggleCat(c)}
          >
            {CAT_LABEL[c]}
          </button>
        ))}
      </div>

      <div className="lex-count" data-testid="lex-count">
        {isFiltered ? `${visibility.visible} Einträge gefunden` : ''}
      </div>

      <div className="lex-entries-col">
        {entries.map((e) => {
          const isOpen = open.has(e.id)
          const shown = visibility.map.get(e.id) !== false
          return (
            <div
              key={e.id}
              id={`lex-${e.id}`}
              ref={(el) => {
                if (el) entryRefs.current.set(e.id, el)
                else entryRefs.current.delete(e.id)
              }}
              className={`lex-entry${isOpen ? ' open' : ''}`}
              style={{ display: shown ? undefined : 'none' }}
            >
              <button
                type="button"
                className="lex-entry-toggle"
                aria-expanded={isOpen}
                onClick={() => toggleEntry(e.id)}
              >
                <span className="lex-entry-q">{e.q}</span>
                <span className="lex-entry-tags">
                  {e.tags.map((t) => (
                    <Tag key={t} cat={t} />
                  ))}
                </span>
                <ChevronDown size={14} className="lex-entry-caret" aria-hidden />
              </button>
              {/* Body immer gemountet (display via .open) - so deckt der Such-Index
                  (textContent) auch eingeklappte Einträge ab, byte-treu zum Oracle. */}
              <div className="lex-entry-body">{e.body}</div>
            </div>
          )
        })}
      </div>

      {isFiltered && visibility.visible === 0 && (
        <div className="lex-no-results">
          Kein Eintrag gefunden für "{query}"
        </div>
      )}

      <div className="lex-disclaimer">
        Berechnungen sind Schätzwerte (ESt-Formel 2026, Grundfreibetrag 12.348 €, Soli-Freigrenze
        20.350 €). Kein Ersatz für steuerliche Beratung. Angaben ohne Gewähr.
      </div>
    </div>
  )
}

const ENTRIES: Entry[] = [
  { id: "eu-vs-gmbh", q: "Wie unterscheiden sich die Rechtsformen?", tags: ["eu", "gmbh"], body: <p>Im Rechner wählst du die Rechtsform passend zu deinem Unternehmen. Entnahmen, Gehalt und Ausschüttungen werden unterschiedlich abgebildet.</p> },
  { id: "gmbh-timing", q: "Was gehört in einen Rechtsformvergleich?", tags: ["gmbh", "strat"], body: <p>Vergleiche Gewinn, Privatbedarf, Rücklagen und Verwaltungskosten. Ein einzelner Gewinnwert entscheidet nicht über eine Gründung.</p> },
  { id: "steuerTipps", q: "Wie hängen Gehalt und Rücklagen zusammen?", tags: ["gmbh"], body: <p>Das Geschäftsführergehalt und der in der Gesellschaft verbleibende Gewinn verändern die Modellrechnung. Prüfe mehrere Varianten statt eines festen Zielgehalts.</p> },
  { id: "gmbh-investments", q: "Wie werden Anlagen verglichen?", tags: ["gmbh", "strat"], body: <p>Vergleiche Anlageform, Kosten, Risiken und spätere Auszahlungen. Firmenvermögen ist nicht unmittelbar privat verfügbar.</p> },
  { id: "34a", q: "Was bedeutet Gewinnthesaurierung?", tags: ["eu"], body: <p>Thesaurierung bedeutet, Gewinn im Betrieb zu belassen. Eine steuerliche Begünstigung hängt von Voraussetzungen und späteren Entnahmen ab. Lass den Einzelfall prüfen.</p> },
  { id: "bilanz", q: "Welche Buchführung ist erforderlich?", tags: ["eu", "gmbh"], body: <p>Rechtsform, Tätigkeit und Bescheide bestimmen die Buchführungspflichten. Prüfe diese Grundlagen vor einem Wechsel der Gewinnermittlung.</p> },
  { id: "gmbh-darlehen", q: "Wie werden Gesellschafterdarlehen eingeordnet?", tags: ["gmbh"], body: <p>Darlehen und Eigenkapital sind unterschiedlich zu behandeln. Dokumentiere Auszahlung, Vertragsbedingungen und Rückzahlung.</p> },
  { id: "drei-rollen", q: "Wie lässt sich die Planung gliedern?", tags: ["strat"], body: <p>Betrachte betriebliche Liquidität, privaten Bedarf und langfristige Rücklagen getrennt. Prüfe anschließend, ob die geplanten Zahlungsströme zusammenpassen.</p> },
  { id: "optimierung", q: "Wie prüfe ich meine Eingaben?", tags: ["eu", "strat"], body: <p>Beginne mit vollständigen Einnahmen und Ausgaben. Ordne private Anteile zu und vergleiche die Modellwerte mit den vorhandenen Belegen.</p> },
  { id: "faelligkeiten", q: "Wo finde ich meine Zahlungstermine?", tags: ["eu", "gmbh"], body: <p>Der Steuerkalender zeigt hinterlegte Fristen. Gleiche Termine und Beträge mit Bescheiden und den tatsächlich geltenden Meldezeiträumen ab.</p> },
  { id: "gf-extras", q: "Wie werden zusätzliche Vergütungen geplant?", tags: ["gmbh"], body: <p>Erfasse neben dem Gehalt auch weitere Leistungen und deren Kosten. Die Behandlung hängt von der konkreten Vereinbarung ab.</p> },
  { id: "steuerprogression", q: "Was zeigt die Steuerprogression?", tags: ["eu"], body: <p>Die Kurve vergleicht die Modellbelastung bei verschiedenen Gewinnen. Der Grenzsteuersatz beschreibt die Änderung beim nächsten zusätzlichen Gewinnbetrag.</p> },
]

function ScopedStyles() {
  return (
    <style>{`
.lex { color: var(--color-text-muted); }
.lex .lex-search-wrap { position:relative; margin-bottom:8px; }
.lex .lex-search-icon { position:absolute; left:12px; top:50%; transform:translateY(-50%); color:var(--color-text-muted); pointer-events:none; }
.lex .lex-search { width:100%; box-sizing:border-box; background:var(--color-surface); border:1px solid var(--color-border); border-radius:8px; padding:9px 14px 9px 34px; font-size:12px; color:var(--color-text-primary); font-family:inherit; outline:none; transition:border-color .2s, box-shadow .2s; }
.lex .lex-search::placeholder { color:var(--color-text-muted); }
.lex .lex-search:focus { border-color:var(--color-primary-500); box-shadow:0 0 0 3px color-mix(in srgb, var(--color-primary-500) 14%, transparent); }
.lex .lex-cats { display:flex; gap:6px; flex-wrap:wrap; margin:6px 0 10px; }
.lex .lex-cat-btn { font-size:10px; font-weight:700; padding:3px 11px; border-radius:20px; border:1px solid var(--color-border); cursor:pointer; background:var(--color-surface); color:var(--color-text-muted); font-family:inherit; transition:background .15s, color .15s, border-color .15s; letter-spacing:.3px; line-height:1.6; }
.lex .lex-cat-btn--eu { color:var(--color-primary-600); border-color:color-mix(in srgb, var(--color-primary-500) 40%, transparent); }
.lex .lex-cat-btn.active { background:var(--color-primary-600); color:#fff; border-color:var(--color-primary-600); }
.lex .lex-count { font-size:10px; color:var(--color-text-muted); text-align:right; margin-bottom:10px; min-height:14px; }
.lex .lex-entries-col { display:grid; grid-template-columns:1fr 1fr; column-gap:18px; align-items:start; }
@media (max-width:760px) { .lex .lex-entries-col { grid-template-columns:1fr; } }
.lex .lex-entry { display:block; background:var(--color-surface); border:1px solid var(--color-border); border-radius:10px; overflow:hidden; margin-bottom:8px; transition:box-shadow .18s; }
.lex .lex-entry:hover { box-shadow:0 2px 14px rgba(0,0,0,.08); }
.lex .lex-entry-toggle { display:flex; align-items:center; gap:10px; padding:13px 16px; cursor:pointer; width:100%; text-align:left; background:none; border:none; font-family:inherit; transition:color .15s; }
.lex .lex-entry-q { flex:1; font-size:12px; font-weight:700; color:var(--color-text-primary); line-height:1.4; }
.lex .lex-entry-caret { color:var(--color-text-muted); transition:transform .22s; flex-shrink:0; }
.lex .lex-entry.open .lex-entry-caret { transform:rotate(180deg); }
.lex .lex-entry-tags { display:flex; gap:5px; flex-shrink:0; }
.lex .lex-tag { font-size:9px; font-weight:700; padding:2px 7px; border-radius:6px; letter-spacing:.3px; border:1px solid var(--color-border); white-space:nowrap; background:var(--color-surface-raised); color:var(--color-text-muted); }
.lex .lex-tag--eu { background:color-mix(in srgb, var(--color-primary-500) 12%, transparent); color:var(--color-primary-600); border-color:color-mix(in srgb, var(--color-primary-500) 30%, transparent); }
.lex .lex-entry-body { display:none; padding:4px 16px 16px; font-size:11.5px; line-height:1.8; color:var(--color-text-muted); border-top:1px solid var(--color-border); }
.lex .lex-entry.open .lex-entry-body { display:block; }
.lex .lex-entry-body strong { color:var(--color-text-primary); }
.lex .lex-entry-body p { margin:10px 0; }
.lex .lex-no-results { padding:16px; font-size:12px; color:var(--color-text-muted); }
.lex .lex-disclaimer { font-size:10px; color:var(--color-text-muted); margin-top:18px; line-height:1.7; font-style:italic; text-align:center; padding:0 20px; }
`}</style>
  )
}
