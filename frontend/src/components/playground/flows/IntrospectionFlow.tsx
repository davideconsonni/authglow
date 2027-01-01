import { useMemo, useState } from 'react'
import { ChevronDown, ChevronRight, Eye, Loader2, RefreshCw } from 'lucide-react'
import { api } from '../../../lib/api'
import { decodeJwt } from '../../../lib/jwt'
import { formatFlowError } from '../../../lib/playgroundErrors'
import { useResourceServers } from '../../../hooks/useResourceServers'
import { JwtRibbon } from '../../shared/JwtRibbon'
import { usePlaygroundStore } from '../../../stores/playgroundStore'
import { FlowStepper } from '../FlowStepper'
import { JsonHighlight } from '../JsonHighlight'
import { ResourceServerPicker } from '../ResourceServerPicker'
import { ResponsePanel } from '../ResponsePanel'

const STEPS = [
  { id: 'input', label: 'Token' },
  { id: 'auth', label: 'Client Auth' },
  { id: 'result', label: 'Result' },
]

export function IntrospectionFlow() {
  const store = usePlaygroundStore()

  const [currentStep, setCurrentStep] = useState('input')
  const [completed, setCompleted] = useState<string[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [response, setResponse] = useState<string | null>(null)
  const [httpStatus, setHttpStatus] = useState<number | null>(null)

  const [localToken, setLocalToken] = useState(store.accessToken)
  const [localHint, setLocalHint] = useState('')
  const [localClientId, setLocalClientId] = useState(store.clientId)
  const [localClientSecret, setLocalClientSecret] = useState(store.clientSecret)
  const [localResource, setLocalResource] = useState(store.resource ?? '')

  const { servers } = useResourceServers()
  const selectedResource = localResource.trim()
  const selectedServer = servers.find((server) => server.resource_uri === selectedResource)

  const decodedClaims = useMemo(() => decodeJwt(localToken), [localToken])
  const [showDecoded, setShowDecoded] = useState(true)

  const handleInputNext = () => {
    store.setAccessToken(localToken)
    store.setResource?.(localResource.trim())
    setCompleted(['input'])
    setCurrentStep('auth')
  }

  const handleIntrospect = async () => {
    setLoading(true)
    setError('')
    setResponse(null)
    setHttpStatus(null)
    try {
      const formBody: Record<string, string> = { token: localToken }
      if (localHint) formBody.token_type_hint = localHint
      const headers: Record<string, string> = {}
      if (localClientId && localClientSecret) {
        headers['Authorization'] = 'Basic ' + btoa(`${localClientId}:${localClientSecret}`)
      }

      const result = await api.postForm('/oauth2/introspect', formBody, { headers })
      setHttpStatus(200)
      setResponse(JSON.stringify(result, null, 2))
      setCompleted(['input', 'auth'])
      setCurrentStep('result')
    } catch (err: unknown) {
      if (err instanceof Error && 'status' in err) setHttpStatus((err as { status: number }).status)
      const msg = formatFlowError(err)
      setError(msg)
      setResponse(JSON.stringify({ error: msg }, null, 2))
    } finally {
      setLoading(false)
    }
  }

  const handleReset = () => {
    setCurrentStep('input')
    setCompleted([])
    setResponse(null)
    setError('')
    setHttpStatus(null)
  }

  const resourceContext = (
    <div
      data-testid="introspection-resource-context"
      className="rounded-xl border border-surface-2 bg-surface-2/50 p-3 space-y-1 text-xs text-text-secondary"
    >
      {selectedServer ? (
        <>
          <p className="font-semibold text-text-primary">
            Resource context: {selectedServer.name}
          </p>
          <p>
            Canonical URI:{' '}
            <code className="font-mono text-text-primary">{selectedServer.resource_uri}</code>
          </p>
          {selectedServer.introspection_client_id ? (
            <>
              <p>
                Linked confidential introspection client:{' '}
                <code
                  data-testid="introspection-linked-client"
                  className="font-mono text-text-primary"
                >
                  {selectedServer.introspection_client_id}
                </code>
              </p>
              <button
                type="button"
                data-testid="use-linked-introspection-client"
                onClick={() => setLocalClientId(selectedServer.introspection_client_id ?? '')}
                className="rounded-lg bg-brand-wash px-2.5 py-1 text-xs font-medium text-brand-accent hover:bg-brand-wash-faint"
              >
                Use linked confidential client
              </button>
            </>
          ) : (
            <p data-testid="introspection-no-linked-client">
              No linked confidential client — bound introspection is disabled for this Resource
              Server (JWKS-only).
            </p>
          )}
          <p className="text-text-muted">
            Bound introspection is all-or-nothing: any failed live-policy check returns{' '}
            <code className="font-mono">active:false</code> with no partial scope.
          </p>
        </>
      ) : selectedResource ? (
        <>
          <p className="font-semibold text-text-primary">Resource context: custom URI</p>
          <p className="break-all">
            <code className="font-mono text-text-secondary">{selectedResource}</code>
          </p>
          <p className="text-text-muted">
            No registered Resource Server matches this URI — expect{' '}
            <code className="font-mono">invalid_target</code> /{' '}
            <code className="font-mono">active:false</code> (negative testing).
          </p>
        </>
      ) : (
        <p>
          No Resource Server selected — legacy introspection. Bound tokens are introspected by the
          Resource Server&apos;s linked confidential client.
        </p>
      )}
    </div>
  )

  return (
    <div className="space-y-4">
      <FlowStepper steps={STEPS} currentStep={currentStep} completedSteps={completed} />

      {currentStep === 'input' && (
        <div className="space-y-3">
          <p className="text-xs text-text-muted">
            RFC 7662 — Token introspection. {store.accessToken ? 'Access token auto-filled from previous flow.' : 'Paste the token to introspect.'}
          </p>
          <div>
            <label className="block mb-1 text-xs font-medium text-text-muted">Token *</label>
            <textarea aria-label="Token" value={localToken} onChange={(e) => setLocalToken(e.target.value)} placeholder="eyJhbGciOiJSUzI1NiIs..." data-testid="introspect-token-input" rows={4} className="w-full rounded-xl border border-surface-2 bg-surface-1 p-3 font-mono text-xs text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none resize-y" />
          </div>
          <ResourceServerPicker value={localResource} onChange={setLocalResource} servers={servers} />
          {resourceContext}
          <div>
            <label htmlFor="introspection-token-type-hint" className="block mb-1 text-xs font-medium text-text-muted">Token Type Hint</label>
            <select id="introspection-token-type-hint" aria-label="Token Type Hint" value={localHint} onChange={(e) => setLocalHint(e.target.value)} className="w-full rounded-xl border border-surface-2 bg-surface-1 py-2.5 px-3 text-sm text-text-primary focus:border-brand-accent focus:outline-none">
              <option value="">Auto-detect</option>
              <option value="access_token">Access Token</option>
              <option value="refresh_token">Refresh Token</option>
            </select>
          </div>
          {decodedClaims && (
            <div className="rounded-xl border border-surface-2 bg-surface-1 overflow-hidden">
              <button
                onClick={() => setShowDecoded(!showDecoded)}
                className="flex items-center gap-2 w-full px-3 py-2 text-xs font-medium text-text-secondary hover:text-text-primary transition-colors"
              >
                {showDecoded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                Decoded Claims
              </button>
              {showDecoded && (
                <div className="border-t border-surface-2">
                  <div className="px-3 py-2 border-b border-surface-2">
                    <p className="text-xs font-medium text-text-muted mb-1">JWT</p>
                    <JwtRibbon token={localToken} />
                  </div>
                  <div className="px-3 py-2 border-b border-surface-2">
                    <p className="text-xs font-medium text-text-muted mb-1">Header</p>
                    <JsonHighlight json={JSON.stringify(decodedClaims.header, null, 2)} maxHeight="max-h-[160px]" />
                  </div>
                  <div className="px-3 py-2">
                    <p className="text-xs font-medium text-text-muted mb-1">Payload</p>
                    <JsonHighlight json={JSON.stringify(decodedClaims.payload, null, 2)} maxHeight="max-h-[240px]" />
                  </div>
                </div>
              )}
            </div>
          )}
          <button onClick={handleInputNext} disabled={!localToken} className="btn-cta flex items-center gap-2 rounded-xl bg-gradient-cta px-4 py-2 text-sm font-semibold text-white shadow-glow-accent hover:scale-[1.02]">
            Next <Eye size={16} />
          </button>
        </div>
      )}

      {currentStep === 'auth' && (
        <div className="space-y-3">
          <p className="text-xs text-text-muted">Client authentication via Basic Auth header. Required by the introspection endpoint.</p>
          {resourceContext}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block mb-1 text-xs font-medium text-text-muted">Client ID</label>
              <input aria-label="Client ID" value={localClientId} onChange={(e) => setLocalClientId(e.target.value)} placeholder="client_id" className="w-full rounded-xl border border-surface-2 bg-surface-1 py-2.5 px-3 font-mono text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
            </div>
            <div>
              <label className="block mb-1 text-xs font-medium text-text-muted">Client Secret</label>
              <input aria-label="Client Secret" value={localClientSecret} onChange={(e) => setLocalClientSecret(e.target.value)} type="password" autoComplete="off" placeholder="secret" className="w-full rounded-xl border border-surface-2 bg-surface-1 py-2.5 px-3 font-mono text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
            </div>
          </div>
            <button onClick={handleIntrospect} disabled={loading} data-testid="introspect-btn" className="btn-cta flex items-center gap-2 rounded-xl bg-gradient-cta px-4 py-2 text-sm font-semibold text-white shadow-glow-accent hover:scale-[1.02]">
            {loading ? <Loader2 size={16} className="animate-spin" /> : <Eye size={16} />}
            Introspect Token
          </button>
        </div>
      )}

      {currentStep === 'result' && (
        <div className="space-y-3">
          {resourceContext}
          <button onClick={handleReset} className="flex items-center gap-2 rounded-xl bg-surface-2 px-4 py-2 text-sm text-text-secondary hover:bg-surface-3">
            <RefreshCw size={16} /> Introspect Another Token
          </button>
        </div>
      )}

      <ResponsePanel response={response} status={httpStatus} error={error} loading={loading} />
    </div>
  )
}
