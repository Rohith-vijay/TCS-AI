import { Alert, Box, Button, Card, CardContent, CircularProgress, LinearProgress, Stack, Typography } from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { apiGet, apiPost, errorText, type Category, type Job, type Page, type Run, type Segment } from '../api/client'
import { hasRole, useAuth } from '../auth'
import PageHeader from '../components/PageHeader'
import ValueKindChip from '../components/ValueKindChip'
import { count, money } from '../format'

export default function SegmentsPage() {
  const { me } = useAuth()
  const qc = useQueryClient()
  const [runId, setRunId] = useState<string | null>(null)
  const segs = useQuery({ queryKey: ['segments'], queryFn: () => apiGet<Page<Segment>>('/ai/segments?page_size=50') })
  const cats = useQuery({ queryKey: ['categories'], queryFn: () => apiGet<Page<Category>>('/categories?page_size=100') })
  const catName = new Map(cats.data?.items.map((c) => [c.code, c.name]))
  const start = useMutation({ mutationFn: () => apiPost<Job>('/ai/segments/run'), onSuccess: (j) => setRunId(j.run_id) })
  const run = useQuery({
    queryKey: ['run', runId],
    queryFn: () => apiGet<Run>(`/ai/runs/${runId}`),
    enabled: Boolean(runId),
    refetchInterval: (q) => {
      const s = q.state.data?.status
      if (s && !['queued', 'running'].includes(s)) {
        qc.invalidateQueries({ queryKey: ['segments'] })
        return false
      }
      return 1500
    },
  })
  const busy = start.isPending || (run.data && ['queued', 'running'].includes(run.data.status))
  const items = segs.data?.items.filter((s) => s.method === 'kmeans') ?? []
  const total = items.reduce((s, x) => s + (x.definition.size ?? 0), 0)

  return (
    <Stack spacing={2}>
      <PageHeader
        title="Customer segments"
        subtitle="RFM (recency, frequency, monetary) + category spend share, clustered with KMeans (k = 4) over the last 90 days"
        actions={hasRole(me, ['admin', 'marketing', 'analyst']) && (
          <Button variant="contained" disabled={Boolean(busy)} onClick={() => start.mutate()}>{busy ? 'Clustering…' : 'Re-run segmentation'}</Button>
        )}
      />
      {start.error && <Alert severity="error">{errorText(start.error)}</Alert>}
      {run.data?.status === 'failed' && <Alert severity="error">{String(run.data.metrics?.error)}</Alert>}
      {segs.isLoading && <CircularProgress />}
      {segs.data && items.length === 0 && <Alert severity="info">No segments yet. Run segmentation to group customers.</Alert>}
      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: 'repeat(auto-fill, minmax(320px, 1fr))' }}>
        {items.map((s) => {
          const d = s.definition
          const shares = Object.entries(d.category_share ?? {}).sort((a, b) => b[1] - a[1])
          return (
            <Card key={s.id}><CardContent>
              <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'flex-start' }}>
                <Typography variant="h6">{s.name}</Typography><ValueKindChip kind={s.value_kind} />
              </Stack>
              <Typography variant="h4" sx={{ mt: 1 }}>{count(d.size)}</Typography>
              <Typography variant="body2" color="text.secondary">customers · {total ? Math.round((d.size / total) * 100) : 0}% of segmented</Typography>
              <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 1, my: 2 }}>
                <Stat label="Last visit" value={`${Math.round(d.avg_recency_days)} days`} />
                <Stat label="Visits" value={d.avg_frequency.toFixed(1)} />
                <Stat label="Spend" value={money(d.avg_monetary)} />
              </Box>
              <Typography variant="caption" color="text.secondary">Share of spend by category</Typography>
              {shares.slice(0, 5).map(([code, v]) => (
                <Box key={code} sx={{ mt: 0.75 }}>
                  <Stack direction="row" sx={{ justifyContent: 'space-between' }}>
                    <Typography variant="body2">{catName.get(code) ?? code}</Typography>
                    <Typography variant="body2" color="text.secondary">{Math.round(v * 100)}%</Typography>
                  </Stack>
                  <LinearProgress variant="determinate" value={v * 100} sx={{ height: 6, borderRadius: 3 }} />
                </Box>
              ))}
            </CardContent></Card>
          )
        })}
      </Box>
    </Stack>
  )
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <Box>
      <Typography variant="caption" color="text.secondary">{label}</Typography>
      <Typography variant="body1" sx={{ fontWeight: 600 }}>{value}</Typography>
    </Box>
  )
}
