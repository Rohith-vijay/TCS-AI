import {
  Alert, Button, Card, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, Stack, Table, TableBody,
  TableCell, TableHead, TablePagination, TableRow, TextField,
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, apiGet, errorText, qs, type Category, type Page, type Product } from '../api/client'
import { hasRole, useAuth } from '../auth'
import PageHeader from '../components/PageHeader'
import StatusChip from '../components/StatusChip'
import { money, pct } from '../format'

const margin = (p: Product) =>
  p.cost_price && p.selling_price && Number(p.selling_price) > 0
    ? ((Number(p.selling_price) - Number(p.cost_price)) / Number(p.selling_price)) * 100
    : null

export default function ProductsPage() {
  const { me } = useAuth()
  const canEdit = hasRole(me, ['admin', 'inventory'])
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState('')
  const [page, setPage] = useState(0)
  const [editing, setEditing] = useState<Product | null>(null)
  const cats = useQuery({ queryKey: ['categories'], queryFn: () => apiGet<Page<Category>>('/categories?page_size=100') })
  const catName = new Map(cats.data?.items.map((c) => [c.id, c.name]))
  const q = useQuery({
    queryKey: ['products', search, category, page],
    queryFn: () => apiGet<Page<Product>>(`/products${qs({ q: search || undefined, category_id: category, page: page + 1, page_size: 25 })}`),
  })
  return (
    <Stack spacing={2}>
      <PageHeader
        title="Products"
        subtitle="Products without cost or selling price are left out of recommendations"
        actions={<>
          <TextField size="small" label="Search SKU / name" value={search} onChange={(e) => { setSearch(e.target.value); setPage(0) }} />
          <TextField select size="small" label="Category" value={category} onChange={(e) => { setCategory(e.target.value); setPage(0) }} sx={{ minWidth: 180 }}>
            <MenuItem value="">All categories</MenuItem>
            {cats.data?.items.map((c) => <MenuItem key={c.id} value={c.id}>{c.name}</MenuItem>)}
          </TextField>
        </>}
      />
      {q.error && <Alert severity="error">{errorText(q.error)}</Alert>}
      {q.isLoading && <CircularProgress />}
      {q.data && (
        <Card>
          <Table size="small">
            <TableHead><TableRow>
              <TableCell>SKU</TableCell><TableCell>Name</TableCell><TableCell>Category</TableCell><TableCell align="right">Cost</TableCell>
              <TableCell align="right">Price</TableCell><TableCell align="right">Margin</TableCell><TableCell>Status</TableCell>{canEdit && <TableCell />}
            </TableRow></TableHead>
            <TableBody>
              {q.data.items.map((p) => (
                <TableRow key={p.id} hover>
                  <TableCell><b>{p.sku}</b></TableCell>
                  <TableCell>{p.name}</TableCell>
                  <TableCell>{(p.category_id && catName.get(p.category_id)) ?? '—'}</TableCell>
                  <TableCell align="right" sx={{ color: p.cost_price ? undefined : 'error.main' }}>{p.cost_price ? money(p.cost_price) : 'missing'}</TableCell>
                  <TableCell align="right" sx={{ color: p.selling_price ? undefined : 'error.main' }}>{p.selling_price ? money(p.selling_price) : 'missing'}</TableCell>
                  <TableCell align="right">{pct(margin(p), 1)}</TableCell>
                  <TableCell><StatusChip status={p.status} /></TableCell>
                  {canEdit && <TableCell><Button size="small" onClick={() => setEditing(p)}>Edit</Button></TableCell>}
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <TablePagination component="div" count={q.data.total} page={page} rowsPerPage={25} rowsPerPageOptions={[25]} onPageChange={(_, p) => setPage(p)} />
        </Card>
      )}
      {editing && <EditProduct product={editing} onClose={() => setEditing(null)} />}
    </Stack>
  )
}

function EditProduct({ product, onClose }: { product: Product; onClose: () => void }) {
  const qc = useQueryClient()
  const [cost, setCost] = useState(product.cost_price ?? '')
  const [price, setPrice] = useState(product.selling_price ?? '')
  const [status, setStatus] = useState(product.status)
  const m = useMutation({
    mutationFn: () => api(`/products/${product.id}`, { method: 'PATCH', json: { cost_price: cost, selling_price: price, status } }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['products'] })
      qc.invalidateQueries({ queryKey: ['data-quality'] })
      onClose()
    },
  })
  return (
    <Dialog open onClose={onClose} fullWidth>
      <DialogTitle>{product.sku} · {product.name}</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ mt: 1 }}>
          <TextField label="Cost price (₹)" type="number" value={cost} onChange={(e) => setCost(e.target.value)} />
          <TextField label="Selling price (₹)" type="number" value={price} onChange={(e) => setPrice(e.target.value)} />
          <TextField select label="Status" value={status} onChange={(e) => setStatus(e.target.value as Product['status'])}>
            <MenuItem value="active">Active</MenuItem><MenuItem value="inactive">Inactive</MenuItem><MenuItem value="discontinued">Discontinued</MenuItem>
          </TextField>
          {m.error && <Alert severity="error">{errorText(m.error)}</Alert>}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" disabled={!cost || !price || m.isPending} onClick={() => m.mutate()}>Save</Button>
      </DialogActions>
    </Dialog>
  )
}
