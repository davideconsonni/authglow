// Mirror of the backend Event Catalog (authglow/models/webhook_events.py).
export const WEBHOOK_EVENT_TYPES = [
  'user.created',
  'user.updated',
  'user.deleted',
  'login.success',
  'login.failed',
  'password.changed',
  'mfa.enrolled',
  'session.revoked',
  'webhook.test',
] as const

// Mirror of the backend URL policy (authglow/api/webhooks.py:
// _validate_registration_url). Returns an error message or null.
export function validateWebhookUrl(url: string, insecure: boolean): string | null {
  let parsed: URL
  try {
    parsed = new URL(url.trim())
  } catch {
    return "Invalid URL (e.g. 'http://' with no hostname)."
  }
  if (!parsed.hostname) return 'URL is missing a hostname.'
  if (parsed.protocol === 'https:') return null
  if (parsed.protocol === 'http:') {
    return insecure
      ? null
      : 'HTTP requires the "Allow insecure HTTP" flag for this endpoint.'
  }
  return `Unsupported scheme: ${parsed.protocol.replace(':', '')}.`
}

export interface WebhookEndpointRow {
  id: string
  url: string
  events: string[]
  active: boolean
  insecure: boolean
  masked_secret: string
  created_at: string
  updated_at: string
}

export interface Delivery {
  id: string
  event_type: string
  attempt: number
  ok: boolean
  status_code: number | null
  error: string | null
  duration_ms: number
  delivered_at: string
}
