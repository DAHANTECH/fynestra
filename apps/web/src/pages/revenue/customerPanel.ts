import type { CustomerCreate, CustomerRow, CustomerUpdate } from '@/lib/api/customers'

export function customerPanelFormFromRow(customer: CustomerRow): CustomerUpdate {
  return {
    name: customer.name,
    display_name: customer.display_name ?? customer.name,
    email: customer.email ?? '',
    contact_person: customer.contact_person ?? customer.name,
    phone: customer.phone ?? '',
    ust_idnr: customer.ust_idnr ?? '',
    strasse: customer.strasse ?? '',
    plz: customer.plz ?? '',
    ort: customer.ort ?? '',
    land: customer.land ?? '',
    status: customer.status,
    testimonial_status: customer.testimonial_status,
    sha_version_override: customer.sha_version_override ?? '',
    notes: customer.notes ?? '',
    url: customer.url ?? '',
  }
}

export function customerPanelFormIsDirty(customer: CustomerRow, form: CustomerUpdate) {
  const initial = customerPanelFormFromRow(customer)
  return (
    initial.name !== (form.name ?? '') ||
    initial.display_name !== (form.display_name ?? '') ||
    initial.email !== (form.email ?? '') ||
    initial.contact_person !== (form.contact_person ?? '') ||
    initial.phone !== (form.phone ?? '') ||
    initial.ust_idnr !== (form.ust_idnr ?? '') ||
    initial.strasse !== (form.strasse ?? '') ||
    initial.plz !== (form.plz ?? '') ||
    initial.ort !== (form.ort ?? '') ||
    initial.land !== (form.land ?? '') ||
    initial.status !== form.status ||
    initial.testimonial_status !== form.testimonial_status ||
    initial.sha_version_override !== (form.sha_version_override ?? '') ||
    initial.notes !== (form.notes ?? '') ||
    initial.url !== (form.url ?? '')
  )
}

export function duplicateReviewConfirmLabel({
  action,
  currentIsPrimary,
  autoAdvanceReview,
  hasNext,
}: {
  action: 'merge' | 'keep'
  currentIsPrimary: boolean
  autoAdvanceReview: boolean
  hasNext: boolean
}) {
  const appendNext = autoAdvanceReview && hasNext
  if (action === 'keep') {
    return appendNext ? 'Getrennt lassen und nächsten öffnen' : 'Getrennt lassen'
  }
  if (currentIsPrimary) {
    return appendNext ? 'Zusammenführen und nächsten öffnen' : 'Zusammenführen'
  }
  return appendNext ? 'In Hauptkontakt übernehmen und nächsten öffnen' : 'In Hauptkontakt übernehmen'
}

export function shaReviewSaveLabel(hasNext: boolean) {
  return hasNext ? 'Speichern und nächsten Fall öffnen' : 'Speichern und Prüffall abschließen'
}

export const emptyCustomerCreate: CustomerCreate = {
  name: '',
  display_name: '',
  email: '',
  contact_person: '',
  phone: '',
  ust_idnr: '',
  strasse: '',
  plz: '',
  ort: '',
  land: 'DE',
  status: 'active',
  testimonial_status: 'unknown',
  notes: '',
  url: '',
}
