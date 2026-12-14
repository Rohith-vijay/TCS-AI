import {
  Alert, Box, Button, Card, CardContent, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, Stack, Table,
  TableBody, TableCell, TableHead, TablePagination, TableRow, TextField, Typography,
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link as RouterLink, useNavigate, useParams } from 'react-router-dom'
import { apiGet, apiPost, errorText, qs, type Campaign, type CampaignDetail, type Page, type Performance } from '../api/client'
import Kpi from '../components/Kpi'
import StatusChip from '../components/StatusChip'
import ValueKindChip from '../components/ValueKindChip'
import { count, label, money, pct } from '../format'

const STATUSES = ['draft', 'submitted', 'approved', 'rejected', 'completed', 'cancelled']

export default function CampaignsPage() {
  const { id } = useParams()
  return id ? <CampaignDetailView id={id} /> : <CampaignList />
}

function CampaignList() {
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(0)
  const navigate = useNavigate()
  const q = useQuery({
    queryKey: ['campaigns', status, page],
    queryFn: () => apiGet<Page<Campaign>>(`/campaigns${qs({ status, page: page + 1, page_size: 20 })}`),
  })
  return (
    <Stack spacing={2}>
      <Stack direction="row" sx={{ alignItems: 'center' }}>
        <Typography variant="h5" sx={{ flexGrow: 1 }}>Campaigns</Typography>
        <TextField select size="small" label="Status" value={status} onChange={(e) => { setStatus(e.target.value); setPage(0) }} sx={{ width: 180 }}>
          <MenuItem value="">All</MenuItem>
          {STATUSES.map((s) => <MenuItem key={s} value={s}>{label(s)}</MenuItem>)}
        </TextField>
      </Stack>
      {q.error && <Alert severity="error">{errorText(q.error)}</Alert>}
      {q.isLoading && <CircularProgress />}
      {q.data && (
        <Card variant="outlined">
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Name</TableCell><TableCell>Status</TableCell><TableCell>Objective</TableCell><TableCell>Dates</TableCell>
                <TableCell align="right">Items</TableCell><TableCell align="right">Max discount</TableCell><TableCell align="right">Budget</TableCell>
                <TableCell align="right">Exp. revenue <ValueKindChip kind="estimate" /></TableCell><TableCell>Finance review</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {q.data.items.map((c) => (
                <TableRow key={c.id} hover sx={{ cursor: 'pointer' }} onClick={() => navigate(`/campaigns/${c.id}`)}>
                  <TableCell>{c.name}</TableCell>
                  <TableCell><StatusChip status={c.status} /></TableCell>
                  <TableCell>{c.objective ? label(c.objective) : '—'}</TableCell>
                  <TableCell>{c.start_date} → {c.end_date}</TableCell>
                  <TableCell align="right">{c.item_count}</TableCell>
                  <TableCell align="right">{pct(c.max_discount_pct)}</TableCell>
                  <TableCell align="right">{money(c.budget)}</TableCell>
                  <TableCell align="right">{money(c.expected_revenue)}</TableCell>
                  <TableCell>{c.needs_finance_review ? 'required' : '—'}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <TablePagination component="div" count={q.data.total} page={page} rowsPerPage={20} rowsPerPageOptions={[20]} onPageChange={(_, p) => setPage(p)} />
        </Card>
      )}
    </Stack>
  )
}

const ACTION_TEXT: Record<string, string> = {
  submit: 'Submit for approval',
  approve: 'Approve & reserve stock',
  reject: 'Reject',
  complete: 'Mark completed (release stock)',
  cancel: 'Cancel',
}

function CampaignDetailView({ id }: { id: string }) {
  const qc = useQueryClient()
  const [rejecting, setRejecting] = useState(false)
  const [comment, setComment] = useState('')
  const q = useQuery({ queryKey: ['campaign', id], queryFn: () => apiGet<CampaignDetail>(`/campaigns/${id}`) })
  const act = useMutation({
    mutationFn: ({ action, comment }: { action: string; comment?: string }) => apiPost<CampaignDetail>(`/campaigns/${id}/${action}`, comment ? { comment } : {}),
    onSuccess: (c) => {
      qc.setQueryData(['campaign', id], c)
      qc.invalidateQueries({ queryKey: ['campaigns'] })
      qc.invalidateQueries({ queryKey: ['dashboard'] })
      qc.invalidateQueries({ queryKey: ['inventory'] })
      setRejecting(false)
      setComment('')
    },
  })
  if (q.isLoading) return <CircularProgress />
  if (q.error) return <Alert severity="error">{errorText(q.error)}</Alert>
  const c = q.data!
  return (
    <Stack spacing={2}>
      <Button component={RouterLink} to="/campaigns" sx={{ alignSelf: 'flex-start' }}>← All campaigns</Button>
      <Stack direction="row" spacing={2} sx={{ alignItems: 'center' }}>
        <Typography variant="h5">{c.name}</Typography>
        <StatusChip status={c.status} />
        {c.needs_finance_review && <Alert severity="warning" sx={{ py: 0 }}>Discount above finance threshold: finance must approve</Alert>}
      </Stack>
      <Typography color="text.secondary">
        {c.objective ? label(c.objective) : 'No objective'} · {c.start_date} → {c.end_date}
      </Typography>
      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))' }}>
        <Kpi title="Items" value={count(c.item_count)} />
        <Kpi title="Budget" value={money(c.budget)} />
        <Kpi title="Expected units" value={count(c.expected_units)} kind="estimate" />
        <Kpi title="Expected revenue" value={money(c.expected_revenue)} kind="estimate" />
        <Kpi title="Expected margin" value={money(c.expected_margin)} kind="estimate" />
      </Box>
      <Stack direction="row" spacing={1}>
        {c.allowed_actions.map((a) => (
          <Button key={a} variant={a === 'reject' || a === 'cancel' ? 'outlined' : 'contained'} color={a === 'reject' ? 'error' : 'primary'}
            disabled={act.isPending} onClick={() => (a === 'reject' ? setRejecting(true) : act.mutate({ action: a }))}>
            {ACTION_TEXT[a] ?? a}
          </Button>
        ))}
        {c.allowed_actions.length === 0 && <Typography variant="body2" color="text.secondary">No actions available for your role at this stage.</Typography>}
      </Stack>
      {act.error && <Alert severity="error">{errorText(act.error)}</Alert>}

      {c.approvals.length > 0 && (
        <Card variant="outlined"><CardContent>
          <Typography variant="h6">Decisions</Typography>
          {c.approvals.map((a) => (
            <Typography key={a.id} variant="body2">{a.decided_at.slice(0, 16).replace('T', ' ')} · {a.stage} · <b>{a.decision}</b>{a.comment ? ` — ${a.comment}` : ''}</Typography>
          ))}
        </CardContent></Card>
      )}

      {['approved', 'completed'].includes(c.status) && <PerformanceCard id={c.id} />}

      <Card variant="outlined">
        <Table size="small">
          <TableHead>
            <TableRow>
              <TableCell>Product</TableCell><TableCell>Store</TableCell><TableCell align="right">Discount</TableCell>
              <TableCell align="right">Exp. units</TableCell><TableCell align="right">Exp. revenue</TableCell><TableCell align="right">Exp. margin</TableCell>
              <TableCell align="right">Reserved</TableCell><TableCell>Kind</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {c.items.map((i) => (
              <TableRow key={i.id}>
                <TableCell><b>{i.sku}</b> {i.product_name}</TableCell>
                <TableCell>{i.store_name}</TableCell>
                <TableCell align="right">{pct(i.discount_pct)}</TableCell>
                <TableCell align="right">{count(i.expected_units)}</TableCell>
                <TableCell align="right">{money(i.expected_revenue)}</TableCell>
                <TableCell align="right">{money(i.expected_margin)}</TableCell>
                <TableCell align="right">{count(i.reserved_qty)}</TableCell>
                <TableCell><ValueKindChip kind={i.value_kind} /></TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Card>

      <Dialog open={rejecting} onClose={() => setRejecting(false)} fullWidth>
        <DialogTitle>Reject campaign</DialogTitle>
        <DialogContent>
          <TextField autoFocus fullWidth multiline minRows={3} label="Reason (required)" value={comment} onChange={(e) => setComment(e.target.value)} sx={{ mt: 1 }} />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setRejecting(false)}>Back</Button>
          <Button color="error" variant="contained" disabled={!comment.trim() || act.isPending} onClick={() => act.mutate({ action: 'reject', comment })}>Reject</Button>
        </DialogActions>
      </Dialog>
    </Stack>
  )
}

function PerformanceCard({ id }: { id: string }) {
  const q = useQuery({ queryKey: ['performance', id], queryFn: () => apiGet<Performance>(`/campaigns/${id}/performance`) })
  if (q.isLoading) return <CircularProgress />
  if (q.error) return <Alert severity="error">{errorText(q.error)}</Alert>
  const p = q.data!
  const t = p.totals
  if (p.days_with_data === 0)
    return <Alert severity="info">Performance appears once sales for the campaign dates are loaded (campaign has not started in the data yet).</Alert>
  return (
    <Card variant="outlined"><CardContent>
      <Typography variant="h6">Performance · {p.days_with_data} of {p.days} days with sales data</Typography>
      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))', my: 2 }}>
        <Kpi title="Units sold" value={count(t.actual_units.value)} kind={t.actual_units.value_kind} />
        <Kpi title="Revenue" value={money(t.actual_revenue.value)} kind={t.actual_revenue.value_kind} />
        <Kpi title="Expected units (to date)" value={count(t.expected_units_to_date.value)} kind="estimate" />
        <Kpi title="Pre-campaign baseline (to date)" value={count(t.baseline_units_to_date.value)} kind="estimate" />
        <Kpi title="Lift vs baseline" value={t.lift_vs_baseline.value == null ? '—' : `${t.lift_vs_baseline.value.toFixed(2)}×`} kind="estimate" />
      </Box>
      <Table size="small">
        <TableHead><TableRow>
          <TableCell>Product</TableCell><TableCell>Store</TableCell><TableCell align="right">Discount</TableCell><TableCell align="right">Sold</TableCell>
          <TableCell align="right">Expected</TableCell><TableCell align="right">Baseline</TableCell><TableCell align="right">Lift</TableCell>
        </TableRow></TableHead>
        <TableBody>
          {p.items.map((i) => (
            <TableRow key={`${i.sku}-${i.store_name}`}>
              <TableCell><b>{i.sku}</b> {i.product_name}</TableCell><TableCell>{i.store_name}</TableCell>
              <TableCell align="right">{pct(i.discount_pct)}</TableCell><TableCell align="right">{count(i.actual_units)}</TableCell>
              <TableCell align="right">{count(i.expected_units_to_date)}</TableCell><TableCell align="right">{count(i.baseline_units_to_date)}</TableCell>
              <TableCell align="right">{i.lift_vs_baseline == null ? '—' : `${i.lift_vs_baseline.toFixed(2)}×`}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </CardContent></Card>
  )
}
