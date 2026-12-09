// Die Perioden-Logik lebt jetzt zentral in @/lib/period (eine Quelle, von
// reports UND tax-package genutzt). Dieser Re-Export haelt die bestehenden
// reports-Importe und Tests unveraendert.
export {
  MONATE,
  GRAN_LABEL,
  buildPeriodParams,
  periodLabel,
  type Granularitaet,
} from '@/lib/period'
