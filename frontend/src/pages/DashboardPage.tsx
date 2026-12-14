import { Alert, Box, Card, CardContent, CircularProgress, Stack, Table, TableBody, TableCell, TableHead, TableRow, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { apiGet, errorText, type Dashboard } from '../api/client'
import Kpi from '../components/Kpi'
import StatusChip from '../components/StatusChip'
import ValueKindChip from '../components/ValueKindChip'
import { count, label, money } from '../format'

const BLUE = '#257de0'
const AXIS = { fontSize: 12, fill: '#666666' }

export default function DashboardPage() {
  const q = useQuery({ queryKey: ['dashboard'], queryFn: () => apiGet<Dashboard>('/analytics/dashboard') })
  if (q.isLoading) return <CircularProgress />
  if (q.error) return <Alert severity="error">{errorText(q.error)}</Alert>
  const d = q.data!
  if (!d.last_sales_day) return <Alert severity="info">No sales yet. Import sales or run the demo seed.</Alert>
  const k = d.kpis
  const s = d.series
  type Row = { week: string; history?: number; forecast?: number }
  const units: Row[] = (s.weekly_sales?.points ?? []).map((p) => ({ week: p.week_ending, history: p.units }))
  // the dashed forecast starts at the last observed week so it continues the solid line
  if (units.length) units[units.length - 1].forecast = units[units.length - 1].history
  for (const p of s.forecast_units?.points ?? []) units.push({ week: p.week_ending, forecast: p.units })

  return (
    <Stack spacing={3}>
      <Typography variant="h5">Dashboard <Typography component="span" color="text.secondary">· sales through {d.last_sales_day}</Typography></Typography>
      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: 'repeat(auto-fill, minmax(210px, 1fr))' }}>
        <Kpi title="Revenue, last 28 days" value={money(k.revenue_28d?.value)} kind={k.revenue_28d?.value_kind} />
        <Kpi title="Units, last 28 days" value={count(k.units_28d?.value)} kind={k.units_28d?.value_kind} />
        <Kpi title="Forecast units, next 4 weeks" value={count(k.forecast_units_next_4w?.value)} kind={k.forecast_units_next_4w?.value_kind} />
        <Kpi title="Low-stock items" value={count(k.low_stock_items?.value)} kind={k.low_stock_items?.value_kind} />
        <Kpi title="Reserved for campaigns (units)" value={count(k.reserved_units?.value)} kind={k.reserved_units?.value_kind} />
        <Kpi title="Pending approvals" value={count(k.pending_approvals?.value)} kind={k.pending_approvals?.value_kind} />
        <Kpi title="Approved campaigns: expected revenue" value={money(k.approved_expected_revenue?.value)} kind={k.approved_expected_revenue?.value_kind} />
      </Box>

      <Card variant="outlined">
        <CardContent>
          <Stack direction="row" spacing={1} sx={{ alignItems: 'center', mb: 1 }}>
            <Typography variant="h6">Weekly units sold and 4-week forecast</Typography>
            {s.weekly_sales && <ValueKindChip kind={s.weekly_sales.value_kind} />}
            <ValueKindChip kind="forecast" />
          </Stack>
          <ResponsiveContainer width="100%" height={280}>
            <LineChart data={units} margin={{ left: 8, right: 16 }}>
              <CartesianGrid stroke="#eeeeee" vertical={false} />
              <XAxis dataKey="week" tick={AXIS} tickLine={false} axisLine={{ stroke: '#cccccc' }} minTickGap={24} />
              <YAxis tick={AXIS} tickLine={false} axisLine={false} tickFormatter={(v) => count(v)} width={70} />
              <Tooltip formatter={(v) => count(v as number)} />
              <Legend />
              <Line name={`Units (${s.weekly_sales?.value_kind ?? 'actual'})`} dataKey="history" stroke={BLUE} strokeWidth={2} dot={false} connectNulls={false} />
              <Line name="Units (forecast)" dataKey="forecast" stroke={BLUE} strokeWidth={2} strokeDasharray="6 4" dot={{ r: 4 }} />
            </LineChart>
          </ResponsiveContainer>
        </CardContent>
      </Card>

      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', lg: '3fr 2fr' } }}>
        <Card variant="outlined">
          <CardContent>
            <Stack direction="row" spacing={1} sx={{ alignItems: 'center', mb: 1 }}>
              <Typography variant="h6">Revenue by category, last 28 days</Typography>
              {s.category_revenue_28d && <ValueKindChip kind={s.category_revenue_28d.value_kind} />}
            </Stack>
            <ResponsiveContainer width="100%" height={300}>
              <BarChart data={s.category_revenue_28d?.points ?? []} layout="vertical" margin={{ left: 24, right: 16 }}>
                <CartesianGrid stroke="#eeeeee" horizontal={false} />
                <XAxis type="number" tick={AXIS} tickFormatter={(v) => money(v)} />
                <YAxis type="category" dataKey="category" tick={AXIS} width={110} />
                <Tooltip formatter={(v) => money(v as number)} />
                <Bar dataKey="revenue" name="Revenue" fill={BLUE} radius={[0, 4, 4, 0]} barSize={18} />
              </BarChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>
        <Card variant="outlined">
          <CardContent>
            <Stack direction="row" spacing={1} sx={{ alignItems: 'center', mb: 1 }}>
              <Typography variant="h6">Campaigns by status</Typography>
              <ValueKindChip kind="actual" />
            </Stack>
            <Table size="small">
              <TableHead><TableRow><TableCell>Status</TableCell><TableCell align="right">Campaigns</TableCell></TableRow></TableHead>
              <TableBody>
                {(s.campaigns_by_status?.points ?? []).map((p) => (
                  <TableRow key={p.status}><TableCell><StatusChip status={p.status} /></TableCell><TableCell align="right">{p.count}</TableCell></TableRow>
                ))}
              </TableBody>
            </Table>
            <Typography variant="h6" sx={{ mt: 3 }}>Stock status</Typography>
            <Table size="small">
              <TableBody>
                {(s.stock_status?.points ?? []).map((p) => (
                  <TableRow key={p.status}><TableCell>{label(p.status)}</TableCell><TableCell align="right">{count(p.count)}</TableCell></TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      </Box>
    </Stack>
  )
}
