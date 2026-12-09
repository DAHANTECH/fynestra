export const isDemo = import.meta.env.VITE_DEMO === '1'
export const DEMO_MESSAGE = 'Demo: nichts gespeichert'
type DemoIndex = Record<string, string>
const fileIndex = isDemo
  ? import.meta.glob<DemoIndex>('../../../public/demo-daten/index.json', { eager: true, import: 'default' })['../../../public/demo-daten/index.json']
  : undefined

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message)
    this.name = 'ApiError'
  }
}

export function demoBlocked(): never {
  if (typeof window !== 'undefined') window.dispatchEvent(new Event('fynestra-demo-blocked'))
  throw new ApiError(405, DEMO_MESSAGE)
}

/** Datei-Links bleiben in der Demo auf der statischen Seite. */
export function apiUrl(path: string): string {
  if (!isDemo) return `/api${path}`
  const filename = fileIndex?.[demoKey(path)]
  return filename && /^[a-zA-Z0-9_-]+\.(pdf|xml)$/.test(filename)
    ? `${import.meta.env.BASE_URL}demo-daten/${filename}`
    : `${import.meta.env.BASE_URL}demo-datei.html`
}

export function demoKey(path: string): string {
  const url = new URL(`/api${path}`, 'https://demo.invalid')
  url.searchParams.sort()
  return `GET ${url.pathname.slice(4)}${url.search}`
}

let indexPromise: Promise<DemoIndex> | undefined

async function demoResponse(path: string, init?: RequestInit): Promise<Response> {
  if ((init?.method ?? 'GET').toUpperCase() !== 'GET' || path.includes('/oauth/')) demoBlocked()
  init?.signal?.throwIfAborted()
  // Ein fehlender Datensatz darf niemals auf das Backend zurückfallen.
  indexPromise ??= fetch(`${import.meta.env.BASE_URL}demo-daten/index.json`).then(async res => {
    if (!res.ok) throw new ApiError(res.status, 'Demo: Datenindex konnte nicht geladen werden')
    return res.json() as Promise<DemoIndex>
  }).catch(error => { indexPromise = undefined; throw error })
  const index = await indexPromise
  init?.signal?.throwIfAborted()
  const filename = index[demoKey(path)]
  if (!filename) throw new ApiError(404, 'Demo: Für diese Auswahl sind keine Beispieldaten aufgezeichnet')
  if (!/^[a-zA-Z0-9_-]+\.(json|pdf|xml)$/.test(filename)) {
    throw new ApiError(500, 'Demo: Ungültiger Dateneintrag')
  }
  const res = await fetch(`${import.meta.env.BASE_URL}demo-daten/${filename}`, { signal: init?.signal })
  if (!res.ok || !filename.endsWith('.json')) return res
  const recorded = await res.json() as { status: number; body: unknown }
  return new Response(recorded.status === 204 ? null : JSON.stringify(recorded.body), {
    status: recorded.status, headers: { 'Content-Type': 'application/json' },
  })
}

/** Response-Zugang erhält spezielle Fehlerkörper und Download-Header. */
async function response(path: string, init?: RequestInit): Promise<Response> {
  return isDemo ? demoResponse(path, init) : fetch(`/api${path}`, init)
}

async function checkedResponse(path: string, init?: RequestInit): Promise<Response> {
  // FormData (Datei-Upload): KEIN JSON-Content-Type setzen - der Browser setzt den
  // multipart/form-data-Header inkl. boundary selbst. Sonst schlägt der Upload fehl.
  const isForm = typeof FormData !== 'undefined' && init?.body instanceof FormData
  const res = await response(path, {
    ...init,
    headers: { ...(isForm ? {} : { 'Content-Type': 'application/json' }), ...init?.headers },
  })
  if (!res.ok) {
    const body = await res.text().catch(() => '')
    // Extrahiert lesbaren Text aus FastAPI-Fehler {"detail":"..."} statt rohem JSON
    let message = body
    try {
      const parsed = JSON.parse(body)
      if (typeof parsed?.detail === 'string') message = parsed.detail
      else if (Array.isArray(parsed?.detail)) {
        message = parsed.detail.map((e: { msg?: string }) => e.msg ?? '').join('; ')
      }
    } catch { /* body war kein JSON → Rohtext behalten */ }
    throw new ApiError(res.status, message || `HTTP ${res.status}: ${path}`)
  }
  return res
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await checkedResponse(path, init)
  // 204 No Content (z.B. DELETE) oder leerer Body: kein JSON zu parsen.
  if (res.status === 204) return undefined as T
  const text = await res.text()
  return (text ? JSON.parse(text) : undefined) as T
}

export const apiClient = {
  response,
  getBlob: async (path: string, signal?: AbortSignal) => (await checkedResponse(path, { signal })).blob(),
  postBlob: async (path: string, body: unknown) => (await checkedResponse(path, { method: 'POST', body: JSON.stringify(body) })).blob(),
  get:    <T>(path: string, signal?: AbortSignal) => request<T>(path, { signal }),
  post:   <T>(path: string, body: unknown)         => request<T>(path, { method: 'POST', body: JSON.stringify(body) }),
  put:    <T>(path: string, body: unknown)         => request<T>(path, { method: 'PUT', body: JSON.stringify(body) }),
  patch:  <T>(path: string, body: unknown)         => request<T>(path, { method: 'PATCH', body: JSON.stringify(body) }),
  delete: <T>(path: string)                        => request<T>(path, { method: 'DELETE' }),
  upload: <T>(path: string, form: FormData)        => request<T>(path, { method: 'POST', body: form }),
}
