const inr = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 })
const num = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 })

export const money = (v: number | string | null | undefined) => (v == null ? '—' : inr.format(Number(v)))
export const count = (v: number | string | null | undefined) => (v == null ? '—' : num.format(Number(v)))
export const pct = (v: number | string | null | undefined, digits = 0) =>
  v == null ? '—' : `${Number(v).toFixed(digits)}%`
export const label = (s: string) => s.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())
