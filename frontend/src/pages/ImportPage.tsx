import { Alert, Button, Card, CardContent, LinearProgress, Link, MenuItem, Stack, TextField, Typography } from '@mui/material'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api, apiGet, errorText, type ImportJob } from '../api/client'
import { useAuth } from '../auth'
import StatusChip from '../components/StatusChip'

const KINDS: Record<string, string[]> = {
  products: ['admin', 'inventory'],
  inventory: ['admin', 'inventory'],
  customers: ['admin'],
  sales: ['admin', 'analyst'],
}

async function download(path: string, filename: string) {
  const text = await api<string>(path, { raw: true })
  const url = URL.createObjectURL(new Blob([text], { type: 'text/csv' }))
  const a = Object.assign(document.createElement('a'), { href: url, download: filename })
  a.click()
  URL.revokeObjectURL(url)
}

export default function ImportPage() {
  const { me } = useAuth()
  const kinds = Object.keys(KINDS).filter((k) => me && KINDS[k].includes(me.role))
  const [kind, setKind] = useState(kinds[0] ?? 'products')
  const [file, setFile] = useState<File | null>(null)
  const [jobId, setJobId] = useState<string | null>(null)
  const upload = useMutation({
    mutationFn: () => {
      const form = new FormData()
      form.append('file', file!)
      return api<{ job_id: string }>(`/imports/${kind}`, { method: 'POST', form })
    },
    onSuccess: (r) => setJobId(r.job_id),
  })
  const job = useQuery({
    queryKey: ['import', jobId],
    queryFn: () => apiGet<ImportJob>(`/imports/${jobId}`),
    enabled: Boolean(jobId),
    refetchInterval: (q) => (q.state.data && ['queued', 'running'].includes(q.state.data.status) ? 1500 : false),
  })
  const j = job.data
  return (
    <Stack spacing={2} sx={{ maxWidth: 720 }}>
      <Typography variant="h5">Import CSV</Typography>
      <Card variant="outlined"><CardContent>
        <Stack spacing={2}>
          <TextField select label="Data" value={kind} onChange={(e) => setKind(e.target.value)}>
            {kinds.map((k) => <MenuItem key={k} value={k}>{k}</MenuItem>)}
          </TextField>
          <Link component="button" sx={{ alignSelf: 'flex-start' }} onClick={() => download(`/imports/templates/${kind}.csv`, `${kind}_template.csv`)}>
            Download {kind} template
          </Link>
          <Button variant="outlined" component="label">
            {file ? file.name : 'Choose .csv file'}
            <input hidden type="file" accept=".csv" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </Button>
          <Button variant="contained" disabled={!file || upload.isPending} onClick={() => upload.mutate()}>Upload</Button>
          {upload.error && <Alert severity="error">{errorText(upload.error)}</Alert>}
        </Stack>
      </CardContent></Card>
      {j && (
        <Card variant="outlined"><CardContent>
          <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}><Typography variant="h6">{j.filename}</Typography><StatusChip status={j.status} /></Stack>
          {['queued', 'running'].includes(j.status) && <LinearProgress sx={{ my: 1 }} />}
          <Typography variant="body2">Rows {j.total} · inserted {j.inserted} · updated {j.updated} · skipped {j.skipped} · rejected {j.rejected}</Typography>
          {j.error_message && <Alert severity="error" sx={{ mt: 1 }}>{j.error_message}</Alert>}
          {j.rejected > 0 && (
            <Button sx={{ mt: 1 }} onClick={() => download(`/imports/${j.id}/rejected.csv`, `rejected_${j.id.slice(0, 8)}.csv`)}>Download rejected rows</Button>
          )}
        </CardContent></Card>
      )}
    </Stack>
  )
}
