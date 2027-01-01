/**
 * Format an API/OAuth error for playground surfaces.
 *
 * OAuth2 protocol endpoints answer with a flat RFC 6749 §5.2 body
 * (`{error, error_description}`), which the API layer attaches as `data`.
 * Prefer the machine-readable error code (e.g. `invalid_target`) over the
 * raw JSON string when present; fall back to the plain error message.
 */
export function formatFlowError(err: unknown, fallback = 'Failed'): string {
  const data = (err as { data?: unknown } | null)?.data
  if (data && typeof data === 'object' && 'error' in data) {
    const record = data as { error?: unknown; error_description?: unknown }
    if (typeof record.error === 'string' && record.error) {
      const description =
        typeof record.error_description === 'string' ? record.error_description : ''
      return description ? `${record.error}: ${description}` : record.error
    }
  }
  return err instanceof Error ? err.message : fallback
}

export function errorStatus(err: unknown): number | null {
  const status = (err as { status?: unknown } | null)?.status
  return typeof status === 'number' ? status : null
}
