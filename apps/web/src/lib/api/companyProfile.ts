import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { apiClient } from './client'

// Vollprofil ist breiter (Steuer-Flags); hier nur die im Settings editierbaren Felder
// typisiert. Das GET liefert das ganze Profil, wir lesen die relevanten Keys daraus.
export interface UstJahresregel {
  jahr: number
  ab_monat: 1 | 4 | 7 | 10
  ust_rhythm: 'm' | 'q' | 'n'
  dauerfristverlaengerung_aktiv: 0 | 1
}
export interface UstFristen {
  jahre: UstJahresregel[]
  fristen: { periode: string; datum: string }[]
}

export interface CompanyProfile {
  ust_rhythm?: string | null
  dauerfristverlaengerung_aktiv?: number | null
  ust_fristen?: UstFristen | null
  ust_idnr_at?: string | null
  finanzamt_name?: string | null
  oss_kassenzeichen?: string | null
  steuerberater_de_name?: string | null
  steuerberater_de_email?: string | null
  steuerberater_de_anrede?: string | null
  steuerberater_at_name?: string | null
  steuerberater_at_email?: string | null
  steuerberater_at_cc?: string | null
  steuerberater_at_anrede?: string | null
  company_name?: string | null
  inhaber?: string | null
  strasse?: string | null
  plz?: string | null
  ort?: string | null
  land?: string | null
  email?: string | null
  telefon?: string | null
  website?: string | null
  iban?: string | null
  bic?: string | null
  bank_name?: string | null
  legal_form?: string | null
  paypal_me_handle?: string | null
  invoice_mail_subject_template?: string | null
  invoice_mail_body_template?: string | null
  invoice_mail_signature?: string | null
  datev_email_eingangsrechnung?: string | null
  datev_email_ausgangsrechnung?: string | null
  datev_email_sonstige?: string | null
  st_nr_de?: string | null
  ust_idnr?: string | null
  st_nr_at?: string | null
  finanzamt_nr?: string | null
  bundesland?: string | null
  /** Gewerbesteuer-Hebesatz in Prozent (REAL, z.B. 410 = Berlin). Editierbar ueber das
   *  Break-Even-Hebesatz-Dropdown (C1) - kanonisch hier, kein zweiter Speicherort. */
  gewst_hebesatz?: number | null
  /** GewSt aktiv (DB 0/1). Nur lesend - kein Schreibpfad in diesem Slice. */
  gewst_active?: number | null
  [key: string]: unknown
}

export type CompanyProfileUpdate = Partial<Record<
  | 'company_name' | 'inhaber' | 'strasse' | 'plz' | 'ort' | 'land'
  | 'email' | 'telefon' | 'website' | 'iban' | 'bic' | 'bank_name'
  | 'paypal_me_handle' | 'invoice_mail_subject_template'
  | 'invoice_mail_body_template' | 'invoice_mail_signature'
  | 'datev_email_eingangsrechnung' | 'datev_email_ausgangsrechnung' | 'datev_email_sonstige'
  | 'legal_form' | 'st_nr_de' | 'ust_idnr' | 'st_nr_at' | 'finanzamt_nr' | 'bundesland'
  | 'ust_idnr_at' | 'finanzamt_name' | 'oss_kassenzeichen' | 'steuerberater_de_name' | 'steuerberater_de_email' | 'steuerberater_de_anrede' | 'steuerberater_at_name' | 'steuerberater_at_email' | 'steuerberater_at_cc' | 'steuerberater_at_anrede',
  string | null
>>

/** Schreib-Body fuers company_profile-PUT: die Stammdaten-Felder (CompanyProfileUpdate, alle string)
 *  PLUS der numerische Gewerbesteuer-Hebesatz (C1). Bewusst ein eigener Typ statt gewst_hebesatz in
 *  CompanyProfileUpdate zu mischen: so bleibt `keyof CompanyProfileUpdate` (die Settings-Formularfelder)
 *  frei vom number-Feld, und der dynamische `body[key] = string|null`-Schreibpfad der Settings-Seite
 *  typt weiter sauber (sonst kollabiert er auf null|undefined). */
export type CompanyProfileWriteBody = CompanyProfileUpdate & { gewst_hebesatz?: number | null; ust_rhythm?: string; dauerfristverlaengerung_aktiv?: number; ust_fristen?: UstFristen | null }

export function useCompanyProfileQuery() {
  return useQuery({
    queryKey: ['company-profile'],
    queryFn: ({ signal }) =>
      apiClient.get<{ profile: CompanyProfile | null }>('/company-profile', signal),
  })
}

export function useUpdateCompanyProfile() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: CompanyProfileWriteBody) =>
      apiClient.put<{ profile: CompanyProfile | null }>('/company-profile', body),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['company-profile'] }) },
  })
}


export function ustRegelFuerPeriode(profil: Pick<CompanyProfile, 'ust_rhythm' | 'dauerfristverlaengerung_aktiv' | 'ust_fristen'>, jahr: number, monat: number) {
  const regel = profil.ust_fristen?.jahre
    .filter((r) => r.jahr === jahr && r.ab_monat <= monat)
    .sort((a, b) => b.ab_monat - a.ab_monat)[0]
  return {
    ust_rhythm: regel?.ust_rhythm ?? profil.ust_rhythm,
    dauerfristverlaengerung_aktiv: regel?.dauerfristverlaengerung_aktiv ?? profil.dauerfristverlaengerung_aktiv,
  }
}
