import { render, screen } from '@testing-library/react'
import { QueryClient } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import App from './App'
import { navFor } from './nav'

function renderApp(path = '/') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App queryClient={qc} />
    </MemoryRouter>,
  )
}

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

afterEach(() => {
  vi.restoreAllMocks()
  localStorage.clear()
})

test('signed-out users are sent to the login page with demo hints', async () => {
  renderApp('/planner')
  expect(await screen.findByRole('button', { name: 'Sign in' })).toBeTruthy()
  expect(screen.getByText('finance@demo-retail.example')).toBeTruthy()
})

test('side nav is filtered by role', () => {
  expect(navFor('store').map((n) => n.label)).toEqual(['Dashboard', 'Forecast explorer', 'Inventory', 'Products'])
  expect(navFor('marketing').map((n) => n.label)).toContain('Planner')
  expect(navFor('marketing').map((n) => n.label)).not.toContain('Import')
  expect(navFor('finance').map((n) => n.label)).toContain('Settings')
  expect(navFor('marketing').map((n) => n.label)).not.toContain('Settings')
})

test('signed-in store user sees dashboard and only permitted nav', async () => {
  localStorage.setItem('rpp.csrf', 'csrf')
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = String(input)
    if (url.endsWith('/auth/refresh')) return json({ access_token: 'token', csrf_token: 'csrf' })
    if (url.endsWith('/auth/me'))
      return json({ id: '1', email: 'store@demo-retail.example', role: 'store', organization_name: 'Demo', organization_id: 'o', store_ids: [], full_name: null })
    if (url.endsWith('/analytics/dashboard')) return json({ last_sales_day: null, kpis: {}, series: {} })
    return json({}, 404)
  })
  renderApp('/')
  expect(await screen.findByText(/No sales yet/, {}, { timeout: 8000 })).toBeTruthy()
  expect(screen.getByRole('link', { name: 'Inventory' })).toBeTruthy()
  expect(screen.queryByRole('link', { name: 'Planner' })).toBeNull()
})
