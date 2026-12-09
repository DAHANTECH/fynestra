import { QueryClient } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useSpeichereJahresendPlan } from '@/lib/api/jahresendrechner'
import { grundwerte } from './hilfen'

const umgebung = vi.hoisted(() => ({ client: undefined as QueryClient | undefined }))
vi.mock('@tanstack/react-query', async importOriginal => ({
  ...await importOriginal<typeof import('@tanstack/react-query')>(),
  useQueryClient: () => umgebung.client,
  useMutation: (optionen: unknown) => optionen,
}))

// Die echten Mutation-Callbacks mit echtem Query-Cache und kontrollierter Antwortreihenfolge prüfen.
function callbacks() {
  return useSpeichereJahresendPlan(2026) as unknown as {
    onMutate: (plan: ReturnType<typeof grundwerte>) => Promise<{ version: number | undefined; passend: boolean }>
    onSuccess: (antwort: ReturnType<typeof grundwerte>, plan: ReturnType<typeof grundwerte>, kontext: { version: number | undefined; passend: boolean }) => void
  }
}
const key = ['jahresendrechner', 2026]
beforeEach(() => { umgebung.client = new QueryClient() })
describe('Speicherantworten im Plan-Cache', () => {
  it('bricht laufende Plan-Abfragen ab und setzt die Serverantwort ohne Invalidierung', async () => {
    const client = umgebung.client!, plan = grundwerte(2026)
    client.setQueryData(key, plan)
    const cancel = vi.spyOn(client, 'cancelQueries'), invalidate = vi.spyOn(client, 'invalidateQueries')
    const mutation = callbacks(), kontext = await mutation.onMutate(plan)
    expect(cancel).toHaveBeenCalledWith({ queryKey: key, exact: true })
    const antwort = { ...plan, kontostand: -100 }
    mutation.onSuccess(antwort, plan, kontext)
    expect(client.getQueryData(key)).toEqual(antwort)
    expect(invalidate).not.toHaveBeenCalled()
  })
  it('bewahrt lokale Änderungen während eines PUT und vor dessen Start', async () => {
    const client = umgebung.client!, alt = grundwerte(2026), neu = { ...alt, kontostand: -100 }
    client.setQueryData(key, alt)
    const mutation = callbacks(), kontext = await mutation.onMutate(alt)
    client.setQueryData(key, neu)
    mutation.onSuccess(alt, alt, kontext)
    expect(client.getQueryData(key)).toEqual(neu)
    const verspätet = await mutation.onMutate(alt)
    mutation.onSuccess(alt, alt, verspätet)
    expect(client.getQueryData(key)).toEqual(neu)
    const aktuell = await mutation.onMutate(neu)
    mutation.onSuccess(neu, neu, aktuell)
    expect(client.getQueryData(key)).toEqual(neu)
  })
})
