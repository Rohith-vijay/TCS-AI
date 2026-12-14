import { Card, CardContent, Chip, Container, Stack, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { apiGet, type Health } from '../api/client'

export default function HomePage() {
  const { data, isLoading, isError } = useQuery({
    queryKey: ['health'],
    queryFn: () => apiGet<Health>('/health'),
    retry: false,
  })

  return (
    <Container maxWidth="md" sx={{ py: 6 }}>
      <Typography variant="h4" component="h1" gutterBottom>
        Retail Promotion Planner
      </Typography>
      <Card variant="outlined">
        <CardContent>
          <Typography variant="subtitle1" gutterBottom>
            API status
          </Typography>
          {isLoading && <Typography>Checking…</Typography>}
          {isError && <Chip color="error" label="API unreachable" />}
          {data && (
            <Stack direction="row" spacing={1}>
              <Chip color={data.db === 'ok' ? 'success' : 'error'} label={`db: ${data.db}`} />
              <Chip color={data.redis === 'ok' ? 'success' : 'error'} label={`redis: ${data.redis}`} />
            </Stack>
          )}
        </CardContent>
      </Card>
    </Container>
  )
}
