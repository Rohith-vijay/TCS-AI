import {
  Alert, Button, Card, CardContent, Checkbox, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, InputAdornment,
  ListItemText, MenuItem, Stack, Switch, Tab, Table, TableBody, TableCell, TableHead, TableRow, Tabs, TextField, Typography,
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { api, apiGet, apiPost, errorText, type Page, type Policy, type Role, type Store, type User } from '../api/client'
import { hasRole, useAuth } from '../auth'
import PageHeader from '../components/PageHeader'
import StatusChip from '../components/StatusChip'

const ROLES: Role[] = ['admin', 'marketing', 'inventory', 'finance', 'store', 'analyst']

export default function SettingsPage() {
  const { me } = useAuth()
  const isAdmin = hasRole(me, ['admin'])
  const [tab, setTab] = useState(0)
  return (
    <Stack spacing={2}>
      <PageHeader title="Settings" />
      <Tabs value={tab} onChange={(_, v) => setTab(v)}>
        <Tab label="Promotion policy" />
        {isAdmin && <Tab label="Users" />}
      </Tabs>
      {tab === 0 && <PolicyForm />}
      {tab === 1 && isAdmin && <Users />}
    </Stack>
  )
}

const FIELDS: { key: keyof Policy; label: string; help: string; unit: string }[] = [
  { key: 'min_margin_pct', label: 'Minimum margin after discount', help: 'Recommendations below this margin are rejected (MARGIN_BELOW_MIN)', unit: '%' },
  { key: 'max_discount_pct', label: 'Maximum discount', help: 'Higher discounts are rejected (DISCOUNT_ABOVE_MAX)', unit: '%' },
  { key: 'safety_buffer_pct', label: 'Stock safety buffer', help: 'Stock must cover expected units plus this buffer, otherwise flagged (STOCK_SHORT)', unit: '%' },
  { key: 'finance_review_discount_pct', label: 'Finance review above discount', help: 'Campaigns with a deeper discount need finance approval', unit: '%' },
  { key: 'finance_review_budget', label: 'Finance review above budget', help: 'Campaigns with a larger budget need finance approval', unit: '₹' },
]

function PolicyForm() {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['policy'], queryFn: () => apiGet<Policy>('/policy') })
  const [form, setForm] = useState<Record<string, string>>({})
  useEffect(() => {
    if (q.data) setForm(Object.fromEntries(FIELDS.map((f) => [f.key, String(q.data[f.key])])))
  }, [q.data])
  const save = useMutation({
    mutationFn: () => api<Policy>('/policy', { method: 'PUT', json: form }),
    onSuccess: (p) => qc.setQueryData(['policy'], p),
  })
  if (q.isLoading) return <CircularProgress />
  if (q.error) return <Alert severity="error">{errorText(q.error)}</Alert>
  return (
    <Card sx={{ maxWidth: 720 }}><CardContent>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        Version {q.data!.version} · changed {q.data!.updated_at.slice(0, 16).replace('T', ' ')} UTC. Saving creates a new version; past recommendations keep the version they were made with.
      </Typography>
      <Stack spacing={2}>
        {FIELDS.map((f) => (
          <TextField key={f.key} type="number" label={f.label} helperText={f.help} value={form[f.key] ?? ''}
            onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}
            slotProps={{ input: { endAdornment: <InputAdornment position="end">{f.unit}</InputAdornment> } }} />
        ))}
        {save.error && <Alert severity="error">{errorText(save.error)}</Alert>}
        {save.isSuccess && <Alert severity="success">Saved as version {save.data.version}.</Alert>}
        <Button variant="contained" sx={{ alignSelf: 'flex-start' }} disabled={save.isPending} onClick={() => save.mutate()}>Save policy</Button>
      </Stack>
    </CardContent></Card>
  )
}

function Users() {
  const qc = useQueryClient()
  const [inviting, setInviting] = useState(false)
  const users = useQuery({ queryKey: ['users'], queryFn: () => apiGet<Page<User>>('/users?page_size=100') })
  const stores = useQuery({ queryKey: ['stores'], queryFn: () => apiGet<Page<Store>>('/stores?page_size=100') })
  const storeName = new Map(stores.data?.items.map((s) => [s.id, s.name]))
  const update = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Record<string, unknown> }) => api(`/users/${id}`, { method: 'PATCH', json: body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['users'] }),
  })
  return (
    <Card><CardContent>
      <Stack direction="row" sx={{ mb: 1, alignItems: 'center' }}>
        <Typography variant="h6" sx={{ flexGrow: 1 }}>Users</Typography>
        <Button variant="contained" onClick={() => setInviting(true)}>Invite user</Button>
      </Stack>
      {update.error && <Alert severity="error" sx={{ mb: 1 }}>{errorText(update.error)}</Alert>}
      {users.isLoading && <CircularProgress />}
      <Table size="small">
        <TableHead><TableRow>
          <TableCell>Email</TableCell><TableCell>Name</TableCell><TableCell>Role</TableCell><TableCell>Stores</TableCell>
          <TableCell>Status</TableCell><TableCell>Last login</TableCell><TableCell>Active</TableCell>
        </TableRow></TableHead>
        <TableBody>
          {users.data?.items.map((u) => (
            <TableRow key={u.id}>
              <TableCell>{u.email}</TableCell>
              <TableCell>{u.full_name ?? '—'}</TableCell>
              <TableCell>
                <TextField select size="small" variant="standard" value={u.role}
                  onChange={(e) => update.mutate({ id: u.id, body: { role: e.target.value } })}>
                  {ROLES.map((r) => <MenuItem key={r} value={r}>{r}</MenuItem>)}
                </TextField>
              </TableCell>
              <TableCell>{u.store_ids.map((s) => <Chip key={s} size="small" label={storeName.get(s) ?? s.slice(0, 6)} sx={{ mr: 0.5 }} />)}</TableCell>
              <TableCell><StatusChip status={u.status} /></TableCell>
              <TableCell>{u.last_login_at ? u.last_login_at.slice(0, 16).replace('T', ' ') : '—'}</TableCell>
              <TableCell><Switch size="small" checked={u.is_active} onChange={(e) => update.mutate({ id: u.id, body: { is_active: e.target.checked } })} /></TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {inviting && <InviteDialog stores={stores.data?.items ?? []} onClose={() => setInviting(false)} />}
    </CardContent></Card>
  )
}

function InviteDialog({ stores, onClose }: { stores: Store[]; onClose: () => void }) {
  const qc = useQueryClient()
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [role, setRole] = useState<Role>('marketing')
  const [storeIds, setStoreIds] = useState<string[]>([])
  const m = useMutation({
    mutationFn: () => apiPost('/users/invite', { email, role, full_name: name || null, store_ids: storeIds }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['users'] }),
  })
  return (
    <Dialog open onClose={onClose} fullWidth>
      <DialogTitle>Invite user</DialogTitle>
      <DialogContent>
        {m.isSuccess ? (
          <Alert severity="success" sx={{ mt: 1 }}>Invitation created for {email}. The invite link is valid for 72 hours (in this local setup it is written to the API log).</Alert>
        ) : (
          <Stack spacing={2} sx={{ mt: 1 }}>
            <TextField label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoFocus />
            <TextField label="Full name" value={name} onChange={(e) => setName(e.target.value)} />
            <TextField select label="Role" value={role} onChange={(e) => setRole(e.target.value as Role)}>
              {ROLES.map((r) => <MenuItem key={r} value={r}>{r}</MenuItem>)}
            </TextField>
            <TextField select label="Stores (required for store role)" value={storeIds}
              slotProps={{ select: { multiple: true, renderValue: (v) => (v as string[]).map((id) => stores.find((s) => s.id === id)?.name).join(', ') } }}
              onChange={(e) => setStoreIds(e.target.value as unknown as string[])}>
              {stores.map((s) => (
                <MenuItem key={s.id} value={s.id}><Checkbox size="small" checked={storeIds.includes(s.id)} /><ListItemText primary={s.name} /></MenuItem>
              ))}
            </TextField>
            {m.error && <Alert severity="error">{errorText(m.error)}</Alert>}
          </Stack>
        )}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{m.isSuccess ? 'Close' : 'Cancel'}</Button>
        {!m.isSuccess && <Button variant="contained" disabled={!email || m.isPending} onClick={() => m.mutate()}>Send invite</Button>}
      </DialogActions>
    </Dialog>
  )
}
