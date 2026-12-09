import { matchAdvice, naechsterSchritt, ytEmbedUrl, ytThumbnailUrl, type Position, type SteuerTippsVideo } from './steuerTippsAdvice'
import type { BreakEvenTaxParams } from '@/lib/breakeven/engine'
import { EduBox } from './EduBox'
import { IabRechner } from './IabRechner'
import { GmbhVergleichTable } from './GmbhVergleichTable'
import { SteuerTippsVideoModal } from './SteuerTippsVideoModal'
import { Play, ExternalLink, ChevronsDownUp, ChevronsUpDown } from 'lucide-react'
import { Fragment, useState } from 'react'

// Video-Karte (Schritt-3-Mockup V1): Thumbnail-Flaeche mit Play-Knopf + Titel + Quelle. Die
// Thumbnail-Flaeche ist bewusst ein neutraler Verlaufs-Platzhalter (kein remote i.ytimg.com-Abruf
// vor dem Klick) - das wahrt die nocookie-Datensparsamkeit des Modals (kein Tracking-Request,
// bevor der Nutzer wirklich auf Play geht) und entspricht exakt dem freigegebenen Mockup.
// Themenvideo -> oeffnet im Modal (nocookie-Embed); istKanal (Kanal/Blog) -> oeffnet extern.
function VideoCard({ video, onOpenModal }: { video: SteuerTippsVideo; onOpenModal: (embedUrl: string, titel: string) => void }) {
  const [hover, setHover] = useState(false)
  const [thumbErr, setThumbErr] = useState(false)
  const embed = video.istKanal ? null : ytEmbedUrl(video.url)
  // Echtes YouTube-Vorschaubild (Fachregel); bei Ladefehler (oder Kanal/Blog) bleibt der
  // Gradient-Platzhalter sichtbar. Das Bild liegt UNTER dem Play-Knopf (z-Index).
  const thumb = video.istKanal ? null : ytThumbnailUrl(video.url)
  const cardStyle: React.CSSProperties = {
    display: 'block', textAlign: 'left', width: '100%', font: 'inherit', padding: 0,
    border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', overflow: 'hidden',
    background: 'var(--color-surface)', cursor: 'pointer',
    boxShadow: hover ? '0 2px 12px rgba(0,0,0,0.08)' : 'none', transition: 'box-shadow .15s',
  }
  const hov = {
    onMouseEnter: () => setHover(true), onMouseLeave: () => setHover(false),
    onFocus: () => setHover(true), onBlur: () => setHover(false),
  }
  const inner = (
    <>
      {/* Thumbnail: echtes YouTube-Vorschaubild ueber dem Gradient-Platzhalter (Fallback bei Ladefehler). */}
      <div style={{ position: 'relative', aspectRatio: '16 / 9', background: 'linear-gradient(0deg, #1f2937, #374151)', display: 'flex', alignItems: 'center', justifyContent: 'center', overflow: 'hidden' }}>
        {thumb && !thumbErr && (
          <img src={thumb} alt="" aria-hidden loading="lazy" onError={() => setThumbErr(true)}
            style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover' }} />
        )}
        <div style={{ position: 'relative', width: 40, height: 40, borderRadius: 999, background: 'rgba(255,255,255,0.92)', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--color-primary-600)' }}>
          <Play size={18} fill="currentColor" aria-hidden />
        </div>
      </div>
      <div style={{ padding: '9px 11px' }}>
        <div style={{ fontSize: 12.5, fontWeight: 600, lineHeight: 1.3, color: 'var(--color-text-primary)' }}>{video.titel}</div>
        <div style={{ fontSize: 11, color: 'var(--color-text-muted)', marginTop: 2, display: 'inline-flex', alignItems: 'center', gap: 4 }}>
          Externes Video{video.istKanal ? ' · Kanal/Blog' : ''}
          {!embed && <ExternalLink size={10} aria-hidden style={{ flex: '0 0 auto', opacity: 0.85 }} />}
        </div>
      </div>
    </>
  )
  return embed ? (
    <button type="button" {...hov} onClick={() => onOpenModal(embed, video.titel)} title="Video im Fenster öffnen" style={cardStyle}>
      {inner}
    </button>
  ) : (
    <a href={video.url} target="_blank" rel="noopener noreferrer" {...hov} title="Auf YouTube/Blog öffnen" style={{ ...cardStyle, textDecoration: 'none' }}>
      {inner}
    </a>
  )
}

// Hebt variable Geld-/Prozent-Werte (€, %) im Fliesstext farblich hervor - die Live-Zahlen aus dem
// Lebensrechner, damit der Nutzer seine eigenen Zahlen sofort erkennt. Datums-/Paragraf-/Jahresangaben
// (31.12., § 7g, Stand 2026) bleiben unberuehrt, da sie kein € oder % tragen.
const NUM_RE = /([+-]?\d{1,3}(?:\.\d{3})*(?:,\d+)?\s?(?:€|%))/g
function highlightNums(text: string): React.ReactNode {
  return text.split(NUM_RE).map((part, i) =>
    i % 2 === 1
      ? <span key={i} style={{ color: 'var(--color-accent-text)', fontWeight: 600 }}>{part}</span>
      : <Fragment key={i}>{part}</Fragment>,
  )
}

// Strategischer SteuerTipps-Berater: "Dein naechster Schritt" (prioritaer) + positionsabhaengige Tipps.
// Kern ("Fuer dich") immer sichtbar, Bildung in standardmaessig offener EduBox. Bei Unterdeckung werden die
// Struktur-Tipps (GmbH/IAB) gedimmt + als zweitrangig markiert (Luecke zuerst).
export function SteuerTippsBerater({ position, params }: { position: Position; params: BreakEvenTaxParams }) {
  const advices = matchAdvice(position)
  const ns = naechsterSchritt(position)
  const [activeVideo, setActiveVideo] = useState<{ embedUrl: string; titel: string } | null>(null)
  // Master-Auf/Zu der grauen EduBox-Akkordeons. Gespeichert werden die ZUGEKLAPPTEN ids (leer =
  // alle offen, byte-treu zum bisherigen Default); so erscheinen auch neu passende Tipps offen.
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set())
  const anyOpen = advices.some((a) => !collapsed.has(a.id))
  const toggleAllEdu = () => setCollapsed(anyOpen ? new Set(advices.map((a) => a.id)) : new Set())
  const toggleEdu = (id: string) => setCollapsed((prev) => {
    const next = new Set(prev)
    if (next.has(id)) next.delete(id); else next.add(id)
    return next
  })
  const secLabel: React.CSSProperties = {
    fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--color-text-muted)',
  }

  // "Ergänzende Videos"-Grid (Schritt-3-Mockup V1): die Videos der zur Position passenden Advices,
  // dedupliziert nach url (ein Video kann zu mehreren Advices gehoeren). Reihenfolge = Advice-Prio.
  const videos: SteuerTippsVideo[] = []
  const seenVideoUrls = new Set<string>()
  for (const a of advices) {
    if (a.video && !seenVideoUrls.has(a.video.url)) {
      seenVideoUrls.add(a.video.url)
      videos.push(a.video)
    }
  }

  return (
    <>
      {/* "Naechster Schritt" als Akzent-Tipcard (Owner-Mockup V1): 2px-Akzent-Oberkante + sanfter
          Primary-Tint hebt die EINE wichtigste Aktion farblich ab - genau die abgestufte, scannbare
          Empfehlungs-Optik, die der Owner wiederhergestellt haben wollte. */}
      <div style={{ background: 'color-mix(in srgb, var(--color-primary-500) 6%, var(--color-surface))', border: '1px solid var(--color-border)', borderTop: '2px solid var(--color-primary-500)', padding: '12px 14px', marginBottom: 12 }}>
        <span style={{ ...secLabel, display: 'block', marginBottom: 3, color: 'var(--color-accent-text)' }}>Dein nächster Schritt</span>
        <span style={{ fontSize: 14, fontWeight: 500, lineHeight: 1.5, color: 'var(--color-text-primary)' }}>{highlightNums(ns.text)}</span>
      </div>

      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, margin: '14px 0 8px' }}>
        <span style={secLabel}>Planungshinweise für deine Position</span>
        {/* Master-Toggle der grauen Zusatzinfo-Akkordeons (alle auf einmal auf-/zuklappen). */}
        <button
          type="button"
          onClick={toggleAllEdu}
          aria-pressed={!anyOpen}
          title={anyOpen ? 'Alle Erklärungen zuklappen' : 'Alle Erklärungen aufklappen'}
          style={{
            display: 'inline-flex', alignItems: 'center', gap: 4, height: 24, padding: '0 8px',
            fontSize: 10.5, fontWeight: 600, cursor: 'pointer', color: 'var(--color-text-muted)',
            background: 'var(--color-surface)', border: '1px solid var(--color-border-strong)',
            borderRadius: 'var(--radius-sm)',
          }}
        >
          {anyOpen ? <ChevronsDownUp size={13} aria-hidden /> : <ChevronsUpDown size={13} aria-hidden />}
          {anyOpen ? 'Alle zuklappen' : 'Alle aufklappen'}
        </button>
      </div>

      {advices.map((a) => {
        const dim = ns.istUnterdeckung && (a.id === 'gmbh-schwelle' || a.id === 'grenzsteuer-iab')
        return (
          <div key={a.id} style={{ padding: '12px 0', borderTop: '1px solid var(--color-border)', opacity: dim ? 0.5 : 1 }}>
            <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--color-text-primary)' }}>
              {a.titel}
              {a.gate === 'stb' && (
                <span style={{ fontSize: 9.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)', border: '1px solid var(--color-border)', borderRadius: 999, padding: '1px 7px', marginLeft: 8 }}>
                  grosse Entscheidung
                </span>
              )}
            </div>
            {dim && (
              <div style={{ fontSize: 11, fontStyle: 'italic', color: 'var(--color-text-muted)', marginTop: 3 }}>
                Bei Unterdeckung zweitrangig - erst die Lücke schließen.
              </div>
            )}
            <div style={{ fontSize: 12.5, lineHeight: 1.55, marginTop: 4, color: 'var(--color-text-primary)' }}>{highlightNums(a.kern(position))}</div>

            {a.id === 'gmbh-schwelle' && <GmbhVergleichTable position={position} params={params} />}
            {a.id === 'grenzsteuer-iab' && <IabRechner grenzPct={position.grenzPct} />}

            <EduBox label={a.bildung.frage} open={!collapsed.has(a.id)} onToggle={() => toggleEdu(a.id)}>
              {a.bildung.absaetze.map((t, i) => (
                <p key={`abs-${i}`} style={{ margin: '0 0 6px', fontSize: 12.5, lineHeight: 1.55, color: 'var(--color-text-secondary)' }}>{t}</p>
              ))}
              {a.bildung.beispiele.map((t, i) => (
                <div key={`bsp-${i}`} style={{ fontSize: 12.5, lineHeight: 1.5, margin: '3px 0', color: 'var(--color-text-secondary)' }}>• {t}</div>
              ))}
            </EduBox>

            <div style={{ fontSize: 12, color: 'var(--color-text-secondary)', marginTop: 7 }}>
              <b style={{ color: 'var(--color-text-primary)' }}>→</b> {highlightNums(a.aktion(position))}
            </div>
          </div>
        )
      })}

      {/* "Ergänzende Videos": dedizierte Karten-Galerie statt Inline-Links (Mockup V1). */}
      {videos.length > 0 && (
        <div style={{ marginTop: 16, paddingTop: 16, borderTop: '1px solid var(--color-border)' }}>
          <div style={{ ...secLabel, marginBottom: 8 }}>Ergänzende Videos</div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: 12 }}>
            {videos.map((v) => (
              <VideoCard key={v.url} video={v} onOpenModal={(embedUrl, titel) => setActiveVideo({ embedUrl, titel })} />
            ))}
          </div>
        </div>
      )}

      {activeVideo && (
        <SteuerTippsVideoModal
          embedUrl={activeVideo.embedUrl}
          titel={activeVideo.titel}
          onClose={() => setActiveVideo(null)}
        />
      )}
    </>
  )
}
