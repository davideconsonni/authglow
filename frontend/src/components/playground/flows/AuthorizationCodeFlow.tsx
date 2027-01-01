import { useState } from 'react'
import { ArrowRight, ExternalLink, Loader2, RefreshCw } from 'lucide-react'
import { api } from '../../../lib/api'
import { usePlaygroundStore, generateState } from '../../../stores/playgroundStore'
import { generateOAuthNonce, generatePkceChallenge, generatePkceVerifier, parseAuthorizationCallback, PLAYGROUND_TRANSACTION_KEY, readJwtClaim } from '../../../lib/oauthCrypto'
import { FlowStepper } from '../FlowStepper'
import { ResponsePanel } from '../ResponsePanel'
import { ResourceServerPicker } from '../ResourceServerPicker'
import { ScopePicker } from '../../shared/ScopePicker'
import { formatFlowError } from '../../../lib/playgroundErrors'

const STEPS = [
  { id: 'config', label: 'Configure' },
  { id: 'authorize', label: 'Authorize' },
  { id: 'code', label: 'Exchange Code' },
  { id: 'tokens', label: 'Tokens' },
]

async function createPkcePair(): Promise<{ verifier: string; challenge: string }> {
  const verifier = generatePkceVerifier()
  return { verifier, challenge: await generatePkceChallenge(verifier) }
}

export function AuthorizationCodeFlow() {
  const store = usePlaygroundStore()

  const [currentStep, setCurrentStep] = useState('config')
  const [completed, setCompleted] = useState<string[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [response, setResponse] = useState<string | null>(null)
  const [httpStatus, setHttpStatus] = useState<number | null>(null)

  const [localClientId, setLocalClientId] = useState(store.clientId)
  const [localClientSecret, setLocalClientSecret] = useState(store.clientSecret)
  const [localRedirectUri, setLocalRedirectUri] = useState(store.redirectUri || `${window.location.origin}/admin/playground/oauth/callback`)
  const [localScopes, setLocalScopes] = useState(store.scopes)
  const [localResource, setLocalResource] = useState(store.resource ?? '')
  const [localState, setLocalState] = useState(store.state)
  const [localCode, setLocalCode] = useState(store.authCode)
  const [callbackUrl, setCallbackUrl] = useState('')
  const [localNonce] = useState(store.nonce || generateOAuthNonce())
  const [codeVerifier, setCodeVerifier] = useState('')
  const [codeChallenge, setCodeChallenge] = useState('')

  const authUrl = (() => {
    if (!localClientId || !localRedirectUri) return ''
    const params = new URLSearchParams({
      response_type: 'code',
      client_id: localClientId,
      redirect_uri: localRedirectUri,
      scope: localScopes.replace(/\s+/g, ' ').trim(),
      state: localState,
      code_challenge: codeChallenge,
      code_challenge_method: 'S256',
      nonce: localNonce,
    })
    if (localResource.trim()) params.set('resource', localResource.trim())
    return `${window.location.origin}/oauth2/authorize?${params.toString()}`
  })()

  const handleConfigNext = async () => {
    const pkce = await createPkcePair()
    setCodeVerifier(pkce.verifier)
    setCodeChallenge(pkce.challenge)
    sessionStorage.setItem(PLAYGROUND_TRANSACTION_KEY, JSON.stringify({
      clientId: localClientId,
      clientSecret: localClientSecret,
      redirectUri: localRedirectUri,
      scopes: localScopes,
      resource: localResource.trim() || undefined,
      state: localState,
      nonce: localNonce,
      codeVerifier: pkce.verifier,
    }))
    store.setClientId(localClientId)
    store.setClientSecret(localClientSecret)
    store.setRedirectUri(localRedirectUri)
    store.setScopes(localScopes)
    store.setResource?.(localResource.trim())
    store.setState(localState)
    store.setNonce(localNonce)
    setCompleted(['config'])
    setCurrentStep('authorize')
  }

  const handleAuthorizeNext = () => {
    setCompleted(['config', 'authorize'])
    setCurrentStep('code')
  }

  const handleExchangeCode = async () => {
    setLoading(true)
    setError('')
    setResponse(null)
    setHttpStatus(null)
    try {
      const exchangeCode = callbackUrl.trim()
        ? parseAuthorizationCallback(callbackUrl.trim(), localRedirectUri, localState)
        : localCode
      if (!exchangeCode) throw new Error('Authorization code or callback URL is required')
      const formBody: Record<string, string> = {
        grant_type: 'authorization_code',
        code: exchangeCode,
        redirect_uri: localRedirectUri,
        code_verifier: codeVerifier || '',
      }
      if (localClientId) formBody.client_id = localClientId
      if (localResource.trim()) formBody.resource = localResource.trim()
      // Strict channel: a `client_secret_basic` client authenticates
      // via the HTTP Basic header, never the form body.
      const headers =
        localClientId && localClientSecret
          ? { Authorization: `Basic ${btoa(`${localClientId}:${localClientSecret}`)}` }
          : undefined

      const result = await api.postForm('/oauth2/token', formBody, { headers })
      const r = result as Record<string, unknown>
      const idToken = typeof r.id_token === 'string' ? r.id_token : ''
      if (localScopes.split(/\s+/).includes('openid') && readJwtClaim<string>(idToken, 'nonce') !== localNonce) {
        throw new Error('OIDC nonce validation failed')
      }

      store.persistTokens(
        (r.access_token as string) || '',
        (r.refresh_token as string) || '',
        idToken,
      )
      setLocalCode(store.authCode)

      setHttpStatus(200)
      setResponse(JSON.stringify(result, null, 2))
      setCompleted(['config', 'authorize', 'code'])
      setCurrentStep('tokens')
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
    setCurrentStep('config')
    setCompleted([])
    setResponse(null)
    setError('')
    setHttpStatus(null)
  }

  return (
    <div className="space-y-4">
      <FlowStepper steps={STEPS} currentStep={currentStep} completedSteps={completed} />

      {currentStep === 'config' && (
        <div className="space-y-3">
          <p className="text-xs text-text-muted">
            Configure the OAuth2 client parameters for the Authorization Code flow.
          </p>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block mb-1 text-xs font-medium text-text-muted">Client ID *</label>
              <input aria-label="Client ID" value={localClientId} onChange={(e) => setLocalClientId(e.target.value)} placeholder="your_client_id" data-testid="playground-client-id" className="w-full rounded-xl border border-surface-2 bg-surface-1 py-2.5 px-3 font-mono text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
            </div>
            <div>
              <label className="block mb-1 text-xs font-medium text-text-muted">Client Secret</label>
              <input aria-label="Client Secret" value={localClientSecret} onChange={(e) => setLocalClientSecret(e.target.value)} type="password" autoComplete="off" placeholder="secret" data-testid="playground-client-secret" className="w-full rounded-xl border border-surface-2 bg-surface-1 py-2.5 px-3 font-mono text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
            </div>
          </div>
          <div>
            <label className="block mb-1 text-xs font-medium text-text-muted">Redirect URI *</label>
            <input aria-label="Redirect URI" value={localRedirectUri} onChange={(e) => setLocalRedirectUri(e.target.value)} placeholder="http://localhost:3000/callback" data-testid="playground-redirect-uri" className="w-full rounded-xl border border-surface-2 bg-surface-1 py-2.5 px-3 font-mono text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block mb-1 text-xs font-medium text-text-muted">Scopes</label>
              <ScopePicker value={localScopes} onChange={setLocalScopes} placeholder="Add custom scope" />
            </div>
            <div className="flex items-end gap-2">
              <div className="flex-1">
                <label className="block mb-1 text-xs font-medium text-text-muted">State</label>
                <input aria-label="State" value={localState} onChange={(e) => setLocalState(e.target.value)} className="w-full rounded-xl border border-surface-2 bg-surface-1 py-2.5 px-3 font-mono text-sm text-text-primary focus:border-brand-accent focus:outline-none" />
              </div>
              <button onClick={() => setLocalState(generateState())} className="rounded-xl bg-surface-2 px-3 py-2.5 text-text-muted hover:text-text-secondary" title="Regenerate state"><RefreshCw size={14} /></button>
            </div>
          </div>
          <ResourceServerPicker
            value={localResource}
            onChange={setLocalResource}
            onApplySuggestedScopes={setLocalScopes}
          />
          <button onClick={handleConfigNext} disabled={!localClientId || !localRedirectUri} data-testid="playground-config-next" className="btn-cta flex items-center gap-2 rounded-xl bg-gradient-cta px-4 py-2 text-sm font-semibold text-white shadow-glow-accent hover:scale-[1.02]">
            Next <ArrowRight size={16} />
          </button>
        </div>
      )}

      {currentStep === 'authorize' && (
        <div className="space-y-3">
          <p className="text-xs text-text-muted">
            Open this URL in a browser to authenticate. After approval you'll be redirected to the callback with a <code className="text-brand-accent">?code=...</code> parameter.
          </p>
          <div className="rounded-xl border border-surface-2 bg-surface-2/50 p-4 space-y-3">
            <code className="block break-all text-xs font-mono text-text-secondary">
              {authUrl}
            </code>
            <div className="flex gap-2">
              <a
                href={authUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center gap-1.5 rounded-lg bg-brand-wash px-3 py-1.5 text-xs font-medium text-brand-accent hover:bg-brand-wash-faint"
              >
                <ExternalLink size={14} /> Open in Browser
              </a>
            </div>
          </div>
          <button onClick={handleAuthorizeNext} className="flex items-center gap-2 rounded-xl bg-gradient-cta px-4 py-2 text-sm font-semibold text-white shadow-glow-accent hover:scale-[1.02]">
            I have the code <ArrowRight size={16} />
          </button>
        </div>
      )}

      {currentStep === 'code' && (
        <div className="space-y-3">
          <p className="text-xs text-text-muted">
            Paste the full callback URL to validate state automatically, or enter only the code for compatibility.
          </p>
          <div>
            <label className="block mb-1 text-xs font-medium text-text-muted">Callback URL</label>
            <input aria-label="Callback URL" value={callbackUrl} onChange={(e) => setCallbackUrl(e.target.value)} placeholder={`${localRedirectUri}?code=...&state=...`} data-testid="playground-callback-url" className="w-full rounded-xl border border-surface-2 bg-surface-1 py-2.5 px-3 font-mono text-xs text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
          </div>
          <div>
            <label className="block mb-1 text-xs font-medium text-text-muted">Authorization Code *</label>
            <input aria-label="Authorization Code" value={localCode} onChange={(e) => { setLocalCode(e.target.value); setCallbackUrl(''); store.setAuthCode(e.target.value) }} placeholder="Paste the code from ?code=..." data-testid="playground-auth-code" className="w-full rounded-xl border border-surface-2 bg-surface-1 py-2.5 px-3 font-mono text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
          </div>
          <button
            onClick={handleExchangeCode}
            disabled={loading || (!localCode && !callbackUrl.trim())}
            data-testid="playground-exchange-code"
            className="flex items-center gap-2 rounded-xl bg-gradient-cta px-4 py-2 text-sm font-semibold text-white shadow-glow-accent hover:scale-[1.02] btn-cta"
          >
            {loading ? <Loader2 size={16} className="animate-spin" /> : <ArrowRight size={16} />}
            Exchange Code for Tokens
          </button>
        </div>
      )}

      {currentStep === 'tokens' && (
        <div className="space-y-3">
          <div className="flex items-center gap-3 p-3 rounded-xl bg-semantic-success/10 border border-semantic-success/20">
            <span className="text-xs text-semantic-success">Tokens obtained and auto-saved. Use them in any other flow.</span>
          </div>
          <button onClick={handleReset} className="flex items-center gap-2 rounded-xl bg-surface-2 px-4 py-2 text-sm text-text-secondary hover:bg-surface-3">
            <RefreshCw size={16} /> Start Over
          </button>
        </div>
      )}

      <ResponsePanel
        response={response}
        status={httpStatus}
        error={error}
        loading={loading}
        resource={localResource.trim()}
      />
    </div>
  )
}
