import { CircularProgress, CssBaseline, ThemeProvider } from '@mui/material'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { lazy, type ReactNode } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import type { Role } from './api/client'
import { AuthProvider, hasRole, useAuth } from './auth'
import Layout from './components/Layout'
import { rolesFor } from './nav'
import LoginPage from './pages/LoginPage'
import { theme } from './theme'

// pages load on demand (keeps the first download small)
const DashboardPage = lazy(() => import('./pages/DashboardPage'))
const PlannerPage = lazy(() => import('./pages/PlannerPage'))
const CampaignsPage = lazy(() => import('./pages/CampaignsPage'))
const ForecastPage = lazy(() => import('./pages/ForecastPage'))
const SegmentsPage = lazy(() => import('./pages/SegmentsPage'))
const InventoryPage = lazy(() => import('./pages/InventoryPage'))
const ProductsPage = lazy(() => import('./pages/ProductsPage'))
const ImportPage = lazy(() => import('./pages/ImportPage'))
const DataQualityPage = lazy(() => import('./pages/DataQualityPage'))
const SettingsPage = lazy(() => import('./pages/SettingsPage'))

function Protected({ children, allow }: { children: ReactNode; allow?: readonly Role[] }) {
  const { me, loading } = useAuth()
  if (loading) return <CircularProgress sx={{ m: 4 }} />
  if (!me) return <Navigate to="/login" replace />
  if (allow && !hasRole(me, allow)) return <Navigate to="/" replace />
  return <>{children}</>
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<Protected><Layout /></Protected>}>
        <Route path="/" element={<DashboardPage />} />
        <Route path="/planner" element={<Protected allow={rolesFor('planner')}><PlannerPage /></Protected>} />
        <Route path="/campaigns" element={<Protected allow={rolesFor('campaigns')}><CampaignsPage /></Protected>} />
        <Route path="/campaigns/:id" element={<Protected allow={rolesFor('campaigns')}><CampaignsPage /></Protected>} />
        <Route path="/forecast" element={<ForecastPage />} />
        <Route path="/segments" element={<Protected allow={rolesFor('segments')}><SegmentsPage /></Protected>} />
        <Route path="/inventory" element={<InventoryPage />} />
        <Route path="/products" element={<ProductsPage />} />
        <Route path="/import" element={<Protected allow={rolesFor('import')}><ImportPage /></Protected>} />
        <Route path="/data-quality" element={<Protected allow={rolesFor('data-quality')}><DataQualityPage /></Protected>} />
        <Route path="/settings" element={<Protected allow={rolesFor('settings')}><SettingsPage /></Protected>} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

export default function App({ queryClient }: { queryClient: QueryClient }) {
  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider theme={theme}>
        <CssBaseline />
        <AuthProvider>
          <AppRoutes />
        </AuthProvider>
      </ThemeProvider>
    </QueryClientProvider>
  )
}
