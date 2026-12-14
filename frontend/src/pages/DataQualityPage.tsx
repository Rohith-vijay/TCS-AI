import { Alert, Box, Card, CardContent, Chip, CircularProgress, Stack, Table, TableBody, TableCell, TableHead, TableRow, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { apiGet, errorText, type DataQuality } from '../api/client'
import Kpi from '../components/Kpi'
import { count, pct } from '../format'

export default function DataQualityPage() {
  const q = useQuery({ queryKey: ['data-quality'], queryFn: () => apiGet<DataQuality>('/data-quality') })
  if (q.isLoading) return <CircularProgress />
  if (q.error) return <Alert severity="error">{errorText(q.error)}</Alert>
  const d = q.data!
  return (
    <Stack spacing={2}>
      <Typography variant="h5">Data quality</Typography>
      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: 'repeat(auto-fill, minmax(220px, 1fr))' }}>
        <Kpi title="Products missing cost/price" value={count(d.products_missing_cost_or_price.count)} />
        <Kpi title={`Inventory not updated in ${d.inventory_stale.days}+ days`} value={count(d.inventory_stale.count)} />
        <Kpi title="Rejected import rows" value={count(d.rejected_rows.total)} />
        <Kpi title="Synthetic share of daily sales" value={pct((d.synthetic_share.sales_daily?.share ?? 0) * 100)} kind="synthetic" />
      </Box>
      {d.products_missing_cost_or_price.count > 0 && (
        <Alert severity="warning">
          These products are excluded from recommendations until cost and price are set:{' '}
          {d.products_missing_cost_or_price.sample_skus.map((s) => <Chip key={s} size="small" label={s} sx={{ mr: 0.5 }} />)}
        </Alert>
      )}
      <Card variant="outlined"><CardContent>
        <Typography variant="h6">Stale inventory (oldest first)</Typography>
        <Table size="small">
          <TableHead><TableRow><TableCell>Store</TableCell><TableCell>SKU</TableCell><TableCell>Last updated</TableCell></TableRow></TableHead>
          <TableBody>
            {d.inventory_stale.sample.map((r) => (
              <TableRow key={`${r.store_code}-${r.sku}`}><TableCell>{r.store_code}</TableCell><TableCell>{r.sku}</TableCell><TableCell>{r.updated_at.slice(0, 10)}</TableCell></TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent></Card>
      <Card variant="outlined"><CardContent>
        <Typography variant="h6">Rejected import rows by kind</Typography>
        <Table size="small"><TableBody>
          {Object.entries(d.rejected_rows.by_kind).map(([k, v]) => <TableRow key={k}><TableCell>{k}</TableCell><TableCell align="right">{count(v)}</TableCell></TableRow>)}
          {Object.keys(d.rejected_rows.by_kind).length === 0 && <TableRow><TableCell>None</TableCell></TableRow>}
        </TableBody></Table>
      </CardContent></Card>
    </Stack>
  )
}
