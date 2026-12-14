export const API_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:5000'

export interface ApiError {
  error: { code: string; message: string; details?: unknown }
}

export class HttpError extends Error {
  status: number
  body: ApiError | null
  constructor(message: string, status: number, body: ApiError | null) {
    super(message)
    this.status = status
    this.body = body
  }
}

// Access token: memory only (gone on reload). Refresh token: httpOnly cookie set by the API, never readable here.
// The CSRF token is not a secret on its own (useless without the cookie); it survives reloads in localStorage.
const CSRF = 'rpp.csrf'
let accessToken: string | null = null

export const tokens = {
  get access() {
    return accessToken
  },
  get csrf() {
    return localStorage.getItem(CSRF)
  },
  set(access: string, csrf?: string | null) {
    accessToken = access
    if (csrf) localStorage.setItem(CSRF, csrf)
  },
  clear() {
    accessToken = null
    localStorage.removeItem(CSRF)
  },
}

let onUnauthorized: () => void = () => {}
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn
}

let refreshing: Promise<boolean> | null = null

/** Get a new access token from the refresh cookie. Concurrent callers share one request. */
export function refreshAccess(): Promise<boolean> {
  if (!tokens.csrf) return Promise.resolve(false)
  refreshing ??= fetch(`${API_URL}/api/v1/auth/refresh`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'X-CSRF-TOKEN': tokens.csrf ?? '' },
  })
    .then(async (res) => {
      if (!res.ok) return false
      const body = await res.json()
      tokens.set(body.access_token, body.csrf_token)
      return true
    })
    .catch(() => false)
    .finally(() => {
      refreshing = null
    })
  return refreshing
}

type Options = { method?: string; json?: unknown; form?: FormData; raw?: boolean }

export async function api<T>(path: string, opts: Options = {}, retried = false): Promise<T> {
  const headers: Record<string, string> = {}
  if (tokens.access) headers.Authorization = `Bearer ${tokens.access}`
  if (path.startsWith('/auth/') && tokens.csrf) headers['X-CSRF-TOKEN'] = tokens.csrf
  let body: BodyInit | undefined
  if (opts.json !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(opts.json)
  } else if (opts.form) {
    body = opts.form
  }
  const res = await fetch(`${API_URL}/api/v1${path}`, {
    method: opts.method ?? 'GET',
    headers,
    body,
    credentials: path.startsWith('/auth/') ? 'include' : 'same-origin', // cookie only travels to /auth/*
  })
  if (res.status === 401 && !retried && !path.startsWith('/auth/login')) {
    if (await refreshAccess()) return api<T>(path, opts, true)
    tokens.clear()
    onUnauthorized()
  }
  if (opts.raw && res.ok) return (await res.text()) as T
  const data = res.status === 204 ? null : await res.json().catch(() => null)
  if (!res.ok) {
    const err = data as ApiError | null
    throw new HttpError(err?.error?.message ?? res.statusText, res.status, err)
  }
  return data as T
}

export const apiGet = <T,>(path: string) => api<T>(path)
export const apiPost = <T,>(path: string, json: unknown = {}) => api<T>(path, { method: 'POST', json })

export function qs(params: Record<string, string | number | boolean | undefined | null>) {
  const p = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') p.set(k, String(v))
  })
  const s = p.toString()
  return s ? `?${s}` : ''
}

export function errorText(e: unknown): string {
  if (e instanceof HttpError) {
    const d = e.body?.error?.details
    return d ? `${e.message} ${JSON.stringify(d)}` : e.message
  }
  return e instanceof Error ? e.message : String(e)
}

// ---------- types
export type Role = 'admin' | 'marketing' | 'inventory' | 'finance' | 'store' | 'analyst'
export type ValueKind = 'actual' | 'forecast' | 'estimate' | 'synthetic'
export type Page<T> = { items: T[]; page: number; page_size: number; total: number }

export type Me = {
  id: string
  email: string
  full_name: string | null
  role: Role
  organization_id: string
  organization_name: string
  store_ids: string[]
}

export type Kpi = { value: number; value_kind: ValueKind }
export type Series<P> = { value_kind: ValueKind; points: P[] }
export type Dashboard = {
  last_sales_day: string | null
  kpis: Record<string, Kpi>
  series: {
    weekly_sales?: Series<{ week_ending: string; units: number; revenue: number; value_kind: ValueKind }>
    forecast_units?: Series<{ week_ending: string; units: number; value_kind: ValueKind }>
    category_revenue_28d?: Series<{ category: string; revenue: number; value_kind: ValueKind }>
    stock_status?: Series<{ status: string; count: number; value_kind: ValueKind }>
    campaigns_by_status?: Series<{ status: string; count: number; value_kind: ValueKind }>
  }
}

export type Objective = 'clear_excess' | 'grow_revenue' | 'protect_margin'
export type Job = { run_id: string; job_id: string; status: string }
export type Run = {
  id: string
  kind: string
  status: 'queued' | 'running' | 'succeeded' | 'failed'
  params: Record<string, unknown>
  metrics: Record<string, any> | null
  finished_at: string | null
}
export type Recommendation = {
  id: string
  run_id: string
  sku: string
  product_name: string
  store_name: string
  store_id: string
  product_id: string
  discount_pct: string
  start_date: string
  end_date: string
  expected_units: string | null
  expected_revenue: string | null
  expected_margin: string | null
  discount_cost: number | null
  margin_pct: number | null
  available: number | null
  days_of_cover: number | null
  value_kind: ValueKind
  status: 'feasible' | 'flagged' | 'rejected'
  selected: boolean
  rank: number
  reasons: string[]
  explanation: string
  input_snapshot: Record<string, any>
}

export type CampaignStatus = 'draft' | 'submitted' | 'approved' | 'rejected' | 'completed' | 'cancelled'
export type Campaign = {
  id: string
  name: string
  status: CampaignStatus
  objective: Objective | null
  start_date: string
  end_date: string
  budget: string
  needs_finance_review: boolean
  max_discount_pct: string | null
  item_count: number
  expected_units: string
  expected_revenue: string
  expected_margin: string
  value_kind: ValueKind
  created_at: string
}
export type CampaignItem = {
  id: string
  sku: string
  product_name: string
  store_name: string
  discount_pct: string
  reserved_qty: number
  expected_units: string | null
  expected_revenue: string | null
  expected_margin: string | null
  value_kind: ValueKind
}
export type CampaignDetail = Campaign & {
  items: CampaignItem[]
  approvals: { id: string; stage: string; decision: string; comment: string | null; decided_at: string }[]
  allowed_actions: string[]
}

export type InventoryRow = {
  id: string
  store_id: string
  product_id: string
  sku: string
  product_name: string
  on_hand: number
  reserved: number
  available: number
  reorder_level: number
  stock_status: 'low' | 'ok'
  updated_at: string
}
export type Store = { id: string; code: string; name: string }

export type ImportJob = {
  id: string
  kind: string
  status: 'queued' | 'running' | 'succeeded' | 'failed'
  filename: string
  total: number
  inserted: number
  updated: number
  skipped: number
  rejected: number
  error_message: string | null
}

export type DataQuality = {
  products_missing_cost_or_price: { count: number; sample_skus: string[] }
  inventory_stale: { days: number; count: number; sample: { store_code: string; sku: string; updated_at: string }[] }
  rejected_rows: { total: number; by_kind: Record<string, number> }
  synthetic_share: Record<string, { rows: number; synthetic_rows: number; share: number }>
}

export type Scenario = {
  discount: number
  expected_units: number
  status: 'feasible' | 'flagged' | 'rejected'
  reasons: string[]
  margin_pct: number | null
  revenue: number
  margin_value: number
  discount_cost: number
  value_kind: ValueKind
}
export type ForecastView = {
  store: { id: string; name: string }
  sku: string
  product_name: string
  cost_price: string | null
  selling_price: string | null
  last_sales_day: string
  status: 'ok' | 'insufficient_history'
  method: 'xgboost' | 'seasonal_naive'
  history_weeks: number
  base_weekly: number
  clean_weeks: number
  available: number
  elasticity: { elasticity: number; source: string; promos: number }
  history: { week_ending: string; units: number; promo: boolean; out_of_stock: boolean; value_kind: ValueKind }[]
  forecast: {
    week_ending: string
    units: number
    lower: number | null
    upper: number | null
    seasonal_index: number
    value_kind: ValueKind
  }[]
  scenarios_2w: Scenario[]
}

export type Product = {
  id: string
  sku: string
  name: string
  category_id: string | null
  cost_price: string | null
  selling_price: string | null
  status: 'active' | 'inactive' | 'discontinued'
}
export type Category = { id: string; code: string; name: string }

export type Segment = {
  id: string
  name: string
  method: string
  value_kind: ValueKind
  created_at: string
  definition: {
    size: number
    favourite_category: string | null
    avg_recency_days: number
    avg_frequency: number
    avg_monetary: number
    category_share: Record<string, number>
  }
}

export type Policy = {
  version: number
  min_margin_pct: string
  max_discount_pct: string
  safety_buffer_pct: string
  finance_review_discount_pct: string
  finance_review_budget: string
  updated_at: string
}

export type User = {
  id: string
  email: string
  full_name: string | null
  role: Role
  is_active: boolean
  status: 'invited' | 'active' | 'inactive'
  store_ids: string[]
  last_login_at: string | null
}

export type Performance = {
  days: number
  days_with_data: number
  observed_value_kind: ValueKind
  totals: Record<'actual_units' | 'actual_revenue' | 'expected_units_to_date' | 'baseline_units_to_date' | 'lift_vs_baseline', { value: number | null; value_kind: ValueKind }>
  items: {
    sku: string
    product_name: string
    store_name: string
    discount_pct: string
    actual_units: number
    actual_revenue: string
    expected_units_to_date: number
    baseline_units_to_date: number
    lift_vs_baseline: number | null
  }[]
}
