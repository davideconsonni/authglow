import { useState } from 'react'
import { Loader2, ShieldCheck, ShieldX } from 'lucide-react'
import { api } from '../../lib/api'
import { buildDiscoveryPaths } from '../../lib/discoveryUrls'
import { formatFlowError } from '../../lib/playgroundErrors'
import { verifyBoundTokenWithJwks, type JwksDocument, type VerifyResult } from '../../lib/verifyJwt'

interface VerifyWithJwksProps {
  token: string
  /** Selected Resource Server URI used for the exact `aud` check. */
  resource?: string
}

async function loadConfiguredIssuer(): Promise<string> {
  try {
    const meta = await api.get<{ issuer?: string }>('/api/meta')
    if (typeof meta?.issuer === 'string' && meta.issuer) return meta.issuer
  } catch {
    /* fall back to the discovery document */
  }
  try {
    const paths = buildDiscoveryPaths(null)
    const oidc = await api.get<{ issuer?: string }>(paths.oidcPath)
    if (typeof oidc?.issuer === 'string') return oidc.issuer
  } catch {
    /* leave empty → issuer check reports it as unavailable */
  }
  return ''
}

export function VerifyWithJwks({ token, resource = '' }: VerifyWithJwksProps) {
  const [loading, setLoading] = useState(false)
  const [result, setResult] = useState<VerifyResult | null>(null)
  const [error, setError] = useState('')

  const handleVerify = async () => {
    setLoading(true)
    setError('')
    setResult(null)
    try {
      const [jwks, issuer] = await Promise.all([
        api.get<JwksDocument>('/.well-known/jwks.json'),
        loadConfiguredIssuer(),
      ])
      const verified = await verifyBoundTokenWithJwks({
        token,
        jwks,
        expectedIssuer: issuer || undefined,
        expectedAudience: resource.trim() || undefined,
      })
      setResult(verified)
    } catch (err) {
      setError(formatFlowError(err, 'JWKS verification failed'))
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="mt-2 space-y-2">
      <button
        type="button"
        onClick={handleVerify}
        disabled={loading}
        data-testid="verify-with-jwks"
        className="inline-flex items-center gap-1.5 rounded-lg bg-surface-2 px-2.5 py-1.5 text-xs font-medium text-text-secondary hover:bg-surface-3 hover:text-text-primary"
      >
        {loading ? (
          <Loader2 size={13} className="animate-spin" aria-hidden="true" />
        ) : (
          <ShieldCheck size={13} aria-hidden="true" />
        )}
        Verify with JWKS
      </button>

      {error && (
        <p role="alert" className="text-xs text-semantic-error">
          {error}
        </p>
      )}

      {result && (
        <div
          data-testid="jwks-verify-result"
          className={`rounded-xl border p-3 space-y-2 ${
            result.ok
              ? 'border-semantic-success/20 bg-semantic-success/5'
              : 'border-semantic-error/20 bg-semantic-error/5'
          }`}
        >
          <p
            data-testid="jwks-verify-overall"
            className={`flex items-center gap-1.5 text-xs font-semibold ${
              result.ok ? 'text-semantic-success' : 'text-semantic-error'
            }`}
          >
            {result.ok ? (
              <ShieldCheck size={14} aria-hidden="true" />
            ) : (
              <ShieldX size={14} aria-hidden="true" />
            )}
            {result.ok
              ? 'Token is valid for the selected resource'
              : 'Token rejected by offline verification'}
          </p>
          <ul className="space-y-1">
            {result.checks.map((check) => (
              <li
                key={check.id}
                data-testid={`verify-check-${check.id}`}
                data-ok={check.ok ? 'true' : 'false'}
                className={`text-xs ${check.ok ? 'text-text-secondary' : 'text-semantic-error'}`}
              >
                <span className="font-semibold">{check.ok ? 'PASS' : 'FAIL'}</span>{' '}
                {check.label}
                {check.reason ? `: ${check.reason}` : ''}
              </li>
            ))}
          </ul>
          <p data-testid="jwks-verify-note" className="text-xs text-text-muted">
            Offline JWKS verification cannot observe live revocations or policy changes. Live
            revocation checks require token introspection (<code className="font-mono">active:false</code>{' '}
            is all-or-nothing, §3.8).
          </p>
        </div>
      )}
    </div>
  )
}
