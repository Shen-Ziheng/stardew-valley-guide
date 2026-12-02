export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...options,
    headers: { 'Content-Type': 'application/json', 'X-Stardew-Action': 'local-review', ...options.headers },
  })
  if (!response.ok) {
    let message = `Request failed (${response.status})`
    try { const body = await response.json(); message = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail ?? body) } catch { /* preserve HTTP status */ }
    throw new Error(message)
  }
  return response.json() as Promise<T>
}

export const messageOf = (error: unknown) => error instanceof Error ? error.message : 'An unexpected error occurred.'
