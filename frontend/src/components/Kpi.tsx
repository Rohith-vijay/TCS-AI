import { Card, CardContent, Stack, Typography } from '@mui/material'
import type { ValueKind } from '../api/client'
import ValueKindChip from './ValueKindChip'

export default function Kpi({ title, value, kind }: { title: string; value: string; kind?: ValueKind }) {
  return (
    <Card variant="outlined">
      <CardContent>
        <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'center' }}>
          <Typography variant="body2" color="text.secondary">
            {title}
          </Typography>
          {kind && <ValueKindChip kind={kind} />}
        </Stack>
        <Typography variant="h5" sx={{ mt: 1 }}>
          {value}
        </Typography>
      </CardContent>
    </Card>
  )
}
