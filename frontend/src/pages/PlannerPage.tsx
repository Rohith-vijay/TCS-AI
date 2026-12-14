import {
  Alert, Box, Button, Card, CardContent, Checkbox, Chip, CircularProgress, Collapse, FormControlLabel, IconButton, MenuItem,
  Stack, Switch, Table, TableBody, TableCell, TableHead, TablePagination, TableRow, TextField, Tooltip, Typography,
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Fragment, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  apiGet, apiPost, errorText, qs, type CampaignDetail, type Job, type Objective, type Page, type Recommendation, type Run, type Store,
} from '../api/client'
import { hasRole, useAuth } from '../auth'
import Kpi from '../components/Kpi'
import StatusChip from '../components/StatusChip'
import ValueKindChip from '../components/ValueKindChip'
import { count, label, money, pct } from '../format'

const OBJECTIVES: { value: Objective; text: string }[] = [
  { value: 'clear_excess', text: 'Clear excess stock (maximise units)' },
  { value: 'grow_revenue', text: 'Grow revenue' },
  { value: 'protect_margin', text: 'Protect margin' },
]

export default function PlannerPage() {
  const { me } = useAuth()
  const canGenerate = hasRole(me, ['admin', 'marketing'])
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [objective, setObjective] = useState<Objective>('clear_excess')
  const [budget, setBudget] = useState('50000')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [storeId, setStoreId] = useState('')
  const [runId, setRunId] = useState<string | null>(null)
  const [selectedOnly, setSelectedOnly] = useState(false)
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(0)
  const [pageSize, setPageSize] = useState(25)
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [open, setOpen] = useState<string | null>(null)
  const [name, setName] = useState('')

  const stores = useQuery({ queryKey: ['stores'], queryFn: () => apiGet<Page<Store>>('/stores?page_size=100') })

  const generate = useMutation({
    mutationFn: () =>
      apiPost<Job>('/ai/recommendations/generate', {
        objective,
        budget,
        ...(start ? { start_date: start } : {}),
        ...(end ? { end_date: end } : {}),
        store_ids: storeId ? [storeId] : [],
      }),
    onSuccess: (j) => {
      setRunId(j.run_id)
      setPage(0)
      setPicked(new Set())
    },
  })

  const run = useQuery({
    queryKey: ['run', runId],
    queryFn: () => apiGet<Run>(`/ai/runs/${runId}`),
    enabled: Boolean(runId),
    refetchInterval: (q) => (q.state.data && ['queued', 'running'].includes(q.state.data.status) ? 1500 : false),
  })
  const runDone = !runId || run.data?.status === 'succeeded'

  const recs = useQuery({
    queryKey: ['recs', runId, selectedOnly, status, page, pageSize],
    queryFn: () =>
      apiGet<Page<Recommendation>>(
        `/ai/recommendations${qs({ run_id: runId, selected: selectedOnly || undefined, status, page: page + 1, page_size: pageSize })}`,
      ),
    enabled: runDone,
  })

  // default campaign selection = the optimizer's picks on the visible page
  useEffect(() => {
    if (recs.data && picked.size === 0) setPicked(new Set(recs.data.items.filter((r) => r.selected).map((r) => r.id)))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [recs.data])

  const firstRunId = recs.data?.items[0]?.run_id
  const create = useMutation({
    mutationFn: () =>
      apiPost<CampaignDetail>('/campaigns', { name: name || `Plan ${new Date().toISOString().slice(0, 10)}`, recommendation_ids: [...picked] }),
    onSuccess: (c) => {
      qc.invalidateQueries({ queryKey: ['campaigns'] })
      navigate(`/campaigns/${c.id}`)
    },
  })

  const pickAllSelected = async () => {
    const ids: string[] = []
    for (let p = 1; ; p++) {
      const r = await apiGet<Page<Recommendation>>(`/ai/recommendations${qs({ run_id: runId, selected: true, page: p, page_size: 100 })}`)
      ids.push(...r.items.map((x) => x.id))
      if (p * 100 >= r.total) break
    }
    setPicked(new Set(ids))
  }

  const toggle = (id: string) => setPicked((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n })
  const m = run.data?.metrics

  return (
    <Stack spacing={3}>
      <Typography variant="h5">Promotion planner</Typography>
      {canGenerate && (
        <Card variant="outlined">
          <CardContent>
            <Stack direction="row" spacing={2} useFlexGap sx={{ flexWrap: 'wrap', alignItems: 'center' }}>
              <TextField select label="Objective" value={objective} onChange={(e) => setObjective(e.target.value as Objective)} sx={{ minWidth: 280 }}>
                {OBJECTIVES.map((o) => <MenuItem key={o.value} value={o.value}>{o.text}</MenuItem>)}
              </TextField>
              <TextField label="Discount budget (₹)" type="number" value={budget} onChange={(e) => setBudget(e.target.value)} sx={{ width: 180 }} />
              <TextField label="Start" type="date" value={start} onChange={(e) => setStart(e.target.value)} slotProps={{ inputLabel: { shrink: true } }} helperText="default: next Monday" />
              <TextField label="End" type="date" value={end} onChange={(e) => setEnd(e.target.value)} slotProps={{ inputLabel: { shrink: true } }} helperText="default: 14 days" />
              <TextField select label="Store" value={storeId} onChange={(e) => setStoreId(e.target.value)} sx={{ minWidth: 200 }}>
                <MenuItem value="">All stores</MenuItem>
                {stores.data?.items.map((s) => <MenuItem key={s.id} value={s.id}>{s.name}</MenuItem>)}
              </TextField>
              <Button variant="contained" size="large" onClick={() => generate.mutate()} disabled={generate.isPending || !runDone}>
                {generate.isPending || !runDone ? 'Generating…' : 'Generate recommendations'}
              </Button>
            </Stack>
            {generate.error && <Alert severity="error" sx={{ mt: 2 }}>{errorText(generate.error)}</Alert>}
          </CardContent>
        </Card>
      )}

      {runId && run.data?.status === 'failed' && <Alert severity="error">Run failed: {String(m?.error)}</Alert>}
      {runId && !runDone && run.data?.status !== 'failed' && (
        <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}><CircularProgress size={20} /><Typography>Running forecast, uplift, feasibility and optimizer…</Typography></Stack>
      )}
      {m && run.data?.status === 'succeeded' && (
        <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: 'repeat(auto-fill, minmax(190px, 1fr))' }}>
          <Kpi title="Candidates evaluated" value={count(m.candidates)} />
          <Kpi title="Selected within budget" value={count(m.selected)} kind="estimate" />
          <Kpi title={`Discount cost / budget`} value={`${money(m.discount_cost)} / ${money(m.budget)}`} kind="estimate" />
          <Kpi title="Excluded (no cost/price)" value={count(m.excluded?.missing_cost_or_price)} />
          <Kpi title="Solver" value={label(String(m.solver_status).toLowerCase())} />
        </Box>
      )}

      <Card variant="outlined">
        <CardContent>
          <Stack direction="row" spacing={2} useFlexGap sx={{ alignItems: 'center', flexWrap: 'wrap', mb: 1 }}>
            <Typography variant="h6" sx={{ flexGrow: 1 }}>
              Recommendations {runId ? '' : '(latest run)'} <ValueKindChip kind="estimate" />
            </Typography>
            <FormControlLabel control={<Switch checked={selectedOnly} onChange={(e) => { setSelectedOnly(e.target.checked); setPage(0) }} />} label="Selected only" />
            <TextField select size="small" label="Feasibility" value={status} onChange={(e) => { setStatus(e.target.value); setPage(0) }} sx={{ width: 150 }}>
              <MenuItem value="">All</MenuItem>
              <MenuItem value="feasible">Feasible</MenuItem>
              <MenuItem value="flagged">Flagged</MenuItem>
              <MenuItem value="rejected">Rejected</MenuItem>
            </TextField>
            {canGenerate && (
              <>
                <Button onClick={pickAllSelected}>Pick all optimizer selections</Button>
                <TextField size="small" label="Campaign name" value={name} onChange={(e) => setName(e.target.value)} />
                <Button variant="contained" disabled={picked.size === 0 || create.isPending} onClick={() => create.mutate()}>
                  Create campaign ({picked.size})
                </Button>
              </>
            )}
          </Stack>
          {create.error && <Alert severity="error" sx={{ mb: 1 }}>{errorText(create.error)}</Alert>}
          {recs.error && <Alert severity="error">{errorText(recs.error)}</Alert>}
          {recs.data && recs.data.total === 0 && <Alert severity="info">No recommendations yet{canGenerate ? ': generate a run above.' : '.'}</Alert>}
          {recs.data && recs.data.total > 0 && (
            <>
              <Typography variant="body2" color="text.secondary">
                Run {firstRunId?.slice(0, 8)} · window {recs.data.items[0]?.start_date} → {recs.data.items[0]?.end_date}
              </Typography>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    {canGenerate && <TableCell padding="checkbox" />}
                    <TableCell>#</TableCell>
                    <TableCell>Product</TableCell>
                    <TableCell>Store</TableCell>
                    <TableCell align="right">Discount</TableCell>
                    <TableCell align="right">Available</TableCell>
                    <TableCell align="right">Exp. units</TableCell>
                    <TableCell align="right">Exp. revenue</TableCell>
                    <TableCell align="right">Margin</TableCell>
                    <TableCell align="right">Discount cost</TableCell>
                    <TableCell>Feasibility</TableCell>
                    <TableCell>Reasons</TableCell>
                    <TableCell />
                  </TableRow>
                </TableHead>
                <TableBody>
                  {recs.data.items.map((r) => (
                    <Fragment key={r.id}>
                      <TableRow hover selected={r.selected}>
                        {canGenerate && (
                          <TableCell padding="checkbox">
                            <Checkbox size="small" checked={picked.has(r.id)} disabled={r.status === 'rejected'} onChange={() => toggle(r.id)} />
                          </TableCell>
                        )}
                        <TableCell>{r.rank}</TableCell>
                        <TableCell><b>{r.sku}</b> {r.product_name}</TableCell>
                        <TableCell>{r.store_name}</TableCell>
                        <TableCell align="right">{pct(r.discount_pct)}</TableCell>
                        <TableCell align="right">{count(r.available)}</TableCell>
                        <TableCell align="right">{count(r.expected_units)}</TableCell>
                        <TableCell align="right">{money(r.expected_revenue)}</TableCell>
                        <TableCell align="right">{pct(r.margin_pct, 1)}</TableCell>
                        <TableCell align="right">{money(r.discount_cost)}</TableCell>
                        <TableCell>
                          <Stack direction="row" spacing={0.5}><StatusChip status={r.status} />{r.selected && <Chip size="small" color="primary" label="selected" />}</Stack>
                        </TableCell>
                        <TableCell>{r.reasons.map((x) => <Chip key={x} size="small" variant="outlined" label={x} sx={{ mr: 0.5 }} />)}</TableCell>
                        <TableCell>
                          <Tooltip title="Why?"><IconButton size="small" onClick={() => setOpen(open === r.id ? null : r.id)}>{open === r.id ? '▴' : '▾'}</IconButton></Tooltip>
                        </TableCell>
                      </TableRow>
                      <TableRow>
                        <TableCell colSpan={13} sx={{ py: 0, borderBottom: open === r.id ? undefined : 'none' }}>
                          <Collapse in={open === r.id} unmountOnExit>
                            <Box sx={{ py: 1.5 }}>
                              <Typography variant="body2">{r.explanation}</Typography>
                              <Typography variant="caption" color="text.secondary">
                                Forecast ({r.input_snapshot.forecast?.status}, {r.input_snapshot.forecast?.history_weeks} weeks history): base {count(r.input_snapshot.forecast?.base_weekly)}/week,
                                seasonal index {JSON.stringify(r.input_snapshot.forecast?.seasonal_index)} · elasticity {r.input_snapshot.elasticity?.elasticity} ({r.input_snapshot.elasticity?.source}) ·
                                policy v{r.input_snapshot.policy?.version}: min margin {r.input_snapshot.policy?.min_margin_pct}%, max discount {r.input_snapshot.policy?.max_discount_pct}%
                              </Typography>
                            </Box>
                          </Collapse>
                        </TableCell>
                      </TableRow>
                    </Fragment>
                  ))}
                </TableBody>
              </Table>
              <TablePagination
                component="div"
                count={recs.data.total}
                page={page}
                rowsPerPage={pageSize}
                rowsPerPageOptions={[25, 50, 100]}
                onPageChange={(_, p) => setPage(p)}
                onRowsPerPageChange={(e) => { setPageSize(Number(e.target.value)); setPage(0) }}
              />
            </>
          )}
        </CardContent>
      </Card>
    </Stack>
  )
}
