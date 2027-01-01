import { useState } from 'react'
import { BookOpen, Loader2, RefreshCw } from 'lucide-react'
import { api } from '../../../lib/api'
import { buildDiscoveryPaths, type DiscoveryPaths } from '../../../lib/discoveryUrls'
import { errorStatus, formatFlowError } from '../../../lib/playgroundErrors'
import { FlowStepper } from '../FlowStepper'
import { JsonHighlight } from '../JsonHighlight'
import { ResponsePanel } from '../ResponsePanel'

const STEPS = [
  { id: 'fetch', label: 'Fetch' },
  { id: 'result', label: 'Metadata' },
]

type JsonObject = Record<string, unknown>

interface DiscoveryState {
  paths: DiscoveryPaths
  oidc: JsonObject
  rfc8414: JsonObject | null
  rfc8414Error: string
  rfc8414Status: number | null
  cimdEnabled: boolean
}

interface WrongUrlState {
  path: string
  status: number | null
  rejected: boolean
  error: string
}

export function OidcDiscoveryFlow() {
  const [currentStep, setCurrentStep] = useState('fetch')
  const [completed, setCompleted] = useState<string[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [response, setResponse] = useState<string | null>(null)
  const [httpStatus, setHttpStatus] = useState<number | null>(null)
  const [result, setResult] = useState<DiscoveryState | null>(null)
  const [wrongLoading, setWrongLoading] = useState(false)
  const [wrongResult, setWrongResult] = useState<WrongUrlState | null>(null)

  const handleFetch = async () => {
    setLoading(true)
    setError('')
    setResponse(null)
    setHttpStatus(null)
    setWrongResult(null)
    try {
      let issuer = ''
      try {
        const meta = await api.get<{ issuer?: string }>('/api/meta')
        if (meta && typeof meta.issuer === 'string') issuer = meta.issuer
      } catch {
        /* meta is an optimization; discovery still works from the default path */
      }

      let paths = buildDiscoveryPaths(issuer)
      const oidc = await api.get<JsonObject>(paths.oidcPath)
      const oidcIssuer = typeof oidc?.issuer === 'string' ? oidc.issuer : ''
      if (!issuer && oidcIssuer) {
        issuer = oidcIssuer
        paths = buildDiscoveryPaths(issuer)
      }

      let rfc8414: JsonObject | null = null
      let rfc8414Error = ''
      let rfc8414Status: number | null = null
      try {
        rfc8414 = await api.get<JsonObject>(paths.rfc8414Path)
        rfc8414Status = 200
      } catch (err) {
        rfc8414Status = errorStatus(err)
        rfc8414Error = formatFlowError(err, 'RFC 8414 metadata fetch failed')
        setError(rfc8414Error)
      }

      const cimdEnabled =
        oidc?.client_id_metadata_document_supported === true ||
        rfc8414?.client_id_metadata_document_supported === true
      const combined = rfc8414
        ? { oidc_discovery: oidc, rfc8414 }
        : { oidc_discovery: oidc, rfc8414_error: rfc8414Error || 'unavailable' }

      setHttpStatus(200)
      setResponse(JSON.stringify(combined, null, 2))
      setResult({ paths, oidc, rfc8414, rfc8414Error, rfc8414Status, cimdEnabled })
      setCompleted(['fetch'])
      setCurrentStep('result')
    } catch (err: unknown) {
      setHttpStatus(errorStatus(err))
      const msg = formatFlowError(err)
      setError(msg)
      setResponse(JSON.stringify({ error: msg }, null, 2))
    } finally {
      setLoading(false)
    }
  }

  const handleTestWrongWellKnown = async () => {
    if (!result) return
    setWrongLoading(true)
    setWrongResult(null)
    try {
      await api.get(result.paths.wrongWellKnownPath)
      setWrongResult({
        path: result.paths.wrongWellKnownPath,
        status: 200,
        rejected: false,
        error: 'Unexpected 200 response for a non-spec well-known URL',
      })
    } catch (err: unknown) {
      const status = errorStatus(err)
      setWrongResult({
        path: result.paths.wrongWellKnownPath,
        status,
        rejected: status === 404,
        error: formatFlowError(err),
      })
    } finally {
      setWrongLoading(false)
    }
  }

  const handleReset = () => {
    setCurrentStep('fetch')
    setCompleted([])
    setResponse(null)
    setError('')
    setHttpStatus(null)
    setResult(null)
    setWrongResult(null)
  }

  return (
    <div className="space-y-4">
      <FlowStepper steps={STEPS} currentStep={currentStep} completedSteps={completed} />

      {currentStep === 'fetch' && (
        <div className="space-y-3">
          <p className="text-xs text-text-muted">
            OpenID Connect Discovery — Returns the OIDC provider metadata including all endpoint URLs, supported scopes, response types, and cryptographic keys URI.
          </p>
          <div className="flex items-center gap-3 p-3 rounded-xl bg-surface-2/50 border border-surface-2">
            <code className="text-sm font-mono text-text-secondary">GET /.well-known/openid-configuration</code>
          </div>
          <button
            onClick={handleFetch}
            disabled={loading}
            className="flex items-center gap-2 rounded-xl bg-gradient-cta px-4 py-2 text-sm font-semibold text-white shadow-glow-accent hover:scale-[1.02] btn-cta"
          >
            {loading ? <Loader2 size={16} className="animate-spin" /> : <BookOpen size={16} />}
            Fetch Discovery Document
          </button>
        </div>
      )}

      {currentStep === 'result' && result && (
        <div className="space-y-3">
          <button onClick={handleReset} className="flex items-center gap-2 rounded-xl bg-surface-2 px-4 py-2 text-sm text-text-secondary hover:bg-surface-3">
            <RefreshCw size={16} /> Fetch Again
          </button>

          <div className="rounded-xl border border-surface-2 bg-surface-1 p-3 space-y-1">
            <p className="text-xs font-semibold uppercase tracking-wider text-text-muted">
              OIDC Discovery
            </p>
            <code data-testid="discovery-oidc-url" className="block break-all text-xs font-mono text-text-secondary">
              {result.paths.oidcUrl ?? result.paths.oidcPath}
            </code>
          </div>

          <div className="rounded-xl border border-surface-2 bg-surface-1 p-3 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-xs font-semibold uppercase tracking-wider text-text-muted">
                RFC 8414 Authorization Server Metadata
              </p>
              {result.cimdEnabled && (
                <span
                  data-testid="discovery-cimd-flag"
                  className="inline-flex items-center rounded-lg bg-brand-wash px-2 py-0.5 text-xs font-medium text-brand-accent"
                >
                  CIMD enabled · client_id_metadata_document_supported=true
                </span>
              )}
            </div>
            <code data-testid="discovery-rfc8414-url" className="block break-all text-xs font-mono text-text-secondary">
              {result.paths.rfc8414Url ?? result.paths.rfc8414Path}
            </code>
            {result.rfc8414 ? (
              <JsonHighlight json={JSON.stringify(result.rfc8414, null, 2)} maxHeight="max-h-[320px]" />
            ) : (
              <p role="alert" className="text-xs text-semantic-error">
                {result.rfc8414Status ? `${result.rfc8414Status}: ` : ''}
                {result.rfc8414Error || 'RFC 8414 metadata unavailable'}
              </p>
            )}
            <div className="pt-1">
              <button
                type="button"
                onClick={handleTestWrongWellKnown}
                disabled={wrongLoading}
                data-testid="discovery-wrong-url-btn"
                className="inline-flex items-center gap-1.5 rounded-lg bg-surface-2 px-2.5 py-1.5 text-xs font-medium text-text-secondary hover:bg-surface-3 hover:text-text-primary"
              >
                {wrongLoading ? <Loader2 size={13} className="animate-spin" /> : null}
                Test wrong well-known URL
              </button>
              {wrongResult && (
                <p
                  data-testid="discovery-wrong-url-result"
                  className={`mt-1 text-xs ${
                    wrongResult.rejected ? 'text-semantic-success' : 'text-semantic-error'
                  }`}
                >
                  GET {wrongResult.path} →{' '}
                  {wrongResult.status ?? 'error'}{' '}
                  {wrongResult.rejected
                    ? '(rejected as expected)'
                    : `(${wrongResult.error})`}
                </p>
              )}
            </div>
          </div>
        </div>
      )}

      <ResponsePanel response={response} status={httpStatus} error={error} loading={loading} />
    </div>
  )
}
