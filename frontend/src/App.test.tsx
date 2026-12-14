import { render, screen } from '@testing-library/react'
import { QueryClient } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import App from './App'

function renderApp() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <MemoryRouter>
      <App queryClient={qc} />
    </MemoryRouter>,
  )
}

afterEach(() => vi.restoreAllMocks())

test('shows API health from /health', async () => {
  vi.spyOn(globalThis, 'fetch').mockResolvedValue(
    new Response(JSON.stringify({ db: 'ok', redis: 'ok' }), { status: 200 }),
  )
  renderApp()
  expect(screen.getByText('Retail Promotion Planner')).toBeTruthy()
  expect(await screen.findByText('db: ok')).toBeTruthy()
  expect(screen.getByText('redis: ok')).toBeTruthy()
})

test('shows unreachable when API errors', async () => {
  vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('network'))
  renderApp()
  expect(await screen.findByText('API unreachable')).toBeTruthy()
})
