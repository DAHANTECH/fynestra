import type { Rechtsform } from './kernView'
import PillSwitch from './PillSwitch'
import type { CSSProperties } from 'react'

interface RechtsformSwitchProps {
  value: Rechtsform
  onChange: (value: Rechtsform) => void
  testIdPrefix: string
  compact?: boolean
  style?: CSSProperties
}

export default function RechtsformSwitch({ value, onChange, testIdPrefix, compact = false, style }: RechtsformSwitchProps) {
  const baseStyle: CSSProperties = {
    width: compact ? 300 : 320,
    maxWidth: '100%',
    flexShrink: 0,
  }
  return (
    <PillSwitch<Rechtsform>
      value={value}
      onChange={onChange}
      testIdPrefix={testIdPrefix}
      size={compact ? 'xs' : 'sm'}
      style={{ ...baseStyle, ...style }}
      options={[{ v: 'eu', label: 'Einzelunternehmen' }, { v: 'gmbh', label: 'GmbH' }]}
    />
  )
}
