import { useMemo } from 'react'
import { JsonHighlight } from './JsonHighlight'
import { VerifyWithJwks } from './VerifyWithJwks'
import { BOUND_TOKEN_TYPS } from '../../lib/verifyJwt'

function base64UrlDecode(str: string): string {
  let base64 = str.replace(/-/g, '+').replace(/_/g, '/')
  const pad = base64.length % 4
  if (pad) base64 += '='.repeat(4 - pad)
  return atob(base64)
}

function decodeJwt(token: string): Record<string, unknown> | null {
  const parts = token.split('.')
  if (parts.length < 2) return null
  try {
    return JSON.parse(base64UrlDecode(parts[1]))
  } catch {
    return null
  }
}

function decodeJwtHeader(token: string): Record<string, unknown> | null {
  const parts = token.split('.')
  if (parts.length < 3) return null
  try {
    return JSON.parse(base64UrlDecode(parts[0]))
  } catch {
    return null
  }
}

function isBoundTyp(typ: unknown): boolean {
  return typeof typ === 'string' && BOUND_TOKEN_TYPS.has(typ.trim().toLowerCase())
}

function formatClaim(value: unknown): string {
  if (value === undefined || value === null) return '—'
  if (typeof value === 'string') return value
  return JSON.stringify(value)
}

interface JwtDecoderProps {
  response: string
  /** Selected Resource Server URI; non-empty activates bound-token UI. */
  resource?: string
}

export function JwtDecoder({ response, resource = '' }: JwtDecoderProps) {
  const tokens = useMemo(() => {
    try {
      const parsed = JSON.parse(response)
      const found: { label: string; value: string }[] = []
      if (parsed.access_token) found.push({ label: 'Access Token', value: parsed.access_token })
      if (parsed.refresh_token) found.push({ label: 'Refresh Token', value: parsed.refresh_token })
      if (parsed.id_token) found.push({ label: 'ID Token', value: parsed.id_token })
      return found
    } catch {
      return []
    }
  }, [response])

  if (tokens.length === 0) {
    return (
      <div className="min-h-[120px] rounded-xl border border-surface-2 bg-surface-2/50 p-4 flex items-center justify-center text-xs text-text-muted">
        No JWT tokens found in this response.
      </div>
    )
  }

  const selectedResource = resource.trim()

  return (
    <div className="space-y-3">
      {tokens.map(t => {
        const payload = decodeJwt(t.value)
        if (!payload) {
          return (
            <div key={t.label} className="rounded-xl border border-semantic-error/20 bg-semantic-error/5 p-3 text-xs text-semantic-error">
              {t.label}: failed to decode
            </div>
          )
        }
        const header = decodeJwtHeader(t.value)
        const isBoundCandidate =
          t.label === 'Access Token' && (selectedResource !== '' || isBoundTyp(header?.typ))
        const highlightedClaims: Array<[string, unknown]> = [
          ['typ', header?.typ],
          ['aud', payload.aud],
          ['client_id', payload.client_id],
          ['azp', payload.azp],
          ['scope', payload.scope],
        ]
        return (
          <div key={t.label} className="space-y-1">
            <p className="text-xs font-semibold uppercase tracking-wider text-text-muted">{t.label}</p>
            {isBoundCandidate && (
              <div
                data-testid="bound-token-claims"
                className="rounded-xl border border-brand-accent/30 bg-brand-wash/40 p-3 space-y-1.5"
              >
                <p className="text-xs font-semibold text-brand-accent">Bound token claims</p>
                <dl className="grid grid-cols-1 gap-1 sm:grid-cols-2">
                  {highlightedClaims.map(([name, value]) => (
                    <div
                      key={name}
                      data-testid={`bound-claim-${name}`}
                      className="flex items-baseline gap-2 text-xs"
                    >
                      <dt className="font-mono text-text-muted">{name}</dt>
                      <dd className="font-mono text-text-primary break-all">
                        {formatClaim(value)}
                      </dd>
                    </div>
                  ))}
                </dl>
                <VerifyWithJwks token={t.value} resource={selectedResource} />
              </div>
            )}
            <JsonHighlight json={JSON.stringify(payload, null, 2)} maxHeight="max-h-[400px]" />
          </div>
        )
      })}
    </div>
  )
}
