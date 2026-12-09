import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import { StaticRouter } from 'react-router-dom/server'
import { describe, expect, it, vi } from 'vitest'
import Page from './index'

vi.mock('@/lib/api/companyProfile', () => ({
  useCompanyProfileQuery: () => ({ data: { profile: null }, isLoading: false, isError: false }),
  useUpdateCompanyProfile: () => ({ isPending: false }),
}))
vi.mock('@/lib/api/customSettings', () => ({
  useCustomFieldsQuery: () => ({ data: [], isLoading: false }),
  useCreateCustomField: () => ({}), useUpdateCustomField: () => ({}), useDeleteCustomField: () => ({}),
}))

describe('Firmenprofil-Formular', () => {
  it('bietet für jede Spalte aus Migration 108 ein Feld und zeigt die UVA-Einstellungen', () => {
    const migration = readFileSync(new URL('../../../../api/migrations/108_company_profile_operator.sql', import.meta.url), 'utf8')
    const fields = [...migration.matchAll(/ADD COLUMN (\w+)/g)].map((match) => match[1])
    expect(fields).toHaveLength(10)
    const html = renderToStaticMarkup(<StaticRouter location="/settings"><Page /></StaticRouter>)
    for (const field of fields) expect(html).toContain(`name="${field}"`)
    expect(html).toContain('Voranmeldungsrhythmus')
    expect(html).toContain('Dauerfristverlängerung')
    expect(html).toContain('Jahresregel hinzufügen')
    expect(html).toContain('Einzelfrist hinzufügen')
    expect(html).toContain('Kassenzeichen aus der OSS-Registrierung')
  })
})
