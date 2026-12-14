import type { Role } from './api/client'

export type NavKey = 'dashboard' | 'planner' | 'campaigns' | 'forecast' | 'segments' | 'inventory' | 'products' | 'import' | 'data-quality' | 'settings'
export type NavItem = { key: NavKey; path: string; label: string; section: string; roles: readonly Role[] }

const ALL: Role[] = ['admin', 'marketing', 'inventory', 'finance', 'store', 'analyst']

// Mirrors the backend @require_roles rules; the backend still enforces them.
export const NAV: NavItem[] = [
  { key: 'dashboard', path: '/', label: 'Dashboard', section: 'Overview', roles: ALL },
  { key: 'planner', path: '/planner', label: 'Planner', section: 'Promotions', roles: ['admin', 'marketing', 'finance', 'analyst', 'inventory'] },
  { key: 'campaigns', path: '/campaigns', label: 'Campaigns', section: 'Promotions', roles: ['admin', 'marketing', 'finance', 'inventory', 'analyst'] },
  { key: 'forecast', path: '/forecast', label: 'Forecast explorer', section: 'Insights', roles: ALL },
  { key: 'segments', path: '/segments', label: 'Customer segments', section: 'Insights', roles: ['admin', 'marketing', 'analyst'] },
  { key: 'inventory', path: '/inventory', label: 'Inventory', section: 'Data', roles: ALL },
  { key: 'products', path: '/products', label: 'Products', section: 'Data', roles: ALL },
  { key: 'import', path: '/import', label: 'Import', section: 'Data', roles: ['admin', 'inventory', 'analyst'] },
  { key: 'data-quality', path: '/data-quality', label: 'Data quality', section: 'Data', roles: ['admin', 'inventory', 'marketing', 'finance', 'analyst'] },
  { key: 'settings', path: '/settings', label: 'Settings', section: 'Admin', roles: ['admin', 'finance'] },
]

export const navFor = (role: Role | undefined) => NAV.filter((n) => role && n.roles.includes(role))
export const rolesFor = (key: NavKey) => NAV.find((n) => n.key === key)!.roles
