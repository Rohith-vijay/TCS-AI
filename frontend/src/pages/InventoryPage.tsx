import {
  Alert, Button, Card, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, Stack, Table, TableBody,
  TableCell, TableHead, TablePagination, TableRow, TextField, Typography,
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { apiGet, apiPost, errorText, qs, type InventoryRow, type Page, type Store } from '../api/client'
import { hasRole, useAuth } from '../auth'
import StatusChip from '../components/StatusChip'
import ValueKindChip from '../components/ValueKindChip'
import { count } from '../format'

export default function InventoryPage() {
  const { me } = useAuth()
  const canAdjust = hasRole(me, ['admin', 'inventory'])
  const [search, setSearch] = useState('')
  const [storeId, setStoreId] = useState('')
  const [stock, setStock] = useState('')
  const [page, setPage] = useState(0)
  const [adjusting, setAdjusting] = useState<InventoryRow | null>(null)
  const stores = useQuery({ queryKey: ['stores'], queryFn: () => apiGet<Page<Store>>('/stores?page_size=100') })
  const storeName = new Map(stores.data?.items.map((s) => [s.id, s.name]))
  const q = useQuery({
    queryKey: ['inventory', search, storeId, stock, page],
    queryFn: () => apiGet<Page<InventoryRow>>(`/inventory${qs({ q: search, store_id: storeId, stock_status: stock, page: page + 1, page_size: 25 })}`),
  })
  return (
    <Stack spacing={2}>
      <Stack direction="row" spacing={2} sx={{ alignItems: 'center' }}>
        <Typography variant="h5" sx={{ flexGrow: 1 }}>Inventory <ValueKindChip kind="actual" /></Typography>
        <TextField size="small" label="Search SKU / name" value={search} onChange={(e) => { setSearch(e.target.value); setPage(0) }} />
        <TextField select size="small" label="Store" value={storeId} onChange={(e) => { setStoreId(e.target.value); setPage(0) }} sx={{ minWidth: 200 }}>
          <MenuItem value="">All stores</MenuItem>
          {stores.data?.items.map((s) => <MenuItem key={s.id} value={s.id}>{s.name}</MenuItem>)}
        </TextField>
        <TextField select size="small" label="Stock" value={stock} onChange={(e) => { setStock(e.target.value); setPage(0) }} sx={{ width: 120 }}>
          <MenuItem value="">All</MenuItem><MenuItem value="low">Low</MenuItem><MenuItem value="ok">OK</MenuItem>
        </TextField>
      </Stack>
      {q.error && <Alert severity="error">{errorText(q.error)}</Alert>}
      {q.isLoading && <CircularProgress />}
      {q.data && (
        <Card variant="outlined">
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Product</TableCell><TableCell>Store</TableCell><TableCell align="right">On hand</TableCell>
                <TableCell align="right">Reserved</TableCell><TableCell align="right">Available</TableCell><TableCell align="right">Reorder level</TableCell>
                <TableCell>Status</TableCell><TableCell>Updated</TableCell>{canAdjust && <TableCell />}
              </TableRow>
            </TableHead>
            <TableBody>
              {q.data.items.map((r) => (
                <TableRow key={r.id} hover>
                  <TableCell><b>{r.sku}</b> {r.product_name}</TableCell>
                  <TableCell>{storeName.get(r.store_id) ?? r.store_id.slice(0, 8)}</TableCell>
                  <TableCell align="right">{count(r.on_hand)}</TableCell>
                  <TableCell align="right">{count(r.reserved)}</TableCell>
                  <TableCell align="right">{count(r.available)}</TableCell>
                  <TableCell align="right">{count(r.reorder_level)}</TableCell>
                  <TableCell><StatusChip status={r.stock_status} /></TableCell>
                  <TableCell>{r.updated_at.slice(0, 10)}</TableCell>
                  {canAdjust && <TableCell><Button size="small" onClick={() => setAdjusting(r)}>Adjust</Button></TableCell>}
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <TablePagination component="div" count={q.data.total} page={page} rowsPerPage={25} rowsPerPageOptions={[25]} onPageChange={(_, p) => setPage(p)} />
        </Card>
      )}
      {adjusting && <AdjustDialog row={adjusting} onClose={() => setAdjusting(null)} />}
    </Stack>
  )
}

function AdjustDialog({ row, onClose }: { row: InventoryRow; onClose: () => void }) {
  const qc = useQueryClient()
  const [delta, setDelta] = useState('')
  const [reason, setReason] = useState('adjustment')
  const [note, setNote] = useState('')
  const m = useMutation({
    mutationFn: () => apiPost('/inventory/adjustments', { store_id: row.store_id, product_id: row.product_id, qty_delta: Number(delta), reason, note: note || null }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['inventory'] })
      qc.invalidateQueries({ queryKey: ['dashboard'] })
      onClose()
    },
  })
  const valid = delta !== '' && Number.isInteger(Number(delta)) && Number(delta) !== 0
  return (
    <Dialog open onClose={onClose} fullWidth>
      <DialogTitle>Adjust stock · {row.sku}</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ mt: 1 }}>
          <Typography variant="body2">On hand {row.on_hand}, reserved {row.reserved}. On hand cannot drop below reserved stock.</Typography>
          <TextField label="Quantity change (+/-)" type="number" value={delta} onChange={(e) => setDelta(e.target.value)} autoFocus />
          <TextField select label="Reason" value={reason} onChange={(e) => setReason(e.target.value)}>
            <MenuItem value="receipt">Receipt</MenuItem><MenuItem value="adjustment">Adjustment</MenuItem><MenuItem value="transfer">Transfer</MenuItem>
          </TextField>
          <TextField label="Note" value={note} onChange={(e) => setNote(e.target.value)} />
          {m.error && <Alert severity="error">{errorText(m.error)}</Alert>}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" disabled={!valid || m.isPending} onClick={() => m.mutate()}>Save</Button>
      </DialogActions>
    </Dialog>
  )
}
