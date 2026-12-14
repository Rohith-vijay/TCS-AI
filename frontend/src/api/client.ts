export const API_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:5000'

export interface ApiError {
  error: { code: string; message: string; details?: unknown }
}

export async function apiGet<T>(path: string): Promise<T> {
  const res = await fetch(`${API_URL}${path}`)
  const body = await res.json().catch(() => null)
  if (!res.ok) {
    const msg = (body as ApiError | null)?.error?.message ?? res.statusText
    throw Object.assign(new Error(msg), { status: res.status, body })
  }
  return body as T
}

export type Health = { db: string; redis: string }
