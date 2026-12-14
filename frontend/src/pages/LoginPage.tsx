import AutoGraphIcon from '@mui/icons-material/AutoGraph'
import { Alert, Box, Button, Card, CardContent, Stack, Table, TableBody, TableCell, TableRow, TextField, Typography } from '@mui/material'
import { useState, type FormEvent } from 'react'
import { Navigate } from 'react-router-dom'
import { errorText } from '../api/client'
import { useAuth } from '../auth'

const DEMO = ['admin', 'marketing', 'inventory', 'finance', 'store', 'analyst']

export default function LoginPage() {
  const { me, login } = useAuth()
  const [email, setEmail] = useState('marketing@demo-retail.example')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  if (me) return <Navigate to="/" replace />

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await login(email, password)
    } catch (err) {
      setError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Box sx={{ minHeight: '100vh', display: 'grid', gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' } }}>
      <Box sx={{ display: { xs: 'none', md: 'flex' }, flexDirection: 'column', justifyContent: 'center', p: 8, color: 'white',
        background: 'linear-gradient(135deg, #0e3d7e 0%, #1b64be 60%, #00a888 100%)' }}>
        <AutoGraphIcon sx={{ fontSize: 56, mb: 2 }} />
        <Typography variant="h3" sx={{ fontWeight: 700, mb: 2 }}>AI Retail Promotion Planner</Typography>
        <Typography variant="h6" sx={{ fontWeight: 400, opacity: 0.9, maxWidth: 480 }}>
          Forecast demand, estimate promo uplift, check stock, margin and budget, and let the optimizer pick the
          discounts. Humans approve every campaign.
        </Typography>
      </Box>
      <Box sx={{ display: 'grid', placeItems: 'center', bgcolor: 'background.default', p: 2 }}>
      <Card sx={{ width: 440 }}>
        <CardContent sx={{ p: 4 }}>
          <Typography variant="h5" gutterBottom>Sign in</Typography>
          <Stack component="form" spacing={2} onSubmit={submit}>
            <TextField label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus />
            <TextField label="Password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            {error && <Alert severity="error">{error}</Alert>}
            <Button type="submit" variant="contained" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</Button>
          </Stack>
          <Typography variant="subtitle2" sx={{ mt: 3 }}>Demo logins (password = DEMO_PASSWORD used for the seed)</Typography>
          <Table size="small">
            <TableBody>
              {DEMO.map((r) => (
                <TableRow key={r} hover sx={{ cursor: 'pointer' }} onClick={() => setEmail(`${r}@demo-retail.example`)}>
                  <TableCell>{r}</TableCell>
                  <TableCell>{r}@demo-retail.example</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
      </Box>
    </Box>
  )
}
