import { Chip } from '@mui/material'

const COLOR: Record<string, 'default' | 'success' | 'warning' | 'error' | 'info' | 'primary'> = {
  feasible: 'success',
  flagged: 'warning',
  rejected: 'error',
  draft: 'default',
  submitted: 'info',
  approved: 'success',
  completed: 'primary',
  cancelled: 'default',
  queued: 'default',
  running: 'info',
  succeeded: 'success',
  failed: 'error',
  low: 'warning',
  ok: 'success',
  active: 'success',
  inactive: 'default',
  discontinued: 'default',
  invited: 'info',
  insufficient_history: 'warning',
}

export default function StatusChip({ status }: { status: string }) {
  return <Chip size="small" color={COLOR[status] ?? 'default'} label={status.replace(/_/g, ' ')} />
}
