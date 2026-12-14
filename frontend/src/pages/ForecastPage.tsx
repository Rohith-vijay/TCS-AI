import { Alert, Autocomplete, Box, Card, CardContent, CircularProgress, MenuItem, Stack, Table, TableBody, TableCell, TableHead, TableRow, TextField, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { apiGet, errorText, qs, type ForecastView, type Page, type Product, type Store } from '../api/client'
import Kpi from '../components/Kpi'
import PageHeader from '../components/PageHeader'
import StatusChip from '../components/StatusChip'
import ValueKindChip from '../components/ValueKindChip'
import { count, money, pct } from '../format'

const BLUE = '#257de0'
const AXIS = { fontSize: 12, fill: '#666666' }

export default function ForecastPage() {
  const [storeId, setStoreId] = useState('')
  const [product, setProduct] = useState<Product | null>(null)
  const [search, setSearch] = useState('')
  const stores = useQuery({ queryKey: ['stores'], queryFn: () => apiGet<Page<Store>>('/stores?page_size=100') })
  const products = useQuery({
    queryKey: ['products-search', search],
    queryFn: () => apiGet<Page<Product>>(`/products${qs({ q: search || undefined, page_size: 30 })}`),
  })
  const store = storeId || stores.data?.items[0]?.id || ''
  const fc = useQuery({
    queryKey: ['forecast', store, product?.id],
    queryFn: () => apiGet<ForecastView>(`/ai/forecast${qs({ store_id: store, product_id: product!.id })}`),
    enabled: Boolean(store && product),
  })
  const d = fc.data
  type Row = { week: string; history?: number; forecast?: number; promo?: boolean }
  const rows: Row[] = d ? d.history.map((h) => ({ week: h.week_ending, history: h.units, promo: h.promo })) : []
  if (d && rows.length) rows[rows.length - 1].forecast = rows[rows.length - 1].history
  d?.forecast.forEach((f) => rows.push({ week: f.week_ending, forecast: f.units }))

  return (
    <Stack spacing={2}>
      <PageHeader title="Forecast explorer" subtitle="Baseline = average of the last 4 non-promo, in-stock weeks × seasonal index from last year" />
      <Card><CardContent>
        <Stack direction="row" spacing={2} useFlexGap sx={{ flexWrap: 'wrap' }}>
          <TextField select label="Store" value={store} onChange={(e) => setStoreId(e.target.value)} sx={{ minWidth: 240 }}>
            {stores.data?.items.map((s) => <MenuItem key={s.id} value={s.id}>{s.name}</MenuItem>)}
          </TextField>
          <Autocomplete
            sx={{ minWidth: 380 }}
            options={products.data?.items ?? []}
            value={product}
            onChange={(_, v) => setProduct(v)}
            onInputChange={(_, v, reason) => reason === 'input' && setSearch(v)}
            getOptionLabel={(p) => `${p.sku} · ${p.name}`}
            isOptionEqualToValue={(a, b) => a.id === b.id}
            filterOptions={(x) => x}
            renderInput={(params) => <TextField {...params} label="Product (search SKU or name)" />}
          />
        </Stack>
      </CardContent></Card>
      {!product && <Alert severity="info">Choose a store and a product to see its sales history, forecast and discount scenarios.</Alert>}
      {fc.isLoading && product && <CircularProgress />}
      {fc.error && <Alert severity="error">{errorText(fc.error)}</Alert>}
      {d && (
        <>
          {d.status === 'insufficient_history' && <Alert severity="warning">Less than 12 weeks of history ({d.history_weeks} weeks): the forecast is rough.</Alert>}
          <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))' }}>
            <Kpi title="Baseline units / week" value={count(d.base_weekly)} kind="forecast" />
            <Kpi title="Next 4 weeks" value={count(d.forecast.reduce((s, f) => s + f.units, 0))} kind="forecast" />
            <Kpi title={`Elasticity (${d.elasticity.source}, ${d.elasticity.promos} promos)`} value={d.elasticity.elasticity.toFixed(2)} kind="estimate" />
            <Kpi title="Available stock" value={count(d.available)} kind="actual" />
            <Kpi title="Price / cost" value={`${money(d.selling_price)} / ${money(d.cost_price)}`} />
          </Box>
          <Card><CardContent>
            <Stack direction="row" spacing={1} sx={{ alignItems: 'center', mb: 1 }}>
              <Typography variant="h6">{d.sku} · {d.product_name} at {d.store.name}</Typography>
              <ValueKindChip kind={d.history[0]?.value_kind ?? 'actual'} /><ValueKindChip kind="forecast" />
            </Stack>
            <ResponsiveContainer width="100%" height={300}>
              <LineChart data={rows} margin={{ left: 8, right: 16 }}>
                <CartesianGrid stroke="#eeeeee" vertical={false} />
                <XAxis dataKey="week" tick={AXIS} tickLine={false} minTickGap={24} />
                <YAxis tick={AXIS} tickLine={false} axisLine={false} allowDecimals={false} width={48} />
                <Tooltip formatter={(v, n, item) => [`${count(v as number)}${(item?.payload as Row)?.promo && n !== 'Forecast' ? ' (promo week)' : ''}`, n]} />
                <Legend />
                <Line name="Units sold / week" dataKey="history" stroke={BLUE} strokeWidth={2}
                  dot={(p: { cx?: number; cy?: number; payload?: Row; index?: number }) => p.payload?.promo
                    ? <circle key={p.index} cx={p.cx} cy={p.cy} r={4} fill="#f47230" stroke="#fff" strokeWidth={2} />
                    : <g key={p.index} />} />
                <Line name="Forecast" dataKey="forecast" stroke={BLUE} strokeWidth={2} strokeDasharray="6 4" dot={{ r: 4 }} />
              </LineChart>
            </ResponsiveContainer>
            <Typography variant="caption" color="text.secondary">Orange dots mark promotion weeks (excluded from the baseline, like stock-out weeks).</Typography>
          </CardContent></Card>
          <Card><CardContent>
            <Stack direction="row" spacing={1} sx={{ alignItems: 'center', mb: 1 }}>
              <Typography variant="h6">Discount scenarios for the next 2 weeks</Typography><ValueKindChip kind="estimate" />
            </Stack>
            <Table size="small">
              <TableHead><TableRow>
                <TableCell>Discount</TableCell><TableCell align="right">Expected units</TableCell><TableCell align="right">Revenue</TableCell>
                <TableCell align="right">Margin %</TableCell><TableCell align="right">Margin</TableCell><TableCell align="right">Discount cost</TableCell>
                <TableCell>Feasibility</TableCell><TableCell>Reasons</TableCell>
              </TableRow></TableHead>
              <TableBody>
                {d.scenarios_2w.map((s) => (
                  <TableRow key={s.discount}>
                    <TableCell>{pct(s.discount * 100)}</TableCell>
                    <TableCell align="right">{count(s.expected_units)}</TableCell>
                    <TableCell align="right">{money(s.revenue)}</TableCell>
                    <TableCell align="right">{pct(s.margin_pct, 1)}</TableCell>
                    <TableCell align="right">{money(s.margin_value)}</TableCell>
                    <TableCell align="right">{money(s.discount_cost)}</TableCell>
                    <TableCell><StatusChip status={s.status} /></TableCell>
                    <TableCell>{s.reasons.join(', ') || '—'}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent></Card>
        </>
      )}
    </Stack>
  )
}
