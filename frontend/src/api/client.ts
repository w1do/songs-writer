const API_BASE = '/api'

let onUnauthorized: (() => void) | null = null

export function setUnauthorizedHandler(fn: (() => void) | null): void {
  onUnauthorized = fn
}

export class ApiError extends Error {
  status: number
  code: string | null
  data: unknown

  constructor(status: number, message: string, code: string | null = null, data: unknown = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.data = data
  }
}

function parseDetail(detail: unknown): { message: string | null; code: string | null } {
  if (typeof detail === 'string') {
    return { message: detail, code: null }
  }
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => (item && typeof item === 'object' ? (item as { msg?: unknown }).msg : null))
      .filter((msg): msg is string => typeof msg === 'string')
    return { message: messages.length > 0 ? messages.join('; ') : null, code: null }
  }
  if (detail && typeof detail === 'object') {
    const data = detail as { message?: unknown; msg?: unknown; code?: unknown }
    const message =
      typeof data.message === 'string' ? data.message : typeof data.msg === 'string' ? data.msg : null
    const code = typeof data.code === 'string' ? data.code : null
    return { message, code }
  }
  return { message: null, code: null }
}

export async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const isFormData = body instanceof FormData
  const response = await fetch(`${API_BASE}${path}`, {
    method,
    credentials: 'same-origin',
    headers: body === undefined || isFormData ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : isFormData ? body : JSON.stringify(body),
  })

  if (!response.ok) {
    if (response.status === 401 && !path.startsWith('/auth/login')) {
      onUnauthorized?.()
    }
    let message = response.statusText
    let code: string | null = null
    let data: unknown = null
    try {
      data = await response.json()
      const parsed = parseDetail((data as { detail?: unknown } | null)?.detail)
      if (parsed.message) {
        message = parsed.message
      }
      code = parsed.code
    } catch {
      // тело ошибки не JSON, оставляем statusText
    }
    throw new ApiError(response.status, message, code, data)
  }

  if (response.status === 204) {
    return undefined as T
  }
  return (await response.json()) as T
}
