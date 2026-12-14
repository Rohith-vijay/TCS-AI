import { Chip, Tooltip } from '@mui/material'
import type { ValueKind } from '../api/client'

const HELP: Record<ValueKind, string> = {
  actual: 'Recorded data',
  synthetic: 'Generated demo data',
  forecast: 'Predicted by the baseline forecast',
  estimate: 'Model estimate (uplift / optimizer)',
}
const COLOR = { actual: 'success', synthetic: 'default', forecast: 'info', estimate: 'warning' } as const

export default function ValueKindChip({ kind }: { kind: ValueKind }) {
  return (
    <Tooltip title={HELP[kind]}>
      <Chip size="small" variant="outlined" color={COLOR[kind]} label={kind} />
    </Tooltip>
  )
}
